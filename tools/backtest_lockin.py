"""
80%×3배 확대 + 교수님 앞서면 축소 — 사전 등록 16-2(report/preregistration_rank.md) 그대로 (2026-11-26).
  계산 모델은 backtest_stoploss.py(사전 등록 13, 손절 없음)와 같고, 이미 2배 롱을 들고 있다고 보고 늘리는 만큼만 비용을 낸다.
  python tools/backtest_lockin.py → report/backtest_lockin.md
"""
from __future__ import annotations

import bisect
import datetime as dt
import os
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import backtest_multi as bm  # noqa: E402
from backtest_endgame_grid import FD, FEE, FXC, MM, download, funding  # noqa: E402

WIN, LATE, BLOCK, NB, TMA = 3, 6, 3, 5000, 100
W0 = (0.55, 0.25, 0.20)
RULES = {"cl": "급락→롱, 아니면 100일선 롱숏", "ls": "100일선 롱숏", "lo": "롱만"}
FULL = os.environ.get("FULL") == "1"          # 사전 등록 11: 전체 경우의 수
if FULL:
    RULES = {**RULES, "so": "숏만", "cf": "급락→쉼, 아니면 100일선 롱숏"}
WS = (0.1, 0.2, 0.3, 0.4, 0.5, 0.75, 1.0) if FULL else (0.1, 0.2, 0.3)
LS_ = (1, 2, 3, 5) if FULL else (1, 2, 3)
TAG = "_full" if FULL else ""
MAIN = ["전체", "코스피 하락·급락장", "BTC 급락 국면", "2025년 이후"]


