"""
자동 실행기 시험 — 가짜 서버·가짜 텔레그램으로 execute_plan.py 를 처음부터 끝까지 돌린다. 네트워크 불필요.

  python tests/test_executor.py
"""
from __future__ import annotations

import datetime as dt
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

# 시험은 실제 risk.json(주인이 정한 실전 값) 대신 고정된 1억 계좌 값으로 돈다
TEST_RISK = {"start_equity_krw": 100_000_000, "defensive_loss_pct": 5, "halt_loss_pct": 8, "max_order_krw": 15_000_000,
             "max_order_pct_of_equity": 15, "max_orders_per_day": 40, "max_convert_krw": 20_000_000, "allow_futures": False,
             "max_futures_leverage": 1, "allow_short": False, "fail_closed": True}

SRC = Path(__file__).resolve().parents[1]
NOW = int(time.time() * 1000)
TODAY = dt.datetime.now(dt.timezone(dt.timedelta(hours=9))).date().isoformat()
ok = bad = 0


def check(name, cond):
    global ok, bad
    if cond:
        ok += 1
    else:
        bad += 1
        print("✗", name)


RULES = {"fxNow": {"usdkrw": {"rate": 1350.0}, "krwPerUsdt": 1350.0}, "ledger": {"quoteStaleMs": 120000},
         "markets": {"kospi": {"label": "코스피", "open": True, "hours": "09:00–15:30", "feeBps": 15, "slipBps": 5},
                     "crypto": {"label": "코인", "open": True, "hours": "24/7", "feeBps": 10, "slipBps": 2}}}
QUOTES = [{"symbol": "005930", "market": "kospi", "price": 61000, "name": "삼성전자", "ts": NOW - 5000},
          {"symbol": "BTCUSDT", "market": "crypto", "price": 80000, "name": "BTCUSDT", "ts": NOW - 2000}]
LB = [{"id": "s1", "nickname": "me", "equityKrw": 100_000_000, "returnPct": 0, "maxDrawdownPct": 0, "trades": 0,
       "conversions": 0, "tradeFeeKrw": 0, "fxCostKrw": 0, "wallets": {"KRW": 100_000_000, "USD": 0, "USDT": 20_000},
       "transitKrw": 0, "byMarket": {}, "futuresEquityKrw": 0}]
ME = {"nickname": "me", "equityKrw": 100_000_000, "wallets": {"KRW": 100_000_000, "USD": 0, "USDT": 0}, "positions": []}
STATE = {"asof": "x", "for_date": TODAY, "regime": "BULL", "regime_ko": "상승장", "level": "균형형",
         "params": {"N": 1}, "selection_ko": "모멘텀", "equity_target": 0.5, "kospi_sleeve": 0.8, "kospi_equity_total": 0.4,
         "filter_note": None, "rebalance": True, "reasons": ["주간 리밸런싱(새 주 첫 거래일)"],
         "targets": [{"code": "005930", "name": "삼성전자", "rank": 1, "metric": "모멘텀 점수", "value": 1.2, "weight": 0.4}],
         "exit20": False, "below_ma20": [], "shock_days_left": 0,
         "btc": {"ok": True, "asof": "x", "close": 80000, "ma": 78000, "ma_n": 50, "dist": 0.026, "on": True,
                 "flipped": True, "symbol": "BTCUSDT", "band": 0.05, "target_weight": 0.2}}


def setup(halt=False):
    d = Path(tempfile.mkdtemp())
    proj = d / "proj"
    shutil.copytree(SRC, proj, ignore=shutil.ignore_patterns("journal", "state", "report", "__pycache__", "bot", "data"))
    for x in ("journal", "state"):
        (proj / x).mkdir()
    r = json.loads((proj / "risk.json").read_text())
    r.update(TEST_RISK, nickname="me")
    (proj / "risk.json").write_text(json.dumps(r))
    (proj / "state" / "strategy_state.json").write_text(json.dumps(STATE, ensure_ascii=False))
    if halt:
        (proj / "state" / "HALT").write_text("x")
    fx = d / "fx"
    fx.mkdir()
    for n, o in (("api_rules", RULES), ("api_quotes", QUOTES), ("api_leaderboard", LB), ("api_me", ME), ("api_health", {"ok": True})):
        (fx / f"{n}.json").write_text(json.dumps(o, ensure_ascii=False))
    return proj, fx


