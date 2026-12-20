#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <stddef.h>

#include "dirents.h"
#include "fileio.h"

namespace {
constexpr DWORD kDescriptorCount = 4096;
constexpr DWORD kInitialPageSize = 16 * 1024;
constexpr DWORD kMaximumPageSize = 1024 * 1024;
constexpr unsigned kNameOffset = 19;

constexpr unsigned char kDtUnknown = 0;
constexpr unsigned char kDtDirectory = 4;
constexpr unsigned char kDtRegular = 8;

struct DirState {
    HANDLE handle;
    HANDLE source_handle;
    BYTE* page;
    DWORD page_capacity;
    FILE_ID_BOTH_DIR_INFO* current;
    bool started;
    bool eof;
    bool after_page;
    unsigned virtual_entry;
    unsigned long long cookie;
    intptr_t error;
};

DirState* states[kDescriptorCount]{};
SRWLOCK& state_lock = rt_directory_lock;
using CompareObjectHandlesFn = BOOL (WINAPI*)(HANDLE,HANDLE);
CompareObjectHandlesFn compare_object_handles=nullptr;
bool compare_object_handles_resolved=false;

void release_state(DirState* state) {
    if(!state)return;
    if(state->page)HeapFree(GetProcessHeap(),0,state->page);
    if(state->handle)CloseHandle(state->handle);
    HeapFree(GetProcessHeap(),0,state);
}

intptr_t win32_error(DWORD error) {
    switch(error) {
    case ERROR_FILE_NOT_FOUND: case ERROR_PATH_NOT_FOUND: return -2; // ENOENT
    case ERROR_ACCESS_DENIED: case ERROR_SHARING_VIOLATION: return -13; // EACCES
    case ERROR_INVALID_HANDLE: return -9; // EBADF
    case ERROR_INVALID_PARAMETER: return -22; // EINVAL
    case ERROR_NOT_ENOUGH_MEMORY: case ERROR_OUTOFMEMORY: return -12; // ENOMEM
    case ERROR_NOACCESS: return -14; // EFAULT
    case ERROR_DIRECTORY: return -20; // ENOTDIR
    case ERROR_NOT_SUPPORTED: case ERROR_INVALID_FUNCTION: return -95; // ENOTSUP
    default: return -5; // EIO
    }
}

void clear_bytes(BYTE* bytes, unsigned count) {
    volatile BYTE* target=bytes;
    for(unsigned i=0;i<count;++i)target[i]=0;
}

bool is_directory_handle(HANDLE handle, intptr_t* error) {
    BY_HANDLE_FILE_INFORMATION info;
    if(!GetFileInformationByHandle(handle,&info)) {
        *error=win32_error(GetLastError());
        return false;
    }
    if(!(info.dwFileAttributes&FILE_ATTRIBUTE_DIRECTORY)) {
        *error=-20; // ENOTDIR
        return false;
    }
    return true;
}

DirState* create_state(HANDLE handle, intptr_t* error) {
    auto state=static_cast<DirState*>(HeapAlloc(GetProcessHeap(),HEAP_ZERO_MEMORY,sizeof(DirState)));
    if(!state) {
        *error=-12;
        return nullptr;
    }
    HANDLE duplicate=INVALID_HANDLE_VALUE;
    if(!DuplicateHandle(GetCurrentProcess(),handle,GetCurrentProcess(),&duplicate,0,FALSE,
                        DUPLICATE_SAME_ACCESS)) {
        *error=win32_error(GetLastError());
        HeapFree(GetProcessHeap(),0,state);
        return nullptr;
    }
    state->page=static_cast<BYTE*>(HeapAlloc(GetProcessHeap(),0,kInitialPageSize));
    if(!state->page) {
        CloseHandle(duplicate);
        HeapFree(GetProcessHeap(),0,state);
        *error=-12;
        return nullptr;
    }
    // Keep the original kernel handle object alive. CompareObjectHandles can
    // then distinguish it from a later open that reuses the same fd and
    // numeric HANDLE value, including a second open of the same directory.
    state->handle=duplicate;
    state->source_handle=handle;
    state->page_capacity=kInitialPageSize;
    return state;
}

bool is_same_handle(HANDLE handle, const DirState* state) {
    if(!compare_object_handles_resolved) {
        HMODULE kernel=GetModuleHandleW(L"kernelbase.dll");
        if(!kernel)kernel=GetModuleHandleW(L"kernel32.dll");
        if(kernel)compare_object_handles=reinterpret_cast<CompareObjectHandlesFn>(
            GetProcAddress(kernel,"CompareObjectHandles"));
        compare_object_handles_resolved=true;
    }
    if(compare_object_handles)return compare_object_handles(handle,state->handle)!=FALSE;
    // Older Windows releases do not export CompareObjectHandles. Preserve
    // ordinary pagination there; reopening the same directory with a reused
    // HANDLE value cannot be distinguished without that API.
    return handle==state->source_handle;
}

bool grow_page(DirState* state) {
    if(state->page_capacity>=kMaximumPageSize)return false;
    DWORD next=state->page_capacity*2;
    if(next>kMaximumPageSize)next=kMaximumPageSize;
    auto page=static_cast<BYTE*>(HeapReAlloc(GetProcessHeap(),0,state->page,next));
    if(!page)return false;
    state->page=page;
    state->page_capacity=next;
    return true;
}

// GetFileInformationByHandleEx returns a list of FILE_ID_BOTH_DIR_INFO
// records and advances the handle's directory cursor. Retain the current
// record until it has actually fit in the caller's buffer.
bool load_page(DirState* state) {
    while(!state->eof) {
        clear_bytes(state->page,state->page_capacity);
        auto info_class=state->started ? FileIdBothDirectoryInfo : FileIdBothDirectoryRestartInfo;
        if(GetFileInformationByHandleEx(state->handle,info_class,state->page,state->page_capacity)) {
            state->started=true;
            state->current=reinterpret_cast<FILE_ID_BOTH_DIR_INFO*>(state->page);
            state->after_page=false;
            return true;
        }

        DWORD error=GetLastError();
        if(error==ERROR_NO_MORE_FILES || error==ERROR_HANDLE_EOF) {
            state->started=true;
            state->eof=true;
            return false;
        }
        if(error==ERROR_MORE_DATA || error==ERROR_INSUFFICIENT_BUFFER) {
            if(grow_page(state))continue;
            state->error=state->page_capacity>=kMaximumPageSize ? -75 : -12;
            return false;
        }
        state->error=win32_error(error);
        return false;
    }
    return false;
}

unsigned utf8_size(const WCHAR* name, unsigned units) {
    unsigned size=0;
    for(unsigned i=0;i<units;++i) {
        unsigned value=static_cast<unsigned>(name[i]);
        if(value>=0xd800 && value<=0xdbff && i+1<units) {
            unsigned low=static_cast<unsigned>(name[i+1]);
            if(low>=0xdc00 && low<=0xdfff) {
                ++i;
                size+=4;
                continue;
            }
        }
        // Preserve an unpaired UTF-16 surrogate using its three-byte WTF-8
        // form instead of silently replacing the name with U+FFFD.
        size+=value<0x80 ? 1 : value<0x800 ? 2 : 3;
    }
    return size;
}

unsigned encode_utf8(const WCHAR* name, unsigned units, char* out) {
    unsigned written=0;
    for(unsigned i=0;i<units;++i) {
        unsigned value=static_cast<unsigned>(name[i]);
        if(value>=0xd800 && value<=0xdbff && i+1<units) {
            unsigned low=static_cast<unsigned>(name[i+1]);
            if(low>=0xdc00 && low<=0xdfff) {
                value=0x10000+((value-0xd800)<<10)+(low-0xdc00);
                ++i;
            }
        }
        if(value<0x80) {
            out[written++]=static_cast<char>(value);
        } else if(value<0x800) {
            out[written++]=static_cast<char>(0xc0|(value>>6));
            out[written++]=static_cast<char>(0x80|(value&0x3f));
        } else if(value<0x10000) {
            out[written++]=static_cast<char>(0xe0|(value>>12));
            out[written++]=static_cast<char>(0x80|((value>>6)&0x3f));
            out[written++]=static_cast<char>(0x80|(value&0x3f));
        } else {
            out[written++]=static_cast<char>(0xf0|(value>>18));
            out[written++]=static_cast<char>(0x80|((value>>12)&0x3f));
            out[written++]=static_cast<char>(0x80|((value>>6)&0x3f));
            out[written++]=static_cast<char>(0x80|(value&0x3f));
        }
    }
    return written;
}

void put_u16(BYTE* out, unsigned value) {
    out[0]=static_cast<BYTE>(value);
    out[1]=static_cast<BYTE>(value>>8);
}

void put_u64(BYTE* out, unsigned long long value) {
    for(unsigned i=0;i<8;++i)out[i]=static_cast<BYTE>(value>>(i*8));
}

unsigned char dirent_type(DWORD attributes) {
    if(attributes&FILE_ATTRIBUTE_REPARSE_POINT)return kDtUnknown;
    if(attributes&FILE_ATTRIBUTE_DIRECTORY)return kDtDirectory;
    if(attributes&FILE_ATTRIBUTE_DEVICE)return kDtUnknown;
    return kDtRegular;
}

unsigned aligned_record_size(unsigned name_size) {
    unsigned raw=kNameOffset+name_size+1;
    return (raw+7)&~7u;
}

// Serialize one name without assuming the caller's buffer is aligned.
bool write_record(BYTE* out, unsigned available, const WCHAR* name, unsigned units,
                  unsigned long long inode, unsigned char type,
                  unsigned long long cookie, unsigned* record_size) {
    unsigned name_size=utf8_size(name,units);
    unsigned size=aligned_record_size(name_size);
    if(size>0xffff)return false;
    if(size>available)return false;
    clear_bytes(out,size);
    put_u64(out,inode);
    put_u64(out+8,cookie);
    put_u16(out+16,size);
    out[18]=type;
    encode_utf8(name,units,reinterpret_cast<char*>(out+kNameOffset));
    out[kNameOffset+name_size]=0;
    *record_size=size;
    return true;
}

void consume_current(DirState* state) {
    if(!state->current)return;
    DWORD next=state->current->NextEntryOffset;
    if(next) {
        state->current=reinterpret_cast<FILE_ID_BOTH_DIR_INFO*>(
            reinterpret_cast<BYTE*>(state->current)+next);
    } else {
        state->current=nullptr;
        state->after_page=true;
    }
}

bool valid_current(const DirState* state) {
    if(!state->current)return false;
    const BYTE* p=reinterpret_cast<const BYTE*>(state->current);
    if(p<state->page || p>=state->page+state->page_capacity)return false;
    DWORD remaining=state->page_capacity-static_cast<DWORD>(p-state->page);
    if(remaining<offsetof(FILE_ID_BOTH_DIR_INFO,FileName))return false;
    if((state->current->FileNameLength&1) || state->current->FileNameLength==0)return false;
    if(state->current->FileNameLength>remaining-static_cast<DWORD>(offsetof(FILE_ID_BOTH_DIR_INFO,FileName)))return false;
    DWORD next=state->current->NextEntryOffset;
    if(next && (next<offsetof(FILE_ID_BOTH_DIR_INFO,FileName) || next>remaining))return false;
    if(next && state->current->FileNameLength>next-static_cast<DWORD>(offsetof(FILE_ID_BOTH_DIR_INFO,FileName)))return false;
    return true;
}

bool is_dot_entry(const WCHAR* name, unsigned units) {
    return units==1 && name[0]==L'.' || units==2 && name[0]==L'.' && name[1]==L'.';
}

intptr_t emit_virtual_entry(DirState* state, BYTE* out, unsigned available, unsigned* used) {
    static const WCHAR dot[]=L".";
    static const WCHAR dotdot[]=L"..";
    const WCHAR* name=state->virtual_entry==0 ? dot : dotdot;
    unsigned units=state->virtual_entry==0 ? 1 : 2;
    unsigned record_size=0;
    if(!write_record(out,available,name,units,0,kDtDirectory,state->cookie+1,&record_size)) {
        return available<aligned_record_size(units) ? -22 : -75;
    }
    ++state->virtual_entry;
    ++state->cookie;
    *used=record_size;
    return 0;
}
}

