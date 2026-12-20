#include "fileio.h"
#include "stat_win.h"
#include "time_win.h"

struct Vector { void* base; size_t length; };

extern "C" intptr_t rt_readv(int fd, const Vector* vectors, int count) {
    if (count < 0 || count > 1024) return -22;
    if (!vectors && count) return -14;
    if (rt_file_handle(fd) == INVALID_HANDLE_VALUE) return -9;
    size_t total = 0;
    for (int i=0; i<count; ++i) {
        if (vectors[i].length > INT64_MAX-total) return -22;
        total += vectors[i].length;
    }
    // Use a single read so a pipe cannot block on the next vector.
    if (!total) return 0;
    if (total > 0x7ffff000) total = 0x7ffff000;
    auto buffer = static_cast<char*>(HeapAlloc(GetProcessHeap(),0,total));
    if (!buffer) return -12;
    intptr_t got = rt_read(fd,buffer,total);
    size_t offset = 0;
    for (int i=0; got>0 && i<count && offset<size_t(got); ++i) {
        size_t n = vectors[i].length;
        if (n > size_t(got)-offset) n = size_t(got)-offset;
        if (n) CopyMemory(vectors[i].base,buffer+offset,n);
        offset += n;
    }
    HeapFree(GetProcessHeap(),0,buffer);
    return got;
}
extern "C" intptr_t rt_lstat(const char* path,void* buf) {
    return rt_newfstatat(-100,path,buf,0x100);
}
extern "C" intptr_t rt_mkdir(const char* path,unsigned) {
    if (!path) return -14;
    int n = MultiByteToWideChar(CP_UTF8,MB_ERR_INVALID_CHARS,path,-1,nullptr,0);
    if (!n) return -84;
    if (n>32767) return -36;
    auto wide=static_cast<wchar_t*>(HeapAlloc(GetProcessHeap(),0,n*sizeof(wchar_t)));
    if (!wide) return -12;
    bool ok=MultiByteToWideChar(CP_UTF8,MB_ERR_INVALID_CHARS,path,-1,wide,n) && CreateDirectoryW(wide,nullptr);
    DWORD error=GetLastError();
    HeapFree(GetProcessHeap(),0,wide);
    if (ok) return 0;
    switch(error) {
        case ERROR_ALREADY_EXISTS: case ERROR_FILE_EXISTS: return -17;
        case ERROR_PATH_NOT_FOUND: case ERROR_FILE_NOT_FOUND: return -2;
        case ERROR_ACCESS_DENIED: return -13;
        case ERROR_FILENAME_EXCED_RANGE: return -36;
        default: return -5;
    }
}
extern "C" intptr_t rt_sched_getaffinity(int pid,size_t bytes,void* mask) {
    if (pid && DWORD(pid)!=GetCurrentProcessId()) return -3;
    if (!mask) return -14;
    if (bytes<8 || bytes%8) return -22;
    DWORD_PTR available,system;
    if (!GetProcessAffinityMask(GetCurrentProcess(),&available,&system) || !available) return -22;
    CopyMemory(mask,&available,8);
    return 8;
}
extern "C" intptr_t rt_nanosleep(const RattleTimespec* req,RattleTimespec*) {
    if (!req) return -14;
    if (req->tv_sec<0 || req->tv_nsec<0 || req->tv_nsec>=1000000000 ||
        req->tv_sec>(INT64_MAX-10000000)/10000000) return -22;
    LARGE_INTEGER due;
    due.QuadPart=-(req->tv_sec*10000000+(req->tv_nsec+99)/100);
    if (!due.QuadPart) { Sleep(0); return 0; }
    HANDLE timer=CreateWaitableTimerW(nullptr,TRUE,nullptr);
    if (!timer) return -12;
    bool ok=SetWaitableTimer(timer,&due,0,nullptr,nullptr,FALSE) &&
            WaitForSingleObject(timer,INFINITE)==WAIT_OBJECT_0;
    CloseHandle(timer);
    return ok?0:-5;
}
