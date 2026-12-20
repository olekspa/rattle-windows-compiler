#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include "paths.h"

static constexpr int AT_FDCWD_VALUE = -100;
static constexpr int AT_REMOVEDIR_VALUE = 0x200;
static constexpr unsigned RENAME_NOREPLACE_VALUE = 1;
static constexpr unsigned RENAME_EXCHANGE_VALUE = 2;
static constexpr unsigned RENAME_WHITEOUT_VALUE = 4;

static intptr_t fail(int e) { return -static_cast<intptr_t>(e); }

static int error_code(DWORD e) {
    switch (e) {
    case ERROR_FILE_NOT_FOUND: case ERROR_PATH_NOT_FOUND: return 2; // ENOENT
    case ERROR_ACCESS_DENIED: case ERROR_WRITE_PROTECT: return 13; // EACCES
    case ERROR_ALREADY_EXISTS: case ERROR_FILE_EXISTS: return 17; // EEXIST
    case ERROR_INVALID_DRIVE: case ERROR_BAD_NETPATH: return 2;
    case ERROR_INVALID_NAME: case ERROR_BAD_PATHNAME: return 22; // EINVAL
    case ERROR_DIRECTORY: return 20; // ENOTDIR
    case ERROR_DIR_NOT_EMPTY: return 39; // ENOTEMPTY
    case ERROR_NOT_SAME_DEVICE: return 18; // EXDEV
    case ERROR_SHARING_VIOLATION: case ERROR_LOCK_VIOLATION: return 16; // EBUSY
    case ERROR_TOO_MANY_OPEN_FILES: return 24; // EMFILE
    case ERROR_DISK_FULL: case ERROR_HANDLE_DISK_FULL: return 28; // ENOSPC
    case ERROR_FILENAME_EXCED_RANGE: return 36; // ENAMETOOLONG
    case ERROR_INVALID_PARAMETER: return 22;
    default: return 5; // EIO
    }
}

static bool utf8_path(const char *src, wchar_t **out) {
    if (!src) { SetLastError(ERROR_INVALID_PARAMETER); return false; }
    int n = MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS, src, -1, nullptr, 0);
    if (!n) return false;
    auto p = static_cast<wchar_t *>(HeapAlloc(GetProcessHeap(), 0, static_cast<SIZE_T>(n) * sizeof(wchar_t)));
    if (!p) { SetLastError(ERROR_NOT_ENOUGH_MEMORY); return false; }
    if (!MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS, src, -1, p, n)) {
        DWORD e = GetLastError(); HeapFree(GetProcessHeap(), 0, p); SetLastError(e); return false;
    }
    *out = p;
    return true;
}

extern "C" intptr_t rt_unlinkat(int dirfd, const char *path, int flags) {
    if (dirfd != AT_FDCWD_VALUE) return fail(9); // EBADF: dirfd support is not implemented
    if (flags & ~AT_REMOVEDIR_VALUE) return fail(22);
    wchar_t *wide = nullptr;
    if (!utf8_path(path, &wide)) return fail(GetLastError() == ERROR_NOT_ENOUGH_MEMORY ? 12 : 22);
    BOOL ok = (flags & AT_REMOVEDIR_VALUE) ? RemoveDirectoryW(wide) : DeleteFileW(wide);
    DWORD e = ok ? ERROR_SUCCESS : GetLastError();
    HeapFree(GetProcessHeap(), 0, wide);
    return ok ? 0 : fail(error_code(e));
}

extern "C" intptr_t rt_renameat2(int olddirfd, const char *oldpath, int newdirfd,
                                    const char *newpath, unsigned flags) {
    if (olddirfd != AT_FDCWD_VALUE || newdirfd != AT_FDCWD_VALUE) return fail(9);
    if (flags & (RENAME_EXCHANGE_VALUE | RENAME_WHITEOUT_VALUE)) return fail(22);
    if (flags & ~RENAME_NOREPLACE_VALUE) return fail(22);
    wchar_t *oldwide = nullptr, *newwide = nullptr;
    if (!utf8_path(oldpath, &oldwide)) return fail(GetLastError() == ERROR_NOT_ENOUGH_MEMORY ? 12 : 22);
    if (!utf8_path(newpath, &newwide)) {
        DWORD e=GetLastError(); HeapFree(GetProcessHeap(),0,oldwide);
        return fail(e == ERROR_NOT_ENOUGH_MEMORY ? 12 : 22);
    }
    DWORD move_flags = MOVEFILE_WRITE_THROUGH;
    if (!(flags & RENAME_NOREPLACE_VALUE)) move_flags |= MOVEFILE_REPLACE_EXISTING;
    BOOL ok = MoveFileExW(oldwide, newwide, move_flags);
    DWORD e = ok ? ERROR_SUCCESS : GetLastError();
    HeapFree(GetProcessHeap(), 0, oldwide); HeapFree(GetProcessHeap(), 0, newwide);
    return ok ? 0 : fail(error_code(e));
}
