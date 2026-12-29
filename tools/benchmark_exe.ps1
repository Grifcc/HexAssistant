# Compare one-file releases in fresh Windows profiles, in alternating order.
# The first preference write is triggered by --self-test 250ms after window.show().
param(
    [Parameter(Mandatory)][string[]]$Exe,
    [ValidateRange(1,20)][int]$Runs = 3
)
$ErrorActionPreference = 'Stop'
$project = Split-Path $PSScriptRoot -Parent
$folder = Join-Path $project ('test-artifacts/bench-' + (Get-Date -Format 'yyyyMMdd-HHmmssfff'))
$null = New-Item -ItemType Directory -Path $folder -Force
$variants = foreach ($path in $Exe) {
    $file = Get-Item -LiteralPath $path
    $tag = 'hd' + [guid]::NewGuid().ToString('N').Substring(0,10)
    $bin = Join-Path $folder ($tag + '.exe')
    Copy-Item -LiteralPath $file.FullName -Destination $bin
    [pscustomobject]@{ File=$file.Name; Bin=$bin; Tag=$tag; MiB=[math]::Round($file.Length/1MB,2) }
}

function Measure-HaidouLaunch($variant, $trial) {
    $dir = Join-Path $folder ($variant.Tag + '-' + $trial)
    $null = New-Item -ItemType Directory -Path $dir
    $info = [Diagnostics.ProcessStartInfo]::new()
    $info.FileName = $variant.Bin
    $info.Arguments = '--self-test result.json'
    $info.WorkingDirectory = $dir
    $info.WindowStyle = [Diagnostics.ProcessWindowStyle]::Hidden
    $info.CreateNoWindow = $true
    $info.UseShellExecute = $false
    $variables = $info.EnvironmentVariables
    foreach ($key in @('PYTHONPATH','PYTHONHOME','VIRTUAL_ENV','HAIDOU_HOME','ARAMHEX_HOME',
                        'QT_PLUGIN_PATH','QT_QPA_PLATFORM_PLUGIN_PATH')) { $variables.Remove($key) }
    $variables['PATH'] = "$env:SystemRoot\System32;$env:SystemRoot"
    $variables['QT_QPA_PLATFORM'] = 'offscreen'
    foreach ($key in @('TEMP','TMP','LOCALAPPDATA','APPDATA','USERPROFILE')) {
        $variables[$key] = Join-Path $dir $key
        $null = New-Item -ItemType Directory -Path $variables[$key]
    }
    $marker = Join-Path $variables['LOCALAPPDATA'] 'HaidouAssistant/userdata/preferences.json'
    $report = Join-Path $dir 'result.json'
    $child = $null
    $ready = 0
    $peak = 0
    $watch = [Diagnostics.Stopwatch]::StartNew()
    $process = [Diagnostics.Process]::Start($info)
    try {
        while (!$process.WaitForExit(15)) {
            if ($watch.Elapsed.TotalSeconds -gt 90) { throw "Timeout $dir" }
            if (!$child) {
                foreach ($p in [Diagnostics.Process]::GetProcessesByName($variant.Tag)) {
                    if ($p.Id -ne $process.Id) { $child = $p } else { $p.Dispose() }
                }
            }
            if ($child -and !$child.HasExited) {
                try {
                    $child.Refresh()
                    $peak = [math]::Max([long]$peak, $child.PeakWorkingSet64)
                    if (!$ready -and [IO.File]::Exists($marker)) {
                        $ready = $watch.ElapsedMilliseconds
                        $ws = $child.WorkingSet64
                        $private = $child.PrivateMemorySize64
                    }
                } catch [InvalidOperationException] { if (!$child.HasExited) { throw } }
            }
        }
        $watch.Stop()
        $data = Get-Content -Encoding UTF8 -LiteralPath $report -Raw | ConvertFrom-Json
        if ($process.ExitCode -or !$data.ok -or !$ready -or !$data.ocr_smoke -or !$data.synergy_pairs) {
            throw "Self test failed, see $dir"
        }
        [pscustomobject]@{
            File = $variant.File; MiB = $variant.MiB; Trial = $trial; MarkerMs = $ready
            WorkingMiB = [math]::Round($ws/1MB,1); PrivateMiB = [math]::Round($private/1MB,1)
            PeakWorkingMiB = [math]::Round($peak/1MB,1); FullMs = $watch.ElapsedMilliseconds
        }
    } finally {
        if ($child) { $child.Dispose() }
        $process.Dispose()
    }
}

Write-Host $folder
$results = @()
for ($n=1; $n -le $Runs; $n++) {
    $order = @($variants)
    if ($n%2 -eq 0) { [array]::Reverse($order) }
    foreach ($variant in $order) {
        $row = Measure-HaidouLaunch $variant $n
        $row | ConvertTo-Json -Compress | Write-Host
        $results += $row
        $results | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $folder 'runs.json') -Encoding UTF8
    }
}
foreach ($variant in $variants) {
    Remove-Item -LiteralPath $variant.Bin
}
