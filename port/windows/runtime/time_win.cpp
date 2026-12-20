#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <bcrypt.h>
#include "time_win.h"

namespace {
constexpr uint64_t FILETIME_UNIX_EPOCH = 116444736000000000ull;
constexpr uint64_t FILETIME_TICKS_PER_SECOND = 10000000ull;
constexpr uint64_t NANOSECONDS_PER_SECOND = 1000000000ull;
}

extern "C" int rt_clock_gettime(int clock_id, RattleTimespec* result) {
    if (!result) return -1;
    if (clock_id == 0) {
        FILETIME ft{};
        GetSystemTimePreciseAsFileTime(&ft);
        ULARGE_INTEGER ticks{};
        ticks.LowPart = ft.dwLowDateTime;
        ticks.HighPart = ft.dwHighDateTime;
        if (ticks.QuadPart < FILETIME_UNIX_EPOCH) return -1;
        const uint64_t unix_ticks = ticks.QuadPart - FILETIME_UNIX_EPOCH;
        result->tv_sec = static_cast<int64_t>(unix_ticks / FILETIME_TICKS_PER_SECOND);
        result->tv_nsec = static_cast<int64_t>((unix_ticks % FILETIME_TICKS_PER_SECOND) * 100);
        return 0;
    }
    if (clock_id == 1) {
        LARGE_INTEGER counter{}, frequency{};
        if (!QueryPerformanceFrequency(&frequency) || frequency.QuadPart <= 0 ||
            !QueryPerformanceCounter(&counter) || counter.QuadPart < 0) return -1;
        const uint64_t ticks = static_cast<uint64_t>(counter.QuadPart);
        const uint64_t hz = static_cast<uint64_t>(frequency.QuadPart);
        const uint64_t whole = ticks / hz;
        const uint64_t fraction = ticks % hz;
        result->tv_sec = static_cast<int64_t>(whole);
        result->tv_nsec = static_cast<int64_t>((fraction * NANOSECONDS_PER_SECOND) / hz);
        return 0;
    }
    return -1;
}

extern "C" int rt_gettimeofday(RattleTimeval* result, void* timezone) {
    if (!result || timezone) return -1;
    FILETIME ft{};
    GetSystemTimePreciseAsFileTime(&ft);
    ULARGE_INTEGER ticks{};
    ticks.LowPart = ft.dwLowDateTime;
    ticks.HighPart = ft.dwHighDateTime;
    if (ticks.QuadPart < FILETIME_UNIX_EPOCH) return -1;
    const uint64_t unix_ticks = ticks.QuadPart - FILETIME_UNIX_EPOCH;
    result->tv_sec = static_cast<int64_t>(unix_ticks / FILETIME_TICKS_PER_SECOND);
    result->tv_usec = static_cast<int64_t>((unix_ticks % FILETIME_TICKS_PER_SECOND) / 10);
    return 0;
}

extern "C" int64_t rt_getrandom(void* buffer, size_t length, unsigned int flags) {
    // Linux GRND_NONBLOCK and GRND_RANDOM are not meaningful for BCrypt's
    // system-preferred RNG, so fail explicitly for either flag.
    if (flags != 0 || (!buffer && length != 0) ||
        length > static_cast<size_t>(INT64_MAX)) return -1;
    const size_t requested = length;
    auto* bytes = static_cast<unsigned char*>(buffer);
    while (length) {
        const ULONG chunk = length > 0xffffffffu ? 0xffffffffu : static_cast<ULONG>(length);
        const NTSTATUS status = BCryptGenRandom(nullptr, bytes, chunk,
                                                BCRYPT_USE_SYSTEM_PREFERRED_RNG);
        if (status < 0) return -1;
        bytes += chunk;
        length -= chunk;
    }
    return static_cast<int64_t>(requested);
}
