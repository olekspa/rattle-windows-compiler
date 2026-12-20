@echo off
setlocal
cd /d "%~dp0"
if not exist out\tmp mkdir out\tmp
set "TEMP=%CD%\out\tmp"
set "TMP=%TEMP%"
set "CARGO_HOME=%CD%\out\cargo"
set "CARGO_TARGET_DIR=%CD%\out\target"
set "ANTT_CACHE_DIR=%CD%\out\antt-cache"
set "ANTT_NO_PROJECT_YAML=1"
call "C:\Program Files\Microsoft Visual Studio\2022\Community\VC\Auxiliary\Build\vcvars64.bat" >nul
if errorlevel 1 exit /b 1
set "PATH=%CD%\..\tool\bin;%PATH%"
cd upstream\antt
if errorlevel 1 exit /b 1
cargo %* --frozen -j4
exit /b %errorlevel%
