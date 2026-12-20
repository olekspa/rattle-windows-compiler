#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include "fileio.h"

SRWLOCK rt_directory_lock = SRWLOCK_INIT;
void (*rt_directory_cleanup)(int) = nullptr;
namespace {
constexpr int kAtFdcwd = -100;
constexpr int kRdonly = 0, kWronly = 1, kRdwr = 2;
constexpr int kNoCtty = 0400, kCreat = 0100, kExcl = 0200, kTrunc = 01000, kAppend = 02000;
constexpr int kNonblock = 04000, kDirectory = 0200000, kCloexec = 02000000;
constexpr int kAccmode = 3;
constexpr DWORD kTableSize = 4096;
HANDLE handles[kTableSize]{};
SRWLOCK cursors[kTableSize]{};
struct Cursor {
    SRWLOCK* lock;
    explicit Cursor(int fd):lock(static_cast<unsigned>(fd)<kTableSize?&cursors[fd]:nullptr) {
        if(lock)AcquireSRWLockExclusive(lock);
    }
    ~Cursor(){if(lock)ReleaseSRWLockExclusive(lock);}
};
SRWLOCK table_lock = SRWLOCK_INIT;

intptr_t error_code(DWORD e) {
    switch(e) {
    case ERROR_FILE_NOT_FOUND: case ERROR_PATH_NOT_FOUND: return -2; // ENOENT
    case ERROR_ACCESS_DENIED: case ERROR_SHARING_VIOLATION: return -13; // EACCES
    case ERROR_FILE_EXISTS: case ERROR_ALREADY_EXISTS: return -17; // EEXIST
    case ERROR_TOO_MANY_OPEN_FILES: return -24; // EMFILE
    case ERROR_DISK_FULL: return -28; // ENOSPC
    case ERROR_INVALID_HANDLE: return -9; // EBADF
    case ERROR_INVALID_PARAMETER: return -22; // EINVAL
    case ERROR_NOT_ENOUGH_MEMORY: case ERROR_OUTOFMEMORY: return -12; // ENOMEM
    case ERROR_BROKEN_PIPE: case ERROR_NO_DATA: return -32; // EPIPE
    case ERROR_DIRECTORY: return -20; // ENOTDIR
    default: return -5; // EIO
    }
}

bool utf8_path(const char* s, wchar_t* out, int capacity) {
    if(!s || !*s) return false;
    int n=MultiByteToWideChar(CP_UTF8,MB_ERR_INVALID_CHARS,s,-1,out,capacity);
    return n>0;
}

HANDLE handle_for(int fd) {
    if(fd==0)return GetStdHandle(STD_INPUT_HANDLE);
    if(fd==1)return GetStdHandle(STD_OUTPUT_HANDLE);
    if(fd==2)return GetStdHandle(STD_ERROR_HANDLE);
    if(fd<3 || fd>=static_cast<int>(kTableSize))return INVALID_HANDLE_VALUE;
    AcquireSRWLockShared(&table_lock);
    HANDLE h=handles[fd];
    ReleaseSRWLockShared(&table_lock);
    return h ? h : INVALID_HANDLE_VALUE;
}

intptr_t transfer(int fd, void* buffer,size_t count,bool writing,bool positioned,int64_t offset) {
    Cursor cursor(fd);
    HANDLE h=handle_for(fd);
    if(h==INVALID_HANDLE_VALUE)return -9;
    if(count>0x7ffff000u)return -22;

    LARGE_INTEGER saved{},target{};
    if(positioned) {
        if(offset<0)return -22;
        target.QuadPart=offset;
        LARGE_INTEGER zero{};
        if(!SetFilePointerEx(h,zero,&saved,FILE_CURRENT) || !SetFilePointerEx(h,target,nullptr,FILE_BEGIN)) {
            auto error=error_code(GetLastError());
            return error;
        }
    }
    DWORD done=0;
    BOOL ok=writing ? WriteFile(h,buffer,static_cast<DWORD>(count),&done,nullptr)
                    : ReadFile(h,buffer,static_cast<DWORD>(count),&done,nullptr);
    DWORD e=ok?ERROR_SUCCESS:GetLastError();
    if(positioned && !SetFilePointerEx(h,saved,nullptr,FILE_BEGIN))return error_code(GetLastError());
    if(ok)return done;
    if(!writing && e==ERROR_HANDLE_EOF)return 0;
    if(positioned && (e==ERROR_INVALID_PARAMETER || e==ERROR_INVALID_FUNCTION)) {
        // Console and pipe handles have no positional I/O equivalent.
        return -29; // ESPIPE
    }
    return error_code(e);
}
}

