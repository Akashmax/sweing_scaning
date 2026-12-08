# Registers a Windows scheduled task that runs scheduled_scan.bat.
# Default: every trading weekday (Mon-Fri) at 19:00. Examples:
#   powershell -ExecutionPolicy Bypass -File schedule_task.ps1
#   powershell -ExecutionPolicy Bypass -File schedule_task.ps1 -Time 18:30
#   powershell -ExecutionPolicy Bypass -File schedule_task.ps1 -Days Friday        # weekly only
param(
    [string[]]$Days = @("Monday", "Tuesday", "Wednesday", "Thursday", "Friday"),
    [string]$Time = "19:00",
    [string]$TaskName = "SwingScanner"
)

# "Monday,Tuesday" arrives as one string when called through a .bat file -> split it
$Days = @($Days | ForEach-Object { $_ -split "," } | ForEach-Object { $_.Trim() } | Where-Object { $_ })

$dir = Split-Path -Parent $MyInvocation.MyCommand.Path
$bat = Join-Path $dir "scheduled_scan.bat"
if (-not (Test-Path $bat)) { Write-Host "scheduled_scan.bat nahi mila: $bat"; exit 1 }

$action = New-ScheduledTaskAction -Execute "cmd.exe" -Argument "/c `"$bat`"" -WorkingDirectory $dir
$trigger = New-ScheduledTaskTrigger -Weekly -DaysOfWeek $Days -At $Time
# StartWhenAvailable: if the laptop was off/asleep at that time, run as soon as it is back on.
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries -ExecutionTimeLimit (New-TimeSpan -Hours 1)

Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Settings $settings `
    -Description "NSE swing scanner - report update (docs\index.html)" -Force | Out-Null

Write-Host ""
Write-Host "Task '$TaskName' ban gaya: har $($Days -join ', ') ko $Time baje."
Write-Host "Laptop us waqt band/sleep me ho to agli baar on hote hi chalega (aapke login hone par)."
Write-Host "Log: $dir\logs\scan.log   |   Hatane ke liye: remove_task.bat"
