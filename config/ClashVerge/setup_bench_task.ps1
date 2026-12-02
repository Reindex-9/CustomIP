param(
    [switch]$Uninstall,
    [switch]$RunNow
)

# ================= Configuration =================
$TaskName      = "ClashStaticChainBench"
$ScheduleTimes = @("11:00", "16:00", "20:30", "22:45")
$PythonExe     = ""   # Leave empty to auto-detect from PATH, or set full path e.g. "C:\Python312\python.exe"
$OutputDirName = "bench_results"
$LogFileName   = "bench.log"
$TimeoutHours  = 1
# =================================================

$ErrorActionPreference = "Stop"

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

if ([string]::IsNullOrWhiteSpace($PythonExe)) {
    $PythonExe = (Get-Command python -ErrorAction Stop).Source
} elseif (-not (Test-Path -LiteralPath $PythonExe)) {
    throw "Python executable not found: $PythonExe"
}

$OutDir  = Join-Path $ScriptDir $OutputDirName
$LogPath = Join-Path $OutDir $LogFileName
New-Item -ItemType Directory -Force -Path $OutDir | Out-Null

$EscOutDir = $OutDir.Replace("'", "''")
$EscPython = $PythonExe.Replace("'", "''")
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
Write-Host "Python   : $PythonExe"
Write-Host "Script   : $ScriptPath"
Write-Host "Log      : $LogPath"

if ($RunNow) {
    Start-ScheduledTask -TaskName $TaskName
    Write-Host "Task triggered immediately."
}
