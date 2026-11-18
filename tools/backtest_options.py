"""
남은 3주 선택지 3개 비교 — 15거래일 구간, 막바지 선물(마지막 5거래일·총자산 20%·BTC 3배 50일선 롱숏) 있을 때/없을 때.

  1. 수익 최대: 코스피 역추세 5종목 100% (최근 21거래일 가장 많이 빠진 5종목, 매주 교체)
  2. 절충: 역추세 5종목 50% + 지금 전략 50% (= 역추세 50 + 코스피 적응형 40 + 비트코인 50일선 10)
  3. 지키기: 지금 전략 (코스피 적응형 80 + 비트코인 50일선 20)
막바지 선물은 구간의 11번째 거래일부터 끝까지, 총자산의 20% 를 떼어 BTC 무기한 선물 3배(격리)에 넣는다 (backtest_endgame.one 과 같은 규칙).

  python tools/backtest_options.py --cached     # data/multi_prices.json (backtest_multi 와 같은 캐시)
"""
from __future__ import annotations

import datetime as dt
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import backtest_multi as bm  # noqa: E402
from backtest_endgame import one as eg_one  # noqa: E402

L15, STEP, EG_DAYS, EG_W, EG_L = 15, 2, 5, 0.2, 3


def run(D, HL, FUND, cfg, Engine, end):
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

    def rev_score(s, j):
        p = KS.P[s]
        if j < 22 or p[j] != p[j] or p[j - 21] != p[j - 21]:
            return None
        return -(p[j] / p[j - 21] - 1)

    rev5 = krw(kcal, bm.xs_mom(KS, lambda i: kcodes, "UP", 2, 5, 1.0, bm.FEE["kospi"], rev_score, lambda s, j: True), False)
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
    import bisect

    def eg_ret(d0, d1):
        """막바지 몫(증거금 기준) 수익률: 한국 날짜 d0 종가 진입 → d1 종가. 데이터 없으면 None."""
        i = bisect.bisect_right(ccal, d0) - 1
        days = (dt.date.fromisoformat(d1) - dt.date.fromisoformat(d0)).days
        if i < 60 or i + days >= len(ccal) or ccal[i] < "2019-09-15":
            return None
        return eg_one(P, H, Lo, F, ma50, i, days, EG_L, "ls")[0]

    FX_B = 0.0105
    OPT = {
        "1. 수익 최대: 역추세 5종목 100%": [(rev5, 1.0, 0.0)],
        "2. 절충: 역추세 50 + 지금 전략 50": [(rev5, 0.5, 0.0), (adapt, 0.4, 0.0), (btc, 0.1, FX_B)],
        "2b. 역추세 25 + 이전 전략 75": [(rev5, 0.25, 0.0), (adapt, 0.6, 0.0), (btc, 0.15, FX_B)],
        "3. 지키기: 지금 전략 (적응형 80 + BTC 20)": [(adapt, 0.8, 0.0), (btc, 0.2, FX_B)],
    }
    bmap, bma = bm.asof(ccal, P), bm.asof(ccal, ma50)

    def window(parts, s, endgame):
        def val(j):
            return sum(w * (1 - fxin) * (e[s - 1 + j] / e[s - 1] if e[s - 1] > 0 else 0.0) for e, w, fxin in parts)
        path = [val(j) for j in range(L15 + 1)]
        if not endgame:
            return path[-1] - 1, path
        k = L15 - EG_DAYS
        r = eg_ret(EV[s - 1 + k], EV[s - 1 + L15])
        if r is None:
            return None, None
        vk = path[k]
        tail = [vk * ((1 - EG_W) * path[j] / path[k] + EG_W * 1.0) for j in range(k, L15 + 1)]
        tail[-1] = vk * ((1 - EG_W) * path[-1] / path[k] + EG_W * (1 + r))
        return tail[-1] - 1, path[:k] + tail

    conds = {"전체 (2018~)": lambda d: True,
             "지금과 비슷 (코스피 급락·하락 + BTC 50일선 아래)": lambda d: kreg.get(d) in ("CRASH", "BEAR") and bmap(d) < bma(d),
             "2026 급락장 (6/22~)": lambda d: d >= "2026-06-22",
             "2025년 이후": lambda d: d >= "2025-01-01"}
    rows = {}
    for name, parts in OPT.items():
        for eg in (False, True):
            key = name + (" + 막바지 선물" if eg else "")
            rows[key] = {}
            for c, keep in conds.items():
                rs = []
                for s in range(1, len(EV) - L15, STEP):
                    if not keep(EV[s]):
                        continue
                    r, path = window(parts, s, eg)
                    if r is None:
                        continue
                    pk, mdd = path[0], 0.0
                    for v in path:
                        pk = max(pk, v)
                        mdd = max(mdd, 1 - v / pk) if pk > 0 else 1.0
                    rs.append((r, mdd))
                if len(rs) < 5:
                    rows[key][c] = None
                    continue
                r = sorted(x[0] for x in rs)
                n = len(r)
                mu = sum(r) / n
                sd = (sum((x - mu) ** 2 for x in r) / (n - 1)) ** 0.5
                rows[key][c] = {"n": n, "mean": mu, "std": sd, "sharpe_w": mu / sd * (252 / L15) ** 0.5 if sd > 0 else None, "median": r[n // 2], "pos": sum(x > 0 for x in r) / n,
                                "p5u": sum(x > 0.05 for x in r) / n, "p10u": sum(x > 0.10 for x in r) / n,
                                "loss5": sum(x < -0.05 for x in r) / n, "loss10": sum(x < -0.10 for x in r) / n,
                                "p5": r[int(n * 0.05)], "worst": r[0], "best": r[-1], "mdd": sum(x[1] for x in rs) / n}
            s = len(EV) - L15 - 1
            r_last, _ = window(parts, s, eg) if s > 0 else (None, None)
            rows[key]["last"] = {"from": EV[s - 1], "to": EV[-1], "ret": r_last}
    daily = {}
    for name, parts in OPT.items():
        daily[name] = {}
        for c, keep in conds.items():
            rr = []
            for t in range(1, len(EV)):
                if not keep(EV[t - 1]):
                    continue
                rr.append(sum(w * (e[t] / e[t - 1] - 1 if e[t - 1] > 0 else 0.0) for e, w, _ in parts))
            n = len(rr)
            if n < 20:
                daily[name][c] = None
                continue
            mu = sum(rr) / n
            sd = (sum((x - mu) ** 2 for x in rr) / (n - 1)) ** 0.5
            v, pk, mdd = 1.0, 1.0, 0.0
            for x in rr:
                v *= 1 + x
                pk = max(pk, v)
                mdd = max(mdd, 1 - v / pk)
            daily[name][c] = {"n": n, "sharpe": mu / sd * 252 ** 0.5 if sd > 0 else None, "ann_ret": v ** (252 / n) - 1,
                              "ann_vol": sd * 252 ** 0.5, "mdd": mdd}
    return {"period": [EV[0], EV[-1]], "rows": rows, "conds": list(conds), "daily": daily,
            "now": {"date": EV[-1], "regime": kreg[EV[-1]], "btc": P[-1], "btc_ma50": ma50[-1]}}


def pct(x):
    return "—" if x is None else f"{x*100:+.1f}%"


def report(res):
    L = ["# 남은 3주 선택지 3개 비교 (15거래일 구간)", "",
         f"평가 {res['period'][0]} ~ {res['period'][1]} · 15거래일 구간 2일 간격 · 원화 · 비용·환전 포함 · "
         "막바지 선물 = 마지막 5거래일 동안 총자산 20% 를 BTC 3배 50일선 롱숏(격리, 실제 펀딩·장중 청산)", ""]
    for c in res["conds"]:
        L += [f"## {c}", "", "| 선택지 | 구간 | 평균 | 3주 샤프 | 중앙값 | 이길 확률 | +5% 넘을 | +10% 넘을 | −5% 넘게 잃을 | −10% 넘게 잃을 | 하위 5% | 최악 | 최고 | 평균 MDD |",
              "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
        for k, v in res["rows"].items():
            x = v.get(c)
            if not x:
                continue
            sw = "—" if x.get("sharpe_w") is None else f"{x['sharpe_w']:.2f}"
            L.append(f"| {k} | {x['n']} | {pct(x['mean'])} | {sw} | {pct(x['median'])} | {x['pos']*100:.0f}% | {x['p5u']*100:.0f}% | "
                     f"{x['p10u']*100:.0f}% | {x['loss5']*100:.0f}% | {x['loss10']*100:.0f}% | {pct(x['p5'])} | {pct(x['worst'])} | "
                     f"{pct(x['best'])} | {x['mdd']*100:.1f}% |")
        L.append("")
    L += ["## 매일 수익률로 본 샤프 비율 (막바지 선물 없음, 연 환산)", "",
          "| 선택지 | " + " | ".join(res["conds"]) + " |", "|---|" + "---:|" * len(res["conds"])]
    for k, v in res["daily"].items():
        cells = []
        for c in res["conds"]:
            x = v.get(c)
            cells.append("—" if not x or x["sharpe"] is None else f"{x['sharpe']:.2f} (연 {x['ann_ret']*100:+.0f}%, 변동성 {x['ann_vol']*100:.0f}%, MDD {x['mdd']*100:.0f}%)")
        L.append(f"| {k} | " + " | ".join(cells) + " |")
    L += ["", "- '지금과 비슷' 열은 그 조건인 날의 다음 날 수익률만 이어 붙인 것 (연 수익률·MDD 는 참고용)", ""]
    k0 = next(iter(res["rows"].values()))["last"]
    L += [f"## 최근 15거래일 실제 ({k0['from']} 종가 → {k0['to']} 종가)", ""]
    L += [f"- {k}: {pct(v['last']['ret'])}" for k, v in res["rows"].items()]
    n = res["now"]
    L += ["", f"지금: {n['date']} 코스피 국면 {n['regime']} · BTC {n['btc']:,.0f} (50일선 {n['btc_ma50']:,.0f})"]
    return "\n".join(L) + "\n"


if __name__ == "__main__":
    ROOT = Path(__file__).resolve().parents[1]
    from strategy_engine import Engine, load_config
    D, HL, FUND = json.loads((ROOT / "data" / "multi_prices.json").read_text(encoding="utf-8"))
    res = run(D, HL, FUND, load_config(), Engine, (dt.date.today() + dt.timedelta(days=1)).isoformat())
    (ROOT / "report" / "backtest_options.md").write_text(report(res), encoding="utf-8")
    print(report(res))
