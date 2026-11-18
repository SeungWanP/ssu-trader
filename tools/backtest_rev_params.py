"""
역추세 몫 설정을 논문 기준 후보끼리 비교 — 2b 배분(역추세 25 · 적응형 60 · 비트코인 15) + 막바지 선물로, backtest_options 와 같은 15거래일 구간.

후보 (괄호는 근거)
  A. 21일 · 5종목            지금 설정 (Jegadeesh 1990 의 1개월 반전, 종목 수는 임의)
  B. 5일 · 10종목            Groot·Huij·Zhou: 대형주 100종목, 지난 1주 수익률 하위 10%, 매주 교체 (Lehmann 1990 의 1주 반전)
  C. 21일 · 10종목           Jegadeesh 1990 기간 + 하위 10%
  D. 5일 · 10종목 · 베타 조정 Blitz·van der Grient·Honarvar / Da·Liu·Schaumburg: 시장 움직임을 뺀 '잔차' 반전이 더 오래 살아남음
모두 매주 첫 거래일 교체, 매수만(공매도 불가), 대상은 코스피 101종목.

  python tools/backtest_rev_params.py     # data/multi_prices.json 필요
"""
from __future__ import annotations

import bisect
import datetime as dt
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import backtest_multi as bm  # noqa: E402
from backtest_endgame import one as eg_one  # noqa: E402

L15, STEP, EG_DAYS, EG_W, EG_L = 15, 2, 5, 0.2, 3
MIX = (0.25, 0.6, 0.15)          # 역추세 · 적응형 · 비트코인 (11/10 저녁 (0.25, 0.55, 0.20) 으로 바꿈 — 실행할 때 지정)
VARIANTS = {"A. 21일·5종목 (지금)": (21, 5, False), "B. 5일·10종목 (Groot·Huij·Zhou)": (5, 10, False),
            "C. 21일·10종목 (Jegadeesh 기간)": (21, 10, False), "D. 5일·10종목·베타 조정 (Blitz 외)": (5, 10, True)}


