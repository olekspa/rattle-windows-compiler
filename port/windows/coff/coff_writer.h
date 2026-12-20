#pragma once
#define NOMINMAX
#include <windows.h>
#include <filesystem>
#include <fstream>
#include <vector>
#include <map>
#include <algorithm>
#include <stdexcept>
#include <charconv>
#include <string_view>
#include <cstdint>
#include <cstring>

namespace rattle::coff {
using Bytes = std::vector<unsigned char>;
using Numbers = std::vector<uint64_t>;
inline void require(bool ok, const char *reason) {
    if (!ok) throw std::runtime_error(reason);
}

// Consume only the normal form of Option (List Nat), never source syntax or
// instructions. Do not salvage partial values from diagnostics or truncation.
inline Numbers read_image(std::string_view s) {
    auto take = [&](std::string_view prefix) {
        if (!s.starts_with(prefix)) return false;
        s.remove_prefix(prefix.size());
        return true;
    };
    require(take("std.Option.some ("), "bootstrap backend refused a reachable item or layout");
    Numbers result;
    while (!take("[])")) {
        uint64_t value;
        auto [next, ec] = std::from_chars(s.data(), s.data()+s.size(), value);
        require(ec == std::errc{}, "bad integer in backend output");
        s.remove_prefix(next-s.data());
        require(take(" \xe2\x88\xb7 "), "bad list in backend output");
        result.push_back(value);
    }
    require(s.empty() || s=="\n" || s=="\r\n", "trailing backend output");
    return result;
}

struct Object {
    Bytes section{0x0f,0x0b,0x0f,0x0b}; // overflow and panic terminate with UD2
    std::vector<IMAGE_SYMBOL> symbols;
    std::vector<IMAGE_RELOCATION> relocations;
    std::map<DWORD,DWORD> starts;
    struct Pointer { DWORD field, target; };
    std::vector<Pointer> pointers;

    void symbol(DWORD start, bool function) {
        IMAGE_SYMBOL s{};
        const char* name = start == 32 ? "rt_main" : "rt_item";
        std::memcpy(s.N.ShortName, name, std::strlen(name));
        s.SectionNumber = 1;
        s.Value = start;
        s.Type = function ? 0x20 : 0;
        s.StorageClass = start == 32 ? IMAGE_SYM_CLASS_EXTERNAL : IMAGE_SYM_CLASS_STATIC;
        require(starts.emplace(start, static_cast<DWORD>(symbols.size())).second, "duplicate item offset");
        symbols.push_back(s);
    }

    // Fixed offsets shared with Emit.location. A tail jump preserves the
    // Rattle return address and leaves the Microsoft ABI bridge in pages.asm.
    static const char* syscall_name(uint64_t id) {
        switch(id) {
#include "../../out/syscalls.inc"
        default: throw std::runtime_error("unbound Rattle system call "+std::to_string(id));
        }
    }
    void jump_at(DWORD offset,const char* name) {
        require(std::strlen(name)<=8,"COFF symbol too long");
        IMAGE_SYMBOL sym{};
        std::memcpy(sym.N.ShortName,name,std::strlen(name));
        sym.StorageClass=IMAGE_SYM_CLASS_EXTERNAL;
        sym.Type=0x20;
        IMAGE_RELOCATION rel{};
        rel.Type=IMAGE_REL_AMD64_REL32;
        rel.VirtualAddress=offset+1;
        rel.SymbolTableIndex=static_cast<DWORD>(symbols.size());
        symbols.push_back(sym);
        relocations.push_back(rel);
        section[offset]=0xe9;
        std::memset(section.data()+offset+1,0,4);
    }
    void routine(const char* name) {
        auto offset=static_cast<DWORD>(section.size());
        section.resize(offset+5);
        jump_at(offset,name);
    }

