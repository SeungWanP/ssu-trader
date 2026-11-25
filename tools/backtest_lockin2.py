"""
교수님 실제 위치 기준 축소 규칙 — 사전 등록 16-4(report/preregistration_rank.md) 그대로 (2026-11-26).
  우리 계산은 backtest_lockin.py(16-2) 의 A·D 와 같다. 교수님 = 나스닥100×원달러 46% + 현금.
  python tools/backtest_lockin2.py → report/backtest_lockin2.md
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



    import yfinance as yf
    nd = yf.download("^NDX", start="2014-01-01", auto_adjust=False, progress=False)["Close"].squeeze().dropna()
    ndd = {d.strftime("%Y-%m-%d"): float(v) for d, v in nd.items()}
    ndc = sorted(ndd)
    ndx = bm.asof(ndc, [ndd[d] for d in ndc])
    NK = lambda d: ndx(d) * fx(d)  # noqa: E731 — 원화로 본 나스닥100

    KF = bm.FEE["kospi"]  # noqa: F841
    E0, PR0, T21, PW = 0.9153, 0.9335, 0.8937, 0.46
    CUT = FEE + 0.0003
    starts = [s for s in range(NS) if ci(EV[s]) >= 130 and crash_at(ci(EV[s]))]
    n = len(starts)
    BS, KEEP = (0.0, 0.005, 0.01, 0.02), (0.0, 0.40, 0.75)
    keys = ["none"] + [(b, k) for k in KEEP for b in BS]
    res = {("A", key): [] for key in keys} | {("E", key): [] for key in keys}
    for s in starts:
        i0, i1 = ci(EV[s]), ci(EV[s + WIN])
        f3 = fut(i0, i1, 3)
        rv = [RV[s + jj] / RV[s] for jj in range(WIN + 1)]
        fdv = [f3[ci(EV[s + jj]) - i0] for jj in range(WIN + 1)]
        pj = [P[ci(EV[s + jj])] for jj in range(WIN + 1)]
        prof = [PR0 * (1 + PW * (NK(EV[s + jj]) / NK(EV[s]) - 1)) for jj in range(WIN + 1)]
        fund = lambda a, b, s=s: sum(Fd(t) for t in range(ci(EV[s + a]) + 1, ci(EV[s + b]) + 1))  # noqa: E731
        mD = 0.745
        costD = (mD - 0.5) * FXC + (FEE + 0.0003) * (mD * 3 - 1.5)
        paths = {"A": (0.5, [0.2 * rv[j] + 0.5 * fdv[j] + 0.3 for j in range(WIN + 1)]),
                 "E": (mD, [0.2 * rv[j] + mD * fdv[j] + (1 - 0.2 - mD) - costD for j in range(WIN + 1)])}
        for nm_, (m, X) in paths.items():
            res[(nm_, "none")].append((E0 * X[-1], prof[-1], False))
            for key in keys[1:]:
                b, keep = key
                Y, hit = list(X), False
                for jj in range(1, WIN):
                    if fdv[jj] == 0:
                        break
                    if E0 * Y[jj] - prof[jj] >= b:
                        notional = 3 * m * pj[jj] / pj[0]        # 지금 명목(시작 총자산 대비, 롱 가정)
                        k_ = min(keep, notional)
                        base = Y[jj] - CUT * (notional - k_)
                        rest = [base + 0.2 * (rv[k] - rv[jj]) + k_ * (pj[k] / pj[jj] - 1 - fund(jj, k)) for k in range(jj + 1, WIN + 1)]
                        Y = Y[:jj + 1] + rest
                        hit = True
                        break
                res[(nm_, key)].append((E0 * Y[-1], prof[-1], hit))
    pc = lambda v: f"{v*100:+.2f}%"  # noqa: E731
    lab = lambda key: "축소 없음" if key == "none" else f"{key[0]*100:.1f}%p 앞서면 → 선물 명목 {key[1]:.0%}"  # noqa: E731
    Lx = ["# 교수님 실제 위치 기준 축소 규칙 — 사전 등록 16-4 그대로 (report/preregistration_rank.md)", "",
          f"실행 {dt.date.today()} · 3거래일 구간 · 시작일이 BTC 급락 국면인 날 {n}개 · 펀딩비 {FU['src']}",
          f"시작: 우리 {E0} · 교수님 {PR0} (나스닥 {PW:.0%}) · 21등 {T21} (100억 기준, 11/26 02:45 순위표)", ""]
    summary = {}
    for nm_, title in (("A", "지금 보유 (역추세 20% + 선물 50%×3배) — 판정 대상"), ("E", "참고: 확대 (역추세 20% + 선물 약 74.5%×3배)")):
        Lx += [f"## {title}", "", "| 규칙 | 끝에 교수님 위 | 21등 아래로 | 축소 걸림 | 평균(시작 대비) | 중앙값 | 최악 |", "|---|---:|---:|---:|---:|---:|---:|"]
        for key in keys:
            r = res[(nm_, key)]
            o = np.array([x[0] for x in r])
            pb = np.mean([x[0] > x[1] for x in r])
            p21 = np.mean(o <= T21)
            ht = np.mean([x[2] for x in r])
            summary[(nm_, key)] = (pb, p21)
            Lx.append(f"| {lab(key)} | {pb:.1%} | {p21:.1%} | {ht:.0%} | {pc(o.mean()/E0-1)} | {pc(np.median(o)/E0-1)} | {pc(o.min()/E0-1)} |")
        Lx.append("")
    # 판정 (A 만)
    p0 = summary[("A", "none")][0]
    cand = sorted(keys, key=lambda k: (-summary[("A", k)][0], summary[("A", k)][1]))
    best = cand[0]
    tie = [k for k in cand if summary[("A", best)][0] - summary[("A", k)][0] <= 0.01]
    tie.sort(key=lambda k: summary[("A", k)][1])
    pick = None
    for k in tie + [c for c in cand if c not in tie]:
        if k == "none":
            pick = k
            break
        b, keep = k
        i = BS.index(b)
        nb = [BS[j] for j in (i - 1, i + 1) if 0 <= j < len(BS)]
        if all(summary[("A", (x, keep))][0] > p0 for x in nb):
            pick = k
            break
    Lx += ["## 판정 (미리 정한 순서)", "", f"- 교수님 위 확률 1등: {lab(best)} ({summary[('A', best)][0]:.1%}) · 축소 없음 {p0:.1%}",
           "- 1%p 안 후보 중 21등 아래 확률 낮은 순: " + ", ".join(f"{lab(k)} ({summary[('A', k)][1]:.1%})" for k in tie),
           f"- 이웃 안정까지 통과한 선택: **{lab(pick)}**", "",
           "## 한계", "- 하루 끝(코스피 종가 시각)에만 앞섰는지 확인한다고 근사 — 실제는 1시간마다 확인할 수 있어 더 빨리 걸릴 수 있다.",
           "- 교수님은 지금 보유(나스닥 46%)를 그대로 둔다고 가정, 21등도 고정. 다른 참가자도 움직인다.",
           "- 줄인 뒤 남은 선물은 강제청산을 무시(명목 75% 이하라 3일 안 청산은 드묾). 숏으로 뒤집힌 구간도 롱 가격 변화로 근사."]
    (ROOT / "report" / "backtest_lockin2.md").write_text("\n".join(Lx) + "\n", encoding="utf-8")
    print("\n".join(Lx))
    return 0


if __name__ == "__main__":
    sys.exit(main())
