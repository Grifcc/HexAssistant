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
    $sha256 = (Get-FileHash -Algorithm SHA256 -LiteralPath $release).Hash.ToLower()
    $size = (Get-Item -LiteralPath $release).Length
    $name = Split-Path -Path $release -Leaf
    $metadata = [ordered]@{
        version = $version
        tag = "v$version"
        name = $name
        url = "https://github.com/Grifcc/HexAssistant/releases/download/v$version/$name"
        size = $size
        sha256 = $sha256
        notes = "HexAssistant v$version"
    } | ConvertTo-Json
    $utf8 = [System.Text.UTF8Encoding]::new($false)
    [System.IO.File]::WriteAllText((Join-Path $projectDir 'dist/SHA256SUMS.txt'), "$sha256  $name`n", $utf8)
    [System.IO.File]::WriteAllText((Join-Path $projectDir 'dist/latest.json'), "$metadata`n", $utf8)
    Write-Host "Standalone build at $release"
    return
}
$stage = Join-Path $projectDir 'build/portable/HaidouAssistant'
Copy-Item -LiteralPath README.md -Destination $stage
Copy-Item -LiteralPath LICENSE,NOTICE.md -Destination $stage
Copy-Item -LiteralPath licenses -Destination $stage -Recurse
New-Item -ItemType Directory -Force -Path "$stage/docs", "$stage/research" | Out-Null
Get-ChildItem -Path docs -Filter *.md -File | Copy-Item -Destination "$stage/docs/"
Copy-Item -LiteralPath docs/images -Destination "$stage/docs/" -Recurse
Copy-Item -LiteralPath research/SOURCE_SNAPSHOT.json -Destination "$stage/research/"
if ($StageOnly) {
    Write-Host "Staged at $stage"
    return
}
& "$PSScriptRoot/install-portable.ps1"
