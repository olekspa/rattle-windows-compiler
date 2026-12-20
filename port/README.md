# Native Windows compiler self-build

From this prepared checkout, use PowerShell 7 in the port directory. The compiler CLI accepts individual steps. The Python driver supplies the crate graph and PE link step. The upstream built-in hosted link step still targets ELF.

    .\stage2-runtime.cmd
    python -B -m bootstrap.check_release out/stage4-inputs/rattle-fixed.exe
    python -B -u -X utf8 -m bootstrap.selfbuild out/stage4-inputs/rattle-fixed.exe out/fresh-verify

Choose a new output directory for each full build. The driver invokes the supplied Windows compiler to generate baseline objects, interfaces, codegen interfaces, AnTT shim source and the import inventory. It links the objects using the Windows adapter and the same generation's shims, checks CLI startup, then compares the entire resulting PE with the input executable. A different parent or changed toolchain can produce a usable executable while failing this final comparison. The output file is retained for inspection.

The prepared upstream checkout has two duplicate inline attributes, on id_in and has. The build removes one duplicate at each site in sibling build-local source copies. The upstream files remain unchanged. The resulting source graph differs from the unmodified checkout at those two sites.

The build uses Python 3.12, MSVC 2022 x64 and the Windows SDK, previously built native runtime objects in out, local Rust and AnTT libraries in out/target/debug, and the generated compiler dependencies in upstream/rattle/build. Rust builds the native AnTT facade and the generated wrappers. No WSL tools are needed. These commands do not provision a clean machine. Keep the initial RattleMini bootstrap separate from the baseline self-build. Its additional floating-point lowering uses FMA and SSE4.1 on this workstation.

The release check uses -O3 --whole-program --no-fallback and executes two PE programs, expecting exit codes 42 and 73. This is a smoke test. Full release self-compilation, proof coverage and performance comparisons are separate checks.

## Earlier bootstrap stages

# Windows stage zero

This workspace contains a native bootstrap driver, a native AnTT host and a work-in-progress self-hosting build. Use PowerShell 7 on x64 Windows with the prepared local dependency trees. No WSL is used by these steps.

## Compile a program

    .\stage0.cmd
    .\out\rattle-stage0.exe check tests\calls.rt
    .\out\rattle-stage0.exe build tests\calls.rt -o out\calls.exe
    .\out\calls.exe
    $LASTEXITCODE
    .\out\rattle-stage0.exe build tests\multi\test.crates -o out\multi.exe
    .\regression.ps1

The two examples return 42 and 73. A manifest contains one crate per line in dependency order, with name, root path relative to the manifest and direct dependency names separated by spaces. The first crate is core. Nested .rt files are collected from each root directory. Source and output filenames may include spaces. Manifest paths currently cannot.

The compiler driver uses native Windows Rust, the upstream AnTT reference frontend and RattleMini bootstrap backend, a Windows COFF writer and the MSVC linker. A single source file gets an empty core crate. Only freestanding programs with a compatible u8 entry point and supported routines are ready. This path performs lowering, not contract proofs. The emitter reserves isolated pages for writable statics. Startup changes those pages to read/write and leaves text executable. The driver does not bundle the standard library or use the final O3 compiler. Overflow and panic trap. Run only trusted local input. The existing Linux leaf experiment in the parent folder is independent.

## Rebuild and inspect

The local upstream tree is based on openrattles/rattle 5fa89525730790f750a35d12d31ed1d976df5bcf. It has materialized links and generated mounts. Preserve that tree. These commands require the prepared VS 2022 environment, project-local Rust and Cargo cache. A clean-machine installer is still outstanding.

    .\cargo.cmd build --release -p antt
    .\cargo.cmd test --manifest-path ..\..\host\Cargo.toml --no-fail-fast
    .\stage0.cmd
    python -B -X utf8 bootstrap\generate.py
    python -B -X utf8 bootstrap\syntax.py --crate all --jobs 4
    python -B -X utf8 bootstrap\names.py --limit 76
    python -B -X utf8 bootstrap\mir.py --crates 1 --batches 542
    python -B -X utf8 bootstrap\audit.py

The test-only cache retry hook replaces Unix FIFO synchronization on Windows. Its changes to the dependency tree are recorded in host/windows-cache.patch. The Windows unit test changes the file after a failed attempt and requires a fresh cache directory on acceptance.

Do not run two writers to the same stage. For unchanged sources and syntax only, names.py --resume --limit 76 can continue after interruption. MIR uses a separate copy of finished named modules. The one-crate invocation tests core. Inspect compiler-names2.log and mir-core.log under out for actual progress. Check omissions against upstream and independently reject reachable stubs before linking. Passing syntax, names or MIR alone does not establish executable correctness.

## Native compiler bootstrap

The compiler graph ends in the upstream bootstrap CLI. That CLI intentionally omits the optimizer and prover. Its entry point is a step toward compiling the full command. A complete result requires the full command to build itself again, generate a native PE using O3 and whole-program optimization, and pass behavior and performance comparisons.

After syntax and names complete, run the following from this directory with the prepared dependencies. The first seven crates share one library build. The historical output directory for those artifacts is out/bob/mir-deps. The command below reads the compiler graph and requires no application checkout.

    python -B -X utf8 bootstrap\mir.py --dependencies --size 30000 --batches 9999
    python -B -X utf8 bootstrap\metadata.py
    python -B -X utf8 bootstrap\compiler_mir.py std_lemmas --stop x64_backend *>out\compiler-mir-a.log
    python -B -X utf8 bootstrap\compiler_mir.py x64_backend --stop resolve *>out\compiler-mir-b.log
    python -B -X utf8 bootstrap\compiler_mir.py resolve --stop typeck *>out\compiler-mir-c.log
    python -B -X utf8 bootstrap\compiler_mir.py typeck --stop engine *>out\compiler-mir-d.log
    python -B -X utf8 bootstrap\compiler_mir.py engine *>out\compiler-mir-e.log

Each of these five compiler jobs has a separate output folder. They can run concurrently subject to available RAM. Rerunning a job on the same toolchain verifies batch boundaries, named input fingerprints and output hashes before reusing its translations. Start from fresh output folders after changing the toolchain or dependency graph.

    python -B -X utf8 bootstrap\compiler_whole.py --partial
    python -B -X utf8 bootstrap\compiler_whole.py
    python -B -X utf8 bootstrap\survey.py

Partial checks only count completed crate ranges and available library batches. The full check requires contiguous ranges, an entry in the bootstrap crate and all five compiler groups. The survey writes the actual runtime dependencies into out/compiler-whole/runtime-required. Missing Windows bindings, missing definitions and overflow stubs fail the survey. The upstream runtime inventory includes Linux functions and is never evidence of a Windows implementation.

For the current build, bootstrap/monitor.py reads the named logs (including out/compiler-names2.log), waits for all five groups and then runs the full check and survey. Run only one monitor. Do not manually invoke the full check or survey while the monitor owns those stages.

## Runtime checks

Run regression.ps1 under PowerShell 7. It builds and executes generated AMD64 programs and calls the private ABI from a C++ fixture. The writable-page test uses a synthetic COFF input. It checks a real PE write/read round trip and rejection of invalid page layouts. The inputs test exercises the stage-zero inputs intrinsic and independently checks UTF-8 conversion, empty arguments, a Unicode environment variable, terminators and page protection. The wait test exercises a single waiting thread. These tests do not establish thread creation, TLS, Linux system-call replacement, full library compatibility or optimization parity.
