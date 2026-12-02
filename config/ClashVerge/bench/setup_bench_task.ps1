param(
    [switch]$Uninstall,
    [switch]$RunNow,
    [string]$PythonExe = ""
)

# ================= Configuration =================
$TaskName      = "ClashStaticChainBench"
$ScheduleTimes = @("11:00", "16:00", "20:30", "22:45")
$OutputDirName = "results"
$LogFileName   = "bench.log"
$TimeoutHours  = 1
# =================================================

$ErrorActionPreference = "Stop"

function Resolve-RealPython {
    param([string]$PreferredPath)

    $prevPref = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try {
        $candidates = New-Object System.Collections.Generic.List[string]
        if (-not [string]::IsNullOrWhiteSpace($PreferredPath)) {
            $candidates.Add($PreferredPath)
        } else {
            foreach ($cmd in @(Get-Command python -All -ErrorAction SilentlyContinue)) {
                if ($cmd.Source) { $candidates.Add($cmd.Source) }
            }

            $pyLauncher = Get-Command py -ErrorAction SilentlyContinue
            if ($pyLauncher) {
                $out = & $pyLauncher.Source -3 -c "import sys; print(sys.executable)" 2>$null
                if ($LASTEXITCODE -eq 0 -and $out) {
                    $resolved = ($out | Select-Object -First 1).Trim()
                    if ($resolved -and (Test-Path -LiteralPath $resolved)) { return $resolved }
                }
            }

            foreach ($pattern in @(
                "$env:LOCALAPPDATA\Programs\Python\Python*\python.exe",
                "C:\Python*\python.exe",
                "$env:USERPROFILE\miniconda3\python.exe",
                "$env:USERPROFILE\anaconda3\python.exe"
            )) {
                foreach ($item in @(Get-Item $pattern -ErrorAction SilentlyContinue | Sort-Object FullName -Descending)) {
                    $candidates.Add($item.FullName)
                }
            }
        }

        foreach ($cand in ($candidates | Select-Object -Unique)) {
            if (-not (Test-Path -LiteralPath $cand)) { continue }
            $out = & $cand -c "import sys; print(sys.executable)" 2>$null
            if ($LASTEXITCODE -eq 0 -and $out) {
                $resolved = ($out | Select-Object -First 1).Trim()
                if ($resolved -and (Test-Path -LiteralPath $resolved)) { return $resolved }
            }
        }
    } finally {
        $ErrorActionPreference = $prevPref
    }
    return $null
}

if ($Uninstall) {
    if (Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue) {
        Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
        Write-Host "Task removed: $TaskName"
    } else {
        Write-Host "Task not found: $TaskName"
    }
    exit 0
}

$ScriptDir  = $PSScriptRoot
$ScriptPath = Join-Path $ScriptDir "bench_static_chain.py"
if (-not (Test-Path -LiteralPath $ScriptPath)) {
    throw "Script not found: $ScriptPath"
}

$ResolvedPython = Resolve-RealPython -PreferredPath $PythonExe
if (-not $ResolvedPython) {
    throw "No usable Python executable found (Windows Store stub skipped). Re-run with: -PythonExe 'C:\path\to\python.exe'"
}

$OutDir  = Join-Path $ScriptDir $OutputDirName
$LogPath = Join-Path $OutDir $LogFileName
New-Item -ItemType Directory -Force -Path $OutDir | Out-Null

$EscOutDir = $OutDir.Replace("'", "''")
$EscPython = $ResolvedPython.Replace("'", "''")
$EscScript = $ScriptPath.Replace("'", "''")
$EscLog    = $LogPath.Replace("'", "''")

$RunnerScript = @"
`$env:PYTHONUTF8 = '1'
try { [Console]::OutputEncoding = [Text.Encoding]::UTF8 } catch {}
New-Item -ItemType Directory -Force -Path '$EscOutDir' | Out-Null
"``n===== `$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') =====" | Out-File -FilePath '$EscLog' -Append -Encoding utf8
& '$EscPython' '$EscScript' --all 2>&1 | Out-File -FilePath '$EscLog' -Append -Encoding utf8
"@

$EncodedCmd = [Convert]::ToBase64String([Text.Encoding]::Unicode.GetBytes($RunnerScript))
$Action = New-ScheduledTaskAction `
    -Execute "powershell.exe" `
    -Argument "-NoProfile -WindowStyle Hidden -EncodedCommand $EncodedCmd"

$Triggers = @($ScheduleTimes | ForEach-Object {
    New-ScheduledTaskTrigger -Daily -At $_
})

$Settings = New-ScheduledTaskSettingsSet `
    -StartWhenAvailable `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -MultipleInstances IgnoreNew `
    -ExecutionTimeLimit (New-TimeSpan -Hours $TimeoutHours)

Register-ScheduledTask `
    -TaskName $TaskName `
    -Action $Action `
    -Trigger $Triggers `
    -Settings $Settings `
    -Description "Scheduled benchmark for Clash static IP chain proxies" `
    -Force | Out-Null

Write-Host "Task registered: $TaskName"
Write-Host "Schedule : $($ScheduleTimes -join ', ')"
Write-Host "Python   : $ResolvedPython"
Write-Host "Script   : $ScriptPath"
Write-Host "Log      : $LogPath"

if ($RunNow) {
    Start-ScheduledTask -TaskName $TaskName
    Write-Host "Task triggered immediately."
}