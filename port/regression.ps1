$ErrorActionPreference='Stop'
Push-Location $PSScriptRoot
try {
    & .\stage0.cmd
    if ($LASTEXITCODE) { throw 'Windows compiler build failed' }
    $cc=(Resolve-Path out\rattle-stage0.exe).Path
    $folder=New-Item -ItemType Directory -Path ("out\native checks Ω "+[guid]::NewGuid())
    function Confirm-Program([string]$file,[int]$expected) {
        $exe=Join-Path $folder.FullName "$expected.exe"
        & $cc check $file
        if ($LASTEXITCODE) { throw "check failed for $file" }
        & $cc build $file -o $exe
        if ($LASTEXITCODE) { throw "build failed for $file" }
        $b=[IO.File]::ReadAllBytes($exe)
        $p=[BitConverter]::ToInt32($b,60)
        if ([BitConverter]::ToUInt16($b,0) -ne 0x5a4d -or [BitConverter]::ToUInt32($b,$p) -ne 0x4550 -or [BitConverter]::ToUInt16($b,$p+4) -ne 0x8664) {throw 'Expected AMD64 PE'}
        & $exe
        if ($LASTEXITCODE -ne $expected) {throw "expected $expected, got $LASTEXITCODE"}
        Write-Output "PASS $file -> $expected"
    }
    Confirm-Program tests\calls.rt 42
    Confirm-Program tests\multi\test.crates 73
    Confirm-Program tests\pages\test.crates 91
    Confirm-Program tests\inputs\test.crates 92
    Confirm-Program tests\syscalls\test.crates 94
    Confirm-Program tests\thread\test.crates 95
    & python -B -X utf8 tests\packed.py
    if ($LASTEXITCODE) { throw 'Packed COFF regression' }
    Confirm-Program tests\file-read\test.crates 77
    $stdout=& (Join-Path $folder.FullName '94.exe')
    if ($LASTEXITCODE -ne 94 -or $stdout -cne 'R') {throw 'Incorrect syscall stdout or exit status'}
    & python -B -X utf8 tests\static.py
    if ($LASTEXITCODE) { throw 'Windows writable static regression' }
    & .\test-spawn.cmd
    if ($LASTEXITCODE) { throw 'Windows thread TLS regression' }
    & .\test-pages.cmd
    if ($LASTEXITCODE) { throw 'Windows runtime ABI regression' }
    & .\test-inputs.cmd
    if ($LASTEXITCODE) { throw 'Windows input fixture build failed' }
    & .\out\inputs_test.exe 'two words' '' 'Ω'
    if ($LASTEXITCODE) { throw 'Windows input bounds regression' }
    $generated=Join-Path $folder.FullName 'fresh input.rt'
    $value=Get-Random -Minimum 75 -Maximum 240
    [IO.File]::WriteAllText($generated,"fn main() -> u8 { if false { 0 } else { $value } }")
    Confirm-Program $generated $value
    $bad=Join-Path $folder.FullName 'bad.exe'
    $result=& $cc build tests\invalid.rt -o $bad 2>&1 | Out-String
    if ($LASTEXITCODE -ne 1 -or (Test-Path $bad) -or $result -notmatch 'mismatched types'){throw "Expected rejection, got $result"}
    Write-Output 'PASS invalid source rejected with no executable'
} finally {Pop-Location}
exit 0

