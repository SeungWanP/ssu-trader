"""
[MA 모드] 비트코인 추세 기간 N 비교 — 현행 비중, 수익 무게 1/0.75/0.5, 6·21거래일 (03:15 주인 요청).
기반: backtest_btc_weight (환전비는 켜질 때만).
비트코인 비중 20% vs 50%·75%·100% — 수익 무게 1 / 0.75 / 0.5 (2026-11-16 03:15, 주인 요청).
30년 표(backtest_30y)는 비트코인 몫 전체에 구간 시작마다 환전비를 매겼다(신호가 꺼져 있어 환전하지 않을 때도) → 50% 안에 불리.
여기서는 **신호가 켜져 실제로 USDT 로 바꾸는 날에만** 그 몫에 환전비 1.05% 를 매긴다(구간 안에서 처음 켜지는 날, 시작부터 켜져 있으면 시작일).
비트코인 몫이 꺼져 있을 땐 원화로 둔다(지금 실제와 같음: cash_usdt 0).
  python tools/backtest_btc_weight.py → report/backtest_btc_weight.md
"""
from __future__ import annotations

import datetime as dt
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import backtest_multi as bm  # noqa: E402
from backtest_endgame_grid import download  # noqa: E402

FX_USDT = 0.0105
_CANDS_UNUSED = [("**현행: 적응형 55 · 역추세 25 · 비트코인 20**", {"ad": 0.55, "rev": 0.25, "btc": 0.20}),
         ("적응형 50 · 비트코인 50", {"ad": 0.50, "btc": 0.50}),
         ("적응형 30 · 역추세 20 · 비트코인 50", {"ad": 0.30, "rev": 0.20, "btc": 0.50}),
         ("적응형 25 · 모멘텀10 25 · 비트코인 50", {"ad": 0.25, "mom": 0.25, "btc": 0.50}),
         ("적응형 25 · 비트코인 50 · 현금 25", {"ad": 0.25, "btc": 0.50}),
         ("적응형 25 · 역추세 25 · 비트코인 50", {"ad": 0.25, "rev": 0.25, "btc": 0.50}),
         ("모멘텀10 25 · 비트코인 75", {"mom": 0.25, "btc": 0.75}),
         ("비트코인 100", {"btc": 1.0})]


