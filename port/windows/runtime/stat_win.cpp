#define WIN32_LEAN_AND_MEAN
#include <windows.h>

#include <stddef.h>
#include <stdint.h>

#include "fileio.h"
#include "stat_win.h"

namespace {

constexpr int kAtFdcwd = -100;
constexpr unsigned kAtSymlinkNofollow = 0x100;
constexpr unsigned kAtNoAutomount = 0x800;
constexpr unsigned kAtEmptyPath = 0x1000;
constexpr unsigned kAtStatxForceSync = 0x2000;
constexpr unsigned kAtStatxDontSync = 0x4000;

constexpr uint32_t kSIfifo = 0010000;
constexpr uint32_t kSIfchr = 0020000;
constexpr uint32_t kSIfdir = 0040000;
constexpr uint32_t kSIfreg = 0100000;
constexpr uint32_t kSIflnk = 0120000;
constexpr uint32_t kPermFile = 0644;
constexpr uint32_t kPermReadOnly = 0444;
constexpr uint32_t kPermDirectory = 0755;
constexpr uint32_t kPermSymlink = 0777;

constexpr uint32_t kStatxBtime = 0x0800;
constexpr uint32_t kStatxBasicStats = 0x07ff;

constexpr DWORD kFileTypeMask = 0x7fff;
constexpr DWORD kIoReparseTagSymlink = 0xa000000c;
constexpr uint64_t kFiletimeUnixEpoch = 116444736000000000ull;
constexpr uint64_t kFiletimeTicksPerSecond = 10000000ull;
constexpr uint64_t kNanosecondsPerSecond = 1000000000ull;
constexpr uint32_t kStatBlockSize = 4096;
constexpr size_t kPathCapacity = 32768;

#pragma pack(push, 1)
struct LinuxTimespec {
    int64_t tv_sec;
    int64_t tv_nsec;
};

struct LinuxStat64 {
    uint64_t st_dev;
    uint64_t st_ino;
    uint64_t st_nlink;
    uint32_t st_mode;
    uint32_t st_uid;
    uint32_t st_gid;
    int32_t st_pad0;
    uint64_t st_rdev;
    int64_t st_size;
    int64_t st_blksize;
    int64_t st_blocks;
    LinuxTimespec st_atim;
    LinuxTimespec st_mtim;
    LinuxTimespec st_ctim;
    int64_t st_reserved[3];
};

struct LinuxStatxTimestamp {
    int64_t tv_sec;
    uint32_t tv_nsec;
    int32_t reserved;
};

struct LinuxStatx {
    uint32_t stx_mask;
    uint32_t stx_blksize;
    uint64_t stx_attributes;
    uint32_t stx_nlink;
    uint32_t stx_uid;
    uint32_t stx_gid;
    uint16_t stx_mode;
    uint16_t stx_spare0;
    uint64_t stx_ino;
    uint64_t stx_size;
    uint64_t stx_blocks;
    uint64_t stx_attributes_mask;
    LinuxStatxTimestamp stx_atime;
    LinuxStatxTimestamp stx_btime;
    LinuxStatxTimestamp stx_ctime;
    LinuxStatxTimestamp stx_mtime;
    uint32_t stx_rdev_major;
    uint32_t stx_rdev_minor;
    uint32_t stx_dev_major;
    uint32_t stx_dev_minor;
    uint64_t stx_mnt_id;
    uint32_t stx_dio_mem_align;
    uint32_t stx_dio_offset_align;
    uint64_t stx_subvol;
    uint32_t stx_atomic_write_unit_min;
    uint32_t stx_atomic_write_unit_max;
    uint32_t stx_atomic_write_segments_max;
    uint32_t stx_dio_read_offset_align;
    uint64_t stx_reserved[9];
};
#pragma pack(pop)

static_assert(sizeof(LinuxStat64) == 144, "Linux x86-64 stat layout must be 144 bytes");
static_assert(offsetof(LinuxStat64, st_mode) == 24, "Linux stat mode offset changed");
static_assert(offsetof(LinuxStat64, st_size) == 48, "Linux stat size offset changed");
static_assert(offsetof(LinuxStat64, st_atim) == 72, "Linux stat timestamp offset changed");
static_assert(sizeof(LinuxStatxTimestamp) == 16, "Linux statx timestamp must be 16 bytes");
static_assert(sizeof(LinuxStatx) == 256, "Linux x86-64 statx layout must be 256 bytes");
static_assert(offsetof(LinuxStatx, stx_ino) == 32, "Linux statx inode offset changed");
static_assert(offsetof(LinuxStatx, stx_atime) == 64, "Linux statx timestamp offset changed");
static_assert(offsetof(LinuxStatx, stx_mnt_id) == 144, "Linux statx mount id offset changed");

struct FileMetadata {
    uint64_t dev;
    uint64_t ino;
    uint64_t nlink;
    uint64_t size;
    uint64_t blocks;
    uint32_t mode;
    bool has_btime;
    LinuxTimespec atime;
    LinuxTimespec mtime;
    LinuxTimespec ctime;
    LinuxTimespec btime;
};

intptr_t error_code(DWORD error) {
    switch (error) {
    case ERROR_FILE_NOT_FOUND:
    case ERROR_PATH_NOT_FOUND:
    case ERROR_INVALID_DRIVE:
    case ERROR_BAD_NETPATH:
        return -2; // ENOENT
    case ERROR_ACCESS_DENIED:
    case ERROR_WRITE_PROTECT:
    case ERROR_PRIVILEGE_NOT_HELD:
        return -13; // EACCES
    case ERROR_SHARING_VIOLATION:
    case ERROR_LOCK_VIOLATION:
        return -16; // EBUSY
    case ERROR_FILE_EXISTS:
    case ERROR_ALREADY_EXISTS:
        return -17; // EEXIST
    case ERROR_DIRECTORY:
        return -20; // ENOTDIR
    case ERROR_INVALID_HANDLE:
        return -9; // EBADF
    case ERROR_INVALID_PARAMETER:
    case ERROR_INVALID_NAME:
    case ERROR_BAD_PATHNAME:
    case ERROR_NO_UNICODE_TRANSLATION:
        return -22; // EINVAL
    case ERROR_TOO_MANY_OPEN_FILES:
        return -24; // EMFILE
    case ERROR_DISK_FULL:
    case ERROR_HANDLE_DISK_FULL:
        return -28; // ENOSPC
    case ERROR_FILENAME_EXCED_RANGE:
        return -36; // ENAMETOOLONG
    case ERROR_CANT_ACCESS_FILE:
    case ERROR_CANT_RESOLVE_FILENAME:
        return -40; // ELOOP
    case ERROR_NOT_ENOUGH_MEMORY:
    case ERROR_OUTOFMEMORY:
        return -12; // ENOMEM
    case ERROR_NOT_SUPPORTED:
    case ERROR_INVALID_FUNCTION:
        return -95; // ENOTSUP
    default:
        return -5; // EIO
    }
}

bool region_is_accessible(const MEMORY_BASIC_INFORMATION& region, bool write) {
    if (region.State != MEM_COMMIT || (region.Protect & PAGE_GUARD) ||
        (region.Protect & 0xff) == PAGE_NOACCESS) return false;
    const DWORD protection = region.Protect & 0xff;
    if (!write) {
        return protection == PAGE_READONLY || protection == PAGE_READWRITE ||
               protection == PAGE_WRITECOPY || protection == PAGE_EXECUTE_READ ||
               protection == PAGE_EXECUTE_READWRITE ||
               protection == PAGE_EXECUTE_WRITECOPY;
    }
    return protection == PAGE_READWRITE || protection == PAGE_WRITECOPY ||
           protection == PAGE_EXECUTE_READWRITE ||
           protection == PAGE_EXECUTE_WRITECOPY;
}

bool address_range_accessible(const void* address, size_t length, bool write) {
    uintptr_t current = reinterpret_cast<uintptr_t>(address);
    const uintptr_t end = current + length;
    if (end < current) return false;
    while (current < end) {
        MEMORY_BASIC_INFORMATION region{};
        if (!VirtualQuery(reinterpret_cast<const void*>(current), &region,
                          sizeof(region)) || !region_is_accessible(region, write))
            return false;
        const uintptr_t region_start = reinterpret_cast<uintptr_t>(region.BaseAddress);
        const uintptr_t region_end = region_start + region.RegionSize;
        if (region_end <= current) return false;
        current = region_end < end ? region_end : end;
    }
    return true;
}

// These guarded copies preserve syscall-style EFAULT results for inaccessible
// addresses without pulling the C++ structured-exception runtime into the ABI.
intptr_t copy_c_string(const char* source, char* destination, size_t capacity,
                       size_t* length) {
    if (!source || !destination || !length) return -14; // EFAULT
    size_t copied = 0;
    while (copied < capacity) {
        const uintptr_t current = reinterpret_cast<uintptr_t>(source + copied);
        MEMORY_BASIC_INFORMATION region{};
        if (!VirtualQuery(reinterpret_cast<const void*>(current), &region,
                          sizeof(region)) || !region_is_accessible(region, false))
            return -14;
        const uintptr_t region_start = reinterpret_cast<uintptr_t>(region.BaseAddress);
        const uintptr_t region_end = region_start + region.RegionSize;
        if (region_end <= current) return -14;
        size_t available = static_cast<size_t>(region_end - current);
        const size_t remaining = capacity - copied;
        if (available > remaining) available = remaining;
        for (size_t i = 0; i < available; ++i) {
            const char c = source[copied + i];
            destination[copied + i] = c;
            if (!c) {
                *length = copied + i;
                return 0;
            }
        }
        copied += available;
    }
    return -36; // ENAMETOOLONG
}

bool copy_to_user(void* destination, const void* source, size_t length) {
    if (!destination || !source ||
        !address_range_accessible(destination, length, true)) return false;
    const unsigned char* from = static_cast<const unsigned char*>(source);
    unsigned char* to = static_cast<unsigned char*>(destination);
    for (size_t i = 0; i < length; ++i) to[i] = from[i];
    return true;
}

intptr_t convert_path(const char* source, wchar_t* destination,
                     char* utf8, size_t* utf8_length) {
    intptr_t result = copy_c_string(source, utf8, kPathCapacity, utf8_length);
    if (result < 0) return result;
    SetLastError(ERROR_SUCCESS);
    int count = MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS, utf8,
                                    static_cast<int>(*utf8_length + 1),
                                    destination, static_cast<int>(kPathCapacity));
    if (!count) {
        DWORD error = GetLastError();
        return error == ERROR_INSUFFICIENT_BUFFER ? -36 : error_code(error);
    }
    return 0;
}

