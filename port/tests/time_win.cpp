#include "../windows/runtime/time_win.h"
#include <cassert>
#include <cstdio>

int main() {
    RattleTimespec before{}, after{}, realtime{};
    assert(rt_clock_gettime(1, &before) == 0);
    for (volatile unsigned i = 0; i < 1000000; ++i) {}
    assert(rt_clock_gettime(1, &after) == 0);
    assert(after.tv_sec > before.tv_sec ||
           (after.tv_sec == before.tv_sec && after.tv_nsec >= before.tv_nsec));
    assert(after.tv_nsec >= 0 && after.tv_nsec < 1000000000);

    assert(rt_clock_gettime(0, &realtime) == 0);
    assert(realtime.tv_sec > 1700000000 && realtime.tv_nsec >= 0 &&
           realtime.tv_nsec < 1000000000);
    assert(rt_clock_gettime(2, &after) == -1);
    assert(rt_clock_gettime(0, nullptr) == -1);

    RattleTimeval timeval{};
    assert(rt_gettimeofday(&timeval, nullptr) == 0);
    assert(timeval.tv_sec > 1700000000 && timeval.tv_usec >= 0 &&
           timeval.tv_usec < 1000000);
    assert(rt_gettimeofday(&timeval, reinterpret_cast<void*>(1)) == -1);

    unsigned char bytes[64]{};
    assert(rt_getrandom(bytes, sizeof bytes, 0) == sizeof bytes);
    bool nonzero = false;
    for (auto byte : bytes) nonzero |= byte != 0;
    assert(nonzero);
    assert(rt_getrandom(nullptr, 0, 0) == 0);
    assert(rt_getrandom(bytes, sizeof bytes, 1) == -1);
    assert(rt_getrandom(nullptr, 1, 0) == -1);

    std::puts("Windows Rattle clock and random ABI passed");
}
