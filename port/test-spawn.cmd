@echo off
setlocal
cd /d "%~dp0"
if not exist out\spawn-test mkdir out\spawn-test || exit /b 1
call "C:\Program Files\Microsoft Visual Studio\2022\Community\VC\Auxiliary\Build\vcvars64.bat" >nul || exit /b 1

ml64 /nologo /c /Foout\spawn-test\spawn.obj windows\runtime\spawn.asm || exit /b 1
cl /nologo /c /O2 /std:c++20 /EHs-c- /GR- /GS- /Zl windows\runtime\spawn.cpp /Foout\spawn-test\spawn_runtime.obj || exit /b 1
ml64 /nologo /D RATTLE_SPAWN_TEST_TLS /c /Foout\spawn-test\spawn_bridge_tls.obj tests\spawn_bridge.asm || exit /b 1
ml64 /nologo /c /Foout\spawn-test\spawn_bridge_no_tls.obj tests\spawn_bridge.asm || exit /b 1

cl /nologo /std:c++20 /O2 /EHsc tests\spawn.cpp out\spawn-test\spawn_bridge_tls.obj out\spawn-test\spawn.obj out\spawn-test\spawn_runtime.obj kernel32.lib /Fe:out\spawn-test\spawn_tls.exe /link /stack:8388608,8388608 /alternatename:rt_tlslo=rt_none /alternatename:rt_tlshi=rt_none || exit /b 1
cl /nologo /std:c++20 /O2 /EHsc tests\spawn.cpp out\spawn-test\spawn_bridge_no_tls.obj out\spawn-test\spawn.obj out\spawn-test\spawn_runtime.obj kernel32.lib /Fe:out\spawn-test\spawn_no_tls.exe /link /stack:8388608,8388608 /alternatename:rt_tlslo=rt_none /alternatename:rt_tlshi=rt_none || exit /b 1

out\spawn-test\spawn_tls.exe tls || exit /b 1
out\spawn-test\spawn_no_tls.exe no-tls || exit /b 1