def main() -> int:
    from strategy_engine import Engine, load_config
    cfg = load_config()
    D, _ = download()
    ser = lambda s: D.get(s) or {}  # noqa: E731
    NAN = bm.NAN
    kcal = sorted(ser("^KS11"))
    kc = sorted(k[:-3] for k in D if k.endswith(".KS"))
    KS = bm.Market(kcal, {**{c: ser(c + ".KS") for c in kc}, "KS11": ser("^KS11"), "UP": {d: float(i + 1) for i, d in enumerate(kcal)}})
    EP = dt.date(1970, 1, 1)
    eng = Engine([(dt.date.fromisoformat(d) - EP).days for d in kcal], [[ser(c + ".KS").get(d, NAN) for d in kcal] for c in kc], KS.P["KS11"], cfg)
    RK = eng.run()
    kad = {kcal[RK["s0"] + k]: RK["eq"][k] for k in range(RK["len"])}

    def rev_score(s, j):
        p = KS.P[s]
        if j < 64 or p[j] != p[j] or p[j - 21] != p[j - 21]:
            return None
        return -(p[j] / p[j - 21] - 1)

    def mom_score(s, j):
        p = KS.P[s]
        if j < 127 or p[j] != p[j] or p[j - 63] != p[j - 63] or p[j - 126] != p[j - 126]:
            return None
        r = [p[k] / p[k - 1] - 1 for k in range(j - 62, j + 1) if p[k] == p[k] and p[k - 1] == p[k - 1]]
        sd = (sum(x * x for x in r) / max(1, len(r))) ** 0.5 or 1e-9
        return ((p[j] / p[j - 63] - 1) + (p[j] / p[j - 126] - 1)) / 2 / sd
    REV = dict(zip(kcal, bm.xs_mom(KS, lambda i: kc, "UP", 2, 10, 1.0, bm.FEE["kospi"], rev_score, lambda s, j: True)))
    MOM = dict(zip(kcal, bm.xs_mom(KS, lambda i: kc, "UP", 2, 10, 1.0, bm.FEE["kospi"], mom_score, lambda s, j: True)))
    B = "BTC-USD"
    ccal = sorted(d for d in ser(B) if d >= "2014-09-17")
    P = bm.ffill(ccal, ser(B))
    MAS = (10, 20, 30, 50, 75, 100, 150, 200)
    MAV = {N: bm.ma(P, N) for N in MAS}
    # 비트코인 몫: 전날 종가 > 50일선이면 다음 날부터 보유. 사고팔 때 0.12%. 원화 기준.
    fxd = ser("KRW=X")
    fxc = sorted(fxd)
    fx = bm.asof(fxc, [fxd[d] for d in fxc])
    ONS = {}
    for N, ma in MAV.items():
        on = [False] * len(ccal)
        for t in range(1, len(ccal)):
            on[t] = ma[t - 1] == ma[t - 1] and P[t - 1] > ma[t - 1]
        ONS[N] = on
    EV = [d for d in kcal if d >= "2015-05-01" and d in kad and d in REV and d in MOM]   # 200일선 준비 뒤
    n = len(EV)
    AD = np.array([kad[d] for d in EV])
    RV = np.array([REV[d] for d in EV])
    MO = np.array([MOM[d] for d in EV])
    # 코스피 거래일 사이 비트코인 원화 수익과 보유 여부(그 구간 첫 달력일 기준)
    import bisect
    ci = lambda d: bisect.bisect_right(ccal, d) - 1  # noqa: E731
    bk = np.array([P[ci(d)] * fx(d) for d in EV])
    ONK = {N: np.array([ONS[N][ci(d)] for d in EV]) for N in MAS}
    CANDS_ = [(f"**{N}일선 (지금)**" if N == 50 else f"{N}일선", {"ad": 0.55, "rev": 0.25, "btc": 0.20}, N) for N in MAS]
    lines = ["# 비트코인 추세 기간(N일선) 비교 — 현행 비중, 수익 무게별, 환전비는 켜질 때만 (2015-05~)", "",
             f"실행 {dt.date.today()} · 비트코인 50일선(전날 종가 확인) · 환전 1.05% · 사고팔 때 0.12% · 꺼져 있을 땐 원화 보유", ""]
    for WIN, title in ((6, "6거래일 (마지막 주)"), (21, "21거래일 (대회 한 달)")):
        NS = n - WIN
        res = []
        for name, w, N in CANDS_:
            onk = ONK[N]
            sc_ret, sc_mdd = np.empty(NS), np.empty(NS)
            for s in range(NS):
                v = {k: w[k] for k in w}
                cash = 1 - sum(w.values())
                bv, held, converted = w.get("btc", 0.0), bool(onk[s]), False
                if held and bv:
                    bv *= 1 - FX_USDT - bm.FEE["coin"]
                    converted = True
                path = [cash + sum(v[k] for k in v if k != "btc") + bv]
                for j in range(1, WIN + 1):
                    t = s + j
                    for k, arr in (("ad", AD), ("rev", RV), ("mom", MO)):
                        if k in v:
                            v[k] *= arr[t] / arr[t - 1]
                    if "btc" in w:
                        if held:
                            bv *= bk[t] / bk[t - 1]
                        now_on = bool(onk[t])
                        if now_on != held:
                            if now_on:
                                bv *= 1 - bm.FEE["coin"] - (0 if converted else FX_USDT)
                                converted = True
                            else:
                                bv *= 1 - bm.FEE["coin"]
                            held = now_on
                    path.append(cash + sum(v[k] for k in v if k != "btc") + bv)
                path = np.array(path)
                pk = np.maximum.accumulate(path)
                sc_ret[s] = path[-1] - 1
                sc_mdd[s] = (1 - path / pk).max()
            res.append((name, sc_ret, sc_mdd))
        lines += [f"## {title} — 구간 {NS}개", "", "| N일선 | 평균 수익 | 중앙값 | 평균 MDD | 최악 | 점수 1:1 | 1:0.75 | 1:0.5 |", "|---|---:|---:|---:|---:|---:|---:|---:|"]
        best = {}
        for lam in (1.0, 0.75, 0.5):
            best[lam] = max(res, key=lambda x: (x[1] - lam * x[2]).mean())[0]
        for name, r, m in res:
            cells = []
            for lam in (1.0, 0.75, 0.5):
                v = (r - lam * m).mean() * 100
                cells.append(f"**{v:+.2f}%**" if name == best[lam] else f"{v:+.2f}%")
            lines.append(f"| {name} | {r.mean()*100:+.2f}% | {np.median(r)*100:+.2f}% | {m.mean()*100:.2f}% | {r.min()*100:+.1f}% | " + " | ".join(cells) + " |")
        lines += ["", "굵은 점수 = 그 무게에서 1등.", ""]
    lines += ["## 지금 신호 (마지막 완성 일봉 기준)", "", "| N일선 | 평균 | 종가 거리 | 신호 |", "|---:|---:|---:|---|"]
    for N in MAS:
        m = MAV[N][-1]
        lines.append(f"| {N} | {m:,.0f} | {(P[-1]/m-1)*100:+.1f}% | {'보유' if P[-1] > m else '현금'} |")
    lines += ["", f"(종가 {P[-1]:,.0f}, {ccal[-1]})", ""]
    lines += ["## 한계", "- 같은 표본 비교(표본 밖 검정 아님). 2014~2021 비트코인 폭등기가 평균을 끌어올린다.",
              "- 지금 비트코인은 50일선 −19%. 다른 N 이면 지금 신호가 다를 수 있다(짧은 N 일수록 빨리 켜짐)."]
    (ROOT / "report" / "backtest_btc_ma2.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    sys.exit(main())
