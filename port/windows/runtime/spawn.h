#pragma once

#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

// Win64 helper called by the private-ABI rt_spawn entry in spawn.asm.
uint32_t rt_spawn_create(void *entry, void *argument, uint64_t stack_bytes);

// Win64 callback bridge: invokes a Rattle descriptor on this thread's stack.
void rt_spawn_dispatch(void *entry, void *argument, void *tls_base);

#ifdef __cplusplus
}
#endif
