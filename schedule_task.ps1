# Registers a Windows Task Scheduler job that runs the KUKU TV phone scrape every day.
# Usage (from this folder):   powershell -ExecutionPolicy Bypass -File .\schedule_task.ps1 -Time 10:00
# Remove it later with:       Unregister-ScheduledTask -TaskName "KUKU TV daily scrape" -Confirm:$false

param(
    [string]$Time = "10:00",
    [string]$TaskName = "KUKU TV daily scrape"
)

$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$python = (Get-Command python -ErrorAction Stop).Source

$action = New-ScheduledTaskAction -Execute "cmd.exe" `
    -Argument "/c `"`"$python`" run_daily.py --source both >> logs\scheduler.log 2>&1`"" `
    -WorkingDirectory $here
$trigger = New-ScheduledTaskTrigger -Daily -At $Time
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -WakeToRun -ExecutionTimeLimit (New-TimeSpan -Hours 3) `
    -RestartCount 2 -RestartInterval (New-TimeSpan -Minutes 30)

New-Item -ItemType Directory -Force (Join-Path $here "logs") | Out-Null
Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Settings $settings `
    -Description "Scrapes the KUKU TV Android app over ADB and pushes the report to GitHub" -Force | Out-Null

Write-Host "Scheduled '$TaskName' daily at $Time (runs while you are logged in)."
Write-Host "Run it now to test:  Start-ScheduledTask -TaskName '$TaskName'"
