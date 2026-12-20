#include "../windows/runtime/fileio.h"
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <cassert>
#include <cstring>
#include <cstdio>
#include <string>
#include <thread>

int main() {
    const auto suffix=std::to_string(GetCurrentProcessId())+"-"+std::to_string(GetTickCount64());
    const auto name=std::string("out/fileio-test/utf8-\xce\xa9-")+suffix+".dat";
    const char* path=name.c_str();
    assert(rt_openat(-100,path,0x40000000,0)==-22); // reject unknown flags
    auto fd=rt_openat(-100,path,0102|0100|0200,0600); // RDWR|CREAT|EXCL
    assert(fd>=3);
    const char first[]="abcdef";
    assert(rt_write(static_cast<int>(fd),first,6)==6);
    assert(rt_lseek(static_cast<int>(fd),0,0)==0);
    char buf[8]{};
    assert(rt_pread64(static_cast<int>(fd),buf,3,2)==3);
    assert(!std::memcmp(buf,"cde",3));
    assert(rt_lseek(static_cast<int>(fd),0,1)==0); // pread leaves cursor
    assert(rt_pwrite64(static_cast<int>(fd),"XY",2,1)==2);
    assert(rt_lseek(static_cast<int>(fd),0,0)==0);
    std::memset(buf,0,sizeof buf);
    assert(rt_read(static_cast<int>(fd),buf,6)==6);
    assert(!std::memcmp(buf,"aXYdef",6));
    assert(rt_read(static_cast<int>(fd),buf,1)==0);
    assert(rt_lseek(static_cast<int>(fd),0,7)==-22);
    assert(rt_close(static_cast<int>(fd))==0);
    assert(rt_close(static_cast<int>(fd))==-9);
    assert(rt_openat(-100,path,0102|0100|0200,0600)==-17);
    fd=rt_openat(-100,path,0,0);
    assert(fd>=3 && rt_close(static_cast<int>(fd))==0);

    fd=rt_openat(-100,path,02001,0);
    assert(fd>=3 && rt_write(static_cast<int>(fd),"!",1)==1);
    assert(rt_close(static_cast<int>(fd))==0);
    fd=rt_openat(-100,path,0,0);
    assert(fd>=3 && rt_read(static_cast<int>(fd),buf,7)==7 && !std::memcmp(buf,"aXYdef!",7));
    std::thread other([&] {
        char byte=0;
        for(int i=0;i<500;++i)assert(rt_pread64(static_cast<int>(fd),&byte,1,2)==1 && byte=='Y');
    });
    for(int i=0;i<500;++i)assert(rt_lseek(static_cast<int>(fd),0,1)==7);
    other.join();
    assert(rt_close(static_cast<int>(fd))==0);
    const auto extra=std::string("out/fileio-test/\xce\xa9-")+suffix+"-path.txt";
    const char* unicode=extra.c_str();
    fd=rt_openat(-100,unicode,0101|0100,0600); // WRONLY|CREAT
    assert(fd>=3 && rt_write(static_cast<int>(fd),"ok",2)==2);
    assert(rt_close(static_cast<int>(fd))==0);

    assert(rt_write(1,"stdout-ok\n",10)==10);
    char* argv=GetCommandLineA();
    (void)argv;
    puts("Win32 file I/O ABI passed");
}
