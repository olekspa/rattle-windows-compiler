@echo off
setlocal
cd /d "%~dp0"
if not exist out\fileio-test mkdir out\fileio-test
call "C:\Program Files\Microsoft Visual Studio\2022\Community\VC\Auxiliary\Build\vcvars64.bat" >nul || exit /b 1
cl /nologo /std:c++20 /O2 /GS- /Zl /c windows\runtime\fileio.cpp /Foout\fileio-test\runtime.obj || exit /b 1
cl /nologo /std:c++20 /EHsc /O2 tests\fileio.cpp out\fileio-test\runtime.obj /link kernel32.lib /out:out\fileio-test.exe || exit /b 1
out\fileio-test.exe
exit /b %errorlevel%
