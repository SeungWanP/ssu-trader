"""
3주(15 거래일) 백테스트 — 대회 남은 기간(11/11~11/30) 하나만 보고 '절대 수익률'을 최대로 할 전략 찾기.

  python tools/backtest_3w.py            # 시세 받기 → report/backtest_3w.md (PC: yfinance 필요)
  python tools/backtest_3w.py --cached

backtest_multi.py 의 시뮬레이터·비용·청산·펀딩 규칙을 그대로 쓰고, 평가만 다르다:
  · 과거의 모든 15거래일 구간(2거래일 간격)을 처음부터 새로 시작 — 원화로 들어가는 환전비용을 구간마다 부과
  · 평균만이 아니라 중앙값, 이길 확률, +5%/+10% 넘길 확률, 하위 5%, 최악을 함께 본다
  · '지금과 비슷한 장'(코스피 급락·하락장, 비트코인 50일선 아래)에서 시작한 구간만 따로 본다
  · 2025년 이후 구간만 따로 본다 (최근 시장)
"""
from __future__ import annotations

import datetime as dt
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import backtest_multi as bm  # noqa: E402

L15, STEP = 15, 2
FEE = bm.FEE
FXC = {("K", "N"): 0.009, ("K", "B"): 0.0105, ("N", "B"): 0.0015}


def fxcost(a, b):
    if a == b:
        return 0.0
    return FXC.get((a, b)) or FXC.get((b, a)) or 0.0


