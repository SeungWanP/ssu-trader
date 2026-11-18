# 윈도우 작업 스케줄러에 자동 운용 작업을 등록한다 (한 번만).
#   powershell -ExecutionPolicy Bypass -File install_schedule.ps1
#   지우려면:  powershell -ExecutionPolicy Bypass -File install_schedule.ps1 -Remove
#
# 등록되는 작업 (평일)
#   SSU-Watchdog   09:10~15:10, 30분마다   장중 급락·서버 상태 감시 (Claude 안 씀)
#   SSU-Tick       14:50                    전날 판단대로 주문 (Claude)
#   SSU-Autopilot  16:10                    시세 갱신 → 내일 할 일 판단 → 스냅샷 (Claude 안 씀)
#   SSU-Review     16:30                    하루 복기 기록 (Claude)
# PC 가 켜져 있어야 실행된다. 절전 모드에서 깨우려면 작업 속성에서 "절전 모드 해제" 를 켠다.
param([switch]$Remove)
$dir = $PSScriptRoot
$names = "SSU-Watchdog", "SSU-Tick", "SSU-Autopilot", "SSU-Review"
if ($Remove) {
  foreach ($n in $names) { Unregister-ScheduledTask -TaskName $n -Confirm:$false -ErrorAction SilentlyContinue }
  Write-Host "삭제 완료"; exit 0
}
$days = "Monday", "Tuesday", "Wednesday", "Thursday", "Friday"
function Add-Task($name, $at, $cmd, $repeatMin = 0, $hours = 0) {
  $action = New-ScheduledTaskAction -Execute "powershell.exe" -Argument "-NoProfile -ExecutionPolicy Bypass -Command `"$cmd`"" -WorkingDirectory $dir
  $trigger = New-ScheduledTaskTrigger -Weekly -DaysOfWeek $days -At $at
  if ($repeatMin -gt 0) {
    $rep = (New-ScheduledTaskTrigger -Once -At $at -RepetitionInterval (New-TimeSpan -Minutes $repeatMin) -RepetitionDuration (New-TimeSpan -Hours $hours)).Repetition
    $trigger.Repetition = $rep
  }
  $set = New-ScheduledTaskSettingsSet -StartWhenAvailable -WakeToRun -ExecutionTimeLimit (New-TimeSpan -Minutes 30)
  Register-ScheduledTask -TaskName $name -Action $action -Trigger $trigger -Settings $set -Force | Out-Null
  Write-Host "등록: $name ($at)"
}
Add-Task "SSU-Watchdog" "09:10" "python tools\watchdog.py >> journal\watchdog.log 2>&1" 30 6
Add-Task "SSU-Tick" "14:50" "& '$dir\run_tick.ps1'"
Add-Task "SSU-Autopilot" "16:10" "& '$dir\run_autopilot.ps1'"
Add-Task "SSU-Review" "16:30" "claude -p '/review' --allowedTools 'mcp__paper__get_*' 'Bash(python tools/*)' 'Read' 'Write(journal/**)' 'Edit(journal/**)' >> journal\review.log 2>&1"
Write-Host "`n확인: 작업 스케줄러 앱 → 작업 스케줄러 라이브러리 → SSU-* 항목"