uint64_t filetime_ticks(FILETIME time) {
    return (static_cast<uint64_t>(time.dwHighDateTime) << 32) |
           static_cast<uint64_t>(time.dwLowDateTime);
}

uint64_t large_time_ticks(LARGE_INTEGER time) {
    return static_cast<uint64_t>(time.QuadPart);
}

void filetime_to_timespec(uint64_t ticks, LinuxTimespec* result) {
    if (ticks >= kFiletimeUnixEpoch) {
        const uint64_t delta = ticks - kFiletimeUnixEpoch;
        result->tv_sec = static_cast<int64_t>(delta / kFiletimeTicksPerSecond);
        result->tv_nsec = static_cast<int64_t>((delta % kFiletimeTicksPerSecond) * 100);
        return;
    }

    const uint64_t delta = kFiletimeUnixEpoch - ticks;
    const uint64_t whole = delta / kFiletimeTicksPerSecond;
    const uint64_t remainder = delta % kFiletimeTicksPerSecond;
    if (!remainder) {
        result->tv_sec = -static_cast<int64_t>(whole);
        result->tv_nsec = 0;
    } else {
        result->tv_sec = -static_cast<int64_t>(whole) - 1;
        result->tv_nsec = static_cast<int64_t>(
            (kFiletimeTicksPerSecond - remainder) * 100);
    }
}

