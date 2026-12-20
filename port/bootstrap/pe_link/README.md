# Native Windows baseline linker

This package reads trusted x86-64 Rattle objects through `bootstrap.rt_object` and writes a console PE32+ directly. The existing COFF writer consumes RattleMini image blocks with fixed runtime offsets. A baseline object instead carries declarations, grouped definitions, instruction fields and data pointers. The direct writer handles programs using only self-contained routines. Programs that reach Windows services use the existing native objects and MSVC in a private temporary directory. A reached AnTT import also runs the native shim generator and Rust toolchain in private directories. Neither path builds the shared runtime.

## Use

From the repository root with Python 3.12 or newer, supply the crate containing `fn main() -> u8` and the object paths in link order. Use a fresh output filename. This example assumes those objects already exist.

```powershell
python -B -m port.bootstrap.pe_link --main-crate app -o app.exe core.object app.object
```

The optional `--compiler` and `--max-type-depth` parameters pin reader expectations. Without them the objects still need to agree with one another. The CLI opens its output exclusively after the link succeeds. Treat input machine code as executable, even when its checksums and metadata are valid.

```python
from port.bootstrap.pe_link import link_files, main_symbol

image = link_files(["core.object", "app.object"], "app")
print(hex(image.rvas[main_symbol("app")]), len(image.data))
```

`link(objects, main_crate)` takes decoded objects. An all-`parse_chunks` input set lacks version checks. A mixed set is refused. File errors, reader errors and `LinkError` remain distinct in the Python API.

## Contracts and boundaries

The following paths are relative to `port/upstream/rattle/compiler/backend`.

- `codegen/src/program.rt` defines the main item hash, qualified name and packed interface. The linker checks all three. `link/versions` checks primary crate names and dependency hashes.
- `link/prune/src` follows relocations and pointers by item, retains ready copy declarations and drops unneeded descriptor, recipe and thunk companions. `link/src/references.rt` checks per-object visibility. A provider in another object still needs an exact declaration. Missing and stale ordinary imports remain errors. Unused foreign declarations can be discarded.
- `link/src/{section,contents}.rt` defines slot sizes, alignment, code padding and zero storage. An empty thunk must share the corresponding body's address. PE separates executable code, constants, writable data and virtual zero storage. The main-thread TLS region follows the cache slots. The load address and four local markers are supported.
- `object/src/relocation.rt` defines all eight relative fields. Address fields retain their LEA prefix. Far halves split at bit 31 and word halves at bit 32. A data pointer instead holds the preferred image base plus target RVA and addend. Each pointer gets a DIR64 base relocation, grouped by page. There is no Linux pointer list.
- `runtime/src/{lib,thread}.rt` and `codegen/baseline/src/memory/routines.rt` define the private ABI. The Windows entry uses a fully committed 32 MiB stack with a 64 KiB reserve below the Rattle limit, clears the frame sentinel and main-thread TLS displacement, calls main and passes AL to Kernel32 ExitProcess. Overflow and panic use upstream traps. Copy, fill and compare use RDI, RSI and RDX. Remainder follows the baseline SSE long division, with raw float bits in RDI and RSI and a zero in RDX for binary32.
- Images must fit signed 32-bit direct reach. The linker honors existing stub fields but does not synthesize large-image stubs. Initialized files are capped at 512 MiB before rope expansion, and alignment is capped at the Windows 64 KiB image allocation granularity. Rattle frames lack Windows unwind metadata.

## Runtime inputs and Windows linkage

Use a trusted checkout with matching artifacts under `port/out`. Missing inputs and unsupported runtime IDs are errors. The linker reads `linker.txt` and `kernel.txt` for the absolute MSVC linker and SDK library paths. It writes only a temporary COFF layout and linked executable inside a unique directory under this package. The caller still controls publication of the final image.

