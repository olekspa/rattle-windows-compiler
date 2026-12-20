@echo off
call "C:\Program Files\Microsoft Visual Studio\2022\Community\VC\Auxiliary\Build\vcvars64.bat" >nul
set PATH=%~dp0tool\bin;%PATH%
set CARGO_HOME=%~dp0cache
cd /d "%~dp0src\antt"
cargo %* --locked -j4 > ..\..\cargo.log 2>&1
exit /b %errorlevel%