bool is_symlink(HANDLE handle, DWORD attributes) {
    if (!(attributes & FILE_ATTRIBUTE_REPARSE_POINT)) return false;
    FILE_ATTRIBUTE_TAG_INFO tag{};
    if (!GetFileInformationByHandleEx(handle, FileAttributeTagInfo, &tag,
                                      sizeof(tag))) return false;
    return tag.ReparseTag == kIoReparseTagSymlink;
}

intptr_t metadata_from_handle(HANDLE handle, FileMetadata* metadata) {
    if (!metadata || !handle || handle == INVALID_HANDLE_VALUE) return -9;
    *metadata = FileMetadata{};
    SetLastError(ERROR_SUCCESS);
    DWORD type = GetFileType(handle);
    if (type == FILE_TYPE_UNKNOWN) {
        DWORD error = GetLastError();
        return error == ERROR_SUCCESS ? -5 : error_code(error);
    }
    type &= kFileTypeMask;

    if (type == FILE_TYPE_CHAR) {
        metadata->mode = kSIfchr | 0666;
        metadata->nlink = 1;
        return 0;
    }
    if (type == FILE_TYPE_PIPE) {
        metadata->mode = kSIfifo | 0600;
        metadata->nlink = 1;
        return 0;
    }
    if (type != FILE_TYPE_DISK) return -5;

    BY_HANDLE_FILE_INFORMATION info{};
    if (!GetFileInformationByHandle(handle, &info)) return error_code(GetLastError());

    const bool link = is_symlink(handle, info.dwFileAttributes);
    if (link) {
        metadata->mode = kSIflnk | kPermSymlink;
    } else if (info.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) {
        metadata->mode = kSIfdir | kPermDirectory;
    } else {
        const uint32_t permissions = (info.dwFileAttributes & FILE_ATTRIBUTE_READONLY)
            ? kPermReadOnly : kPermFile;
        metadata->mode = kSIfreg | permissions;
    }

    metadata->dev = info.dwVolumeSerialNumber;
    metadata->ino = (static_cast<uint64_t>(info.nFileIndexHigh) << 32) |
                    static_cast<uint64_t>(info.nFileIndexLow);
    metadata->nlink = info.nNumberOfLinks ? info.nNumberOfLinks : 1;
    metadata->size = (static_cast<uint64_t>(info.nFileSizeHigh) << 32) |
                     static_cast<uint64_t>(info.nFileSizeLow);
    metadata->blocks = metadata->size / 512 + ((metadata->size % 512) != 0);
    metadata->has_btime = true;

    FILE_BASIC_INFO basic{};
    if (GetFileInformationByHandleEx(handle, FileBasicInfo, &basic, sizeof(basic))) {
        filetime_to_timespec(large_time_ticks(basic.LastAccessTime), &metadata->atime);
        filetime_to_timespec(large_time_ticks(basic.LastWriteTime), &metadata->mtime);
        filetime_to_timespec(large_time_ticks(basic.ChangeTime), &metadata->ctime);
        filetime_to_timespec(large_time_ticks(basic.CreationTime), &metadata->btime);
    } else {
        filetime_to_timespec(filetime_ticks(info.ftLastAccessTime), &metadata->atime);
        filetime_to_timespec(filetime_ticks(info.ftLastWriteTime), &metadata->mtime);
        filetime_to_timespec(filetime_ticks(info.ftLastWriteTime), &metadata->ctime);
        filetime_to_timespec(filetime_ticks(info.ftCreationTime), &metadata->btime);
    }
    return 0;
}

