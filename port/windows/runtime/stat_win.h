#pragma once

#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

// Linux x86-64 stat-family entry points used by the Rattle Windows runtime.
// Output buffers use the Linux kernel layouts: 144 bytes for stat and
// 256 bytes for statx.
intptr_t rt_fstat(int fd, void* statbuf);
intptr_t rt_newfstatat(int dirfd, const char* pathname, void* statbuf,
                       unsigned flags);
intptr_t rt_statx(int dirfd, const char* pathname, unsigned flags,
                  unsigned mask, void* statxbuf);

#ifdef __cplusplus
}
#endif
