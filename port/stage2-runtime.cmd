@echo off
setlocal
cd /d "%~dp0"
call "C:\Program Files\Microsoft Visual Studio\2022\Community\VC\Auxiliary\Build\vcvars64.bat" >nul || exit /b 1
ml64 /nologo /c /Foout\stage2_abi.obj windows\runtime\stage2.asm || exit /b 1
cl /nologo /c /Zl /GS- /O2 /EHs-c- windows\runtime\stage2.cpp /Foout\stage2.obj || exit /b 1
