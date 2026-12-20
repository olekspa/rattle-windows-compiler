#pragma once

#include <cstdint>

// Linux getdents64 ABI. The buffer contains aligned linux_dirent64 records;
// failures are returned as negative errno values.
extern "C" intptr_t rt_getdents64(int fd, void* buf, unsigned count);