size_t wide_length(const wchar_t* value) {
    size_t length = 0;
    while (value[length]) ++length;
    return length;
}

bool is_absolute_path(const wchar_t* path) {
    if (path[0] == L'/' || path[0] == L'\\') return true;
    const wchar_t drive = path[0];
    const bool letter = (drive >= L'A' && drive <= L'Z') ||
                        (drive >= L'a' && drive <= L'z');
    return letter && path[1] == L':' && (path[2] == L'/' || path[2] == L'\\');
}

intptr_t query_path(const wchar_t* path, bool nofollow, FileMetadata* metadata) {
    DWORD attributes = FILE_FLAG_BACKUP_SEMANTICS;
    if (nofollow) attributes |= FILE_FLAG_OPEN_REPARSE_POINT;
    HANDLE handle = CreateFileW(path, FILE_READ_ATTRIBUTES,
        FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE, nullptr,
        OPEN_EXISTING, attributes, nullptr);
    if (handle == INVALID_HANDLE_VALUE) return error_code(GetLastError());
    intptr_t result = metadata_from_handle(handle, metadata);
    CloseHandle(handle);
    return result;
}

intptr_t current_directory(wchar_t* result) {
    DWORD length = GetCurrentDirectoryW(static_cast<DWORD>(kPathCapacity), result);
    if (!length) return error_code(GetLastError());
    if (length >= kPathCapacity) return -36;
    return 0;
}

