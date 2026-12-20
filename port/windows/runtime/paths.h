#pragma once
#include <stdint.h>
#ifdef __cplusplus
extern "C" {
#endif
intptr_t rt_unlinkat(int dirfd, const char *path, int flags);
intptr_t rt_renameat2(int olddirfd, const char *oldpath, int newdirfd,
                      const char *newpath, unsigned flags);
#ifdef __cplusplus
}
#endif
