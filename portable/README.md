# Rattle for Windows x64 · v0.1.0-preview.1

This unsigned developer preview builds single-file console programs on 64-bit x86 Windows. You can use it offline. It includes the compiler, linker, host DLL and precompiled libraries. You do not need a seed compiler, WSL, Python, Rust, Visual Studio, the Windows SDK or administrator access.

## First run

1. Download [Rattle-Windows-x64-v0.1.0-preview.1.zip](https://github.com/olekspa/rattle-windows-compiler/releases/download/v0.1.0-preview.1/Rattle-Windows-x64-v0.1.0-preview.1.zip) from the [release](https://github.com/olekspa/rattle-windows-compiler/releases/tag/v0.1.0-preview.1). GitHub's automatic source archives contain the original port.
2. From the download folder, run `Get-FileHash .\Rattle-Windows-x64-v0.1.0-preview.1.zip -Algorithm SHA256` in PowerShell. Compare the hash with the one on the release page before running the kit.
3. Use **Extract All** to unpack the ZIP to a writable folder. Keep the files together. Open PowerShell in the extracted `windows-x64` folder, next to `rattle.exe`.

~~~powershell
.\build.cmd
.\hello.exe
~~~

The first command builds `examples\hello\main.rt` into `hello.exe` in your current directory. The compiler prints a note that Windows builds use `--unproved`. The second command prints `Hello, world!`.

## Build a program

Copy the example, edit the copy in a text editor, then compile and run it.

~~~powershell
Copy-Item .\examples\hello\main.rt .\myapp.rt
.\build.cmd .\myapp.rt .\myapp.exe
.\myapp.exe
~~~

The second example uses the standard library for formatting, collections and error handling.

~~~powershell
.\build.cmd .\examples\bank\main.rt .\bank.exe
.\bank.exe
Get-Content .\examples\bank\expected.txt
~~~

The last line of the program's output should be `total: 150.50`. For an optimized build, append `--optimized` after the output path. This selects `-O3 --whole-program` and can use about 9 GB of committed memory for the bank example. Start with the default build on a smaller machine.

## Troubleshooting

- **Output already exists.** Choose a fresh output name. The launcher refuses to overwrite an existing file.
- **Missing compiler files.** Extract the entire archive again. The compiler loads `rattle_host.dll` from its own directory. The launcher uses `lib\` for precompiled interfaces, objects and bodies. The `std\` folder provides long filenames for other Rattle tools.
- **Paths.** Quote paths containing spaces. Avoid commas in the kit, source and output paths. The compiler uses commas to separate crate names.
- **Windows warns about an unfamiliar program.** These binaries are unsigned. Verify the archive against the published hash and follow your organization's security policy.

## What this preview covers

The kit compiles and links native Windows executables. The included samples can run away from the compiler folder on x64 Windows. They do not require the compiler DLL. Applications that use extra libraries may have other dependencies. This kit does not bundle a desktop UI framework, a file picker or the tools to rebuild the compiler itself. Windows code generation has no formal proof coverage.

The compiler and host were built from [Open Rattle at af5dc1c6a](https://github.com/openrattleorg/rattle/tree/af5dc1c6acf213ed11b1f22c6fbe931a65ff99e3) with local changes to the Windows standard library for file and directory links, aliases and path handling. The native compiler was built twice with the same host DLL. The 641 files matched across those builds. The release uses the resulting compiler and a host DLL built with reduced optimization. The earlier self-build in this repository has a different executable hash.

## Distributing your program

The original Windows port and runtime are available under Apache-2.0. You may link the runtime into your application and distribute it under those terms. You can choose a separate license for your own code. Include the applicable license texts and attribution notices with your distribution. Mark any files you modified and preserve required source notices. The ZIP includes `LICENSE`, `NOTICE` and a `notices\` directory with third-party terms. See [Apache License 2.0, section 4](https://www.apache.org/licenses/LICENSE-2.0) for the full conditions.

For help, [open an issue](https://github.com/olekspa/rattle-windows-compiler/issues) with the release version, Windows version, command and error text. Remove personal paths and sensitive details first.
