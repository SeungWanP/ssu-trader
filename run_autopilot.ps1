# 장 마감 뒤 실행: 시세 갱신 → 자동 조종기 판단 → 계좌 스냅샷. Claude 를 쓰지 않는다.
Set-Location $PSScriptRoot
New-Item -ItemType Directory -Force journal | Out-Null
$log = "journal\autopilot.log"
"=== $(Get-Date -Format s) autopilot ===" | Tee-Object -Append $log
python tools\autopilot.py 2>&1 | Tee-Object -Append $log
if ((Get-Content risk.json -Raw | ConvertFrom-Json).nickname) {
  python tools\snapshot.py 2>&1 | Tee-Object -Append $log
  python tools\sync_fills.py 2>&1 | Tee-Object -Append $log
}
