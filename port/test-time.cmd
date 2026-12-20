@echo off
setlocal
cd /d "%~dp0"
call "C:\Program Files\Microsoft Visual Studio\2022\Community\VC\Auxiliary\Build\vcvars64.bat" >nul || exit /b 1
if not exist out\time-test mkdir out\time-test || exit /b 1
cl /nologo /std:c++20 /O2 /EHsc /c windows\runtime\time_win.cpp /Foout\time-test\time_win.obj || exit /b 1
cl /nologo /std:c++20 /O2 /EHsc tests\time_win.cpp out\time-test\time_win.obj bcrypt.lib /Foout\time-test\test.obj /Fe:out\time-test\test.exe || exit /b 1
out\time-test\test.exe
