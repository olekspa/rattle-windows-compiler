@echo off
setlocal
cd /d "%~dp0"
if not exist out\dirents-test mkdir out\dirents-test
call "C:\Program Files\Microsoft Visual Studio\2022\Community\VC\Auxiliary\Build\vcvars64.bat" >nul || exit /b 1
cl /nologo /std:c++20 /O2 /GS- /Zl /c windows\runtime\fileio.cpp /Foout\dirents-test\fileio.obj || exit /b 1
cl /nologo /std:c++20 /O2 /GS- /Zl /c windows\runtime\dirents.cpp /Foout\dirents-test\dirents.obj || exit /b 1
dumpbin /nologo /symbols out\dirents-test\dirents.obj >out\dirents-test\dirents-symbols.txt || exit /b 1
findstr /i /c:"memset" /c:"memcpy" /c:"__security_" /c:"__CxxFrameHandler" /c:"_CxxThrowException" out\dirents-test\dirents-symbols.txt >nul && exit /b 1
cl /nologo /std:c++20 /EHsc /O2 tests\dirents.cpp out\dirents-test\fileio.obj out\dirents-test\dirents.obj /link kernel32.lib /out:out\dirents-test\dirents_test.exe || exit /b 1
out\dirents-test\dirents_test.exe
exit /b %errorlevel%
