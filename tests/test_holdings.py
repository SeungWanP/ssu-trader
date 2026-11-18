"""11/11 사고 재발 방지 — /api/me 의 최근 체결(fills)을 보유로 세지 않기, 잘못 팔린 역추세 종목 주중 보충.  python tests/test_holdings.py"""
import copy
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / ".claude" / "hooks"))
import plan_orders as po  # noqa: E402
from common import find_positions  # noqa: E402

ok = bad = 0


def check(name, cond):
    global ok, bad
    print(("✓ " if cond else "✗ ") + name)
    ok, bad = ok + bool(cond), bad + (not cond)


# 산 직후의 /api/me 모양 (11/11 14:46): 보유 362주 + 최근 체결 121·121·120주
me = {"equityKrw": 1e10, "wallets": {"KRW": 7.5e9},
      "positions": [{"symbol": "000150", "market": "kospi", "qty": 362}],
      "fills": [{"symbol": "000150", "side": "buy", "qty": 121}, {"symbol": "000150", "side": "buy", "qty": 121},
                {"symbol": "000150", "side": "buy", "qty": 120}],
      "rejects": [{"symbol": "000150", "qty": 999}],
      "futures": {"positions": [{"symbol": "BTCUSDT.P", "qty": 0.5}]}}
with tempfile.TemporaryDirectory() as d:
    p = Path(d) / "me.json"
    p.write_text(json.dumps(me), encoding="utf-8")
    h = po.holdings(p)
check("보유는 positions 만 (체결·거부 안 셈) → 362주", h.get("000150") == 362)
check("현물 보유에 선물 포지션 안 섞임", all(r["symbol"] != "BTCUSDT.P" for r in find_positions(me)))
check("선물 응답(맨 위 positions)은 그대로 읽음", find_positions(me["futures"])[0]["symbol"] == "BTCUSDT.P")
check("positions 가 없는 모양이면 fills·rejects 는 건너뜀",
      sum(r["qty"] for r in find_positions({"data": {"holdings": [{"symbol": "A", "qty": 5}], "fills": [{"symbol": "A", "qty": 5}]}})) == 5)

# 같은 날 두 번째 실행: 목표대로 다 샀으면 할 일 없음
st = json.loads((ROOT / "state" / "strategy_state.json").read_text(encoding="utf-8"))
codes = st["rev"]["codes"]
px = {c: 100000.0 for c in codes}
E = 1e10
per = st["rev"]["weight"] / len(codes) * E
full = {c: int(per // 100000.0) for c in codes}
s1 = copy.deepcopy(st)
s1["rebalance"] = True
r = po.plan(s1, full, E, px, 1e8)
check("리밸런싱 날 다시 돌아도 다 산 뒤엔 주문 0건", len(r["orders"]) == 0)

# 다음 날(주중): 대부분 팔려 있으면 역추세 몫만 목표까지 다시 삼, 파는 주문은 없음
s2 = copy.deepcopy(st)
s2["rebalance"] = False
s2["for_date"] = "2026-11-12"
s2["dividend"] = {"ok": True, "events": []}
held = {c: 0 for c in codes}
held[codes[0]] = full[codes[0]]             # 하나는 그대로
held[codes[1]] = int(full[codes[1]] * 0.8)  # 80% — 70% 위라 그대로
held[codes[2]] = int(full[codes[2]] * 0.5)  # 50% — 보충
r = po.plan(s2, {k: v for k, v in held.items() if v}, E, px, 1e8)
buys = {o["symbol"] for o in r["orders"] if o["side"] == "buy"}
check("주중 보충: 70% 아래 종목만 삼", buys == set(codes[2:]))
check("주중 보충: 파는 주문 없음", not any(o["side"] == "sell" for o in r["orders"]))
check("보충 주문 이유에 '역추세 몫 보충'", all("역추세 몫 보충" in o["note"] for o in r["orders"]))
q2 = sum(o["qty"] for o in r["orders"] if o["symbol"] == codes[2])
check("보충은 목표 수량까지", q2 + held[codes[2]] == full[codes[2]])

# 배당락 전날로 팔아 둔 종목은 배당락일 전엔 보충하지 않음
r = po.plan(s2, {}, E, px, 1e8, div_sold={codes[3]: {"ex_date": "2026-11-13"}})
check("배당 때문에 판 종목은 배당락일 전 보충 안 함", codes[3] not in {o["symbol"] for o in r["orders"]})
r = po.plan(s2, {}, E, px, 1e8, div_sold={codes[3]: {"ex_date": "2026-11-12"}})
check("배당락일에는 한 번만 다시 삼 (보충·배당 재매수 중복 없음)",
      sum(1 for o in r["orders"] if o["symbol"] == codes[3] and o["side"] == "buy") == 1 or
      sum(o["qty"] for o in r["orders"] if o["symbol"] == codes[3]) == full[codes[3]])
# 같은 날 되돌리기 차단: 서버 최근 체결(fills, ts=ms)에서 오늘 한 거래를 읽는지
import datetime as _dt  # noqa: E402
import execute_plan as ep  # noqa: E402
_K = _dt.timezone(_dt.timedelta(hours=9))
_ms = lambda y, m, d, h: int(_dt.datetime(y, m, d, h, tzinfo=_K).timestamp() * 1000)  # noqa: E731
_orig = ep.STATE
with tempfile.TemporaryDirectory() as d:
    ep.STATE = Path(d)
    (ep.STATE / "portfolio.json").write_text(json.dumps({"fills": [
        {"symbol": "000150", "side": "buy", "ts": _ms(2026, 11, 12, 14)},
        {"symbol": "005930", "side": "sell", "ts": _ms(2026, 11, 11, 15)}]}), encoding="utf-8")
    td = ep.traded_today("2026-11-12")
ep.STATE = _orig
check("오늘 산 종목을 '오늘 거래'로 읽음", ("000150", "buy") in td)
check("어제 거래는 오늘로 안 셈", ("005930", "sell") not in td)
print(f"{ok} 통과 · {bad} 실패")
sys.exit(1 if bad else 0)
