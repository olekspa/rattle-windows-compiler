@echo off
setlocal
cd /d "%~dp0"
call "C:\Program Files\Microsoft Visual Studio\2022\Community\VC\Auxiliary\Build\vcvars64.bat" >nul || exit /b 1
cl /nologo /O2 /EHsc tests\inputs.cpp shell32.lib /Foout\inputs_test.obj /Fe:out\inputs_test.exe || exit /b 1
