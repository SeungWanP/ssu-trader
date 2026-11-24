"""
20등 안에 들기(수익만) — 사전 등록 16(report/preregistration_rank.md) 그대로 (2026-11-24).
  계산 모델은 backtest_stoploss.py(사전 등록 13, 손절 없음)와 같고, 이미 2배 롱을 들고 있다고 보고 늘리는 만큼만 비용을 낸다.
  python tools/backtest_rank.py → report/backtest_rank.md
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

WIN, LATE, BLOCK, NB, TMA = 4, 6, 4, 5000, 100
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
    kreg = {kcal[i]: eng.REG[i] for i in range(len(kcal))}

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



    KIx = {d: v for d, v in zip(kcal, KS.P["KS11"])}
    KI = np.array([KIx[d] for d in EV])
    KF = bm.FEE["kospi"]
    CANDS = [(r, k, w, L) for (r, k) in ((0.2, 0.0), (0.4, 0.0), (0.6, 0.0), (0.2, 0.3)) for w in (0.2, 0.3, 0.4, 0.5) for L in (2, 3)
             if r + k + w <= 1.0 + 1e-9]
    CANDS += [(0.0, 0.0, w, L) for w in (0.2, 0.3, 0.4, 0.5, 0.6, 0.8) for L in (2, 3)]      # 사전 등록 16-1: 역추세 0%
    starts = [s for s in range(NS) if ci(EV[s]) >= 130 and crash_at(ci(EV[s]))]
    kbear = np.array([kreg.get(EV[s]) in ("BEAR", "CRASH") for s in starts])
    K, n = len(CANDS), len(starts)
    R = np.full((K, n), np.nan)
    LQ = np.zeros((K, n))
    for j, s in enumerate(starts):
        i0, i1 = ci(EV[s]), ci(EV[s + WIN])
        fpc = {L: fut(i0, i1, L) for L in (2, 3)}
        rv = RV[s + WIN] / RV[s]
        ki = KI[s + WIN] / KI[s]
        for c, (r, k, w, L) in enumerate(CANDS):
            cost = abs(r - 0.2) * KF + k * KF + max(0.0, w - 0.2) * FXC + FEE * max(0.0, w * L - 0.4)
            fp = fpc[L][-1]
            end = r * rv + k * ki + w * fp + (1 - r - k - w) - cost
            R[c, j] = end - 1
            LQ[c, j] = 1.0 if fp == 0 else 0.0
    G1, G0, G5 = 0.017, 0.0005, 0.05
    def st(c, m):
        x = R[c, m]
        return dict(p17=float((x >= G1).mean()), p0=float((x >= G0).mean()), p5=float((x >= G5).mean()), mean=float(x.mean()),
                    med=float(np.median(x)), worst=float(x.min()), lq=float(LQ[c, m].mean()))
    allm = np.ones(n, bool)
    S = [st(c, allm) for c in range(K)]
    best = max(range(K), key=lambda c: (S[c]["p17"], S[c]["mean"]))
    top = [c for c in range(K) if S[best]["p17"] - S[c]["p17"] <= 0.01]
    pick = max(top, key=lambda c: S[c]["mean"])
    nm = lambda c: ((f"역추세 {int(CANDS[c][0]*100)}%" if CANDS[c][0] else "역추세 없음") + (f" + 지수 {int(CANDS[c][1]*100)}%" if CANDS[c][1] else "")  # noqa: E731
                    + f" · 선물 {int(CANDS[c][2]*100)}%×{CANDS[c][3]}배" + (" (지금)" if CANDS[c] == (0.2, 0.0, 0.2, 2) else ""))
    pc = lambda v: f"{v*100:+.2f}%"  # noqa: E731
    order = sorted(range(K), key=lambda c: (-S[c]["p17"], -S[c]["mean"]))
    Lx = ["# 20등 안에 들기 (수익만) — 사전 등록 16 그대로 (report/preregistration_rank.md)", "",
          f"실행 {dt.date.today()} · 4거래일 구간 · 시작일이 BTC 급락 국면인 날 {n}개 ({EV[starts[0]]}~{EV[starts[-1]]}) · 그중 코스피 하락·급락장 {int(kbear.sum())}개 · 펀딩비 {FU['src']}", "",
          f"## 판정: **{nm(pick)}** — +1.7% 이상 확률 {S[pick]['p17']:.0%}, 평균 {pc(S[pick]['mean'])}", "",
          "| 순위 | 조합 | +1.7% 이상 (19등 선) | +0.05% 이상 (20등 선) | +5% 이상 | 평균 | 중앙값 | 최악 | 강제청산 |",
          "|---:|---|---:|---:|---:|---:|---:|---:|---:|"]
    for i_, c in enumerate(order, 1):
        x = S[c]
        Lx.append(f"| {i_} | {nm(c)} | {x['p17']:.0%} | {x['p0']:.0%} | {x['p5']:.0%} | {pc(x['mean'])} | {pc(x['med'])} | {pc(x['worst'])} | {x['lq']:.1%} |")
    Lx += ["", f"## 참고: 코스피도 하락·급락장인 날만 ({int(kbear.sum())}개, 판정 제외)", "", "| 조합 | +1.7% 이상 | 평균 | 최악 |", "|---|---:|---:|---:|"]
    for c in order[:10] + ([0] if 0 not in order[:10] else []):
        if kbear.sum():
            x = st(c, kbear)
            Lx.append(f"| {nm(c)} | {x['p17']:.0%} | {pc(x['mean'])} | {pc(x['worst'])} |")
    Lx += ["", "## 한계", "- 일봉 고가·저가로 청산 판정, 금액 충격 슬리피지 제외, 생존 편향. 4거래일 구간은 겹친다. 이미 보유한 선물은 구간 시작가에 들고 있다고 근사.",
           "- 다른 참가자의 움직임은 모른다 — 확률은 '우리 수익이 +1.7% 를 넘을 확률'이지 '19등 안에 들 확률'이 아니다."]
    (ROOT / "report" / "backtest_rank.md").write_text("\n".join(Lx) + "\n", encoding="utf-8")
    print("\n".join(Lx))
    return 0


if __name__ == "__main__":
    sys.exit(main())
