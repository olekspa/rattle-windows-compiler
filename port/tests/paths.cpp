#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <cassert>
#include <cstdio>
#include <cstring>
#include <string>
#include "../windows/runtime/paths.h"

static std::string path(const char *name) {
    char dir[MAX_PATH];
    DWORD n=GetTempPathA(MAX_PATH,dir);
    assert(n && n<MAX_PATH);
    std::string p(dir);
    p += "rattle-path-test-";
    p += name;
    return p;
}
static void file(const std::string& p) {
    wchar_t w[MAX_PATH];
    int n=MultiByteToWideChar(CP_UTF8,MB_ERR_INVALID_CHARS,p.c_str(),-1,w,MAX_PATH);
    assert(n>0);
    HANDLE h=CreateFileW(w,GENERIC_WRITE,0,nullptr,CREATE_ALWAYS,FILE_ATTRIBUTE_NORMAL,nullptr);
    assert(h!=INVALID_HANDLE_VALUE); CloseHandle(h);
}
static DWORD attrs(const std::string& p) {
    wchar_t w[MAX_PATH];
    int n=MultiByteToWideChar(CP_UTF8,MB_ERR_INVALID_CHARS,p.c_str(),-1,w,MAX_PATH);
    assert(n>0); return GetFileAttributesW(w);
}
static void remove_file(const std::string& p) {
    wchar_t w[MAX_PATH];
    int n=MultiByteToWideChar(CP_UTF8,MB_ERR_INVALID_CHARS,p.c_str(),-1,w,MAX_PATH);
    assert(n>0); DeleteFileW(w);
}
int main() {
    auto a=path("Ω-a.tmp"), b=path("Ω-b.tmp"), c=path("Ω-c.tmp");
    remove_file(a); remove_file(b); remove_file(c);
    file(a); file(b);
    assert(rt_renameat2(-100,a.c_str(),-100,c.c_str(),1)==0);
    assert(attrs(a)==INVALID_FILE_ATTRIBUTES);
    assert(attrs(c)!=INVALID_FILE_ATTRIBUTES);
    assert(rt_renameat2(-100,b.c_str(),-100,c.c_str(),1)==-17);
    assert(attrs(b)!=INVALID_FILE_ATTRIBUTES);
    assert(rt_renameat2(-100,b.c_str(),-100,c.c_str(),0)==0);
    assert(attrs(b)==INVALID_FILE_ATTRIBUTES);
    assert(rt_unlinkat(-100,c.c_str(),0)==0);
    assert(rt_unlinkat(-100,c.c_str(),0)==-2);
    assert(rt_unlinkat(3,a.c_str(),0)==-9);
    assert(rt_unlinkat(-100,c.c_str(),1)==-22);
    const char invalid[]={char(0xff),0};
    assert(rt_unlinkat(-100,invalid,0)==-22);
    auto d=path("Ω-directory");
    wchar_t wd[MAX_PATH]; assert(MultiByteToWideChar(CP_UTF8,MB_ERR_INVALID_CHARS,d.c_str(),-1,wd,MAX_PATH)>0);
    assert(CreateDirectoryW(wd,nullptr));
    assert(rt_unlinkat(-100,d.c_str(),1)==-22);
    assert(rt_unlinkat(-100,d.c_str(),0x200)==0);
    assert(rt_renameat2(-100,d.c_str(),-100,c.c_str(),2)==-22);
    std::puts("Windows UTF-8 path ABI passed");
}