def run(proj, fx, clock="14:00"):
    env = {**os.environ, "SSU_FIXTURES": str(fx), "SSU_SIMULATE": "1", "TELEGRAM_SIMULATE": "1",
           "SSU_TOKEN": "test", "EXEC_CLOCK": clock}
    env.pop("TELEGRAM_BOT_TOKEN", None)
    p = subprocess.run([sys.executable, str(proj / "tools" / "execute_plan.py")], env=env, capture_output=True, text=True, timeout=120)
    return p


def rows(path):
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []


# 1. 정상 흐름: 코스피 매수 분할 + 환전(견적 먼저) + 비트코인 매수
proj, fx = setup()
p = run(proj, fx)
check("실행 성공", p.returncode == 0)
T = rows(proj / "journal" / "trades.jsonl")
O = rows(proj / "journal" / "orders.jsonl")
k = [t for t in T if t.get("symbol") == "005930"]
c = [t for t in T if t["kind"] == "convert"]
b = [t for t in T if t.get("symbol") == "BTCUSDT"]
check("코스피 4,000만원어치 분할 매수", len(k) >= 3 and all(t["status"] == "체결" for t in k)
      and abs(sum(t["amount_krw"] for t in k) - 40_000_000) < 100_000)
check("환전 2번 (한도 안에서 분할)", len(c) == 2 and all(t["status"] == "체결" for t in c))
dry_first = [o for o in O if o.get("tool") == "convert"]
check("환전 전에 견적(dryRun)", dry_first and dry_first[0]["dryRun"] is True)
check("비트코인 약 2,000만원 매수", b and abs(sum(t["amount_krw"] for t in b) - 20_000_000) < 200_000)
check("모든 주문에 이유", all(len(t.get("note", "")) >= 8 for t in T))
check("판단 기록 남김", (proj / "journal" / f"{TODAY}.md").exists())
out = (proj / "state" / "telegram_outbox.txt")
check("텔레그램 알림", out.exists() and "자동 매매" in out.read_text(encoding="utf-8"))

# 2. 비상정지: 아무 주문도 안 함
proj, fx = setup(halt=True)
p = run(proj, fx)
check("HALT 면 주문 0건", not rows(proj / "journal" / "trades.jsonl"))
check("HALT 알림", "비상정지" in (proj / "state" / "telegram_outbox.txt").read_text(encoding="utf-8"))

# 3. 장 마감 뒤: 코스피는 미루고 비트코인만
proj, fx = setup()
p = run(proj, fx, clock="16:00")
T = rows(proj / "journal" / "trades.jsonl")
check("장 마감 뒤 코스피 주문 없음", not [t for t in T if t.get("symbol") == "005930"])
check("비트코인은 24시간이라 진행", [t for t in T if t.get("symbol") == "BTCUSDT"])

# 4. 한도 초과 주문은 훅이 막는다 (총자산을 작게 → 15% 한도에 걸림)
proj, fx = setup()
lb = json.loads(json.dumps(LB))
lb[0]["equityKrw"] = 60_000_000
(fx / "api_leaderboard.json").write_text(json.dumps(lb))
p = run(proj, fx)
B = rows(proj / "journal" / "blocked.jsonl")
check("한도 넘는 주문은 차단 기록", len(B) > 0)

# 5. 주문 직전 잔고를 새로 읽고, 모자라면 살 수 있는 만큼만 (주인 공지 11/10)
proj, fx = setup()
me = json.loads(json.dumps(ME))
me["wallets"]["KRW"] = 10_000_000
(fx / "api_me.json").write_text(json.dumps(me, ensure_ascii=False))
p = run(proj, fx)
T = rows(proj / "journal" / "trades.jsonl")
k = [t for t in T if t.get("symbol") == "005930" and t.get("side") == "buy"]
check("잔고 1,000만원이면 한 번 매수 ≤ 1,000만원", k and all(t["amount_krw"] <= 10_000_000 for t in k))
check("줄인 이유를 기록", "로 줄임" in p.stdout + (proj / "journal" / f"{TODAY}.md").read_text(encoding="utf-8"))

