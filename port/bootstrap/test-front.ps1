param([string]$File, [string]$Antt = 'target\release\antt.exe', [string]$Name = 'status')
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot
$project = "$root\out\bootstrap"
$env:ANTT_NO_PROJECT_YAML = '1'
$env:ANTT_CACHE_DIR = "$root\out\dev-cache"
$bytes = [IO.File]::ReadAllBytes((Resolve-Path $File))
$crates = '[ record { name = text "core"; dependencies = []; files = [ ([], []) ] }, record { name = text "app"; dependencies = []; files = [ ([], [ ' + ($bytes -join ', ') + ' ]) ] } ]'
$src = [IO.File]::ReadAllText("$PSScriptRoot\Input.antt.in").Replace('@CRATES@',$crates)
[IO.File]::WriteAllText("$project\src\Input.antt", $src + "`n")
$lib = "$project\src\Lib.antt"
if (![IO.File]::ReadAllText($lib).Contains('pub mod Input')) { [IO.File]::AppendAllText($lib, "pub mod Input`n") }
if ($Name -eq 'status') { $Name='result' }
& "$root\out\$Antt" nf --whole --step-limit 400000000000 --memory-limit 256GiB "$project\src\Input.antt" $Name
exit $LASTEXITCODE
