#include "coff/coff_writer.h"
#include <iostream>

// Native compiler graphs can contain millions of bytes. Keep the CLI normal
// form path for small programs and accept a compact, bounded block stream for
// already-validated compiler batches. Both use the same COFF validation.
static rattle::coff::Numbers blocks() {
    using namespace rattle::coff;
    std::ifstream in("image.blocks",std::ios::binary);
    in.exceptions(std::ios::badbit|std::ios::failbit);
    auto word=[&]() {
        uint64_t x;
        in.read(reinterpret_cast<char*>(&x),sizeof x);
        return x;
    };
    require(word()==0x314b4c4257545252ull,"bad block version");
    auto count=word();
    require(count && count<=0x7fffffffull,"bad block count");
    Numbers result;
    Bytes buf(65536);
    while(count--) {
        auto kind=word(),start=word(),size=word(),refs=word();
        require(kind>=1 && kind<=7 && size<0x80000000ull && refs%3==0 &&
                refs/3<=size/8,"invalid packed block");
        result.insert(result.end(),{kind,start,size,refs});
        if(kind==5) {
            require(size==5 && !refs,"bad packed system call");
            result.insert(result.end(),{word(),0,0,0,0});
        } else {
            for(auto left=size;left;) {
                auto n=std::min<uint64_t>(left,buf.size());
                in.read(reinterpret_cast<char*>(buf.data()),n);
                result.insert(result.end(),buf.begin(),buf.begin()+n);
                left-=n;
            }
        }
        while(refs--)result.push_back(word());
    }
    require(in.peek()==std::char_traits<char>::eof(),"trailing packed bytes");
    return result;
}

int main(int argc,char** argv) try {
    if(argc==2 && std::string_view(argv[1])=="--blocks") {
        rattle::coff::Object(blocks()).write("program.obj");
    } else if(argc==1) {
        std::ifstream input("image.txt",std::ios::binary);
        std::string text((std::istreambuf_iterator<char>(input)),{});
        rattle::coff::Object(rattle::coff::read_image(text)).write("program.obj");
    } else throw std::runtime_error("usage: coff.exe [--blocks]");
    return 0;
} catch(const std::exception& e){std::cerr<<e.what()<<'\n';return 1;}
