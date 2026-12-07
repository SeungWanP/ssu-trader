# SSU Trader — Claude Code 트레이딩 에이전트

[과제 브리프](https://ssu-vibecoding-pnl-rank.lazzy.chat/brief)의 트레이딩 에이전트입니다.
Claude Code 가 수업 서버의 MCP 도구(`paper`)로 직접 시세를 읽고 주문합니다.
**매매 판단은 백테스트한 규칙대로 자동 조종기(`tools/autopilot.py`)가**, 주문·대응·기록은 Claude 가, 한도는 훅이 맡습니다.

## 최종 결과와 제출물 (대회 2026-11-10 ~ 11-30)

| 순위 | 수익률 (원화 환산 총자산) | MDD | 자동 실행 | 서버 거부 / 같은 거부 반복 | 토큰 |
|---|---|---|---|---|---|
| 19등 / 23팀 | −12.55% (8,744,588,403원, 시작 100억) | 15.2% | GitHub Actions 948회 | 2,326건 중 5건(0.21%) / 0건 | 커밋 전체 0건 |

- 첫 2주(11/10~11/23)는 정한 규칙대로 운용해 −5.9%(MDD 10.2%) — 첫날 같은 비중(코스피 80·비트코인 20)으로 사 두기만 한 경우(−11.5%)의 절반만 잃었다.
- 마지막 주에는 순위 가산점을 목표로 15분마다 순위를 보며 선물의 방향·크기를 바꿨고, 11/30 밤 비트코인 선물 롱을 16.7배까지 키운 뒤 청산해 크게 잃었다. 경위: `journal/2026-11-30.md`, `report/decision_calcs_1130.md`, `report/종합_대회전체_기록.md`.
- 전략 노트·회고(각 1~2쪽)는 별도 문서로 제출. 근거 자료는 이 저장소에 있다.

| 보고 싶은 것 | 파일 |
|---|---|
| 에이전트 코드 (판단 → 주문 → 검사 → 기록) | `tools/autopilot.py` → `tools/plan_orders.py` → `tools/execute_plan.py` → `.claude/hooks/risk_guard.py` · `order_log.py` |
| 자동 실행 일정 | `.github/workflows/bot.yml` |
| 에이전트 운영 지침 | `CLAUDE.md` |
| 거래 장부 · 막힌 주문 · 총자산 스냅샷 | `journal/trades.jsonl` · `journal/blocked.jsonl` · `journal/equity_history.csv` |
| 일별 판단 기록 · 전략 결정 · 사고표 | `journal/YYYY-MM-DD.md` · `journal/strategy_decisions.md` · `journal/incidents.md` |
| 백테스트 · 사전 등록 보고서 | `report/backtest_*.md` · `report/preregistration_*.md` |

## 최종 전략 (11/10~11/30): 적응형 55% + 역추세 10종목 25% + 비트코인 20% + 막바지 레버리지

- 대회가 11/30 에 끝나고 절대수익률로 평가해서 남은 3주 선택지를 백테스트했고(`report/backtest_options.md`), 수익과 안정성을 함께 보려고 **샤프 비율이 어느 조건에서도 상위권인 안**을 골랐습니다. 지금과 비슷한 장 3주: 평균 +1.2%, −10% 넘게 잃을 확률 7%, 최악 −23%.
- **적응형 코스피 55%**: 아래 국면 × 단계 규칙. 규칙의 '주식 비중'은 이 55% 안에서의 비중입니다.
- **역추세 25%**: 매주 첫 거래일 최근 21거래일 가장 많이 빠진 하위 10%(10종목)를 같은 비중으로. `sleeves.rev`. 기간·종목 수는 논문 기준 — Jegadeesh(1990) 1개월 반전, Groot·Huij·Zhou 대형주 주간 교체. 비교: `report/backtest_rev_params.md`.
- **비트코인 20%** (현물): 어제까지 완성된 일봉이 100일선 위면 보유, 아래면 원화로 둠 (11/16 50일선 → 100일선, `report/backtest_btc_ma2.md`).
- **막바지 레버리지** (11/17~11/30): 총자산 20% 를 격리 증거금으로 BTC 무기한 선물 2배. 비트코인 급락 국면(50일선 −15% 이하 & 30일 −15% 이하)이면 롱, 아니면 100일선 위 롱·아래 숏. 이 기간 다른 몫은 ×0.8. 근거: 후보 280개 사전 등록 9·11 (`report/backtest_overlay*.md`, `report/objectivity_review_2026-11-16.md`).
  주인 승인(`/approve`, 11/16) 뒤 시작했다. 11/24부터는 순위 목표로 50%×3배, 11/28 숏, 11/30 롱으로 바꿨다 (`journal/strategy_decisions.md`).

### 적응형 규칙
2000~2026년 코스피 101종목 실제 일봉(배당 미포함)으로 1,152개 조합을 백테스트해 골랐습니다. 근거: `report/strategy_research.md`.

- **국면**(상승장 / 하락장 / 급락장)을 매일 판단하고, 국면마다 다른 방식(모멘텀 / 역추세 / 저변동성)과 비중을 씁니다.
- **급락 반응**: 코스피가 하루 −2.5% 이하로 마감하면 3거래일 주식 0%. 선거 같은 예정 이벤트 전에 미리 줄이지는 않습니다(백테스트상 손해).
- **자동 단계 조정**: 지금 방식이 최근 10거래일 −5% 넘게 잃으면 한 단계 방어적으로(균형형 → 안정형), 위 단계가 다시 +2% 넘게 벌면 복귀.
- 사람이 없어도 GitHub Actions 가 매일 판단하고(16:10) 다음 날 14:45 에 주식, 매일 09:10 에 선물을 주문합니다. 바뀐 내용과 이유는 `journal/strategy_changes.jsonl` 에 남습니다.

| 백테스트 (한 달 구간) | 평균 | 최악 | 평균 MDD | 2026 급락장 | 연평균 / 최대 낙폭 |
|---|---:|---:|---:|---:|---|
| 이 전략 | +1.0% | −13.1% | 3.1% | −0.6% | 11.9% / 30.3% |
| 코스피 보유 | +1.0% | −37.0% | 5.4% | −6.3% | 10.0% / 54.5% |


## PC 없이 자동으로 돌리기: GitHub Actions + 텔레그램

PC 를 꺼 둬도 GitHub 서버가 정해진 시각에 대신 돌립니다. 판단·주문 규칙과 안전장치(risk_guard 훅)·장부(order_log 훅)는 PC 와 똑같은 코드입니다.

| 한국 시각 | 하는 일 |
|---|---|
| 평일 14:45 (예비 14:52·14:55·15:04) | `tools/execute_plan.py` — 오늘 계획대로 주문 (코스피는 15:20 전까지만) |
| 매일 09:10 (예비 09:22) | `tools/execute_plan.py --futures-only` — 막바지 선물 |
| 11/28~ 15분마다 | `tools/rival_check.py` — 순위 확인, 정해 둔 선에서 알림·정리 |
| 평일 16:10 | `tools/autopilot.py` — 다음 날 판단, 바뀌면 텔레그램 알림 |
| 평일 16:30 | 하루 요약 텔레그램 |
| 장중 30분마다 | `tools/watchdog.py` — 급락·서버 감시, 이상하면 텔레그램 |
| 그 밖 1시간마다 | 텔레그램 명령 확인 |

텔레그램 명령: `/status` 계좌 · `/strategy` 전략 · `/today` 오늘 거래 · `/halt` 멈춤 · `/resume` 재개 (한글 '상태', '멈춤' 도 됨). 처음 `/start` 를 보낸 사람만 주인으로 등록되고 다른 사람 명령은 무시합니다.
GitHub 은 예약 시각보다 몇 분~수십 분 늦게 돌 때가 있어 명령 답이 늦을 수 있습니다.

비밀값 (저장소 Settings → Secrets and variables → Actions): `SSU_TOKEN`, `TELEGRAM_BOT_TOKEN`, (선택) `TELEGRAM_CHAT_ID`.
시험: Actions 탭 → trading-bot → Run workflow → `tick-sim` (서버에 주문을 보내지 않고 흐름만, 기록도 저장 안 함).
**GitHub 으로 돌리면 PC 의 작업 스케줄러는 지운다** (`install_schedule.ps1 -Remove`) — 같은 날 두 곳에서 주문하지 않게.

## 과제 요구사항 ↔ 구현

| 브리프 요구사항 | 어디서 | 확인 방법 |
|---|---|---|
| 스스로 시세를 읽고 판단·주문 | `tools/autopilot.py`(판단) → `tools/plan_orders.py`(주문 목록) → `/tick`(주문) | `install_schedule.ps1` 로 무인 실행 |
| 백테스트로 고른 전략, 실전과 같은 코드 | `tools/strategy_engine.py`, `config/strategy.json` | `python tests/test_engine_parity.py`, `python tests/test_decide_next.py`, `python tools/backtest_strategy.py` |
| 주문 전 잔고·장 시간·시세 신선도 확인 | `.claude/hooks/risk_guard.py` | `python tests/test_hooks.py` |
| 거부를 읽고 대응, 같은 거부 반복 금지 | risk_guard (서버 거부 2번 된 똑같은 주문 차단), `CLAUDE.md` 규칙 6 | 테스트 "같은 거부 반복 방지" |
| 무엇을 왜 했는지 기록 | 이유(note) 없는 주문 차단 + `order_log.py` 자동 장부 + 판단 기록 | `/trades` |
| 비용 모델 ("얼마 오르면 본전인가") | `tools/cost_model.py`, 리밸런싱 계획의 주문별 본전 표시 | `python tools/cost_model.py` |
| 리스크 한도를 에이전트가 넘지 못하게 | `risk.json` + risk_guard, Claude 의 수정 금지(settings deny) | 테스트 "손실 단계 / 비상정지" |
| 정산 지연을 계획에 반영 | dryRun 견적 강제, 환전 중인 돈은 잔고에서 제외 | 테스트 "환전" |
| 죽지 않기 | 502·타임아웃 시 재주문 금지·확인 후 진행, `/api/health`, tick 단위 재시작 | `CLAUDE.md` 서버 규칙 |
| 토큰은 환경변수로, 커밋 금지 | `.mcp.json` 은 `${SSU_TOKEN}`, `.gitignore`, `tools/check_secrets.py` | `python tools/check_secrets.py` |
| 전략 노트·회고 | 별도 제출 문서 (근거: `journal/`, `report/종합_대회전체_기록.md`) | 최대 손실 거래 자료 `report/decision_calcs_1130.md` |

```
CLAUDE.md                 봇의 운영 지침 (대회 규칙, 스탠스, 손실 단계, 기록 방식)
.mcp.json                 대회 서버 MCP 연결 (토큰은 환경변수 SSU_TOKEN)
risk.json                 위험 한도 — 주인만 수정 (Claude 는 수정 금지로 설정됨)
.claude/settings.json     권한 + 훅 등록
.claude/hooks/
  risk_guard.py           주문 직전 검사: 이유 없는 주문·한도 초과·선물·공매도·정지 단계·HALT·견적 없는 환전 차단
  order_log.py            주문·환전마다 거래 장부 자동 기록 (journal/trades.jsonl, journal/trades/날짜.md)
  common.py               두 훅이 함께 쓰는 함수
.claude/skills/           /setup /status /strategy /tick /rebalance /review /trades /backtest /final-report (/screen 은 예전 것)
config/strategy.json      적응형 전략 규칙 — 주인만 수정 (바꾸면 반드시 backtest_strategy 로 재검증)
config/events.json        예정 이벤트 달력 (알림용)
tools/
  strategy_engine.py      백테스트와 실전이 같이 쓰는 엔진 (국면·선택·비중·급락 반응·자동 단계 조정)
  market_data.py          시세 캐시 (Yahoo, 2000년~, data/kospi_close.csv)
  autopilot.py            매일 장 마감 뒤: 내일 할 일 판단 → state/strategy_state.json, 변경 이력 기록
  plan_orders.py          판단 → 실제 주문 목록 (이유 문장 포함) → state/order_plan.json
  watchdog.py             장중 30분마다: 코스피 급락·서버 상태 감시 (토큰 불필요)
  backtest_strategy.py    전략 전체 백테스트 → report/strategy_backtest.md
  backtest_multi.py       코스피·나스닥·코인·선물 비교 백테스트 → report/multi_market_backtest.md
  btc_sleeve.py           비트코인 몫(총자산 20%) 100일선 신호 — autopilot 이 매일 부름
  backtest_3w.py          남은 3주 기준 전 시장 비교 · backtest_endgame.py 막바지 레버리지 백테스트
  execute_plan.py         Claude 없이 계획대로 주문 (GitHub Actions) — 훅 검사·장부 그대로
  ssu_api.py              서버 REST 클라이언트 · telegram_bot.py 텔레그램 알림·명령
  screen_kospi.py         코스피 모멘텀 스크리너
  plan_rebalance.py       리밸런싱 주문 계획 + 주문별 이유 문장 (주문은 안 함)
  backtest_rotation.py    스탠스 전체를 한 달 구간 수백 개로 백테스트
  snapshot.py             총자산·순위 스냅샷 → journal/equity_history.csv
  sync_fills.py           추정 체결가를 실제 체결가로 보정
  cost_model.py           시장·진입 경로별 본전 상승률 (수수료·환전·펀딩비)
  make_report.py          최종 보고서·청산 거래·최대 손실 거래 자료 생성 → report/
  check_secrets.py        저장소에 토큰이 남았는지 검사 (커밋 전 훅으로 등록 가능)
tests/                    훅 테스트 30개 · 엔진 일치 테스트 15개 · 실전 판단 테스트 246개 (네트워크 불필요)
                          ※ test_rev_sleeve·test_holdings 의 역추세 비중 항목은 11/16 설정(역추세 25%)을 전제로 한다.
                            11/26 주인 결정으로 역추세가 0% 인 최종 설정·상태에서는 그 항목만 실패로 표시된다 (코드 오류 아님).
install_schedule.ps1      윈도우 작업 스케줄러 등록 (watchdog · tick · autopilot · review)
bot/                      이전 키트: 백테스트 엔진, 전략, API 클라이언트, Streamlit 대시보드
run_tick.sh               사람 없이 /tick 한 번 실행 (cron 용)
journal/                  거래 장부, 스냅샷, 날짜별 판단 기록
report/                   최종 보고서
state/HALT                이 파일이 있으면 모든 주문 차단 (비상정지)
```

## 윈도우에서 시작하기 (이 PC)

PowerShell 을 열고 순서대로:

```powershell
cd "$HOME\Documents\ssu-trader"
powershell -ExecutionPolicy Bypass -File install.ps1   # 처음 한 번: Claude Code 설정(.claude, .mcp.json)을 제자리로
python -m pip install -r bot\requirements.txt      # 필요한 라이브러리 (수 분 걸릴 수 있음)

# 토큰을 내 계정 환경변수로 저장 (저장소 안에는 남지 않음). 저장 후 PowerShell 을 새로 열어야 적용됩니다.
setx SSU_TOKEN "여기에_토큰"
```

새 PowerShell 창에서:

```powershell
cd "$HOME\Documents\ssu-trader"
notepad risk.json                      # "nickname" 에 가입 때 정한 닉네임 입력 후 저장
python tools\check_secrets.py         # ✓ 토큰 흔적 없음 이 나오면 OK
python tests\test_engine_parity.py    # 15 일치 · 0 불일치 → 엔진이 백테스트와 같다
python tools\market_data.py           # 시세 받기 (처음 한 번 수 분)
python tools\backtest_strategy.py --no-update   # 이 PC 에서 백테스트 재현 → 연평균 약 11.9% 근처면 정상
python tools\autopilot.py --no-update            # 오늘 판단 보기
claude                                 # MCP 서버(paper) 사용을 물으면 허용 → /setup → /strategy
```

자동 운용을 켜려면 (한 번만):

```powershell
powershell -ExecutionPolicy Bypass -File install_schedule.ps1
```

평일 09:10~15:10 감시, 14:50 주문, 16:10 판단, 16:30 복기가 등록됩니다. PC 가 켜져 있어야 합니다. 멈추려면 `New-Item state\HALT`.
안전장치(훅)는 `python` 명령으로 실행되도록 이미 맞춰 두었습니다.

## 시작하기 (macOS / Linux)

```bash
# 1) 준비
npm install -g @anthropic-ai/claude-code      # Claude Code 가 없다면
cd ssu-trader
python -m venv .venv && source .venv/bin/activate
pip install -r bot/requirements.txt
cp .env.example .env                           # .env 를 열어 토큰 입력 (이 파일은 git 에 안 올라감)
set -a; . ./.env; set +a                       # 현재 터미널에 토큰 적용

# 2) risk.json 의 "nickname" 에 가입 때 정한 닉네임 입력 (훅이 리더보드에서 총자산·잔고를 찾는 데 사용)

# 3) 토큰이 저장소에 없는지 확인하고, 커밋 전 자동 검사 등록
python tools/check_secrets.py
git init && echo 'python tools/check_secrets.py --staged' > .git/hooks/pre-commit && chmod +x .git/hooks/pre-commit

# 4) Claude Code 실행 (이 폴더에서) — .mcp.json 이 paper 서버를 자동으로 연결합니다
claude
```

> **안내문의 `claude mcp add ... --header "Authorization: Bearer <토큰>"` 은 실행하지 않아도 됩니다.**
> 이 프로젝트의 `.mcp.json` 이 같은 서버를 `paper` 라는 이름으로, 토큰은 `.env` 에서 읽어 연결합니다.
> 이미 실행했다면 같은 서버가 두 번 등록되니 `claude mcp remove trading` 으로 하나를 지우세요.
> 처음 실행하면 Claude Code 가 프로젝트의 MCP 서버를 쓸지 묻습니다 — 허용하면 됩니다.

Claude Code 안에서 순서대로:

| 순서 | 명령 | 하는 일 |
|---|---|---|
| 1 | `/setup` | MCP 연결 확인, get_rules 요약, 닉네임·보안 점검, 비용표 |
| 2 | `/backtest rotation` | **실제 KRX 데이터로 스탠스를 먼저 검증.** 한 달(성적 구간 길이) 구간들에서 단순 보유보다 나은지 확인 |
| 3 | `/status` | 계좌·순위·손실 단계 점검 |
| 4 | `/screen` | 이번 주 코스피 후보 |
| 5 | `/rebalance` | 계획을 보여 주고 승인받은 뒤 주문 |
| 매일 | `/review` | 마감 복기 |

## 거래 기록과 최종 보고서

**기록은 자동입니다.** 주문이 나갈 때마다 훅이 장부를 씁니다. Claude 가 기록을 잊어도 남고, Claude 가 장부를 고칠 수도 없습니다.

| 파일 | 내용 | 누가 씀 |
|---|---|---|
| `journal/trades.jsonl` | 매수·매도·환전 장부: 시각, 종목, 수량, 체결가, 원화 금액, 비용, **이유**, 주문 전 총자산 | 훅 (자동) |
| `journal/trades/날짜.md` | 날짜별 거래 표 (사람이 읽는 용) | 훅 (자동) |
| `journal/blocked.jsonl` | 훅이 막은 주문과 이유 | 훅 (자동) |
| `journal/equity_history.csv` | 총자산·순위·1위·중앙값 스냅샷 | `tools/snapshot.py` (tick 마다) |
| `journal/날짜.md` | 판단 기록: 한 일과 안 한 일, 이유 | Claude |

- 모든 주문에 **이유(note)** 가 있어야 합니다. 없으면 훅이 막습니다. 리밸런싱 계획이 순위·점수가 담긴 이유를 미리 만들어 줍니다.
- 주문 응답에 체결가가 없으면 주문 직전 시세가 '추정'으로 기록되고, `tools/sync_fills.py` 가 공개 체결 피드에서 실제 체결가로 고칩니다.
- 언제든 `/trades today`, `/trades week`, `/trades 005930` 으로 장부를 볼 수 있습니다.

**대회가 끝나면** Claude Code 에서:
```
/final-report SSU 바이브코딩 모의투자 최종 보고서
```
→ `report/final_report.html` (성과 요약, 수익률·순위 추이, 회고, 주간 요약, 종목별 손익, 전체 거래 내역과 이유, 리스크 관리 기록),
`report/trades.csv` (엑셀용 전체 장부), `report/summary.json`.
HTML 은 브라우저에서 열어 인쇄 → PDF 로 저장할 수 있습니다. 회고는 Claude 가 장부와 판단 기록을 읽고 쓰되, 장부에 있는 숫자만 쓰게 되어 있습니다.

## 자동 운용

```bash
chmod +x run_tick.sh
crontab -e
# 평일 09:15~15:15 매시 + 매일 21:00
15 9-15 * * 1-5  /절대경로/ssu-trader/run_tick.sh >> /절대경로/ssu-trader/journal/cron.log 2>&1
0 21 * * *       /절대경로/ssu-trader/run_tick.sh >> /절대경로/ssu-trader/journal/cron.log 2>&1
```

- 자동 실행에서는 사람이 승인할 수 없어서 주문 도구를 미리 허용합니다. 그래서 **훅이 마지막 방어선**입니다.
- 비상정지: `touch state/HALT` (Claude 는 이 파일을 지울 수 없게 막혀 있음). 재개: 직접 `rm state/HALT`.
- PC 가 꺼져 있으면 cron 도 돌지 않습니다. 대회 동안 켜 둘 서버(클라우드 무료 VM 등)를 쓰는 게 좋습니다.

## 안전장치 정리

| 막는 것 | 어디서 |
|---|---|
| 1회 주문 1억 원 또는 총자산 15% 초과 | risk_guard |
| 손실 8% 이상에서 매수, 원화→외화 환전 | risk_guard |
| 선물 배수 상한 초과 (처음 3배, 11/28 주인이 25배로) | risk_guard (`max_futures_leverage`) |
| 보유보다 많이 파는 매도 (공매도) | risk_guard (토큰으로 보유 확인 가능할 때) |
| dryRun 견적 없는 환전, 5억 원 초과 환전 | risk_guard |
| 하루 주문 한도 초과 (400건, 11/30 주인이 2,500건으로) | risk_guard |
| 가격·총자산 확인 실패 시 매수 | risk_guard (`fail_closed: true`) |
| 이유(note) 없는 주문·환전 | risk_guard |
| `.env` 읽기, risk.json·훅·설정 수정, HALT 삭제, 장부 수정·삭제 | settings.json deny |

테스트: 위 규칙들을 가짜 서버 응답으로 돌려 모두 의도대로 막히거나 통과하는 것, 주문 → 장부 → 체결가 보정 → 보고서까지 이어지는 것을 확인했습니다. 종목별 손익(선입선출) 계산은 손으로 푼 답과 일치합니다.

## 확인이 필요한 것

- **도구 이름·인증**: 사용 안내(guide.html)로 확인했습니다 — Bearer 인증, 현물 주문 `place_order`(= POST /api/signal), 환전 `convert`.
  다만 주문 응답과 get_portfolio 의 정확한 필드 모양은 토큰으로 첫 호출을 해 봐야 압니다. 훅은 응답 모양이 달라도
  최대한 찾아 읽고(체결가를 못 찾으면 '추정'으로 남기고 sync_fills 가 보정), `/setup` 이 첫 응답을 확인합니다.
- **성적 구간**: 2026-11-10 시작(100억 원), 11/30 24:00 마감.
- **macOS/Linux 에서 쓸 때**: 훅이 `python` 으로 실행되게 맞춰져 있습니다. `python` 명령이 없으면
  `.claude/settings.json` 의 `"command": "python"` 두 곳을 `"python3"` 으로 바꾸세요.
- `tools/backtest_rotation.py` 는 가짜 데이터로 계산이 맞는지만 확인했습니다. **전략이 통하는지는 실제 데이터로 `/backtest rotation` 을 돌려 봐야 압니다.**

이 프로젝트는 모의투자 대회용이며 실제 투자 조언이 아닙니다.