extern "C" HANDLE rt_file_handle(int fd) { return handle_for(fd); }

extern "C" intptr_t rt_openat(int dirfd,const char* path,int flags,unsigned) {
    if((flags & kAccmode)>kRdwr || (flags & ~(kAccmode|kNoCtty|kCreat|kExcl|kTrunc|kAppend|kNonblock|kDirectory|kCloexec)))return -22;
    struct PathBuffer {
        wchar_t* data;
        ~PathBuffer(){if(data) HeapFree(GetProcessHeap(),0,data);}
    } buffer{static_cast<wchar_t*>(HeapAlloc(GetProcessHeap(),0,32768*sizeof(wchar_t)))};
    auto wide=buffer.data;
    if(!wide)return -12;
    if(!utf8_path(path,wide,32768))return -22;
    if(dirfd!=kAtFdcwd && wide[0]!=L'\\' && !(wide[0] && wide[1]==L':'))return -95; // ENOTSUP
    DWORD access=(flags&kAccmode)==kRdonly?GENERIC_READ:
                 (flags&kAccmode)==kWronly?GENERIC_WRITE:(GENERIC_READ|GENERIC_WRITE);
    if((flags&kAppend) && (access&GENERIC_WRITE))
        access=(access&~GENERIC_WRITE)|FILE_APPEND_DATA;
    DWORD disposition=(flags&kCreat)?((flags&kExcl)?CREATE_NEW:((flags&kTrunc)?CREATE_ALWAYS:OPEN_ALWAYS)):
                      ((flags&kTrunc)?TRUNCATE_EXISTING:OPEN_EXISTING);
    HANDLE h=CreateFileW(wide,access,FILE_SHARE_READ|FILE_SHARE_WRITE|FILE_SHARE_DELETE,nullptr,
        disposition,(flags&kDirectory)?FILE_FLAG_BACKUP_SEMANTICS:FILE_ATTRIBUTE_NORMAL,nullptr);
    if(h==INVALID_HANDLE_VALUE)return error_code(GetLastError());
    if(flags&kDirectory) {
        BY_HANDLE_FILE_INFORMATION info{};
        if(!GetFileInformationByHandle(h,&info) || !(info.dwFileAttributes&FILE_ATTRIBUTE_DIRECTORY)) {
            CloseHandle(h);return -20;
        }
    }
    AcquireSRWLockExclusive(&table_lock);
    for(int fd=3;fd<static_cast<int>(kTableSize);++fd)if(!handles[fd]) {
        handles[fd]=h;ReleaseSRWLockExclusive(&table_lock);return fd;
    }
    ReleaseSRWLockExclusive(&table_lock);
    CloseHandle(h);return -24;
}

extern "C" intptr_t rt_close(int fd) {
    if(fd>=0 && fd<3)return 0; // standard handles remain owned by the process
    if(fd<3 || fd>=static_cast<int>(kTableSize))return -9;
    Cursor cursor(fd);
    AcquireSRWLockExclusive(&rt_directory_lock);
    AcquireSRWLockExclusive(&table_lock);
    HANDLE h=handles[fd];handles[fd]=nullptr;
    ReleaseSRWLockExclusive(&table_lock);
    if(h && rt_directory_cleanup)rt_directory_cleanup(fd);
    ReleaseSRWLockExclusive(&rt_directory_lock);
    if(!h)return -9;
    return CloseHandle(h)?0:error_code(GetLastError());
}
extern "C" intptr_t rt_read(int fd,void* b,size_t n){return transfer(fd,b,n,false,false,0);}
extern "C" intptr_t rt_write(int fd,const void* b,size_t n){return transfer(fd,const_cast<void*>(b),n,true,false,0);}
extern "C" intptr_t rt_pread64(int fd,void* b,size_t n,int64_t o){return transfer(fd,b,n,false,true,o);}
extern "C" intptr_t rt_pwrite64(int fd,const void* b,size_t n,int64_t o){return transfer(fd,const_cast<void*>(b),n,true,true,o);}
extern "C" int64_t rt_lseek(int fd,int64_t offset,int whence) {
    Cursor cursor(fd);
    HANDLE h=handle_for(fd);if(h==INVALID_HANDLE_VALUE)return -9;
    DWORD method=whence==0?FILE_BEGIN:whence==1?FILE_CURRENT:whence==2?FILE_END:0xffffffff;
    if(method==0xffffffff)return -22;
    LARGE_INTEGER move{},result{};move.QuadPart=offset;
    if(!SetFilePointerEx(h,move,&result,method))return error_code(GetLastError());
    return result.QuadPart;
}
