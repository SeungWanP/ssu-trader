"""
비트코인 추세 기간(N일선) 비교 — 사전 등록 6(report/preregistration_btc_ma.md, 커밋 12ead96) 그대로 (2026-11-16).
  python tools/backtest_btc_ma.py → report/backtest_btc_ma.md
"""
from __future__ import annotations

import datetime as dt
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import backtest_multi as bm  # noqa: E402
from backtest_endgame_grid import FXC, download  # noqa: E402

WIN, BLOCK, NB = 21, 22, 5000
NS_ = (10, 20, 30, 50, 75, 100, 150, 200)


def main() -> int:
    from strategy_engine import Engine, load_config
    cfg = load_config()
    D, _ = download()
    ser = lambda s: D.get(s) or {}  # noqa: E731
    NAN = bm.NAN
    kcal = sorted(ser("^KS11"))
    kcodes = sorted(k[:-3] for k in D if k.endswith(".KS"))
    KS = bm.Market(kcal, {**{c: ser(c + ".KS") for c in kcodes}, "KS11": ser("^KS11"), "UP": {d: float(i + 1) for i, d in enumerate(kcal)}})
    EP = dt.date(1970, 1, 1)
    eng = Engine([(dt.date.fromisoformat(d) - EP).days for d in kcal], [[ser(c + ".KS").get(d, NAN) for d in kcal] for c in kcodes], KS.P["KS11"], cfg)
    RK = eng.run()
    kad = {kcal[RK["s0"] + k]: RK["eq"][k] for k in range(RK["len"])}

    def rev_score(s, j):
        p = KS.P[s]
        if j < 64 or p[j] != p[j] or p[j - 21] != p[j - 21]:
            return None
        return -(p[j] / p[j - 21] - 1)
    REV = dict(zip(kcal, bm.xs_mom(KS, lambda i: kcodes, "UP", 2, 10, 1.0, bm.FEE["kospi"], rev_score, lambda s, j: True)))
    B = "BTC-USD"
    ccal = sorted(d for d in ser(B) if d >= "2014-09-17")
    CO = bm.Market(ccal, {B: ser(B)})
    fxd = ser("KRW=X")
    fxc = sorted(fxd)
    fx = bm.asof(fxc, [fxd[d] for d in fxc])
    BTC = {n: bm.asof(ccal, bm.trend(CO, B, n, bm.FEE["coin"], confirm=1)) for n in NS_}
    HOLD = bm.asof(ccal, CO.P[B])
    EV = [d for d in kcal if d >= "2014-11-20" and d in kad and d in REV and d >= ccal[0]]
    # 200일선이 준비되기 전(데이터 시작 후 200일) 구간은 모든 N 에서 뺀다 — 같은 구간 비교
    start_ok = ccal[min(len(ccal) - 1, 200)]
    EV = [d for d in EV if d >= start_ok]
    AD = np.array([kad[d] for d in EV])
    RV = np.array([REV[d] for d in EV])
    n = len(EV)
    NS = n - WIN
    J = np.arange(WIN + 1)
    I0 = np.arange(NS)[:, None] + J[None, :]

    def rel(a):
        x = a[I0]
        return x / x[:, :1]
    rAD, rRV = rel(AD), rel(RV)
    START = np.array(EV[:NS])
    res = {}
    for N in list(NS_) + ["hold"]:
        b = np.array([(HOLD(d) if N == "hold" else BTC[N](d)) * fx(d) for d in EV])
        rB = rel(b)
        port = 0.55 * rAD + 0.25 * rRV + 0.20 * (1 - FXC) * rB
        alone = (1 - FXC) * rB
        out = {}
        for nm, path in (("port", port), ("alone", alone)):
            pk = np.maximum.accumulate(path, axis=1)
            mdd = (1 - path / pk).max(axis=1)
            ret = path[:, -1] - 1   # 시작 가치 1 기준 (환전 비용 반영)
            out[nm] = (ret, mdd)
        res[N] = out

    def sc(N, lam=1.0, which="port"):
        r, m = res[N][which]
        return r - lam * m

    # 워크포워드
    rng = np.random.default_rng(20261116)
    rows, diff = [], []
    for Y in range(2019, 2027):
        tr = np.array([EV[s + WIN] < f"{Y}-01-01" for s in range(NS)])
        te = np.array([x[:4] == str(Y) for x in START])
        if not tr.any() or not te.any():
            continue
        best = max(NS_, key=lambda N: sc(N)[tr].mean())
        d = sc(best)[te] - sc(50)[te]
        rows.append((Y, best, int(te.sum()), float(d.mean())))
        diff += list(d)
    diff = np.array(diff)
    mu = float(diff.mean())
    k = -(-len(diff) // BLOCK)
    st = rng.integers(0, len(diff), (NB, k))
    Ib = ((st[:, :, None] + np.arange(BLOCK)[None, None, :]) % len(diff)).reshape(NB, -1)[:, :len(diff)]
    p = float(((diff - mu)[Ib].mean(axis=1) >= mu).mean())
    full_best = max(NS_, key=lambda N: sc(N).mean())
    passed = mu > 0 and p < 0.10 and full_best != 50
    verdict = f"바꾸자고 제안 → {full_best}일선" if passed else "50일선 유지"

    def pc(v):
        return f"{v*100:+.2f}%"
    L = ["# 비트코인 추세 기간 비교 — 사전 등록 6 그대로 (report/preregistration_btc_ma.md, 커밋 12ead96)", "",
         f"실행 {dt.date.today()} · 21거래일 구간 {NS}개 ({EV[0]}~) · 포트폴리오 = 적응형 55 · 역추세 25 · 비트코인 N일선 20 · 점수 = 수익 − MDD", "",
         f"## 판정: **{verdict}**", "",
         f"- 워크포워드 표본 밖 차이(해마다 고른 N − 50일선) {mu*100:+.3f}%p, p = {p:.3f} → {'통과' if mu > 0 and p < 0.10 else '실패'}",
         f"- 전체 기간 1등: {full_best}일선", "",
         "## 전체 기간 (같은 표본)", "",
         "| N일선 | 점수(1:1) | 점수(수익−0.5×MDD) | 포트 평균 | 포트 MDD | 포트 최악 | 비트코인 단독 평균 | 단독 중앙값 | 단독 MDD | 단독 최악 | 2018~ 점수 | 2022~ 점수 |",
         "|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
    m18 = START >= "2018-01-01"
    m22 = START >= "2022-01-01"
    for N in list(NS_) + ["hold"]:
        r, m = res[N]["port"]
        ra, ma_ = res[N]["alone"]
        nm = "보유(필터 없음)" if N == "hold" else (f"**{N} (지금)**" if N == 50 else str(N))
        L.append(f"| {nm} | {pc(sc(N).mean())} | {pc(sc(N, 0.5).mean())} | {pc(r.mean())} | {m.mean()*100:.1f}% | {pc(r.min())} | {pc(ra.mean())} | {pc(np.median(ra))} | "
                 f"{ma_.mean()*100:.1f}% | {pc(ra.min())} | {pc(sc(N)[m18].mean())} | {pc(sc(N)[m22].mean())} |")
    L += ["", "## 워크포워드 — 해마다 그 전 데이터로 고른 N", "", "| 시험 연도 | 고른 N | 구간 | 50일선 대비 |", "|---:|---:|---:|---:|"]
    L += [f"| {Y} | {b} | {c} | {d*100:+.3f}%p |" for Y, b, c, d in rows]
    L += ["", "## 한계", "- 비트코인 데이터 2014년부터, 200일선 준비 기간을 빼 모든 N 을 같은 구간에서 비교. 겹치는 구간은 블록 22로 묶어 검정."]
    (ROOT / "report" / "backtest_btc_ma.md").write_text("\n".join(L) + "\n", encoding="utf-8")
    print("\n".join(L))
    return 0


if __name__ == "__main__":
    sys.exit(main())
