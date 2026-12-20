@echo off
setlocal
cd /d "%~dp0"
if not exist out\stat-test mkdir out\stat-test || exit /b 1
call "C:\Program Files\Microsoft Visual Studio\2022\Community\VC\Auxiliary\Build\vcvars64.bat" >nul || exit /b 1

cl /nologo /std:c++20 /O2 /GS- /Zl /c windows\runtime\fileio.cpp /Foout\stat-test\fileio.obj || exit /b 1
cl /nologo /std:c++20 /O2 /GS- /Zl /c windows\runtime\stat_win.cpp /Foout\stat-test\stat_win.obj || exit /b 1
cl /nologo /std:c++20 /O2 /GS- /Zl /c tests\stat_win.cpp /Foout\stat-test\stat_test.obj || exit /b 1
ml64 /nologo /c /Foout\stat-test\memory.obj windows\runtime\memory.asm || exit /b 1

dumpbin /nologo /symbols out\stat-test\stat_win.obj >out\stat-test\symbols.txt || exit /b 1
findstr /i /c:"__chkstk" /c:"__C_specific_handler" /c:"__security_check_cookie" out\stat-test\symbols.txt >nul && exit /b 1
dumpbin /nologo /symbols out\stat-test\fileio.obj >out\stat-test\fileio-symbols.txt || exit /b 1
findstr /i /c:"__chkstk" /c:"__C_specific_handler" /c:"__security_check_cookie" out\stat-test\fileio-symbols.txt >nul && exit /b 1
dumpbin /nologo /symbols out\stat-test\stat_test.obj >out\stat-test\test-symbols.txt || exit /b 1
findstr /i /c:"__chkstk" /c:"__C_specific_handler" /c:"__security_check_cookie" out\stat-test\test-symbols.txt >nul && exit /b 1
link /nologo /NODEFAULTLIB /SUBSYSTEM:CONSOLE /ENTRY:stat_test_entry /OUT:out\stat-test\stat_test.exe out\stat-test\stat_test.obj out\stat-test\stat_win.obj out\stat-test\fileio.obj out\stat-test\memory.obj kernel32.lib || exit /b 1
dumpbin /nologo /imports out\stat-test\stat_test.exe >out\stat-test\imports.txt || exit /b 1
findstr /i /c:"VCRUNTIME" /c:"UCRTBASE" /c:"MSVCP" /c:"MSVCRT" out\stat-test\imports.txt >nul && exit /b 1
findstr /i /c:"KERNEL32.dll" out\stat-test\imports.txt >nul || exit /b 1
out\stat-test\stat_test.exe
exit /b %errorlevel%
