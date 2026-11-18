# 장중 실행(기본 14:50): 자동 조종기가 전날 정한 할 일을 Claude 가 주문으로 실행한다.
# 멈추려면 state\HALT 파일을 만든다:  New-Item state\HALT
$ErrorActionPreference = "Continue"
Set-Location $PSScriptRoot
New-Item -ItemType Directory -Force journal | Out-Null
$log = "journal\tick.log"
if (-not $env:SSU_TOKEN) { "SSU_TOKEN 이 없습니다. setx SSU_TOKEN ""토큰"" 후 새 창에서 실행하세요." | Tee-Object -Append $log; exit 1 }
if (Test-Path "state\HALT") { "$(Get-Date -Format s) HALT — tick 건너뜀" | Tee-Object -Append $log; exit 0 }
if (Test-Path "state\server_down") { "$(Get-Date -Format s) 서버 응답 없음(watchdog) — tick 건너뜀" | Tee-Object -Append $log; exit 0 }
$st = $null
if (Test-Path "state\strategy_state.json") { $st = Get-Content state\strategy_state.json -Raw | ConvertFrom-Json }
$today = Get-Date -Format "yyyy-MM-dd"
if (-not $st -or $st.for_date -ne $today) {
  "판단 파일이 오늘 것이 아님 → autopilot 먼저 실행" | Tee-Object -Append $log
  python tools\autopilot.py 2>&1 | Tee-Object -Append $log
}
"=== $(Get-Date -Format s) tick ===" | Tee-Object -Append $log
claude -p "/tick" --allowedTools "mcp__paper__*" "Bash(python tools/*)" "Read" "Write(journal/**)" "Edit(journal/**)" "Write(state/**)" 2>&1 | Tee-Object -Append $log