- **Inputs** use `inputs.obj`, `memory.obj` and Shell32. Static 2001 occupies a dedicated page. Before entering Rattle, `rt_prepare_inputs` publishes six bounds over UTF-8 strings and two null-terminated pointer lists, then protects the page read-only. Initialization failure exits with status 1114.
- **Pages** use `pages.obj` with private RDI, RSI and RDX arguments. The existing VirtualAlloc bridge is intended for whole allocations. A zero-length unmap does nothing. Growth may allocate a fresh region and copy. Partial Linux mapping operations are outside this contract.
- **System calls** use the full ItemId from `runtime/src/calls.rt` or the special `report` ID. The original 19 names are listed in `runtime.CALL_NAMES`. `runtime.EXTRA_CALLS` binds `readv`, `lstat`, `mkdir`, `sched_getaffinity` and `nanosleep` through the separate `stage2.obj` and `stage2_abi.obj` when reached. The linker checks the ordered `syscalls.inc` manifest and binds the corresponding `syscalls.obj` entries with `fileio.obj`, `paths.obj`, `time_win.obj`, `stat_win.obj`, `dirents.obj`, `memory.obj` and BCrypt. These shims implement a subset of Linux flags and handle semantics. For example, relative openat paths require AT_FDCWD. Unsupported cases return the shim's negative errno. Keep the manifest and object from the same build.
- **Threads** use `spawn.obj`, `spawn_abi.obj`, `wait.obj` and the synchronization library. The entry descriptor's preceding word holds the code pointer. Each child receives a separate zeroed TLS region through R14. Spawn rejects TLS alignment beyond 4096 bytes at link time. Timed waits have Windows millisecond granularity and can return early.
- **Tables** follow `abi/tables/src/routine.rt` and `codegen/src/fills.rt`. A reached table needs the pinned generated `port/out/table.txt` listing and upstream tag stubs and format definitions. The encoder assembles procedures 0 through 119, built-in data at 253 and tag helpers at 254 and 255. Missing or mismatched source digests stop the link. Settings reserve 256 MiB of virtual zero storage for the shared table arena after the 128-byte header and slots. The default child stack is 8 MiB. Startup runs marked copies before holder recipes, then replaces static holes with values from shortcut slots. Versioned objects supply their type depth. Raw chunks use the upstream default of 128.

The temporary COFF layout has private code, constant, data and zero sections. ADDR32NB bindings expose the final Windows routine RVAs. ADDR64 entries request loader relocations for Rattle pointers. Once MSVC assigns addresses, both output paths apply the same Rattle instruction patches and fill real preferred-base pointers. No service is replaced with an empty stub.

## Stage-two AnTT imports

The stage driver must supply the ordered baseline `.object` set and the main crate `rattle`. The linker does not invoke the driver or consume its hosted image. Linux-only pointer-list markers, explicit runtime definitions/imports and references to the Linux start and ignore-action symbols remain unsupported.

For a reached `antt::facade` wrapper the linker checks its `ShimImport` crossing against the wrapper interface and the object's foreign declarations. It keeps the original Rattle body. The body calls a generated Win64 adapter, which calls the exact hash-suffixed Rust shim through a rel32 relocation. The adapter handles the private integer registers and stack words, Win64 home space and the hidden result pointer for a two-word slice. A missing shim, stale signature or unsupported crossing is a link error. Ordinary private calls to `os::thread_local::destroy_all` use the existing Rattle implementation. Foreign exports, C function pointers, general C imports and arbitrary Rust ABI crossings remain unsupported.

The build uses the existing native `port/out/compiler-native/rattle-bootstrap.exe`, completed interfaces under `port/out/stage2-inputs`, the matching upstream sources, project-local `tool/bin/rustc.exe` and the test-profile dependencies from `port/host` in `port/out/target/debug`. The dependency set must be unambiguous. The shim source, facade rlib, Rust static library and LINK outputs are temporary. The resulting executable uses MSVC CRT startup for Rust and has no separate AnTT DLL. Link only trusted local objects and toolchains.

## Isolated checks

```powershell
python -I -B -m unittest discover -s port/bootstrap/pe_link -t port -v
```

Run the Windows suite with the matching artifacts listed above. Tests serialize small checked fixtures, including a complete CLI file with a paged listing. They check upstream relocation vectors and error cases, inspect PE headers and fixups independently, and execute generated test programs in temporary subdirectories here. The AnTT integration tests use the completed compiler-produced `antt.object` and a small test caller. They check pruning, rejection of broken metadata, native symbol binding and parsing a snippet through the real Rust facade. After the stage driver has completed the input set, run `python -B -m port.bootstrap.pe_link.check_stage2` from the repository root. This links the compiler in a private folder and requires the new executable to reproduce both `antt.shims` and `antt.object` byte for byte.