intptr_t stat_at_path(int dirfd, const wchar_t* path, unsigned flags,
                      FileMetadata* metadata) {
    const bool nofollow = (flags & kAtSymlinkNofollow) != 0;
    if (!path[0]) {
        if (!(flags & kAtEmptyPath)) return -2; // ENOENT
        if (dirfd != kAtFdcwd) {
            HANDLE handle = rt_file_handle(dirfd);
            if (handle == INVALID_HANDLE_VALUE) return -9;
            return metadata_from_handle(handle, metadata);
        }
        wchar_t* cwd = static_cast<wchar_t*>(HeapAlloc(
            GetProcessHeap(), 0, kPathCapacity * sizeof(wchar_t)));
        if (!cwd) return -12;
        intptr_t result = current_directory(cwd);
        if (result >= 0) result = query_path(cwd, nofollow, metadata);
        HeapFree(GetProcessHeap(), 0, cwd);
        return result;
    }

    if (dirfd == kAtFdcwd || is_absolute_path(path))
        return query_path(path, nofollow, metadata);

    HANDLE directory = rt_file_handle(dirfd);
    if (directory == INVALID_HANDLE_VALUE) return -9;
    BY_HANDLE_FILE_INFORMATION info{};
    if (!GetFileInformationByHandle(directory, &info)) return error_code(GetLastError());
    if (!(info.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY)) return -20; // ENOTDIR

    wchar_t* combined = static_cast<wchar_t*>(HeapAlloc(
        GetProcessHeap(), 0, kPathCapacity * sizeof(wchar_t)));
    if (!combined) return -12;
    DWORD base_length = GetFinalPathNameByHandleW(directory, combined,
        static_cast<DWORD>(kPathCapacity), FILE_NAME_NORMALIZED | VOLUME_NAME_DOS);
    if (!base_length) {
        intptr_t result = error_code(GetLastError());
        HeapFree(GetProcessHeap(), 0, combined);
        return result;
    }
    if (base_length >= kPathCapacity) {
        HeapFree(GetProcessHeap(), 0, combined);
        return -36;
    }

    const size_t path_length = wide_length(path);
    size_t needed = static_cast<size_t>(base_length) + path_length + 1;
    bool separator = base_length > 0 && combined[base_length - 1] != L'/' &&
                     combined[base_length - 1] != L'\\';
    if (separator) ++needed;
    if (needed > kPathCapacity) {
        HeapFree(GetProcessHeap(), 0, combined);
        return -36;
    }

    size_t at = 0;
    at = base_length;
    if (separator) combined[at++] = L'\\';
    for (size_t i = 0; i <= path_length; ++i) combined[at + i] = path[i];
    intptr_t result = query_path(combined, nofollow, metadata);
    HeapFree(GetProcessHeap(), 0, combined);
    return result;
}

intptr_t store_stat(const FileMetadata* metadata, void* destination) {
    if (!destination) return -14;
    LinuxStat64 result{};
    result.st_dev = metadata->dev;
    result.st_ino = metadata->ino;
    result.st_nlink = metadata->nlink;
    result.st_mode = metadata->mode;
    result.st_uid = 0;
    result.st_gid = 0;
    result.st_rdev = 0;
    result.st_size = static_cast<int64_t>(metadata->size);
    result.st_blksize = kStatBlockSize;
    result.st_blocks = static_cast<int64_t>(metadata->blocks);
    result.st_atim = metadata->atime;
    result.st_mtim = metadata->mtime;
    result.st_ctim = metadata->ctime;
    return copy_to_user(destination, &result, sizeof(result)) ? 0 : -14;
}

void store_statx_timestamp(LinuxStatxTimestamp* destination,
                           const LinuxTimespec& source) {
    destination->tv_sec = source.tv_sec;
    destination->tv_nsec = static_cast<uint32_t>(source.tv_nsec);
}

