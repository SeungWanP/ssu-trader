"""
막바지 레버리지 백테스트 — 대회 마지막 며칠만 BTC 무기한 선물(격리 증거금)에 일부를 넣으면 어떻게 되나.

  python tools/backtest_endgame.py --cached     # backtest_multi 와 같은 시세 캐시(data/multi_prices.json) 사용

과거 모든 날을 '막바지 시작일'로 놓고 N일(달력 기준, 코인은 24시간) 동안:
  · 시작할 때 KRW→USDT 환전 1.05%, 진입·청산 수수료 0.07%씩
  · 방향: 50일선/20일선 위면 롱, 아래면 숏 (매일 다시 보고 바뀌면 뒤집음) · 또는 롱만
  · 격리 증거금: 잃을 수 있는 최대는 넣은 증거금. 장중 고가·저가가 청산선을 건드리면 그 증거금은 0
  · 펀딩비: 바이낸스 실제 기록 (롱이 내고 숏이 받음)
결과는 '그 몫(증거금) 기준' 수익률. 총자산 영향 = 비중 × 이 수익률.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import backtest_multi as bm  # noqa: E402

FEE, FX, MM = 0.0007, 0.0105, 0.004


def one(P, H, Lo, F, ma, s, days, L, mode):
    """시작일 s 부터 days 일. 돌려주는 것: (증거금 기준 수익률, 청산됐나)."""
    V = 1 - FX
    side = 0
    for t in range(s, s + days + 1):
        if t > s:                                          # 하루 지나며 손익·청산·펀딩
            if side:
                adv = (1 - Lo[t] / P[t - 1]) if side > 0 else (H[t] / P[t - 1] - 1)
                if adv >= 1 / L - MM:
                    return -1.0, True
                V *= 1 + side * L * (P[t] / P[t - 1] - 1) - side * L * F(t)
                if V <= 0:
                    return -1.0, True
        if t == s + days:
            break
        m = ma[t]                                          # 오늘 종가로 방향 정하고 종가에 체결
        want = 1 if mode == "long" else (0 if m != m else (1 if P[t] > m else -1))
        if want != side:
            V *= 1 - FEE * L * (abs(want - side))
            side = want
    V *= 1 - FEE * L * abs(side)                           # 마지막에 청산
    return V - 1, False


def run(D, HL, FUND, end, starts_from="2019-09-15"):
    ser = lambda s: {d: v for d, v in (D.get(s) or {}).items() if d < end}  # noqa: E731
    B = "BTC-USD"
    cal = sorted(d for d in ser(B) if d >= "2017-06-01")
    P = bm.ffill(cal, ser(B))
    H = bm.ffill(cal, HL[B]["h"])
    Lo = bm.ffill(cal, HL[B]["l"])
    fund = FUND.get(B, {})
    F = lambda t: fund.get(cal[t], bm.FUND_DEFAULT)  # noqa: E731
    MA = {n: bm.ma(P, n) for n in (20, 50)}
    out = {}
    for days in (5, 7, 10):
        for L in (2, 3, 5):
            for mode, n in (("ls", 50), ("ls", 20), ("long", 50)):
                name = f"{days}일 · {L}배 · " + ("롱만" if mode == "long" else f"{n}일선 롱숏")
                res = {"all": [], "below50": [], "y2025": []}
                for s in range(60, len(cal) - days - 1):
                    if cal[s] < starts_from:
                        continue
                    r, liq = one(P, H, Lo, F, MA[n], s, days, L, mode)
                    res["all"].append((r, liq))
                    if P[s] < MA[50][s]:
                        res["below50"].append((r, liq))
                    if cal[s] >= "2025-01-01":
                        res["y2025"].append((r, liq))
                out[name] = {k: summ(v) for k, v in res.items()}
    i = len(cal) - 1
    now = {"date": cal[i], "btc": P[i], "ma20": MA[20][i], "ma50": MA[50][i]}
    return {"rows": out, "now": now}


def summ(v):
    if not v:
        return None
    r = sorted(x[0] for x in v)
    n = len(r)
    return {"n": n, "mean": sum(r) / n, "median": r[n // 2], "pos": sum(x > 0 for x in r) / n,
            "p20": sum(x > 0.2 for x in r) / n, "p50": sum(x > 0.5 for x in r) / n,
            "liq": sum(1 for x in v if x[1]) / n, "p10": r[int(n * 0.1)], "worst": r[0], "best": r[-1]}


if __name__ == "__main__":
    ROOT = Path(__file__).resolve().parents[1]
    D, HL, FUND = json.loads((ROOT / "data" / "multi_prices.json").read_text(encoding="utf-8"))
    import datetime as dt
    res = run(D, HL, FUND, (dt.date.today() + dt.timedelta(days=1)).isoformat())
    for k, v in res["rows"].items():
        a = v["below50"]
        print(f"{k:<24} 평균 {a['mean']*100:+6.1f}%  중앙 {a['median']*100:+6.1f}%  이길 {a['pos']*100:4.0f}%  청산 {a['liq']*100:4.0f}%")