# 5-1. 같은 날 되돌리기 차단 (11/11 사고 유형): 오늘 산 종목을 오늘 '비중 초과'로 팔려 하면 그 주문만 건너뛰고 기록
proj, fx = setup()
me = json.loads(json.dumps(ME))
me["positions"] = [{"symbol": "005930", "market": "kospi", "qty": 1000}]          # 6,100만원 > 목표 4,000만원 → 계획은 매도
me["fills"] = [{"symbol": "005930", "side": "buy", "qty": 1000, "ts": NOW - 600_000}]  # 10분 전에 산 것
(fx / "api_me.json").write_text(json.dumps(me, ensure_ascii=False))
p = run(proj, fx)
T = rows(proj / "journal" / "trades.jsonl")
B = rows(proj / "journal" / "blocked.jsonl")
check("오늘 산 종목은 오늘 안 팖", not [t for t in T if t.get("symbol") == "005930" and t.get("side") == "sell"])
check("되돌리기 차단을 차단 기록에 남김", any("같은 날 되돌리기" in b.get("reason", "") for b in B))
check("차단을 텔레그램 보고에 표시", "되돌리기" in (proj / "state" / "telegram_outbox.txt").read_text(encoding="utf-8"))

# 6. 요청 속도: 봇·훅 합쳐 초당 3건 미만 (state/.ratelimit 공유)
import time as _t
sys.path.insert(0, str(SRC / "tools"))
import ssu_api  # noqa: E402
ssu_api.ROOT_DIR = proj
t0 = _t.time()
for _ in range(6):
    ssu_api._throttle()
check("6번 요청에 2초 이상 (초당 2.5건)", _t.time() - t0 >= 2.0 - 0.05)
sys.path.insert(0, str(SRC / ".claude" / "hooks"))
import common as hc  # noqa: E402
hc.ROOT = proj
t0 = _t.time()
hc.rate_wait(proj)
ssu_api._throttle()
check("훅과 봇이 같은 제한을 나눠 씀", _t.time() - t0 >= 0.4 - 0.05)
(proj / "state" / ".cache_api_rules.json").write_text(json.dumps({"cached": True}))
hc.BASE = "http://127.0.0.1:9"
os.environ.pop("SSU_FIXTURES", None)
check("규칙 조회는 60초 캐시", hc.fetch("/api/rules") == {"cached": True})
try:
    hc.fetch("/api/me", auth=True)
    fresh = False
except Exception:  # noqa: BLE001
    fresh = True
check("본인 계좌 조회는 캐시 안 함", fresh)
(proj / "state" / ".cache_api_leaderboard.json").write_text(json.dumps([{"cached": 1}]))
check("총자산(순위표)은 3초 캐시", hc.fetch("/api/leaderboard") == [{"cached": 1}])

# 11/24 사고: 실제 저장소에서 돌린 시험(SSU_SIMULATE, 가짜 저장소 아님)은 장부에 쓰지 않는다
import importlib  # noqa: E402
_o = {k: os.environ.get(k) for k in ("SSU_SIMULATE", "SSU_FIXTURES")}
os.environ["SSU_SIMULATE"] = "1"
os.environ.pop("SSU_FIXTURES", None)
import execute_plan as _xp  # noqa: E402
importlib.reload(_xp)
check("실제 저장소 시험 실행은 장부(order_log) 건너뜀", _xp.hook("order_log.py", {"tool_name": "x"}) == (0, ""))
for _k, _v in _o.items():
    if _v is None:
        os.environ.pop(_k, None)
    else:
        os.environ[_k] = _v

print(f"{ok} 통과 · {bad} 실패")
sys.exit(1 if bad else 0)
