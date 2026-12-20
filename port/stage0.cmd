@echo off
setlocal
cd /d "%~dp0"
pwsh -NoProfile -File bootstrap\prepare.ps1 -Backend || exit /b 1
call "C:\Program Files\Microsoft Visual Studio\2022\Community\VC\Auxiliary\Build\vcvars64.bat" >nul || exit /b 1
echo %VCToolsInstallDir%bin\Hostx64\x64\link.exe>out\linker.txt
echo %WindowsSdkDir%Lib\%WindowsSDKVersion%um\x64\kernel32.lib>out\kernel.txt
python -B -X utf8 bootstrap\bridges.py || exit /b 1
ml64 /nologo /c /Foout\spawn_abi.obj windows\runtime\spawn.asm || exit /b 1
ml64 /nologo /c /Foout\memory.obj windows\runtime\memory.asm || exit /b 1
ml64 /nologo /c /Foout\syscalls.obj out\syscalls.asm || exit /b 1
for %%f in (fileio paths time_win stat_win dirents spawn) do (
  cl /nologo /c /Zl /GS- /O2 /EHs-c- windows\runtime\%%f.cpp /Foout\%%f.obj || exit /b 1
)
ml64 /nologo /c /Foout\wait.obj windows\runtime\wait.asm || exit /b 1
ml64 /nologo /c /Foout\pages.obj windows\runtime\pages.asm || exit /b 1
ml64 /nologo /c /Foout\start.obj windows\runtime\start.asm || exit /b 1
cl /nologo /c /GS- /O2 windows\runtime\inputs.cpp /Foout\inputs.obj || exit /b 1
cl /nologo /std:c++20 /EHsc /O2 windows\writer.cpp /Foout\writer.obj /Fe:out\coff.exe || exit /b 1
..\tool\bin\rustc --edition 2024 -O windows\driver.rs -o out\rattle-stage0.exe

