"""
막바지 선물 손절선 — 사전 등록 13(report/preregistration_stoploss.md) 그대로 (2026-11-16).
  계산 모델은 backtest_robust_endgame.py(사전 등록 12)와 같고 손절만 더한다.
  python tools/backtest_stoploss.py → report/backtest_stoploss.md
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

WIN, LATE, BLOCK, NB, TMA = 10, 6, 20, 5000, 100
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

    def want(t):
        m, mt = MA50[t], MA100[t]
        if mt != mt:
            return 0
        if m == m and t >= 30 and P[t] / m - 1 <= -0.15 and P[t] / P[t - 30] - 1 <= -0.15:
            return 1
        return 1 if P[t] > mt else -1

    def fut(i0, i1, stop=None, pess=False, L=2):
        """선물 몫 가치(달력일별, 시작 1). robust_endgame.fut 와 같고, 몫 가치가 1−stop 아래로 가면 그날 청산(다시 안 들어감)."""
        V, side, qty, Vm, out, dead, converted, hit_stop = 1.0, 0, 0.0, 1.0, [], False, False, False
        floor = None if stop is None else 1.0 - stop
        for t in range(i0, i1 + 1):
            if t > i0 and side and not dead:
                m0, ref = Vm, P[t - 1]
                if side > 0:
                    liq = (qty * ref - m0) / (qty * (1 - MM))
                    worst = Lo[t]
                    hit = worst <= liq
                else:
                    liq = (qty * ref + m0) / (qty * (1 + MM))
                    worst = H[t]
                    hit = worst >= liq
                sp = None if floor is None else ref + side * (floor - m0) / qty      # 몫 가치가 floor 가 되는 가격
                stop_hit = sp is not None and ((side > 0 and Lo[t] <= sp) or (side < 0 and H[t] >= sp))
                if stop_hit and not (hit and ((side > 0 and liq >= sp) or (side < 0 and liq <= sp))):
                    px = worst if pess else sp
                    if hit and pess:                                             # 비관: 그날 최악가가 청산가를 넘으면 청산
                        V, dead, side = 0.0, True, 0
                    else:
                        V = m0 + side * qty * (px - ref) - FEE * qty * px
                        V, dead, side, hit_stop = max(V, 0.0), True, 0, True
                elif hit:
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
                if side:
                    V -= FEE * qty * P[t]
                out.append(V)
                break
            w_ = want(t)
            if w_ != side:
                if side:
                    V -= FEE * qty * P[t]
                if w_ and not converted:
                    V *= 1 - FXC
                    converted = True
                side = w_
                if side:
                    qty = V * L / P[t]
                    V -= FEE * qty * P[t]
                    Vm = V
            out.append(V)
        return out, hit_stop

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


    STOPS = (0.10, 0.15, 0.20, 0.25, 0.30, 0.40, 0.50)
    cands = [("현행(선물 없음)", "none", None, False), ("손절 없음(지금 계획)", "fut", None, False)]
    for s_ in STOPS:
        cands.append((f"손절 {int(s_*100)}% · 낙관", "fut", s_, False))
        cands.append((f"손절 {int(s_*100)}% · 비관", "fut", s_, True))
    K = len(cands)
    R = np.full((K, NS), np.nan)
    M = np.full((K, NS), np.nan)
    SH = np.zeros((K, NS))
    for s in range(NS):
        bp = base_path(s, 0, WIN, 1.0)
        i0, i1 = ci(EV[s]), ci(EV[s + WIN])
        for k, (name, kind, stop, pess) in enumerate(cands):
            if kind == "none":
                path = bp
            else:
                if i0 < 130:
                    continue
                fp, hs = fut(i0, i1, stop, pess)
                path = [bp[jj] * 0.8 + 0.2 * fp[ci(EV[s + jj]) - i0] for jj in range(WIN + 1)]
                SH[k, s] = 1.0 if hs else 0.0
            arr = np.array(path)
            R[k, s] = float(arr[-1] - 1)
            M[k, s] = float((1 - arr / np.maximum.accumulate(arr)).max())
    START = np.array(EV[:NS])
    def crash_d(t):
        m = MA50[t]
        return m == m and t >= 30 and P[t] / m - 1 <= -0.15 and P[t] / P[t - 30] - 1 <= -0.15
    FL = {"전체": np.ones(NS, bool), "코스피 하락·급락장": np.array([kreg.get(EV[s]) in ("BEAR", "CRASH") for s in range(NS)]),
          "BTC 급락 국면": np.array([crash_d(ci(EV[s])) for s in range(NS)]), "2025년 이후": START >= "2025-01-01"}
    ok = ~np.isnan(R).any(axis=0)

    def stat(k):
        rs, tl = [], []
        for c in MAIN:
            m = FL[c] & ok
            if m.sum() >= 5:
                rs.append(R[k, m].mean())
                tl.append((R[k, m] < -0.10).mean())
        return float(np.mean(rs)), float(np.mean(tl))
    S = [stat(k) for k in range(K)]
    base_r, base_t = S[1]
    idx = {name: k for k, (name, *_r) in enumerate(cands)}
    good = {s_: S[idx[f"손절 {int(s_*100)}% · 비관"]][0] > base_r and S[idx[f"손절 {int(s_*100)}% · 비관"]][1] <= base_t for s_ in STOPS}
    passing = [s_ for s_ in STOPS if good[s_]]
    pick, why = None, "1·2 를 만족하는 손절선 없음 → 손절 없음 유지"
    if passing:
        best = max(passing, key=lambda s_: S[idx[f"손절 {int(s_*100)}% · 비관"]][0])
        i = STOPS.index(best)
        nb = [STOPS[j] for j in (i - 1, i + 1) if 0 <= j < len(STOPS)]
        if all(good[x] for x in nb):
            pick, why = best, f"손절 {int(best*100)}% — 비관 체결에서도 낫고 이웃({', '.join(str(int(x*100)) + '%' for x in nb)})도 만족"
        else:
            why = f"가장 나은 손절 {int(best*100)}% 의 이웃 중 만족 못 하는 것 있음 → 손절 없음 유지"
    pc = lambda v: f"{v*100:+.2f}%"  # noqa: E731
    Lines = ["# 막바지 선물 손절선 — 사전 등록 13 그대로 (report/preregistration_stoploss.md)", "",
             f"실행 {dt.date.today()} · 10거래일 구간 {int(ok.sum())}개 ({EV[0]}~) · 선물 20% 2배 급락→롱, 아니면 100일선 롱숏 · 펀딩비 {FU['src']}", "",
             f"## 판정: **{'손절 ' + str(int(pick*100)) + '% 넣자고 제안' if pick else '손절 없음 유지'}** ({why})", "",
             "| 선택지 | 4조건 평균 수익 | −10% 확률 | 전체 중앙값 | 평균 MDD | 전체 최악 | 손절 걸린 비율 | 판정 1·2 (비관) |",
             "|---|---:|---:|---:|---:|---:|---:|:---:|"]
    for k, (name, kind, stop, pess) in enumerate(cands):
        m = ok
        mark = ("O" if good[stop] else "X") if (stop is not None and pess) else ""
        Lines.append(f"| {name} | {pc(S[k][0])} | {S[k][1]:.1%} | {pc(np.median(R[k, m]))} | {M[k, m].mean()*100:.2f}% | {pc(R[k, m].min())} | "
                     f"{SH[k, m].mean():.1%} | {mark} |")
    Lines += ["", "- 4조건 = 전체 · 코스피 하락·급락장 · BTC 급락 국면 · 2025년 이후 평균. 손절은 선물 몫(총자산 20%) 기준.",
              "- 낙관 = 손절가에 체결, 비관 = 그날 최저가(롱)·최고가(숏)에 체결.",
              "", "## 한계", "- 일봉 고가·저가라 장중 순서 모름. 금액 충격 슬리피지 제외. 생존 편향(코스피 101종목). 10거래일 구간은 겹친다."]
    (ROOT / "report" / "backtest_stoploss.md").write_text("\n".join(Lines) + "\n", encoding="utf-8")
    print("\n".join(Lines))
    return 0


if __name__ == "__main__":
    sys.exit(main())
