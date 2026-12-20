@echo off
setlocal
cd /d "%~dp0"
call "C:\Program Files\Microsoft Visual Studio\2022\Community\VC\Auxiliary\Build\vcvars64.bat" >nul || exit /b 1
if not exist out\paths-test mkdir out\paths-test
cl /nologo /c /O2 /GS- /Zl /EHs-c- windows\runtime\paths.cpp /Foout\paths-test\paths.obj || exit /b 1
cl /nologo /O2 /EHsc tests\paths.cpp out\paths-test\paths.obj /Fe:out\paths-test\paths_test.exe || exit /b 1
out\paths-test\paths_test.exe
if errorlevel 1 exit /b 1
dumpbin /nologo /symbols out\paths-test\paths.obj | findstr /c:"UNDEF" /c:"External" >out\paths-test\symbols.txt
findstr /c:"__imp_" out\paths-test\symbols.txt >nul && exit /b 1
findstr /c:"MultiByteToWideChar" out\paths-test\symbols.txt >nul || exit /b 1
findstr /c:"MoveFileExW" out\paths-test\symbols.txt >nul || exit /b 1
