#define WIN32_LEAN_AND_MEAN
#include <windows.h>

#include <cstddef>
#include <cstdint>
#include <cstdio>
#include <cstdlib>

extern "C" unsigned char spawn_test_entry[];
extern "C" unsigned char spawn_tls_slot;
extern "C" int test_spawn(void *entry, void *argument, uint64_t stack_bytes);
extern "C" int test_dispatch_preserves(void *entry, void *argument, void *tls_base);

struct Batch {
    volatile LONG arrived;
    volatile LONG finished;
    volatile LONG failures;
    LONG target;
};

struct Job {
    Batch *batch;
    unsigned char marker;
    unsigned char use_tls;
    void *tls_address;
};

static_assert(offsetof(Job, batch) == 0);
static_assert(offsetof(Job, marker) == 8);
static_assert(offsetof(Job, use_tls) == 9);
static_assert(offsetof(Job, tls_address) == 16);
static_assert(offsetof(Batch, arrived) == 0);
static_assert(offsetof(Batch, finished) == 4);
static_assert(offsetof(Batch, failures) == 8);

static bool wait_for(Batch &batch) {
    const ULONGLONG deadline = GetTickCount64() + 10000;
    while (InterlockedCompareExchange(&batch.finished, 0, 0) != batch.target) {
        if (GetTickCount64() >= deadline) return false;
        Sleep(1);
    }
    return true;
}

static int run(bool use_tls) {
    Batch batch{};
    batch.target = 2;
    Job jobs[2] = {
        { &batch, 0x41, static_cast<unsigned char>(use_tls), nullptr },
        { &batch, 0x42, static_cast<unsigned char>(use_tls), nullptr },
    };

    if (use_tls && spawn_tls_slot != 0) {
        std::fputs("TLS template was not zero initialized\n", stderr);
        return 1;
    }

    for (auto &job : jobs) {
        if (!test_spawn(spawn_test_entry, &job, 1024 * 1024)) {
            std::fputs("rt_spawn returned false\n", stderr);
            return 1;
        }
    }
    if (!wait_for(batch)) {
        std::fputs("spawned Rattle workers did not finish\n", stderr);
        return 1;
    }
    if (InterlockedCompareExchange(&batch.failures, 0, 0) != 0) {
        std::fputs("Rattle child ABI, stack, or TLS check failed\n", stderr);
        return 1;
    }
    if (use_tls && spawn_tls_slot != 0) {
        std::fputs("child wrote into the TLS template instead of its copy\n", stderr);
        return 1;
    }
    if (use_tls) {
        const ULONGLONG deadline = GetTickCount64() + 10000;
        for (auto &job : jobs) {
            MEMORY_BASIC_INFORMATION info{};
            while (!VirtualQuery(job.tls_address, &info, sizeof(info)) || info.State != MEM_FREE) {
                if (GetTickCount64() >= deadline) {
                    std::fputs("child TLS allocation was not released\n", stderr);
                    return 1;
                }
                Sleep(1);
            }
        }
    }
    Job abi_job{ &batch, 0x43, 0, nullptr };
    if (!test_dispatch_preserves(spawn_test_entry, &abi_job, nullptr)) {
        std::fputs("Win64 nonvolatile register preservation failed\n", stderr);
        return 1;
    }

    std::printf("PASS %s spawn ABI, stack, TLS and cleanup\n", use_tls ? "TLS" : "no-TLS");
    return 0;
}

int main(int argc, char **argv) {
    if (argc != 2) {
        std::fputs("usage: spawn-test tls|no-tls\n", stderr);
        return 2;
    }
    if (argv[1][0] == 't' && argv[1][1] == 'l' && argv[1][2] == 's' && argv[1][3] == '\0') {
        return run(true);
    }
    if (argv[1][0] == 'n' && argv[1][1] == 'o' && argv[1][2] == '-' &&
        argv[1][3] == 't' && argv[1][4] == 'l' && argv[1][5] == 's' &&
        argv[1][6] == '\0') {
        return run(false);
    }
    std::fputs("usage: spawn-test tls|no-tls\n", stderr);
    return 2;
}
