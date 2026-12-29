param([switch]$StageOnly, [switch]$OneFile)
$ErrorActionPreference = 'Stop'
$projectDir = Split-Path $PSScriptRoot -Parent
Set-Location -LiteralPath $projectDir
$env:PYTHONUTF8 = '1'
$env:PYTHONPATH = 'app'
# Prevent unrelated Anaconda/Qt DLLs on the developer PATH entering the bundle.
$env:PATH = "$projectDir\.venv\Scripts;$env:SystemRoot\System32;$env:SystemRoot"
$python = Join-Path $projectDir '.venv/Scripts/python.exe'
$version = & $python tools/prepare_windows.py
if ($LASTEXITCODE -ne 0 -or $version -notmatch '^\d+\.\d+\.\d+$') { throw 'Failed to prepare Windows resources.' }
# Only replace staging output. The installed directory may contain personal data.
$layout = if ($OneFile) { 'standalone' } else { 'portable' }
& $python -m PyInstaller --noconfirm --clean --distpath "build/$layout" tools/haidou.spec -- $layout
if ($LASTEXITCODE -ne 0) { throw 'PyInstaller failed.' }
if ($OneFile) {
    $exe = Join-Path $projectDir 'build/standalone/HaidouAssistantStandalone.exe'
    if ($StageOnly) { Write-Host "Staged at $exe"; return }
    New-Item -ItemType Directory -Force -Path 'dist' | Out-Null
    $release = Join-Path $projectDir "dist/HaidouAssistant-$version.exe"
    Copy-Item -LiteralPath $exe -Destination $release -Force
    Write-Host "Standalone build at $release"
    return
}
$stage = Join-Path $projectDir 'build/portable/HaidouAssistant'
Copy-Item -LiteralPath README.md -Destination $stage
Copy-Item -LiteralPath LICENSE,NOTICE.md -Destination $stage
Copy-Item -LiteralPath licenses -Destination $stage -Recurse
New-Item -ItemType Directory -Force -Path "$stage/docs", "$stage/research" | Out-Null
Copy-Item -LiteralPath docs/0.1.2连接修复.md,docs/0.2.0试用说明.md,docs/0.2.7性能测试.md,docs/导入格式.md -Destination "$stage/docs/"
Copy-Item -LiteralPath docs/images -Destination "$stage/docs/" -Recurse
Copy-Item -LiteralPath research/SOURCE_SNAPSHOT.json -Destination "$stage/research/"
if ($StageOnly) {
    Write-Host "Staged at $stage"
    return
}
& "$PSScriptRoot/install-portable.ps1"
