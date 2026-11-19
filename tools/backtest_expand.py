"""
지금 상태에서 비트코인 롱을 늘릴까 — 사전 등록 15(report/preregistration_expand.md) 그대로 (2026-11-19).
  계산 모델은 backtest_stoploss.py(사전 등록 13, 손절 없음)와 같고, 이미 2배 롱을 들고 있다고 보고 늘리는 만큼만 비용을 낸다.
  python tools/backtest_expand.py → report/backtest_expand.md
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

WIN, LATE, BLOCK, NB, TMA = 7, 6, 7, 5000, 100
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



    CANDS = [(0.20, 2), (0.25, 2), (0.30, 2), (0.20, 3), (0.25, 3), (0.30, 3)]
    K = len(CANDS)
    starts = [s for s in range(NS) if ci(EV[s]) >= 130 and crash_at(ci(EV[s]))]
    deep = np.array([crash_at(ci(EV[s]), -0.18, -0.20) for s in starts])
    R = np.full((K, len(starts)), np.nan)
    M = np.full((K, len(starts)), np.nan)
    LQ = np.zeros((K, len(starts)))
    for j, s in enumerate(starts):
        bp = np.array(base_path(s, 0, WIN, 1.0))
        i0, i1 = ci(EV[s]), ci(EV[s + WIN])
        for k, (w, L) in enumerate(CANDS):
            cost = max(0.0, w - 0.20) * FXC + FEE * max(0.0, w * L - 0.40)       # 늘리는 만큼만: 추가 증거금 환전 + 추가 명목 수수료
            fp = fut(i0, i1, L)
            path = np.array([bp[jj] * (1 - w) + w * fp[ci(EV[s + jj]) - i0] for jj in range(WIN + 1)]) - cost
            R[k, j] = path[-1] - 1
            M[k, j] = (1 - path / np.maximum.accumulate(path)).max()
            LQ[k, j] = 1.0 if fp[-1] == 0 else 0.0
    SC = R - M
    n = len(starts)
    rng = np.random.default_rng(20261119)
    kb = -(-n // BLOCK)
    I = ((rng.integers(0, n, (NB, kb))[:, :, None] + np.arange(BLOCK)) % n).reshape(NB, -1)[:, :n]
    rows, ok1, better = [], {}, {}
    for k, c in enumerate(CANDS):
        d = SC[k] - SC[0]
        mu = float(d.mean())
        p = float(((d - mu)[I].mean(axis=1) >= mu).mean()) if k else float("nan")
        t10 = float((R[k] < -0.10).mean())
        ok1[c] = t10 <= 0.05
        better[c] = mu > 0
        rows.append((c, SC[k].mean(), R[k].mean(), np.median(R[k]), M[k].mean(), R[k].min(), t10, LQ[k].mean(), mu, p))
    def nbrs(c):
        w, L = c
        ws = [0.20, 0.25, 0.30]
        out = []
        i = ws.index(w)
        for j in (i - 1, i + 1):
            if 0 <= j < 3:
                out.append((ws[j], L))
        out.append((w, 3 if L == 2 else 2))
        return [x for x in out if x != (0.20, 2)]
    passing = []
    for (c, sc, r, md, mdd, worst, t10, lq, mu, p) in rows[1:]:
        if ok1[c] and mu > 0 and p < 0.02 and all(better[x] for x in nbrs(c)):
            passing.append((sc, c))
    pick = max(passing)[1] if passing else None
    pc = lambda v: f"{v*100:+.2f}%"  # noqa: E731
    nm = lambda c: f"증거금 {int(c[0]*100)}% × {c[1]}배 (명목 {int(round(c[0]*c[1]*100))}%)" + (" — 지금" if c == (0.20, 2) else "")  # noqa: E731
    Lx = ["# 지금 상태에서 비트코인 롱을 늘릴까 — 사전 등록 15 그대로 (report/preregistration_expand.md)", "",
          f"실행 {dt.date.today()} · 7거래일 구간 · 시작일이 BTC 급락 국면인 날 {n}개 ({EV[starts[0]]}~{EV[starts[-1]]}) · 점수 = 수익 − MDD · 펀딩비 {FU['src']}", "",
          f"## 판정: **{'늘리자: ' + nm(pick) if pick else '지금 그대로 (증거금 20% × 2배)'}**", "",
          "| 선택지 | 평균 점수 | 평균 수익 | 중앙값 | 평균 MDD | 최악 | −10% 확률 | 강제청산 | 점수 차이 vs 지금 | p (기준 < 0.02) |",
          "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for (c, sc, r, md, mdd, worst, t10, lq, mu, p) in rows:
        Lx.append(f"| {nm(c)} | {pc(sc)} | {pc(r)} | {pc(md)} | {mdd*100:.2f}% | {pc(worst)} | {t10:.1%} | {lq:.1%} | {mu*100:+.2f}%p | {'' if p != p else f'{p:.3f}'} |")
    Lx += ["", f"## 참고: 더 깊은 급락(50일선 −18% & 30일 −20%)으로 시작한 날만 ({int(deep.sum())}개, 판정 제외)", "",
           "| 선택지 | 평균 수익 | 평균 MDD | −10% 확률 |", "|---|---:|---:|---:|"]
    for k, c in enumerate(CANDS):
        if deep.sum():
            Lx.append(f"| {nm(c)} | {pc(R[k, deep].mean())} | {M[k, deep].mean()*100:.2f}% | {(R[k, deep] < -0.10).mean():.1%} |")
    Lx += ["", "## 한계", "- 일봉 고가·저가로 청산 판정, 금액 충격 슬리피지 제외, 생존 편향(코스피 101종목). 7거래일 구간은 겹친다(블록 7 부트스트랩).",
           "- '이미 롱 보유'는 구간 시작가에 들고 있다고 근사(실제 평균 진입가 64,633 와 다름 — 청산가는 실제가 더 멀거나 가까울 수 있음)."]
    (ROOT / "report" / "backtest_expand.md").write_text("\n".join(Lx) + "\n", encoding="utf-8")
    print("\n".join(Lx))
    return 0


if __name__ == "__main__":
    sys.exit(main())