def run(D, HL, FUND, cfg, Engine, end, only=None):
    ser = lambda s: {d: v for d, v in (D.get(s) or {}).items() if d < end}  # noqa: E731
    NAN = bm.NAN
    kcal = sorted(ser("^KS11"))
    kcodes = sorted(k[:-3] for k in D if k.endswith(".KS") and k[:-3] not in cfg.get("universe_exclude", []))
    KS = bm.Market(kcal, {**{c: ser(c + ".KS") for c in kcodes}, "KS11": ser("^KS11"),
                          "UP": {d: float(i + 1) for i, d in enumerate(kcal)}})
    EP = dt.date(1970, 1, 1)
    eng = Engine([(dt.date.fromisoformat(d) - EP).days for d in kcal],
                 [[ser(c + ".KS").get(d, NAN) for d in kcal] for c in kcodes], KS.P["KS11"], cfg)
    RK = eng.run()
    s0 = RK["s0"]
    kad = {kcal[s0 + k]: RK["eq"][k] for k in range(RK["len"])}
    kreg = {kcal[i]: eng.REG[i] for i in range(len(kcal))}
    EV = [d for d in kcal if d >= bm.EV_START and d in kad]
    fxd = ser("KRW=X")
    fxc = sorted(fxd)
    fx = bm.asof(fxc, [fxd[d] for d in fxc])

    def krw(cal, eq, usd):
        g = bm.asof(cal, eq)
        return [g(d) * (fx(d) if usd else 1.0) for d in EV]

    M = KS.P["KS11"]
    T = len(kcal)
    mr = [0.0] + [(M[i] / M[i - 1] - 1) if M[i - 1] == M[i - 1] and M[i] == M[i] and M[i - 1] > 0 else 0.0 for i in range(1, T)]
    beta_cache = {}

    def beta(s, j):
        k = (s, j)
        if k in beta_cache:
            return beta_cache[k]
        p = KS.P[s]
        xs, ys = [], []
        for i in range(max(1, j - 251), j + 1):
            if p[i] == p[i] and p[i - 1] == p[i - 1] and p[i - 1] > 0:
                xs.append(mr[i])
                ys.append(p[i] / p[i - 1] - 1)
        b = 1.0
        if len(xs) > 120:
            mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
            vx = sum((x - mx) ** 2 for x in xs)
            b = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / vx if vx > 0 else 1.0
        beta_cache[k] = b
        return b

    def score_fn(L, adj):
        def f(s, j):
            p = KS.P[s]
            if j < max(L + 1, 22) or p[j] != p[j] or p[j - L] != p[j - L] or p[j - L] <= 0:
                return None
            r = p[j] / p[j - L] - 1
            if adj:
                rm = M[j] / M[j - L] - 1
                r -= beta(s, j) * rm
            return -r
        return f

    revs = {name: krw(kcal, bm.xs_mom(KS, lambda i: kcodes, "UP", 2, N, 1.0, bm.FEE["kospi"], score_fn(L, adj), lambda s, j: True), False)
            for name, (L, N, adj) in VARIANTS.items() if only is None or name in only}
    adapt = krw(EV, [kad[d] for d in EV], False)
    B = "BTC-USD"
    ccal = sorted(d for d in ser(B) if d >= "2017-06-01")
    CO = bm.Market(ccal, {B: ser(B)})
    btc = krw(ccal, bm.trend(CO, B, 50, bm.FEE["coin"], confirm=1), True)
    P = CO.P[B]
    H, Lo = bm.ffill(ccal, HL[B]["h"]), bm.ffill(ccal, HL[B]["l"])
    fund = FUND.get(B, {})
    F = lambda t: fund.get(ccal[t], bm.FUND_DEFAULT)  # noqa: E731
    ma50 = CO.MA(B, 50)
    bmap, bma = bm.asof(ccal, P), bm.asof(ccal, ma50)
    eg_cache = {}

    def eg_ret(d0, d1):
        if (d0, d1) in eg_cache:
            return eg_cache[(d0, d1)]
        i = bisect.bisect_right(ccal, d0) - 1
        days = (dt.date.fromisoformat(d1) - dt.date.fromisoformat(d0)).days
        r = None if (i < 60 or i + days >= len(ccal) or ccal[i] < "2019-09-15") else eg_one(P, H, Lo, F, ma50, i, days, EG_L, "ls")[0]
        eg_cache[(d0, d1)] = r
        return r

    FX_B = 0.0105

    def window(parts, s, endgame):
        def val(j):
            return sum(w * (1 - fxin) * (e[s - 1 + j] / e[s - 1] if e[s - 1] > 0 else 0.0) for e, w, fxin in parts)
        path = [val(j) for j in range(L15 + 1)]
        if not endgame:
            return path[-1] - 1
        k = L15 - EG_DAYS
        r = eg_ret(EV[s - 1 + k], EV[s - 1 + L15])
        if r is None:
            return None
        return path[k] * ((1 - EG_W) * path[-1] / path[k] + EG_W * (1 + r)) - 1

    conds = {"전체 (2018~)": lambda d: True,
             "지금과 비슷 (코스피 급락·하락 + BTC 50일선 아래)": lambda d: kreg.get(d) in ("CRASH", "BEAR") and bmap(d) < bma(d),
             "2026 급락장 (6/22~)": lambda d: d >= "2026-06-22",
             "2025년 이후": lambda d: d >= "2025-01-01"}

    def stats(r):
        n = len(r)
        if n < 5:
            return None
        r = sorted(r)
        mu = sum(r) / n
        sd = (sum((x - mu) ** 2 for x in r) / (n - 1)) ** 0.5
        return {"n": n, "mean": mu, "sharpe_w": mu / sd * (252 / L15) ** 0.5 if sd > 0 else None,
                "p10u": sum(x > 0.10 for x in r) / n, "loss10": sum(x < -0.10 for x in r) / n, "worst": r[0]}

    def daily(parts):
        out = {}
        for c, keep in conds.items():
            rr = [sum(w * (e[t] / e[t - 1] - 1 if e[t - 1] > 0 else 0.0) for e, w, _ in parts)
                  for t in range(1, len(EV)) if keep(EV[t - 1])]
            n = len(rr)
            mu = sum(rr) / n
            sd = (sum((x - mu) ** 2 for x in rr) / (n - 1)) ** 0.5
            v, pk, mdd = 1.0, 1.0, 0.0
            for x in rr:
                v *= 1 + x
                pk = max(pk, v)
                mdd = max(mdd, 1 - v / pk)
            out[c] = {"sharpe": mu / sd * 252 ** 0.5 if sd > 0 else None, "ann_ret": v ** (252 / n) - 1, "mdd": mdd}
        return out

    rows, dly = {}, {}
    for name, rv in revs.items():
        mixes = {name + " — 역추세만 100%": [(rv, 1.0, 0.0)],
                 name + " — 2b 배분": [(rv, MIX[0], 0.0), (adapt, MIX[1], 0.0), (btc, MIX[2], FX_B)]}
        for mk, parts in mixes.items():
            dly[mk] = daily(parts)
            for eg in ((False, True) if "2b" in mk else (False,)):
                key = mk + (" + 막바지" if eg else "")
                rows[key] = {}
                for c, keep in conds.items():
                    rs = [window(parts, s, eg) for s in range(1, len(EV) - L15, STEP) if keep(EV[s])]
                    rows[key][c] = stats([x for x in rs if x is not None])
                s = len(EV) - L15 - 1
                rows[key]["last"] = window(parts, s, eg)
    return {"period": [EV[0], EV[-1]], "conds": list(conds), "rows": rows, "daily": dly}


