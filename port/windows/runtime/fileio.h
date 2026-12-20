#pragma once
#include <cstddef>
#include <cstdint>
#define WIN32_LEAN_AND_MEAN
#include <windows.h>

// C ABI used by the Windows Rattle runtime bridge. Failures use Linux-style
// negative errno values so callers can keep their existing error handling.
extern "C" {
intptr_t rt_openat(int dirfd, const char* path, int flags, unsigned mode);
intptr_t rt_close(int fd);
intptr_t rt_read(int fd, void* buffer, size_t count);
intptr_t rt_write(int fd, const void* buffer, size_t count);
int64_t rt_lseek(int fd, int64_t offset, int whence);
intptr_t rt_pread64(int fd, void* buffer, size_t count, int64_t offset);
intptr_t rt_pwrite64(int fd, const void* buffer, size_t count, int64_t offset);
HANDLE rt_file_handle(int fd);
}

// Always acquire this lock before table_lock when both are needed.
// The directory module registers its cleanup while holding this lock.
extern SRWLOCK rt_directory_lock;
extern void (*rt_directory_cleanup)(int);
