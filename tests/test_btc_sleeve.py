"""비트코인 몫 테스트: 신호 정의(백테스트와 같은지)와 주문 계획.  python tests/test_btc_sleeve.py"""
from __future__ import annotations

import datetime as dt
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import backtest_multi as bm  # noqa: E402
from btc_sleeve import signal  # noqa: E402
from plan_orders import plan_btc  # noqa: E402

ok = bad = 0


def check(name, cond):
    global ok, bad
    if cond:
        ok += 1
    else:
        bad += 1
        print("✗", name)


# 1. 신호가 백테스트(backtest_multi.trend, confirm=1)의 보유 여부와 매일 같은지
import random  # noqa: E402
random.seed(5)
d0 = dt.date(2020, 1, 1)
closes, p = {}, 10000.0
for i in range(400):
    p *= 1 + random.gauss(0, 0.03)
    closes[(d0 + dt.timedelta(days=i)).isoformat()] = p
cal = sorted(closes)
M = bm.Market(cal, {"B": closes})
st = {"on": None}
holding = []
for i in range(1, len(cal)):
    on = M.above("B", 50, i, 1)       # i 일 종가에 체결할 때 쓰는 신호 = i-1 일까지
    holding.append(on)
same = 0
for i in range(52, len(cal)):
    s = signal({d: closes[d] for d in cal[:i]}, 50)   # i-1 일까지 완성된 봉
    same += s["on"] == holding[i - 1]
check("신호 = 백테스트 보유 여부", same == len(cal) - 52)

# 2. 주문 계획
E, PX, FX = 100_000_000, 80_000.0, 1450.0
base = {"ok": True, "asof": "2026-11-02", "close": 82000, "ma": 80000, "ma_n": 50, "dist": 0.025, "on": True,
        "flipped": True, "symbol": "BTCUSDT", "band": 0.05, "target_weight": 0.2}
steps, _ = plan_btc(base, 0, 0, E, PX, FX, False, 15_000_000, 20_000_000)
conv = [x for x in steps if x["type"] == "convert"]
buys = [x for x in steps if x["type"] == "spot" and x["side"] == "buy"]
check("진입: 환전 먼저", steps[0]["type"] == "convert")
check("진입: 환전 한 번 ≤ 1,500만원×95%", all(x["amount"] <= 15_000_000 * 0.95 + 10_000 for x in conv))
check("진입: 환전 합계 ≈ 2,000만원 + 1.05%", 20_000_000 < sum(x["amount"] for x in conv) < 20_400_000)
check("진입: 매수 금액 ≈ 2,000만원", abs(sum(x["est_krw"] for x in buys) - 20_000_000) < 20_000)
check("진입: 주문 한 번 ≤ 1,500만원", all(x["est_krw"] <= 15_000_000 for x in buys))
check("진입: note 에 신호", all("50일선" in x["note"] for x in steps))

usdt_enough = 20_000_000 / FX * 1.01
steps, _ = plan_btc(base, 0, usdt_enough, E, PX, FX, False, 15_000_000, 20_000_000)
check("USDT 충분하면 환전 없음", not any(x["type"] == "convert" for x in steps))

q = 20_000_000 / FX / PX
off = {**base, "on": False, "close": 78000, "dist": -0.025, "target_weight": 0.0}
steps, _ = plan_btc(off, q, 0, E, PX, FX, False, 15_000_000, 20_000_000)
check("이탈: 전량 매도, 환전 없음", all(x["side"] == "sell" for x in steps) and abs(sum(x["qty"] for x in steps) - q) < 3e-5)

steps, _ = plan_btc({**base, "flipped": False}, q, 0, E, PX, FX, False, 15_000_000, 20_000_000)
check("보유 중 목표 근처면 거래 없음", steps == [])

q_up = q * 1.4      # 가격 상승으로 28%
steps, skip = plan_btc({**base, "flipped": False}, q_up, 0, E, PX, FX, False, 15_000_000, 20_000_000)
check("비중 초과는 리밸런싱 날까지 기다림", steps == [] and skip)
steps, _ = plan_btc({**base, "flipped": False}, q_up, 0, E, PX, FX, True, 15_000_000, 20_000_000)
check("리밸런싱 날엔 초과분 매도", steps and all(x["side"] == "sell" for x in steps))

steps, skip = plan_btc({**base, "target_weight": None}, q, 0, E, PX, FX, True, 15_000_000, 20_000_000)
check("판단 없으면 거래 안 함", steps == [] and skip)

import btc_sleeve  # noqa: E402
# 11/17: Yahoo 에 어제 봉이 아직 없으면 그 날만 코인베이스로 채움 (기존 날짜는 Yahoo 값 유지)
import datetime as _dt  # noqa: E402
import tempfile as _tf  # noqa: E402
_o = (btc_sleeve.CACHE, btc_sleeve._binance, btc_sleeve._yahoo, btc_sleeve._coinbase)
try:
    btc_sleeve.CACHE = Path(_tf.mkdtemp()) / "c.csv"
    _t = _dt.datetime.now(btc_sleeve.UTC).date()
    _d = lambda k: (_t - _dt.timedelta(days=k)).isoformat()  # noqa: E731
    btc_sleeve._binance = lambda st: (_ for _ in ()).throw(Exception("451"))
    btc_sleeve._yahoo = lambda: {_d(3): 1.0, _d(2): 2.0}
    btc_sleeve._coinbase = lambda days=6: {_d(2): 2.1, _d(1): 3.0}
    _c = btc_sleeve.update()
    check("어제 봉 없으면 코인베이스로 채움", _c.get(_d(1)) == 3.0)
    check("이미 있는 날은 Yahoo 값 유지", _c.get(_d(2)) == 2.0)
finally:
    btc_sleeve.CACHE, btc_sleeve._binance, btc_sleeve._yahoo, btc_sleeve._coinbase = _o

print(f"{ok} 통과 · {bad} 실패")
sys.exit(1 if bad else 0)
