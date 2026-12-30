@echo off
setlocal EnableExtensions DisableDelayedExpansion
rem SPDX-License-Identifier: Apache-2.0
rem Build one Rattle source file using the libraries next to this launcher.
set "kit=%~dp0"
set "mode=--baseline"
if not "%~4"=="" goto usage
if not "%~3"=="" (
    if /i not "%~3"=="--optimized" goto usage
    set "mode=-O3 --whole-program"
)
if "%~1"=="" (
    if not "%~2"=="" goto usage
    set "source=%kit%examples\hello\main.rt"
    set "output=%CD%\hello.exe"
) else (
    if /i not "%~x1"==".rt" goto usage
    if /i not "%~x2"==".exe" goto usage
    set "source=%~f1"
    set "output=%~f2"
)
if not "%kit:,=%"=="%kit%" goto comma
if not "%source:,=%"=="%source%" goto comma
if not "%output:,=%"=="%output%" goto comma
if not exist "%kit%rattle.exe" goto incomplete
if not exist "%kit%rattle_host.dll" goto incomplete
for %%C in (core os access heap global alloc std) do (
    for %%E in (rti rtc rto rtb) do if not exist "%kit%lib\%%C.%%E" goto incomplete
)
if not exist "%source%" (
    echo Source file not found "%source%" 1>&2
    exit /b 2
)
if exist "%output%" (
    echo Output already exists "%output%". Choose a new filename. 1>&2
    exit /b 2
)
set "libs=core,os,access,heap,global,alloc,std"
"%kit%rattle.exe" build --unproved %mode% --target x86_64-windows ^
    --library-crates %libs% --crate-name app --output "%output%" ^
    "core=%kit%lib\core.rti" "os=%kit%lib\os.rti" "access=%kit%lib\access.rti" ^
    "heap=%kit%lib\heap.rti" "global=%kit%lib\global.rti" "alloc=%kit%lib\alloc.rti" ^
    "std=%kit%lib\std.rti" "app=%source%,%libs%"
if errorlevel 1 exit /b %errorlevel%
if not exist "%output%" exit /b 1
echo Built "%output%"
exit /b 0

:usage
echo Usage: build.cmd [source.rt output.exe [--optimized]] 1>&2
exit /b 2
:incomplete
echo Missing compiler files. Extract the entire Windows x64 release ZIP and keep its folders together. 1>&2
exit /b 2
:comma
echo Choose paths without commas for the kit, source and output. 1>&2
exit /b 2
