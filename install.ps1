# 한 번만 실행: _setup 폴더의 Claude Code 설정을 제자리(.claude, .mcp.json)로 옮긴다.
#   powershell -ExecutionPolicy Bypass -File install.ps1
Set-Location $PSScriptRoot
if (-not (Test-Path "_setup")) { Write-Host "이미 설치되어 있습니다."; exit 0 }
# .claude 가 이미 있으면 Copy-Item 이 .claude\claude 로 겹쳐 넣으므로 robocopy 로 합친다
robocopy "_setup\claude" ".claude" /E /NFL /NDL /NJH /NJS /NP | Out-Null
if (Test-Path ".claude\claude") { Remove-Item -Recurse -Force ".claude\claude" }
Copy-Item -Force "_setup\mcp.json" ".mcp.json"
if (Test-Path "_setup\github") { robocopy "_setup\github" ".github" /E /NFL /NDL /NJH /NJS /NP | Out-Null }
Remove-Item -Recurse -Force "_setup"
$need = ".claude\settings.json", ".claude\hooks\risk_guard.py", ".claude\hooks\order_log.py", ".claude\hooks\common.py", ".mcp.json"
$miss = $need | Where-Object { -not (Test-Path $_) }
if ($miss) { Write-Host "빠진 파일: $miss" } else { Write-Host "설치 완료: 안전장치(훅) 3개, 스킬 10개, MCP 설정" }
Get-ChildItem ".claude\skills" -Directory | ForEach-Object { "  /" + $_.Name }
