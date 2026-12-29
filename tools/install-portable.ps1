$ErrorActionPreference = 'Stop'
$projectDir = Split-Path $PSScriptRoot -Parent
$stage = Join-Path $projectDir 'build/portable/HaidouAssistant'
$target = Join-Path $projectDir 'dist/HaidouAssistant'
$files = @('_internal', 'docs', 'research', 'licenses', 'README.md', 'LICENSE', 'NOTICE.md', 'HaidouAssistant.exe')
foreach ($file in $files) {
    if (-not (Test-Path -LiteralPath (Join-Path $stage $file))) { throw "Missing build output: $file" }
}
$exe = Join-Path $target 'HaidouAssistant.exe'
if (Get-Process -Name HaidouAssistant -ErrorAction SilentlyContinue | Where-Object { $_.Path -eq $exe }) {
    throw 'Close HaidouAssistant and run tools/install-portable.ps1 again.'
}
New-Item -ItemType Directory -Force -Path $target | Out-Null
foreach ($file in $files) {
    Copy-Item -LiteralPath (Join-Path $stage $file) -Destination $target -Recurse -Force
}
Write-Host "Installed $exe"