    explicit Object(const Numbers& ns) {
        static_assert(sizeof(IMAGE_SYMBOL)==18 && sizeof(IMAGE_RELOCATION)==10);
        // The emitter returns reverse discovery order. Maintain a single
        // read/execute extent so all its image-relative references stay valid.
        routine("rt_map");
        routine("rt_unmap");
        routine("rt_remap");
        routine("rt_wait");
        routine("rt_wake");
        size_t i = 0;
        uint64_t upper = 1ull << 31;
        std::vector<DWORD> writable;
        bool inputs=false, tls_done=false;
        DWORD tls_lo=0, tls_hi=0;
        while (i < ns.size()) {
            require(ns.size()-i>=4, "truncated block");
            auto kind=ns[i++], start=ns[i++], size=ns[i++], refs=ns[i++];
            require(kind>=1 && kind<=7, "unknown image block kind");
            require(start>=32 && start<upper && size<=upper-start, "invalid or overlapping item");
            require(size<=ns.size()-i && refs<=ns.size()-i-size && refs%3==0, "invalid block length");
            require(start!=32 || (kind==1 && size!=0), "entry is not code");
            if (section.size()<start+size) section.resize(static_cast<size_t>(start+size),0xcc);
            if (kind==6) {
                require(!tls_done && start%4096==0 && size>0 && refs==0,"bad TLS placement");
                require(std::all_of(ns.begin()+i,ns.begin()+i+size,[](auto n){return n==0;}),"invalid TLS initializer");
                if(!tls_hi)tls_hi=static_cast<DWORD>((start+size+4095)&~uint64_t(4095));
                tls_lo=static_cast<DWORD>(start);
            } else if(tls_hi) tls_done=true;
            if(kind==3 || kind==6) {
                auto end=(start+size+4095)&~uint64_t(4095);
                require(end<=upper,"writable item overlaps another page");
                if(section.size()<end)section.resize(static_cast<size_t>(end),0);
            }
            upper=start;
            symbol(static_cast<DWORD>(start),kind==1 || kind==5 || kind==7);
            if (kind==7) {
                require(size==5 && refs==0 &&
                    std::all_of(ns.begin()+i,ns.begin()+i+5,[](auto v){return v==0;}),
                    "invalid spawn bridge");
                jump_at(static_cast<DWORD>(start),"rt_spawn");
                i+=5;
                continue;
            }
            if (kind==5) {
                require(size==5 && refs==0 && !ns[i+1] && !ns[i+2] && !ns[i+3] && !ns[i+4],
                        "invalid Windows runtime jump");
                jump_at(static_cast<DWORD>(start),syscall_name(ns[i]));
                i+=5;
                continue;
            }
            if (kind==3 || kind==6) {
                const auto extent=(size+4095)&~uint64_t(4095);
                require(start%4096==0, "misaligned writable item");
                if (size) {
                    writable.push_back(static_cast<DWORD>(start-32));
                    writable.push_back(static_cast<DWORD>(extent));
                }
            }
            if (kind==4) {
                require(!inputs && start%4096==0 && size==4096 && refs==0,"bad input page");
                inputs=true;
                auto& sym=symbols.back();
                std::memcpy(sym.N.ShortName,"rt_input",8);
                sym.StorageClass=IMAGE_SYM_CLASS_EXTERNAL;
            }
            for (size_t j=0;j<size;++j) {
                require(ns[i]<=255,"non-byte in machine code");
                section[start+j]=static_cast<unsigned char>(ns[i++]);
            }
            uint64_t end=0;
            for (;refs;refs-=3) {
                auto offset=ns[i++], target=ns[i++], addend=ns[i++];
                require(offset>=end && offset<=size && size-offset>=8 && target<0x80000000ull,"invalid pointer");
                end=offset+8;
                std::memcpy(section.data()+start+offset,&addend,8);
                pointers.push_back({static_cast<DWORD>(start+offset),static_cast<DWORD>(target)});
            }
        }
        require(starts.contains(32),"no main function");
        if(tls_hi) {
            auto bound=[&](const char* name,DWORD offset) {
                IMAGE_SYMBOL s{};
                std::memcpy(s.N.ShortName,name,8);
                s.SectionNumber=1;
                s.Value=offset;
                s.StorageClass=IMAGE_SYM_CLASS_EXTERNAL;
                symbols.push_back(s);
            };
            bound("rt_tlslo",tls_lo);
            bound("rt_tlshi",tls_hi);
        }
        // Page list uses offsets from rt_main and is outside every mutable extent.
        section.resize((section.size()+3)&~size_t(3),0);
        IMAGE_SYMBOL table{};
        std::memcpy(table.N.ShortName,"rt_pages",8);
        table.SectionNumber=1;
        table.Value=static_cast<DWORD>(section.size());
        table.StorageClass=IMAGE_SYM_CLASS_EXTERNAL;
        symbols.push_back(table);
        writable.push_back(0);
        auto bytes=reinterpret_cast<const unsigned char*>(writable.data());
        section.insert(section.end(),bytes,bytes+writable.size()*sizeof(DWORD));
        for (auto p:pointers) {
            require(starts.contains(p.target),"pointer to unplaced item");
            IMAGE_RELOCATION rel{};
            rel.VirtualAddress=p.field;
            rel.SymbolTableIndex=starts.at(p.target);
            rel.Type=IMAGE_REL_AMD64_ADDR64;
            relocations.push_back(rel);
        }
    }

    void write(const std::filesystem::path& path) const {
        IMAGE_FILE_HEADER header{};
        header.Machine=IMAGE_FILE_MACHINE_AMD64;
        header.NumberOfSections=1;
        IMAGE_SECTION_HEADER sec{};
        std::memcpy(sec.Name,".rattle",7);
        sec.Characteristics=IMAGE_SCN_CNT_CODE|IMAGE_SCN_MEM_EXECUTE|IMAGE_SCN_MEM_READ|IMAGE_SCN_ALIGN_4096BYTES;
        sec.PointerToRawData=sizeof(header)+sizeof(sec);
        sec.SizeOfRawData=static_cast<DWORD>(section.size());
        const auto extra=relocations.size()>=0xffff;
        size_t after=sec.PointerToRawData+section.size();
        if (!relocations.empty()) sec.PointerToRelocations=static_cast<DWORD>(after);
        sec.NumberOfRelocations=extra ? 0xffff : static_cast<WORD>(relocations.size());
        if (extra) sec.Characteristics|=IMAGE_SCN_LNK_NRELOC_OVFL;
        after+=(relocations.size()+extra)*sizeof(IMAGE_RELOCATION);
        require(after+symbols.size()*sizeof(IMAGE_SYMBOL)+4<=UINT32_MAX,"object exceeds COFF limits");
        header.PointerToSymbolTable=static_cast<DWORD>(after);
        header.NumberOfSymbols=static_cast<DWORD>(symbols.size());
        std::ofstream out;
        out.exceptions(std::ios::failbit|std::ios::badbit);
        out.open(path,std::ios::binary);
        auto put=[&](const auto& x){ out.write(reinterpret_cast<const char*>(&x),sizeof(x)); };
        put(header); put(sec);
        out.write(reinterpret_cast<const char*>(section.data()),section.size());
        if (extra) {
            IMAGE_RELOCATION count{};
            count.VirtualAddress=static_cast<DWORD>(relocations.size()+1);
            put(count);
        }
        for (auto& r:relocations) put(r);
        for (auto& s:symbols) put(s);
        put(DWORD{4}); // empty string table
        out.close();
    }
};
}
