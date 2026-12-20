$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
$env:ANTT_NO_PROJECT_YAML = 1
$pin = '5fa89525730790f750a35d12d31ed1d976df5bcf'
if (!(Test-Path community)) {
    git -c core.autocrlf=false clone --sparse --filter=blob:none --no-checkout https://github.com/openrattles/rattle.git community
    if ($LASTEXITCODE) { throw 'clone failed' }
    git -C community sparse-checkout set antt/crates antt/kernels antt/tools antt/lib antt/third_party
    if ($LASTEXITCODE) { throw 'sparse checkout failed' }
    git -C community checkout --detach $pin
    if ($LASTEXITCODE) { throw 'checkout failed' }
}
if ((git -C community rev-parse HEAD) -ne $pin) { throw 'Unexpected community revision' }
if (git -C community status --porcelain --untracked-files=no) { throw 'Unexpected tracked edits' }
& .\community.cmd build -p antt
if ($LASTEXITCODE) { throw 'AnTT build failed, inspect community.log' }
Push-Location community\antt
try {
    $env:ANTT_CACHE_DIR = Join-Path $PSScriptRoot 'cache\antt'
    & .\target\debug\antt.exe check lib
    if ($LASTEXITCODE) { throw 'Library check failed' }
} finally { Pop-Location }

$bad = & .\community\antt\target\debug\antt.exe check negative 2>&1 | Out-String
if ($LASTEXITCODE -ne 1 -or $bad -notmatch 'TypeMismatch') { throw $bad }
Write-Output 'PASS negative type check'
exit 0
