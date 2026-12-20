#define WIN32_LEAN_AND_MEAN
#include <windows.h>

#include "spawn.h"

extern "C" unsigned char rt_tlslo;
extern "C" unsigned char rt_tlshi;

namespace {

constexpr SIZE_T kContextPage = 4096;
constexpr uint64_t kDefaultStackBytes = 8ull * 1024 * 1024;
constexpr uint64_t kWindowsStackReserve = 64ull * 1024;
constexpr uint64_t kThreadStartAllowance = 16ull * 1024;

struct SpawnContext {
    void *entry;
    void *argument;
    void *allocation;
    void *tls_base;
};

DWORD WINAPI spawn_thread_proc(void *opaque) {
    auto *context = static_cast<SpawnContext *>(opaque);
    rt_spawn_dispatch(context->entry, context->argument, context->tls_base);
    VirtualFree(context->allocation, 0, MEM_RELEASE);
    return 0;
}

} // namespace

extern "C" uint32_t rt_spawn_create(void *entry, void *argument, uint64_t stack_bytes) {
    const uintptr_t tls_low = reinterpret_cast<uintptr_t>(&rt_tlslo);
    const uintptr_t tls_high = reinterpret_cast<uintptr_t>(&rt_tlshi);
    if (tls_high < tls_low) return 0;

    const uintptr_t tls_bytes = tls_high - tls_low;
    const SIZE_T size_limit = static_cast<SIZE_T>(-1);
    if (tls_bytes > size_limit - kContextPage) return 0;

    const SIZE_T allocation_bytes = kContextPage + static_cast<SIZE_T>(tls_bytes);
    auto *allocation = static_cast<unsigned char *>(VirtualAlloc(
        nullptr, allocation_bytes, MEM_RESERVE | MEM_COMMIT, PAGE_READWRITE));
    if (!allocation) return 0;

    auto *context = reinterpret_cast<SpawnContext *>(allocation);
    context->entry = entry;
    context->argument = argument;
    context->allocation = allocation;
    context->tls_base = tls_bytes ? allocation + kContextPage : nullptr;

    const uint64_t effective_stack = stack_bytes ? stack_bytes : kDefaultStackBytes;
    constexpr uint64_t overhead = kWindowsStackReserve + kThreadStartAllowance;
    if (effective_stack > static_cast<uint64_t>(size_limit) - overhead) {
        VirtualFree(allocation, 0, MEM_RELEASE);
        return 0;
    }

    // CreateThread interprets this as initial commit. Rattle's limit is set to
    // StackLimit + 64 KiB, and the extra allowance covers the native callback
    // frame while keeping the requested Rattle stack available above that limit.
    const SIZE_T commit_bytes = static_cast<SIZE_T>(effective_stack + overhead);
    HANDLE thread = CreateThread(nullptr, commit_bytes, spawn_thread_proc, context, 0, nullptr);
    if (!thread) {
        VirtualFree(allocation, 0, MEM_RELEASE);
        return 0;
    }

    // The thread owns its context from the moment CreateThread succeeds.
    CloseHandle(thread);
    return 1;
}
