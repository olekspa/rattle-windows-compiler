#pragma once

#include <cstddef>
#include <cstdint>

// Linux x64 time_t and suseconds_t are signed 64-bit integers. Keep these
// layouts independent of the host CRT headers.
struct RattleTimespec {
    int64_t tv_sec;
    int64_t tv_nsec;
};

struct RattleTimeval {
    int64_t tv_sec;
    int64_t tv_usec;
};

extern "C" int rt_clock_gettime(int clock_id, RattleTimespec* result);
extern "C" int rt_gettimeofday(RattleTimeval* result, void* timezone);
extern "C" int64_t rt_getrandom(void* buffer, size_t length, unsigned int flags);
