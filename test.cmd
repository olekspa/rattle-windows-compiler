@echo off
setlocal
cd /d "%~dp0"
call "C:\Program Files\Microsoft Visual Studio\2022\Community\VC\Auxiliary\Build\vcvars64.bat" >nul
tool\bin\rustc --test leaf.rs -o checks.exe && checks.exe || exit /b 1
tool\bin\rustc -O leaf.rs -o leaf-coff.exe || exit /b 1
leaf-coff.exe leaf.bin probe.obj || exit /b 1
link /nologo /dll /noentry /export:blend /out:probe.dll probe.obj || exit /b 1
cl /nologo /O2 harness.cpp probe.obj /Fe:probe-test.exe || exit /b 1
probe-test.exe