def pct(x):
    return "—" if x is None else f"{x*100:+.1f}%"


def report(res):
    L = ["# 역추세 몫 설정 비교 — 논문 기준 후보 (15거래일 구간)", "",
         f"평가 {res['period'][0]} ~ {res['period'][1]} · 원화 · 비용·환전 포함 · 코드 `tools/backtest_rev_params.py`", ""]
    for c in res["conds"]:
        L += [f"## {c}", "", "| 후보 | 구간 | 평균 | 3주 샤프 | +10% 넘을 | −10% 넘게 잃을 | 최악 |", "|---|---:|---:|---:|---:|---:|---:|"]
        for k, v in res["rows"].items():
            x = v.get(c)
            if x:
                sw = "—" if x["sharpe_w"] is None else f"{x['sharpe_w']:.2f}"
                L.append(f"| {k} | {x['n']} | {pct(x['mean'])} | {sw} | {x['p10u']*100:.0f}% | {x['loss10']*100:.0f}% | {pct(x['worst'])} |")
        L.append("")
    L += ["## 매일 수익률 샤프 (막바지 없음, 연 환산)", "", "| 후보 | " + " | ".join(res["conds"]) + " |", "|---|" + "---:|" * len(res["conds"])]
    for k, v in res["daily"].items():
        L.append(f"| {k} | " + " | ".join("—" if v[c]["sharpe"] is None else f"{v[c]['sharpe']:.2f} (MDD {v[c]['mdd']*100:.0f}%)" for c in res["conds"]) + " |")
    L += ["", "## 최근 15거래일 실제", ""] + [f"- {k}: {pct(v['last'])}" for k, v in res["rows"].items()]
    return "\n".join(L) + "\n"


if __name__ == "__main__":
    ROOT = Path(__file__).resolve().parents[1]
    from strategy_engine import Engine, load_config
    D, HL, FUND = json.loads((ROOT / "data" / "multi_prices.json").read_text(encoding="utf-8"))
    res = run(D, HL, FUND, load_config(), Engine, (dt.date.today() + dt.timedelta(days=1)).isoformat())
    (ROOT / "report" / "backtest_rev_params.md").write_text(report(res), encoding="utf-8")
    print(report(res))
