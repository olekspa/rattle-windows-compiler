param([switch]$Backend)
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot
$repo = Join-Path $root 'upstream\rattle'
$work = Join-Path $root 'out\bootstrap'
[IO.Directory]::CreateDirectory("$work\src") | Out-Null
$project = Get-Content "$repo\reference\antt-project.json" -Raw | ConvertFrom-Json
$project.name = 'RattleWin'
foreach ($field in $project.mounts.PSObject.Properties) {
    $field.Value = [IO.Path]::GetFullPath("$repo\reference\$($field.Value)").Replace('\','/')
}
$project.mounts | Add-Member NoteProperty RattleReference "$repo\reference".Replace('\','/')
$modules = @('Front', 'Check')
if ($Backend) {
    $project.mounts | Add-Member NoteProperty RattleMini "$repo\bootstrap\backend".Replace('\','/')
    $project.mounts | Add-Member NoteProperty Rattle.object "$repo\build\mounts\object".Replace('\','/')
    $modules += 'Emit'
}
[IO.File]::WriteAllText("$work\antt-project.json", ($project | ConvertTo-Json -Depth 5 -Compress))
foreach ($module in $modules) { Copy-Item "$PSScriptRoot\$module.antt" "$work\src\" }
[IO.File]::WriteAllText("$work\src\Lib.antt", (($modules | ForEach-Object {"pub mod $_"}) -join "`n") + "`n")