extern "C" intptr_t rt_getdents64(int fd,void* buf,unsigned count) {
    if(fd<0 || fd>=static_cast<int>(kDescriptorCount))return -9;

    AcquireSRWLockExclusive(&state_lock);
    rt_directory_cleanup=[](int index) {
        if(states[index])release_state(states[index]);
        states[index]=nullptr;
    };
    HANDLE handle=rt_file_handle(fd);
    if(handle==INVALID_HANDLE_VALUE) {
        ReleaseSRWLockExclusive(&state_lock);
        return -9;
    }
    intptr_t error=0;
    if(!is_directory_handle(handle,&error)) {
        ReleaseSRWLockExclusive(&state_lock);
        return error;
    }
    if(count && !buf) {
        ReleaseSRWLockExclusive(&state_lock);
        return -14;
    }
    if(!count) {
        ReleaseSRWLockExclusive(&state_lock);
        return 0;
    }

    DirState* state=states[fd];
    if(state && !is_same_handle(handle,state)) {
        release_state(state);
        states[fd]=nullptr;
        state=nullptr;
    }
    if(!state) {
        state=create_state(handle,&error);
        if(!state) {
            ReleaseSRWLockExclusive(&state_lock);
            return error;
        }
        states[fd]=state;
    }
    if(state->error) {
        error=state->error;
        ReleaseSRWLockExclusive(&state_lock);
        return error;
    }

    BYTE* output=static_cast<BYTE*>(buf);
    unsigned used=0;
    while(used<count) {
        if(state->virtual_entry<2) {
            unsigned record_size=0;
            error=emit_virtual_entry(state,output+used,count-used,&record_size);
            if(error) {
                if(used)break;
                ReleaseSRWLockExclusive(&state_lock);
                return error;
            }
            used+=record_size;
            continue;
        }

        if(!state->current) {
            if(state->after_page)state->after_page=false;
            if(!load_page(state)) {
                if(state->error && !used) {
                    error=state->error;
                    ReleaseSRWLockExclusive(&state_lock);
                    return error;
                }
                break;
            }
        }

        if(!valid_current(state)) {
            state->error=-5;
            if(!used) {
                ReleaseSRWLockExclusive(&state_lock);
                return state->error;
            }
            break;
        }

        unsigned units=state->current->FileNameLength/sizeof(WCHAR);
        const WCHAR* name=state->current->FileName;
        if(is_dot_entry(name,units)) {
            consume_current(state);
            continue;
        }

        unsigned name_size=utf8_size(name,units);
        unsigned record_size=aligned_record_size(name_size);
        if(record_size>0xffff) {
            state->error=-75; // EOVERFLOW
            if(!used) {
                ReleaseSRWLockExclusive(&state_lock);
                return state->error;
            }
            break;
        }
        if(record_size>count-used) {
            if(used)break;
            ReleaseSRWLockExclusive(&state_lock);
            return -22; // EINVAL: the first record cannot fit
        }

        unsigned written=0;
        unsigned long long inode=static_cast<unsigned long long>(state->current->FileId.QuadPart);
        if(!write_record(output+used,count-used,name,units,inode,
                         dirent_type(state->current->FileAttributes),state->cookie+1,&written)) {
            state->error=-5;
            if(!used) {
                ReleaseSRWLockExclusive(&state_lock);
                return state->error;
            }
            break;
        }
        used+=written;
        ++state->cookie;
        consume_current(state);
    }

    ReleaseSRWLockExclusive(&state_lock);
    return used;
}
