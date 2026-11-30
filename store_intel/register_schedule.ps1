# NOTE: running this script registers a scheduled task on the machine. It is not run by any automation.
# Registers WMM nightly intel run: Task Scheduler, daily 09:05 local.
$action = New-ScheduledTaskAction -Execute "python" `
  -Argument "nightly.py run" `
  -WorkingDirectory $PSScriptRoot
$trigger = New-ScheduledTaskTrigger -Daily -At 9:05am
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Hours 1)
Register-ScheduledTask -TaskName "WMM store-intel nightly" `
  -Action $action -Trigger $trigger -Settings $settings -Force
Write-Host "Registered: daily 09:05, catch-up enabled (missed runs execute late)."
