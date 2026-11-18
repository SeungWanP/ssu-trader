#!/usr/bin/env bash
# 사람 없이 /tick 을 한 번 실행한다. cron 이나 작업 스케줄러에 등록해서 쓴다.
#
#   crontab -e  에 예시 (평일 09:15~15:15 매시 15분, 그리고 매일 21:00 코인 점검):
#   15 9-15 * * 1-5  /path/to/ssu-trader/run_tick.sh >> /path/to/ssu-trader/journal/cron.log 2>&1
#   0 21 * * *       /path/to/ssu-trader/run_tick.sh >> /path/to/ssu-trader/journal/cron.log 2>&1
#
# 주문 도구는 여기서 미리 허용한다 (사람이 승인할 수 없으므로).
# 대신 .claude/hooks/risk_guard.py 가 매 주문을 검사해 한도를 넘으면 막는다.
# 멈추고 싶으면:  touch state/HALT
set -euo pipefail
cd "$(dirname "$0")"

# 토큰은 .env 에서 읽는다 (.env 는 git 에 올리지 말 것)
if [ -f .env ]; then set -a; . ./.env; set +a; fi
: "${SSU_TOKEN:?SSU_TOKEN 이 없습니다. .env 를 만드세요 (.env.example 참고)}"

if [ -f state/HALT ]; then
  echo "$(date '+%F %T') HALT — tick 건너뜀"
  exit 0
fi

echo "=== $(date '+%F %T') tick ==="
# 스냅샷은 Claude 와 별개로 먼저 찍는다 (tick 이 실패해도 자산 곡선은 이어지도록)
python3 tools/snapshot.py || echo "snapshot 실패 (계속 진행)"
claude -p "/tick" \
  --allowedTools "mcp__paper__*" "Bash(python tools/*)" "Bash(python bot/backtest.py *)" \
                 "Read" "Write(journal/**)" "Edit(journal/**)" "Write(state/**)"
