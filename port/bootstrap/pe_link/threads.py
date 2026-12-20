"""Win64 implementations of Rattle's private thread ABI."""

from ..rt_object import Contents, Runtime, SymbolKind


# port/windows/runtime/{spawn.asm,spawn.cpp,wait.asm}. The adapters preserve
# the Win64 nonvolatile state around private-ABI calls and initialize each
# child's Rattle TLS displacement.
THREADS = {
    Runtime.SPAWN: "rt_spawn",
    Runtime.WAIT: "rt_wait",
    Runtime.WAKE: "rt_wake",
}

# Native COFF files are built independently by the Windows port setup.
THREAD_OBJECTS = ("spawn.obj", "spawn_abi.obj", "wait.obj")

_PAGE = 4096


def validate_threads(program):
    """Reject child TLS layouts the Win64 shim cannot align safely.

    `rt_spawn_create` reserves a page before the TLS copy and starts that copy
    at `allocation + 4096`; therefore its base is guaranteed 4 KiB alignment.
    The main-thread image may contain more strongly aligned locals, but a
    spawned thread cannot honor those alignments with this allocator.
    """
    if not any(s.kind is SymbolKind.RUNTIME and s.runtime is Runtime.SPAWN
               for s in program.runtime):
        return

    widest = max((d.align for d in program.definitions
                  if d.contents is Contents.THREAD_LOCAL), default=1)
    if widest > _PAGE:
        raise ValueError(
            f"Windows thread TLS alignment {widest} exceeds the 4096-byte alignment "
            "provided by rt_spawn_create"
        )