intptr_t store_statx(const FileMetadata* metadata, void* destination) {
    if (!destination) return -14;
    LinuxStatx result{};
    result.stx_mask = kStatxBasicStats | (metadata->has_btime ? kStatxBtime : 0);
    result.stx_blksize = kStatBlockSize;
    result.stx_nlink = static_cast<uint32_t>(metadata->nlink);
    result.stx_uid = 0;
    result.stx_gid = 0;
    result.stx_mode = static_cast<uint16_t>(metadata->mode);
    result.stx_ino = metadata->ino;
    result.stx_size = metadata->size;
    result.stx_blocks = metadata->blocks;
    result.stx_dev_minor = static_cast<uint32_t>(metadata->dev);
    store_statx_timestamp(&result.stx_atime, metadata->atime);
    if (metadata->has_btime) store_statx_timestamp(&result.stx_btime, metadata->btime);
    store_statx_timestamp(&result.stx_ctime, metadata->ctime);
    store_statx_timestamp(&result.stx_mtime, metadata->mtime);
    return copy_to_user(destination, &result, sizeof(result)) ? 0 : -14;
}

intptr_t validate_statx_flags(unsigned flags) {
    constexpr unsigned allowed = kAtSymlinkNofollow | kAtNoAutomount |
                                 kAtEmptyPath | kAtStatxForceSync |
                                 kAtStatxDontSync;
    if ((flags & ~allowed) ||
        (flags & (kAtStatxForceSync | kAtStatxDontSync)) ==
            (kAtStatxForceSync | kAtStatxDontSync)) return -22;
    return 0;
}

} // namespace

extern "C" intptr_t rt_fstat(int fd, void* statbuf) {
    HANDLE handle = rt_file_handle(fd);
    if (handle == INVALID_HANDLE_VALUE) return -9;
    FileMetadata metadata{};
    intptr_t result = metadata_from_handle(handle, &metadata);
    if (result < 0) return result;
    return store_stat(&metadata, statbuf);
}

extern "C" intptr_t rt_newfstatat(int dirfd, const char* pathname,
                                   void* statbuf, unsigned flags) {
    constexpr unsigned allowed = kAtSymlinkNofollow | kAtNoAutomount | kAtEmptyPath;
    if (flags & ~allowed) return -22;
    HANDLE heap = GetProcessHeap();
    char* utf8 = static_cast<char*>(HeapAlloc(heap, 0, kPathCapacity));
    wchar_t* wide = static_cast<wchar_t*>(HeapAlloc(
        heap, 0, kPathCapacity * sizeof(wchar_t)));
    if (!utf8 || !wide) {
        if (utf8) HeapFree(heap, 0, utf8);
        if (wide) HeapFree(heap, 0, wide);
        return -12;
    }
    size_t length = 0;
    intptr_t result = convert_path(pathname, wide, utf8, &length);
    if (result >= 0) {
        FileMetadata metadata{};
        result = stat_at_path(dirfd, wide, flags, &metadata);
        if (result >= 0) result = store_stat(&metadata, statbuf);
    }
    HeapFree(heap, 0, utf8);
    HeapFree(heap, 0, wide);
    return result;
}

extern "C" intptr_t rt_statx(int dirfd, const char* pathname, unsigned flags,
                               unsigned, void* statxbuf) {
    intptr_t result = validate_statx_flags(flags);
    if (result < 0) return result;
    HANDLE heap = GetProcessHeap();
    char* utf8 = static_cast<char*>(HeapAlloc(heap, 0, kPathCapacity));
    wchar_t* wide = static_cast<wchar_t*>(HeapAlloc(
        heap, 0, kPathCapacity * sizeof(wchar_t)));
    if (!utf8 || !wide) {
        if (utf8) HeapFree(heap, 0, utf8);
        if (wide) HeapFree(heap, 0, wide);
        return -12;
    }
    size_t length = 0;
    result = convert_path(pathname, wide, utf8, &length);
    if (result >= 0) {
        FileMetadata metadata{};
        result = stat_at_path(dirfd, wide, flags, &metadata);
        if (result >= 0) result = store_statx(&metadata, statxbuf);
    }
    HeapFree(heap, 0, utf8);
    HeapFree(heap, 0, wide);
    return result;
}
