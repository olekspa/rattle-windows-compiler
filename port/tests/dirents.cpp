#define WIN32_LEAN_AND_MEAN
#include <windows.h>

#include "../windows/runtime/dirents.h"
#include "../windows/runtime/fileio.h"

#include <cassert>
#include <cstdint>
#include <cstdio>
#include <set>
#include <string>
#include <vector>

namespace {
constexpr int kAtFdcwd = -100;
constexpr int kDirectory = 0200000;
constexpr unsigned kRecordNameOffset = 19;
constexpr unsigned kEntryCount = 900;

std::wstring append_component(const std::wstring& base,const std::wstring& name) {
    return base+L"\\"+name;
}

std::wstring ascii_name(unsigned index) {
    std::wstring result=L"entry-";
    if(index<1000)result+=L"0";
    if(index<100)result+=L"0";
    if(index<10)result+=L"0";
    result+=std::to_wstring(index);
    result+=L".txt";
    return result;
}

void make_file(const std::wstring& path) {
    HANDLE file=CreateFileW(path.c_str(),GENERIC_WRITE,0,nullptr,CREATE_NEW,
                            FILE_ATTRIBUTE_NORMAL,nullptr);
    assert(file!=INVALID_HANDLE_VALUE);
    assert(CloseHandle(file));
}

std::string ascii_path(const std::wstring& path) {
    std::string result;
    result.reserve(path.size());
    for(wchar_t c:path) {
        assert(c>=0 && c<128);
        result.push_back(static_cast<char>(c));
    }
    return result;
}
}

int main() {
    const wchar_t* root=L"out\\dirents-test";
    if(!CreateDirectoryW(root,nullptr))assert(GetLastError()==ERROR_ALREADY_EXISTS);

    std::wstring tree=std::wstring(root)+L"\\tree-"+
        std::to_wstring(GetCurrentProcessId())+L"-"+
        std::to_wstring(GetTickCount());
    assert(CreateDirectoryW(tree.c_str(),nullptr));

    std::vector<std::wstring> files;
    files.reserve(kEntryCount+1);
    for(unsigned i=0;i<kEntryCount;++i) {
        std::wstring name=ascii_name(i);
        std::wstring path=append_component(tree,name);
        make_file(path);
        files.push_back(path);
    }
    const std::wstring unicode_name=L"utf8-\u03a9.txt";
    const std::wstring unicode_path=append_component(tree,unicode_name);
    make_file(unicode_path);
    files.push_back(unicode_path);

    const std::string directory=ascii_path(tree);
    intptr_t fd=rt_openat(kAtFdcwd,directory.c_str(),kDirectory,0);
    assert(fd>=3);
    assert(rt_getdents64(9999,nullptr,0)==-9);
    assert(rt_getdents64(static_cast<int>(fd),nullptr,1)==-14);

    // A too-small buffer must not consume the first entry.
    char tiny[1]{};
    assert(rt_getdents64(static_cast<int>(fd),tiny,sizeof(tiny))==-22);

    std::string regular_path=directory+"\\entry-0000.txt";
    intptr_t regular=rt_openat(kAtFdcwd,regular_path.c_str(),0,0);
    assert(regular>=3);
    char output[512]{};
    assert(rt_getdents64(static_cast<int>(regular),output,sizeof(output))==-20);
    assert(rt_close(static_cast<int>(regular))==0);

    std::set<std::string> names;
    unsigned calls=0;
    unsigned long long previous_cookie=0;
    for(;;) {
        intptr_t got=rt_getdents64(static_cast<int>(fd),output,sizeof(output));
        assert(got>=0);
        if(got==0)break;
        ++calls;
        unsigned offset=0;
        while(offset<static_cast<unsigned>(got)) {
            assert(static_cast<unsigned>(got)-offset>=kRecordNameOffset+1);
            const unsigned char* record=reinterpret_cast<const unsigned char*>(output+offset);
            unsigned reclen=static_cast<unsigned>(record[16])|
                (static_cast<unsigned>(record[17])<<8);
            assert(reclen>=kRecordNameOffset+1);
            assert((reclen&7)==0);
            assert(reclen<=static_cast<unsigned>(got)-offset);

            unsigned long long cookie=0;
            for(unsigned i=0;i<8;++i)cookie|=static_cast<unsigned long long>(record[8+i])<<(i*8);
            assert(cookie>previous_cookie);
            previous_cookie=cookie;

            unsigned name_end=kRecordNameOffset;
            while(name_end<reclen && record[name_end])++name_end;
            assert(name_end<reclen);
            std::string name(reinterpret_cast<const char*>(record+kRecordNameOffset),
                             name_end-kRecordNameOffset);
            assert(names.insert(name).second);
            if(name=="." || name=="..")assert(record[18]==4);
            if(name=="entry-0000.txt" || name=="utf8-\xce\xa9.txt")assert(record[18]==8);
            offset+=reclen;
        }
        assert(offset==static_cast<unsigned>(got));
        assert(calls<1000);
    }

    assert(calls>1); // exercises repeated getdents64 calls and native page refill
    assert(names.size()==kEntryCount+3); // files plus synthetic dot entries
    assert(names.count(".")==1 && names.count("..") ==1);
    assert(names.count("entry-0000.txt")==1);
    assert(names.count("entry-0899.txt")==1);
    assert(names.count("utf8-\xce\xa9.txt")==1);
    assert(rt_getdents64(static_cast<int>(fd),output,sizeof(output))==0);
    assert(rt_close(static_cast<int>(fd))==0);

    // A descriptor reused for another open of the same path must get a fresh
    // enumeration, even when Windows reuses the same numeric HANDLE value.
    fd=rt_openat(kAtFdcwd,directory.c_str(),kDirectory,0);
    assert(fd>=3);
    intptr_t reopened=rt_getdents64(static_cast<int>(fd),output,sizeof(output));
    assert(reopened>0);
    assert(output[kRecordNameOffset]=='.' && output[kRecordNameOffset+1]==0);
    assert(rt_close(static_cast<int>(fd))==0);

    for(const auto& path:files)assert(DeleteFileW(path.c_str()));
    assert(RemoveDirectoryW(tree.c_str()));
    puts("Win32 getdents64 pagination passed");
}