def main() -> int:
    from strategy_engine import Engine, load_config
    cfg = load_config()
    D, HL = download()
    FU = funding()
    ser = lambda s: D.get(s) or {}  # noqa: E731
    NAN = bm.NAN
    kcal = sorted(ser("^KS11"))
    kc = sorted(k[:-3] for k in D if k.endswith(".KS"))
    KS = bm.Market(kcal, {**{c: ser(c + ".KS") for c in kc}, "KS11": ser("^KS11"), "UP": {d: float(i + 1) for i, d in enumerate(kcal)}})
    EP = dt.date(1970, 1, 1)
    eng = Engine([(dt.date.fromisoformat(d) - EP).days for d in kcal], [[ser(c + ".KS").get(d, NAN) for d in kcal] for c in kc], KS.P["KS11"], cfg)
    RK = eng.run()
    kad = {kcal[RK["s0"] + k]: RK["eq"][k] for k in range(RK["len"])}
    kreg = {kcal[i]: eng.REG[i] for i in range(len(kcal))}  # noqa: F841

    def rev_score(s, j):
        p = KS.P[s]
        if j < 64 or p[j] != p[j] or p[j - 21] != p[j - 21]:
            return None
        return -(p[j] / p[j - 21] - 1)
    REV = dict(zip(kcal, bm.xs_mom(KS, lambda i: kc, "UP", 2, 10, 1.0, bm.FEE["kospi"], rev_score, lambda s, j: True)))
    B = "BTC-USD"
    ccal = sorted(d for d in ser(B) if d >= "2014-09-17")
    P = bm.ffill(ccal, ser(B))
    H, Lo = bm.ffill(ccal, HL["h"]), bm.ffill(ccal, HL["l"])
    fd = FU["d"]
    Fd = lambda t: fd.get(ccal[t], FD)  # noqa: E731
    fxd = ser("KRW=X")
    fxc = sorted(fxd)
    fx = bm.asof(fxc, [fxd[d] for d in fxc])
    ci = lambda d: bisect.bisect_right(ccal, d) - 1  # noqa: E731

    MA50, MA100 = bm.ma(P, 50), bm.ma(P, 100)

    def trend(t):
        m = MA100[t]
        return None if m != m else (1 if P[t] > m else -1)

    def crash_at(t, dm=-0.15, dr=-0.15):
        m = MA50[t]
        return m == m and t >= 30 and P[t] / m - 1 <= dm and P[t] / P[t - 30] - 1 <= dr

    def want(t):
        if MA100[t] != MA100[t]:
            return 0
        return 1 if crash_at(t) else (1 if P[t] > MA100[t] else -1)

    def fut(i0, i1, L):
        """이미 롱을 들고 있는 선물 몫(시작 1, 진입 비용 없음). 방향이 바뀌면 뒤집고(수수료), 강제청산이면 0."""
        V, side, Vm, out, dead = 1.0, 1, 1.0, [], False
        qty = V * L / P[i0]
        for t in range(i0, i1 + 1):
            if t > i0 and side and not dead:
                m0, ref = Vm, P[t - 1]
                hit = Lo[t] <= (qty * ref - m0) / (qty * (1 - MM)) if side > 0 else H[t] >= (qty * ref + m0) / (qty * (1 + MM))
                if hit:
                    V, dead, side = 0.0, True, 0
                else:
                    pnl = side * qty * (P[t] - P[t - 1])
                    fund = side * qty * P[t - 1] * Fd(t)
                    V += pnl - fund
                    Vm = m0 + pnl - fund
            if dead:
                out.append(V)
                continue
            if t == i1:
                out.append(V)
                break
            if t > i0:
                w_ = want(t)
                if w_ != side:
                    V -= FEE * qty * P[t]
                    side = w_
                    if side:
                        qty = V * L / P[t]
                        V -= FEE * qty * P[t]
                        Vm = V
            out.append(V)
        return out

    # 비트코인 현물 몫(100일선, 켜질 때만 환전) — 원화
    on = [False] * len(ccal)
    for t in range(1, len(ccal)):
        on[t] = trend(t - 1) == 1
    EV = [d for d in kcal if d >= "2014-12-01" and d in kad and d in REV]
    n = len(EV)
    AD = np.array([kad[d] for d in EV])
    RV = np.array([REV[d] for d in EV])
    bk = np.array([P[ci(d)] * fx(d) for d in EV])
    onk = np.array([on[ci(d)] for d in EV])
    NS = n - WIN

    def base_path(s, j0, j1, scale):
        """j0..j1 동안 바탕 3몫 가치(시작 = scale)."""
        a, r, bv = W0[0] * scale, W0[1] * scale, W0[2] * scale
        held, conv = bool(onk[s + j0]), False
        if held:
            bv *= 1 - FXC - bm.FEE["coin"]
            conv = True
        out = [a + r + bv]
        for j in range(j0 + 1, j1 + 1):
            t = s + j
            a *= AD[t] / AD[t - 1]
            r *= RV[t] / RV[t - 1]
            if held:
                bv *= bk[t] / bk[t - 1]
            if bool(onk[t]) != held:
                bv *= 1 - bm.FEE["coin"] - (0 if (conv or held) else FXC)
                conv = conv or not held
                held = not held
            out.append(a + r + bv)
        return out



    KF = bm.FEE["kospi"]
    starts = [s for s in range(NS) if ci(EV[s]) >= 130 and crash_at(ci(EV[s]))]
    n = len(starts)
    G10, G23, L16 = 0.0999, 0.023, -0.0162
    out = {"A": [], "B": [], "C": [], "D": [], "E": []}
    lq = {"A": 0, "B": 0, "C": 0, "D": 0, "E": 0}
    trig = 0
    for s in starts:
        i0, i1 = ci(EV[s]), ci(EV[s + WIN])
        f3 = fut(i0, i1, 3)                                     # 선물 몫 가치(시작 1, 달력일별)
        rv = [RV[s + jj] / RV[s] for jj in range(WIN + 1)]
        fdv = [f3[ci(EV[s + jj]) - i0] for jj in range(WIN + 1)]  # 거래일 끝마다 선물 몫
        A = [0.2 * rv[jj] + 0.5 * fdv[jj] + 0.3 for jj in range(WIN + 1)]
        costB = 0.2 * KF + 0.3 * FXC + FEE * (2.4 - 1.5) + 0.0003 * (2.4 - 1.5)
        B = [0.8 * fdv[jj] + 0.2 - costB for jj in range(WIN + 1)]
        def lock(X, add_n):
            X = list(X)
            for jj in range(1, WIN + 1):
                if X[jj] - 1 >= G10 and jj < WIN:
                    cut = 0.001 * add_n * X[jj]
                    return X[:jj + 1] + [(X[jj] - cut) * A[k] / A[jj] for k in range(jj + 1, WIN + 1)], True
            return X, False
        C, hit = lock(B, 0.9)
        trig += hit
        mD = 0.745                                              # 16-3: 역추세 20% + 남은 원화 → 증거금 약 74.5%
        costD = (mD - 0.5) * FXC + (FEE + 0.0003) * (mD * 3 - 1.5)
        D = [0.2 * rv[jj] + mD * fdv[jj] + (1 - 0.2 - mD) - costD for jj in range(WIN + 1)]
        E, _ = lock(D, mD * 3 - 1.5)
        for k, path in (("A", A), ("B", B), ("C", C), ("D", D), ("E", E)):
            out[k].append(path[-1] - 1)
            if fdv[-1] == 0:
                lq[k] += 1
    pc = lambda v: f"{v*100:+.2f}%"  # noqa: E731
    nm = {"A": "(A) 지금 그대로: 역추세 20% + 선물 50%×3배", "B": "(B) 역추세 다 팔고 선물 80%×3배", "C": "(C) B + 교수님 선(+10%) 넘으면 50%×3배로 축소",
          "D": "(D) 역추세 20% 유지 + 남은 원화로 선물 약 74.5%×3배", "E": "(E) D + 교수님 선 넘으면 50%×3배로 축소"}
    Lx = ["# 80%×3배 확대 + 교수님 앞서면 축소 — 사전 등록 16-2 그대로 (report/preregistration_rank.md)", "",
          f"실행 {dt.date.today()} · 3거래일 구간 · 시작일이 BTC 급락 국면인 날 {n}개 · 펀딩비 {FU['src']} · (C) 축소가 걸린 구간 {trig}개", "",
          "| 선택지 | +10% 이상 (교수님 선) | +2.3% 이상 (19등) | −1.6% 이하 (21등 아래) | 평균 | 중앙값 | 최악 | 강제청산 |",
          "|---|---:|---:|---:|---:|---:|---:|---:|"]
    for k in ("A", "B", "C", "D", "E"):
        x = np.array(out[k])
        Lx.append(f"| {nm[k]} | {(x >= G10).mean():.0%} | {(x >= G23).mean():.0%} | {(x <= L16).mean():.0%} | {pc(x.mean())} | {pc(np.median(x))} | {pc(x.min())} | {lq[k]/n:.1%} |")
    Lx += ["", "## 한계", "- 하루 끝(코스피 종가 시각)에만 교수님 선을 확인한다고 근사. 실제 축소는 1시간마다 확인 예정이라 더 빠를 수 있다.",
           "- 교수님 수익률은 0% 근처로 고정 가정(나스닥 절반 보유, 주인 말). 다른 참가자도 움직인다."]
    (ROOT / "report" / "backtest_lockin.md").write_text("\n".join(Lx) + "\n", encoding="utf-8")
    print("\n".join(Lx))
    return 0


if __name__ == "__main__":
    sys.exit(main())
