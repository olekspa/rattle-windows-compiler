@echo off
setlocal
cd /d "%~dp0"
call "C:\Program Files\Microsoft Visual Studio\2022\Community\VC\Auxiliary\Build\vcvars64.bat" >nul || exit /b 1
ml64 /nologo /c /Foout\wait.obj windows\runtime\wait.asm || exit /b 1
ml64 /nologo /c /Foout\pages.obj windows\runtime\pages.asm || exit /b 1
ml64 /nologo /c /Foout\pages_bridge.obj tests\pages_bridge.asm || exit /b 1
cl /nologo /O2 /EHsc tests\pages.cpp out\pages_bridge.obj out\pages.obj out\wait.obj synchronization.lib /Foout\pages_test.obj /Fe:out\pages_test.exe || exit /b 1
out\pages_test.exe