def run(D, HL, FUND, cfg, Engine, end):
    ser = lambda s: {d: v for d, v in (D.get(s) or {}).items() if d < end}  # noqa: E731
    NAN = bm.NAN
    # ── 코스피 ──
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

    def k_mom_score(s, j):
        p = KS.P[s]
        if j < 130 or p[j] != p[j] or p[j - 126] != p[j - 126]:
            return None
        return ((p[j] / p[j - 63] - 1) + (p[j] / p[j - 126] - 1)) / 2 / bm.vol(KS.R[s], 63, j)

    def k_mom_ok(s, j):
        m20, m60 = KS.MA(s, 20)[j], KS.MA(s, 60)[j]
        return KS.P[s][j] > m60 and m20 > m60

    def k_rev_score(s, j):
        p = KS.P[s]
        if j < 22 or p[j] != p[j] or p[j - 21] != p[j - 21]:
            return None
        return -(p[j] / p[j - 21] - 1)

    S = {}   # 이름 → (원화 곡선, 시장 K/N/B/F)
    S["코스피 적응형 (지금 전략의 80% 몫)"] = (krw(EV, [kad[d] for d in EV], False), "K")
    S["코스피 지수 보유"] = (krw(kcal, bm.hold(KS, "KS11", 0.0), False), "K")
    for N in (3, 5, 10):
        S[f"코스피 모멘텀 {N}종목 100% (지수 60일선 필터)"] = (krw(kcal, bm.xs_mom(KS, lambda i: kcodes, "KS11", 60, N, 1.0, FEE["kospi"], k_mom_score, k_mom_ok, confirm=3), False), "K")
    S["코스피 모멘텀 5종목 100% (필터 없음)"] = (krw(kcal, bm.xs_mom(KS, lambda i: kcodes, "UP", 2, 5, 1.0, FEE["kospi"], k_mom_score, k_mom_ok), False), "K")
    for N in (5, 10):
        S[f"코스피 역추세 {N}종목 100%"] = (krw(kcal, bm.xs_mom(KS, lambda i: kcodes, "UP", 2, N, 1.0, FEE["kospi"], k_rev_score, lambda s, j: True), False), "K")

    # ── 나스닥 ──
    NQ = [s for s in D if D.get(s) and "." not in s and not s.startswith("^") and "-" not in s and s != "KRW=X"]
    ucal = sorted(ser("^NDX"))
    US = bm.Market(ucal, {**{s: ser(s) for s in NQ}, "NDX": ser("^NDX"), "UP": {d: float(i + 1) for i, d in enumerate(ucal)}})

    def nq_score(s, j):
        p = US.P[s]
        if j < 127 or p[j] != p[j] or p[j - 126] != p[j - 126] or p[j - 126] <= 0:
            return None
        return ((p[j] / p[j - 63] - 1) + (p[j] / p[j - 126] - 1)) / 2 / bm.vol(US.R[s], 63, j)

    def nq_ok(s, j):
        m20, m60 = US.MA(s, 20)[j], US.MA(s, 60)[j]
        return US.P[s][j] > m60 and m20 > m60

    S["나스닥100 보유"] = (krw(ucal, bm.hold(US, "NDX", FEE["us"]), True), "N")
    for N in (3, 5, 10):
        S[f"나스닥 모멘텀 {N}종목 100% (지수 60일선 필터)"] = (krw(ucal, bm.xs_mom(US, lambda i: NQ, "NDX", 60, N, 1.0, FEE["us"], nq_score, nq_ok, confirm=3), True), "N")
    S["나스닥 모멘텀 5종목 100% (필터 없음)"] = (krw(ucal, bm.xs_mom(US, lambda i: NQ, "UP", 2, 5, 1.0, FEE["us"], nq_score, nq_ok), True), "N")
    S["나스닥 롱숏 (상승장 상위5 롱 · 하락장 하위5 숏 50%)"] = (krw(ucal, bm.xs_mom(US, lambda i: NQ, "NDX", 60, 5, 1.0, FEE["us"], nq_score, nq_ok, short=0.5, confirm=3), True), "N")

    # ── 코인 ──
    allc = sorted({c for v in bm.POINT_IN_TIME.values() for c in v.split()} | set(bm.SERVER_COINS))
    ccal = sorted(d for d in ser("BTC-USD") if d >= "2017-06-01")
    CO = bm.Market(ccal, {bm.ytk(c): ser(bm.ytk(c)) for c in allc if D.get(bm.ytk(c))})
    years = [int(d[:4]) for d in ccal]
    pit = {y: [bm.ytk(c) for c in v.split() if bm.ytk(c) in CO.P] for y, v in bm.POINT_IN_TIME.items()}
    B = "BTC-USD"

    def c_score(s, j):
        p = CO.P[s]
        if j < 64 or p[j] != p[j] or p[j - 30] != p[j - 30]:
            return None
        return (p[j] / p[j - 30] - 1) / bm.vol(CO.R[s], 30, j)

    def c_ok(s, j):
        m = CO.MA(s, 20)[j]
        return m == m and CO.P[s][j] > m

    S["비트코인 보유"] = (krw(ccal, bm.hold(CO, B, FEE["coin"]), True), "B")
    S["비트코인 50일선 추세 100%"] = (krw(ccal, bm.trend(CO, B, 50, FEE["coin"], confirm=1), True), "B")
    S["비트코인 20일선 추세 100%"] = (krw(ccal, bm.trend(CO, B, 20, FEE["coin"], confirm=1), True), "B")
    S["코인 모멘텀 3종목 100% (그해 상위20, BTC 50일선 필터)"] = (krw(ccal, bm.xs_mom(CO, lambda i: pit.get(years[i], pit[2018]), B, 50, 3, 1.0, FEE["coin"], c_score, c_ok), True), "B")

    # ── 무기한 선물 (실제 펀딩비, 장중 청산) ──
    def fund(a, t):
        return FUND.get(a, {}).get(ccal[t], bm.FUND_DEFAULT)
    hl = {}
    for c in bm.PERPS:
        s = bm.ytk(c)
        if s in HL and s in CO.P:
            hi, lo = bm.ffill(ccal, HL[s]["h"]), bm.ffill(ccal, HL[s]["l"])
            pc = CO.P[s]
            hl[s] = ([0.0] + [max(0.0, hi[t] / pc[t - 1] - 1) if pc[t - 1] == pc[t - 1] and hi[t] == hi[t] else 0.0 for t in range(1, len(ccal))],
                     [0.0] + [max(0.0, 1 - lo[t] / pc[t - 1]) if pc[t - 1] == pc[t - 1] and lo[t] == lo[t] else 0.0 for t in range(1, len(ccal))])

    def adverse(a, t, side):
        h = hl.get(a)
        return 0.0 if h is None else (h[1][t] if side > 0 else h[0][t])
    for L in (1, 2, 3):
        S[f"BTC 선물 50일선 롱숏 {L}배"] = (krw(ccal, bm.fut_trend(CO, [B], L, 50, fund, adverse), True), "F")
    S["BTC 선물 20일선 롱숏 2배"] = (krw(ccal, bm.fut_trend(CO, [B], 2, 20, fund, adverse), True), "F")

    # ── 시장 갈아타기: 매주 코스피·나스닥100·비트코인 중 최근 수익률(원화) 1등에 100%, 다 마이너스면 현금 ──
    kp, np_, bp = (bm.asof(kcal, KS.P["KS11"]), bm.asof(ucal, US.P["NDX"]), bm.asof(ccal, CO.P[B]))
    px = {"K": [kp(d) for d in EV], "N": [np_(d) * fx(d) for d in EV], "B": [bp(d) * fx(d) for d in EV]}
    wk = bm.weekly(EV)
    fee = {"K": FEE["kospi"], "N": FEE["us"], "B": FEE["coin"]}

    def switcher(look):
        eq, held, cur, V = [1.0], None, "K", 1.0      # held: 보유 시장(None=현금), cur: 지금 가진 통화
        for t in range(1, len(EV)):
            if held:
                V *= px[held][t] / px[held][t - 1]
            if wk[t] and t > look + 1:
                mom = {m: px[m][t - 1] / px[m][t - 1 - look] - 1 for m in px}
                best = max(mom, key=mom.get)
                want = best if mom[best] > 0 else None
                if want != held:
                    if held:
                        V *= 1 - fee[held]
                    if want:
                        V *= (1 - fxcost(cur, want)) * (1 - fee[want])
                        cur = want
                    held = want
            eq.append(V)
        return eq
    S["시장 갈아타기 (최근 1달 1등 시장)"] = (switcher(21), "K")
    S["시장 갈아타기 (최근 3달 1등 시장)"] = (switcher(63), "K")

    # ── 15거래일 구간 평가 ──
    FXIN = {"K": 0.0, "N": 0.009, "B": 0.0105, "F": 0.0105}
    bmap = bm.asof(ccal, CO.P[B])
    bma = bm.asof(ccal, CO.MA(B, 50))
    btc_below = {d: bmap(d) < bma(d) for d in EV}

    def stats(parts, keep):
        rs = []
        for s in range(1, len(EV) - L15, STEP):
            if not keep(EV[s]):
                continue
            path = [0.0] * (L15 + 1)
            for e, w, fxin in parts:
                a = e[s - 1]
                for j in range(L15 + 1):
                    path[j] += w * (1 - fxin) * (e[s - 1 + j] / a if a > 0 else 0.0)
            pk, mdd = path[0], 0.0
            for v in path:
                pk = max(pk, v)
                mdd = max(mdd, 1 - v / pk) if pk > 0 else 1.0
            rs.append((path[-1] - 1, mdd))
        if len(rs) < 5:
            return None
        r = sorted(x[0] for x in rs)
        n = len(r)
        return {"n": n, "mean": sum(r) / n, "median": r[n // 2], "pos": sum(x > 0 for x in r) / n,
                "p5u": sum(x > 0.05 for x in r) / n, "p10u": sum(x > 0.10 for x in r) / n,
                "p5": r[int(n * 0.05)], "worst": r[0], "best": r[-1], "loss10": sum(x < -0.10 for x in r) / n,
                "mdd": sum(x[1] for x in rs) / n}

    conds = {"전체 (2018~)": lambda d: True, "2025년 이후": lambda d: d >= "2025-01-01",
             "코스피 급락·하락장": lambda d: kreg.get(d) in ("CRASH", "BEAR"),
             "비트코인 50일선 아래": lambda d: btc_below.get(d, False),
             "지금과 비슷 (코스피 급락·하락 + BTC 50일선 아래)": lambda d: kreg.get(d) in ("CRASH", "BEAR") and btc_below.get(d, False)}
    combos = {
        "지금 전략: 코스피 적응형 80 + 비트코인 50일선 20": [("코스피 적응형 (지금 전략의 80% 몫)", .8), ("비트코인 50일선 추세 100%", .2)],
        "코스피 모멘텀5 50 + 나스닥 모멘텀5 50": [("코스피 모멘텀 5종목 100% (지수 60일선 필터)", .5), ("나스닥 모멘텀 5종목 100% (지수 60일선 필터)", .5)],
        "나스닥 모멘텀5 50 + 비트코인 50일선 50": [("나스닥 모멘텀 5종목 100% (지수 60일선 필터)", .5), ("비트코인 50일선 추세 100%", .5)],
        "코스피 적응형 50 + BTC 선물 50일선 2배 50": [("코스피 적응형 (지금 전략의 80% 몫)", .5), ("BTC 선물 50일선 롱숏 2배", .5)],
    }
    rows = {}
    for n, (e, mk) in S.items():
        rows[n] = {"market": mk, **{c: stats([(e, 1.0, FXIN[mk])], f) for c, f in conds.items()}}
    for n, parts in combos.items():
        P = [(S[x][0], w, FXIN[S[x][1]]) for x, w in parts]
        rows[n] = {"market": "mix", **{c: stats(P, f) for c, f in conds.items()}}

    # ── 지금 신호 (마지막 거래일 종가 기준) ──
    i = len(kcal) - 1
    now = {"date": kcal[-1], "kospi_regime": kreg[kcal[-1]], "kospi": KS.P["KS11"][i], "kospi_ma60": KS.MA("KS11", 60)[i],
           "ndx": US.P["NDX"][-1], "ndx_ma60": US.MA("NDX", 60)[-1], "btc": CO.P[B][-1], "btc_ma50": CO.MA(B, 50)[-1],
           "btc_ma20": CO.MA(B, 20)[-1], "usdkrw": fx(kcal[-1])}
    jk, ju, jc = len(kcal) - 1, len(ucal) - 1, len(ccal) - 1
    now["kospi_mom_top"] = [s for v, s in sorted(((k_mom_score(s, jk) or -9, s) for s in kcodes), reverse=True) if k_mom_ok(s, jk)][:5]
    now["kospi_rev_top"] = [s for v, s in sorted(((k_rev_score(s, jk) or -9, s) for s in kcodes), reverse=True)][:5]
    now["nq_mom_top"] = [s for v, s in sorted(((nq_score(s, ju) or -9, s) for s in NQ), reverse=True) if nq_ok(s, ju)][:5]
    now["coin_mom_top"] = [s for v, s in sorted(((c_score(s, jc) or -9, s) for s in pit.get(2026, [])), reverse=True) if c_ok(s, jc)][:3]
    mom21 = {m: px[m][-1] / px[m][-22] - 1 for m in px}
    mom63 = {m: px[m][-1] / px[m][-64] - 1 for m in px}
    now["market_mom_21"], now["market_mom_63"] = mom21, mom63
    last15 = {n: (e[-1] / e[-16] - 1) if e[-16] > 0 else -1.0 for n, (e, mk) in S.items()}
    return {"period": [EV[0], EV[-1]], "rows": rows, "now": now, "last15": last15, "conds": list(conds)}


def pct(x):
    return "—" if x is None else f"{x*100:+.1f}%"


def report(res):
    L = ["# 3주(15거래일) 백테스트 — 11/11~11/30 절대 수익률용", "",
         f"평가 {res['period'][0]} ~ {res['period'][1]} · 15거래일 구간을 2일 간격으로 처음부터 시작 · 원화 기준 · 매매·환전·펀딩 비용 포함 · 선물은 장중 청산", ""]
    for c in res["conds"]:
        L += [f"## {c}", "", "| 전략 | 구간 수 | 평균 | 중앙값 | 이길 확률 | +5% 넘을 확률 | +10% 넘을 확률 | −10% 넘게 잃을 확률 | 하위 5% | 최악 | 최고 |",
              "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
        rows = [(n, r[c]) for n, r in res["rows"].items() if r[c]]
        for n, x in sorted(rows, key=lambda t: -t[1]["mean"]):
            L.append(f"| {n} | {x['n']} | {pct(x['mean'])} | {pct(x['median'])} | {x['pos']*100:.0f}% | {x['p5u']*100:.0f}% | {x['p10u']*100:.0f}% | "
                     f"{x['loss10']*100:.0f}% | {pct(x['p5'])} | {pct(x['worst'])} | {pct(x['best'])} |")
        L.append("")
    n = res["now"]
    L += ["## 지금 신호", "", f"- {n['date']} 종가: 코스피 {n['kospi']:,.0f} (60일선 {n['kospi_ma60']:,.0f}) · 국면 {n['kospi_regime']}",
          f"- 나스닥100 {n['ndx']:,.0f} (60일선 {n['ndx_ma60']:,.0f}) · 비트코인 {n['btc']:,.0f} (50일선 {n['btc_ma50']:,.0f}, 20일선 {n['btc_ma20']:,.0f}) · 원달러 {n['usdkrw']:,.1f}",
          "- 최근 1달 시장 수익률(원화): " + ", ".join(f"{k} {pct(v)}" for k, v in n["market_mom_21"].items()),
          "- 최근 3달: " + ", ".join(f"{k} {pct(v)}" for k, v in n["market_mom_63"].items()),
          f"- 코스피 모멘텀 상위: {n['kospi_mom_top']} · 역추세 상위: {n['kospi_rev_top']}",
          f"- 나스닥 모멘텀 상위: {n['nq_mom_top']} · 코인 모멘텀 상위: {n['coin_mom_top']}", "",
          "## 최근 15거래일 실제 성과 (참고)", ""] + [f"- {k}: {pct(v)}" for k, v in sorted(res["last15"].items(), key=lambda t: -t[1])]
    return "\n".join(L) + "\n"


def main():
    import argparse
    ROOT = Path(__file__).resolve().parents[1]
    from strategy_engine import Engine, load_config
    ap = argparse.ArgumentParser()
    ap.add_argument("--cached", action="store_true")
    a = ap.parse_args()
    cache = ROOT / "data" / "multi_prices.json"
    if a.cached and cache.exists():
        D, HL, FUND = json.loads(cache.read_text(encoding="utf-8"))
    else:
        D, HL, FUND = bm._download()
        cache.parent.mkdir(exist_ok=True)
        cache.write_text(json.dumps([D, HL, FUND]), encoding="utf-8")
    res = run(D, HL, FUND, load_config(), Engine, (dt.date.today() + dt.timedelta(days=1)).isoformat())
    (ROOT / "report" / "backtest_3w.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    (ROOT / "report" / "backtest_3w.md").write_text(report(res), encoding="utf-8")
    print("→ report/backtest_3w.md")


if __name__ == "__main__":
    main()
