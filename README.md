# Rattle for Windows x64

[Download the portable compiler](https://github.com/olekspa/rattle-windows-compiler/releases/download/v0.1.0-preview.1/Rattle-Windows-x64-v0.1.0-preview.1.zip) · [Release notes and SHA-256](https://github.com/olekspa/rattle-windows-compiler/releases/tag/v0.1.0-preview.1) · [Using the kit](portable/README.md)

## Build your first program

Extract the entire release ZIP. Open PowerShell in the **windows-x64** folder that contains the compiler and run these commands.

~~~powershell
.\build.cmd
.\hello.exe
~~~

You should see `Hello, world!`. Edit a copy of the sample and choose a fresh output filename for each build.

~~~powershell
Copy-Item .\examples\hello\main.rt .\myapp.rt
.\build.cmd .\myapp.rt .\myapp.exe
.\myapp.exe
~~~

This unsigned preview includes the native compiler, host DLL, precompiled standard library, runtime objects and examples. It runs on x64 Windows without installing WSL, Rust, Python, Visual Studio or a Windows SDK. Windows builds use `--unproved`. The compiler checks no formal proofs for this target.

## License and redistribution

The original code in this repository, including the [Windows runtime](port/windows/runtime/), is licensed under the [Apache License 2.0](LICENSE). You may link the runtime into your application and distribute the result under the license terms. Your own application code can have its own license.

When distributing the runtime, include the license and applicable [notices](NOTICE), mark modified files and retain the required source notices. Third-party components keep their own terms. The portable ZIP includes a `notices` directory. See [section 4 of the license](LICENSE#L89-L128) for details.

## About the source here

The release uses a newer [Open Rattle](https://github.com/openrattleorg/rattle/tree/af5dc1c6acf213ed11b1f22c6fbe931a65ff99e3) compiler with Windows standard library changes. The [kit notes](portable/README.md) describe its origins. GitHub's automatic source archives contain the earlier port documented below. Its bootstrap instructions and executable digest apply to that earlier experiment.

## Original Windows self-build

**Rattle rebuilt itself on Windows, and the new `rattle.exe` matched its parent byte for byte.**

This is an unofficial Windows port of [Rattle](https://github.com/anthropics/rattle), built on the [Open Rattles community fork](https://github.com/openrattles/rattle/tree/5fa89525730790f750a35d12d31ed1d976df5bcf). The baseline self-build ran entirely on Windows x64 without WSL.

### What matched

We gave the Windows compiler its own source tree and a fresh output directory. It compiled 209 crates and generated the AnTT shims. The Windows linker assembled the next compiler using those fresh outputs. We ran the new executable and compared it with the one that built it.

| Check | Result |
| --- | --- |
| Intermediate files | 629 of 629 identical |
| AnTT imports linked | 136 |
| Parent and rebuilt executable | 124,662,784 bytes each |
| Byte comparison | Exact match |

Both executables had this SHA-256 digest.

```text
c786800d3568df3e12acf4e86281a1920174ab32a12122e365087621284f33bc
```

The rebuilt compiler also passed [two native execution tests](port/bootstrap/check_release.py) with `-O3 --whole-program --no-fallback`. The single-crate program returned 42 and the cross-crate program returned 73. The compiler itself used the baseline backend. Full optimized self-compilation and performance comparisons are still ahead.

### How it works

- The [self-build driver](port/bootstrap/selfbuild.py) runs the compiler and compares the resulting executable with its parent.
- The [object reader](port/bootstrap/rt_object/) decodes Rattle crates. The [Windows linker](port/bootstrap/pe_link/) resolves symbols, applies relocations and produces PE executables.
- The [Windows runtime](port/windows/runtime/) and [AnTT integration](port/bootstrap/win_ffi/) connect generated code to Windows services and native proof tooling.

### Repeating the original self-build

Start with the [prepared-workspace instructions](port/README.md). The original seed compiler, generated dependencies, native libraries and build outputs are excluded from Git. A fresh clone needs further setup to repeat this historical build. To compile an application, use the portable ZIP above.

The verified build uses a Python driver, MSVC, the Windows SDK and Rust for AnTT support. The driver corrects two duplicate inline attributes in build-local copies of the pinned sources. The upstream hosted linker still emits ELF, so the Windows build uses the PE linker here. Native execution tests do not establish formal verification of the Windows backend.

## Earlier experiments

The following notes cover the original host and leaf-code experiments. The historical Linux fixture is independent of the native self-build.

## Native host
Run python fetch.py with Python 3.11+, requests and Windows tar, then .\check-host.ps1 with Git symlinks enabled and VS 2022 Community C++ installed. The pinned Rust nightly is unpacked locally with manifest and component checksums. No global PATH changes. The script uses the Open Rattles AnTT implementation at 5fa89525730790f750a35d12d31ed1d976df5bcf. See https://github.com/openrattles/rattle/issues/16 . This is a distinct fork from Tom-R-Main/OpenRattle.

The independent original-source experiment in src/ was extracted from anthropics/rattle 3237c1496bb7566637d2bacf51c67d8c984d4e56, materializing links and renaming con.rs to constructors.rs. appendvec.patch records the VirtualAlloc/VirtualFree implementation and module rename. Run build.cmd test -p antt-appendvec --lib in that local tree. The full unmodified remainder still needs Windows mappings in antt-values. Prefer the community host over duplicating that work.

## Native target experiment
Run test.cmd on Windows with the pinned toolchain. leaf.bin is the 14-byte Rattle O3 fixture, SHA256 4a41732a5ebc003bb9edaddb9e00769b10a26a7beacd4d1963eedd23f5a020f5. Regenerate locally with wsl -d Ubuntu -e bash probe.sh then python extract.py probe.elf. This uses the existing Linux bootstrap and overnight Bazel library cache. It explicitly uses unproved codegen. The probe uses Rattle's Rust dialect.

The native Rust tool leaf-coff.exe only accepts a tiny instruction whitelist for a two-u64 leaf. It remaps registers without touching Windows nonvolatile registers, writes a single COFF text section and exposes blend. MSVC links the result statically into a harness and separately into a DLL. Both calls must agree with unsigned C++ arithmetic for one million pairs. Negative tests reject unsupported calls, truncation and invalid register state. No performance or formal guarantee. Never use the ELF extractor on untrusted input.
