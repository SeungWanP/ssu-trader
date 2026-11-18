"""
막바지 선물(20% 2배 급락→롱) 강건성 검증 — 사전 등록 12(report/preregistration_robust_endgame.md) 그대로 (2026-11-16).
  계산 모델은 backtest_overlay.py(사전 등록 11)와 같다.
  python tools/backtest_robust_endgame.py → report/backtest_robust_endgame.md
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

    MA = {m: bm.ma(P, m) for m in (40, 50, 60, 80, 100, 120)}

    def crash(t, cm=50, cd=0.15, lb=30):
        m = MA[cm][t]
        return m == m and t >= lb and P[t] / m - 1 <= -cd and P[t] / P[t - lb] - 1 <= -cd

    def trend(t, tm=TMA):
        m = MA[tm][t]
        return None if m != m else (1 if P[t] > m else -1)

    def want(t, v):
        cm, cd, lb, tm = v
        tr = trend(t, tm)
        if tr is None:
            return 0
        return 1 if crash(t, cm, cd, lb) else tr

    def fut(i0, i1, L, v, delay=0, ck=1.0):
        """선물 몫 가치(달력일별, 시작 1). backtest_overlay.fut 와 같고, delay=1 이면 하루 전 종가 신호, ck=비용 배수."""
        fee = FEE * ck
        V, side, qty, Vm, out, dead, converted = 1.0, 0, 0.0, 1.0, [], False, False
        for t in range(i0, i1 + 1):
            if t > i0 and side and not dead:
                m0, ref = Vm, P[t - 1]
                if side > 0:
                    hit = Lo[t] <= (qty * ref - m0) / (qty * (1 - MM))
                else:
                    hit = H[t] >= (qty * ref + m0) / (qty * (1 + MM))
                if hit:
                    V, dead, side = 0.0, True, 0
                else:
                    pnl = side * qty * (P[t] - P[t - 1])
                    f = Fd(t)
                    if ck != 1.0 and side * f > 0:
                        f *= ck
                    fund = side * qty * P[t - 1] * f
                    V += pnl - fund
                    Vm = m0 + pnl - fund
            if dead:
                out.append(V)
                continue
            if t == i1:
                if side:
                    V -= fee * qty * P[t]
                out.append(V)
                break
            w_ = want(t - delay, v)
            if w_ != side:
                if side:
                    V -= fee * qty * P[t]
                if w_ and not converted:
                    V *= 1 - FXC
                    converted = True
                side = w_
                if side:
                    qty = V * L / P[t]
                    V -= fee * qty * P[t]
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

    BASEV = (50, 0.15, 30, 100)
    cands = [("현행", None, 0, 1.0)]
    cands.append(("대상(지금 기준)", BASEV, 0, 1.0))
    grid = [(cm, cd, lb, tm) for cm in (40, 50, 60) for cd in (0.10, 0.15, 0.20) for lb in (20, 30, 45) for tm in (80, 100, 120)]
    for v in grid:
        if v != BASEV:
            cands.append((f"이웃 {v[0]}일선 −{int(v[1]*100)}% {v[2]}일 · 추세 {v[3]}일선", v, 0, 1.0))
    cands.append(("실행 하루 지연", BASEV, 1, 1.0))
    cands.append(("비용 2배", BASEV, 0, 2.0))
    K = len(cands)
    R = np.full((K, NS), np.nan)
    LQ = np.zeros((K, NS))
    for s in range(NS):
        bp = base_path(s, 0, WIN, 1.0)
        i0, i1 = ci(EV[s]), ci(EV[s + WIN])
        for k, (name, v, dl, ck) in enumerate(cands):
            if v is None:
                path = bp
            else:
                if i0 < 130:
                    continue
                fp = fut(i0, i1, 2, v, dl, ck)
                path = [bp[jj] * 0.8 + 0.2 * fp[ci(EV[s + jj]) - i0] for jj in range(WIN + 1)]
                LQ[k, s] = 1.0 if fp[-1] == 0 else 0.0
            R[k, s] = float(path[-1] - 1)
    START = np.array(EV[:NS])
    FL = {"전체": np.ones(NS, bool), "코스피 하락·급락장": np.array([kreg.get(EV[s]) in ("BEAR", "CRASH") for s in range(NS)]),
          "BTC 급락 국면": np.array([crash(ci(EV[s])) for s in range(NS)]), "2025년 이후": START >= "2025-01-01"}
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
    r0 = S[0][0]
    good = lambda k: S[k][0] > r0 and S[k][1] <= 0.05  # noqa: E731
    nbk = [k for k in range(K) if cands[k][0].startswith("이웃")]
    share = float(np.mean([good(k) for k in nbk]))
    passA = share >= 0.80
    kd = next(k for k in range(K) if cands[k][0] == "실행 하루 지연")
    kc = next(k for k in range(K) if cands[k][0] == "비용 2배")
    passB, passC = good(kd), good(kc)
    yrs = []
    for Y in range(2015, 2027):
        m = ok & np.array([x[:4] == str(Y) for x in START])
        if m.sum():
            yrs.append((Y, int(m.sum()), float((R[1, m] - R[0, m]).mean())))
    npos = sum(1 for y in yrs if y[2] > 0)
    passD = npos >= len(yrs) / 2
    allp = passA and passB and passC and passD
    pc = lambda v: f"{v*100:+.2f}%"  # noqa: E731
    nbr = np.array([S[k][0] for k in nbk])
    L = ["# 막바지 선물 강건성 검증 — 사전 등록 12 그대로 (report/preregistration_robust_endgame.md)", "",
         f"실행 {dt.date.today()} · 10거래일 구간 {int(ok.sum())}개 ({EV[0]}~) · 대상 = 선물 20% 2배 급락→롱, 아니면 100일선 롱숏 · 펀딩비 {FU['src']}", "",
         f"## 판정: **{'강건함 → 계획대로' if allp else '일부 실패 → 주인에게 보고'}**", "",
         f"- (가) 기준 숫자 이웃 {len(nbk)}개 중 현행보다 낫고 −10% 확률 ≤5% 인 비율 **{share:.0%}** (기준 80%) → {'통과' if passA else '실패'}",
         f"- (나) 실행 하루 지연: 평균 {pc(S[kd][0])} · −10% {S[kd][1]:.1%} (현행 {pc(r0)}) → {'통과' if passB else '실패'}",
         f"- (다) 비용 2배: 평균 {pc(S[kc][0])} · −10% {S[kc][1]:.1%} → {'통과' if passC else '실패'}",
         f"- (라) 연도별: {len(yrs)}개 해 중 {npos}개 해에서 현행보다 나음 (기준 절반) → {'통과' if passD else '실패'}", "",
         f"대상(지금 기준): 4조건 평균 {pc(S[1][0])} · −10% {S[1][1]:.1%} / 현행 {pc(r0)} · {S[0][1]:.1%}", "",
         f"참고: 이웃 평균 수익 최소 {pc(nbr.min())} · 중앙값 {pc(np.median(nbr))} · 최대 {pc(nbr.max())} · 현행보다 낮은 이웃 {int((nbr <= r0).sum())}개", "",
         "## 연도별 (대상 − 현행, 그 해 시작 구간 평균)", "", "| 연도 | 구간 | 차이 |", "|---:|---:|---:|"]
    L += [f"| {Y} | {c} | {d*100:+.2f}%p |" for Y, c, d in yrs]
    L += ["", "## 이웃 전체 (4조건 평균 수익 순)", "", "| 순위 | 기준 | 평균 수익 | −10% 확률 | 강제청산 | 현행보다 낫고 −10%≤5% |", "|---:|---|---:|---:|---:|:---:|"]
    order = sorted(range(1, K), key=lambda k: -S[k][0])
    for i, k in enumerate(order, 1):
        L.append(f"| {i} | {cands[k][0]} | {pc(S[k][0])} | {S[k][1]:.1%} | {LQ[k, ok].mean():.1%} | {'O' if good(k) else 'X'} |")
    L += ["", "## 한계", "- 계산 모델은 사전 등록 11 과 같다: 일봉 고가·저가 청산(장중 순서 모름), 금액 충격 슬리피지 제외, 생존 편향(코스피 101종목).",
          "- 10거래일 구간은 겹친다. 연도별 표는 해마다 구간이 약 245개지만 서로 겹쳐 실질 표본은 작다."]
    (ROOT / "report" / "backtest_robust_endgame.md").write_text("\n".join(L) + "\n", encoding="utf-8")
    print("\n".join(L))
    return 0


if __name__ == "__main__":
    sys.exit(main())
