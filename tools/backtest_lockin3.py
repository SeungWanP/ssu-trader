"""
앞선 지금 선물 남길 비율 — 사전 등록 16-5(report/preregistration_rank.md) 그대로 (2026-11-26).
  우리 계산은 backtest_lockin.py(16-2) 의 A·D 와 같다. 교수님 = 나스닥100×원달러 46% + 현금.
  python tools/backtest_lockin3.py → report/backtest_lockin3.md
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

    REVW = float(os.environ.get("REVW", "0.2"))   # 16-6: 역추세 몫 남길 비중 (0.2 유지 / 0 전량 매도)
    HOL = os.environ.get("HOL") == "1"            # 16-7: 나스닥 휴장 반영 (반나절만, 원달러는 3일)
    NOW9 = os.environ.get("NOW9") == "1"          # 16-9: 14:30 순위표, 코스피 하락장 시작일도 따로
    TEAM = os.environ.get("TEAM") == "1" or NOW9          # 16-8: 팀 결정 비교 (11:23 순위표)
    REVD = int(os.environ.get("REVD", "3"))       # 역추세 몫을 들고 있는 거래일 수 (1 = 오늘 종가에 매도)
    E0, PR0, T21, PW = (0.9555, 0.9463, 0.8877, 0.46) if NOW9 else (0.9552, 0.9456, 0.8855, 0.46) if TEAM else (0.9502, 0.9464, 0.8856, 0.46) if HOL else (0.9568, 0.9465, 0.8850, 0.46)
    CUT = FEE + 0.0003
    NOW_N = 1.56                                   # 지금 선물 명목 / 총자산
    KS_ = (45.035 / 175.664, 0.0) if NOW9 else (1.0, 45.035 / 175.664, 0.0) if TEAM else (1.0, 0.5, 0.0) if HOL else (1.0, 0.75, 0.5, 0.25, 0.0)
    allst = [s for s in range(NS) if ci(EV[s]) >= 130]
    crst = [s for s in allst if crash_at(ci(EV[s]))]
    def run(starts):
        R = {k: [] for k in KS_}
        for s in starts:
            i0, i1 = ci(EV[s]), ci(EV[s + WIN])
            f3 = fut(i0, i1, 3)
            fe = f3[i1 - i0]                        # 그대로 들고 간 선물 몫(시작 1)
            rv = RV[s + min(REVD, WIN)] / RV[s]
            if HOL:
                nd1 = ndx(EV[s + 1]) / ndx(EV[s]) - 1
                prof = PR0 * (1 + PW * ((1 + 0.5 * nd1) * (fx(EV[s + WIN]) / fx(EV[s])) - 1))
            else:
                prof = PR0 * (1 + PW * (NK(EV[s + WIN]) / NK(EV[s]) - 1))
            for k in KS_:
                fut_pnl = 0.5 * k * (fe - 1)        # 선물 몫 0.5 ×3배 = 명목 150% ≈ 지금 156%
                cost = CUT * NOW_N * (1 - k)
                rw = REVW
                X = 1 + rw * (rv - 1) + fut_pnl - cost - (0.2 - rw) * bm.FEE["kospi"] - (rw * bm.FEE["kospi"] if REVD < 3 else 0)
                R[k].append((E0 * X, prof, fe == 0))
        return R
    pc = lambda v: f"{v*100:+.2f}%"  # noqa: E731
    spill = []
    if HOL:                                        # 파급효과: 미국 휴장 다음 한국 거래일의 코스피 하루 변동
        nset = set(ndc)
        k1 = KS.P["KS11"]
        rr = [(kcal[j], k1[j] / k1[j - 1] - 1) for j in range(1, len(kcal)) if k1[j] == k1[j] and k1[j - 1] == k1[j - 1] and kcal[j] > ndc[0]]
        def us_closed_before(d):                   # 한국 d 날 아침 전 미국 평일 밤이 휴장이었나
            x = dt.date.fromisoformat(d) - dt.timedelta(days=1)
            return x.weekday() < 5 and x.isoformat() not in nset and x.isoformat() < ndc[-1]
        h = np.array([r for d, r in rr if us_closed_before(d)])
        o = np.array([r for d, r in rr if not us_closed_before(d)])
        spill = [f"- 파급효과({ndc[0][:4]}~, 미국 휴장 판정 가능한 기간): 미국 휴장 다음 날 코스피 하루 변동 {h.std()*100:.2f}% ({len(h)}일) · 보통 날 {o.std()*100:.2f}% ({len(o)}일) · 평균 {h.mean()*100:+.2f}% vs {o.mean()*100:+.2f}%", ""]
    Lx = ["# 앞선 지금 선물 남길 비율 — 사전 등록 16-5 그대로 (report/preregistration_rank.md)", "",
          f"실행 {dt.date.today()} · 3거래일 · 펀딩비 {FU['src']}",
          f"역추세 코스피 {REVW:.0%} {'유지' if REVW >= 0.2 else '(전량 매도)'}{f' · {REVD}거래일 뒤 매도' if REVD < 3 else ''} · 시작: 우리 {E0} · 교수님 {PR0} (나스닥 {PW:.0%}) · 21등 {T21} (100억 기준, 11/26 {'14:30' if NOW9 else '11:23' if TEAM else '10:18' if HOL else '09:24'} 순위표) · 지금 선물 명목 약 {NOW_N:.0%}", ""]
    Lx += spill
    summ = {}
    k1 = KS.P["KS11"]
    def kdown(s):                                  # 시작일 코스피가 60일선 아래
        j = kcal.index(EV[s]) if EV[s] in kcal else None
        if j is None or j < 60:
            return False
        w = [x for x in k1[j - 59:j + 1] if x == x]
        return len(w) > 50 and k1[j] < np.mean(w)
    kst = [s for s in crst if kdown(s)]
    groups = (("BTC 급락 국면 시작 — 판정 대상", crst), ("BTC 급락 + 코스피 60일선 아래 시작 (16-9)", kst), ("참고: 모든 날", allst)) if NOW9 \
        else (("BTC 급락 국면 시작 — 판정 대상", crst), ("참고: 모든 날", allst))
    for title, st_ in groups:
        R = run(st_)
        Lx += [f"## {title} ({len(st_)}구간)", "", "| 선물 남김 | 명목 | 끝에 교수님 위 | 21등 아래로 | 평균(시작 대비) | 중앙값 | 최악 | 강제청산 |", "|---:|---:|---:|---:|---:|---:|---:|---:|"]
        for k in KS_:
            r = R[k]
            o = np.array([x[0] for x in r])
            pb = np.mean([x[0] > x[1] for x in r])
            p21 = np.mean(o <= T21)
            lq = np.mean([x[2] for x in r]) if k > 0 else 0.0
            if st_ is crst:
                summ[k] = (pb, p21)
            Lx.append(f"| {k:.0%} | {k*NOW_N:.0%} | {pb:.1%} | {p21:.1%} | {pc(o.mean()/E0-1)} | {pc(np.median(o)/E0-1)} | {pc(o.min()/E0-1)} | {lq:.1%} |")
        Lx.append("")
    best = max(KS_, key=lambda k: (summ[k][0], -summ[k][1]))
    tie = sorted([k for k in KS_ if summ[best][0] - summ[k][0] <= 0.01], key=lambda k: summ[k][1])
    Lx += ["## 판정 (미리 정한 순서)", "", f"- 교수님 위 확률 1등: 남김 {best:.0%} ({summ[best][0]:.1%})",
           "- 1%p 안 후보(21등 아래 확률 낮은 순): " + ", ".join(f"{k:.0%} ({summ[k][1]:.1%})" for k in tie),
           f"- 선택: **선물 {tie[0]:.0%} 남김**", "",
           "## 한계", "- 교수님은 지금 보유(나스닥 46%) 그대로, 21등 고정 가정. 다른 참가자도 움직인다.",
           "- 선물 몫은 16-2 의 A 모델(증거금 50% × 3배, 이미 롱 보유)을 비율 k 로 줄인 것. 실제 명목 156% 와 약간 다르다."]
    (ROOT / "report" / (("backtest_lockin3_now" if NOW9 else "backtest_lockin3_team" if TEAM else "backtest_lockin3_hol" if HOL else "backtest_lockin3") + ("" if REVW >= 0.2 else "_rev0") + ("" if REVD >= 3 else f"_revd{REVD}") + ".md")).write_text("\n".join(Lx) + "\n", encoding="utf-8")
    print("\n".join(Lx))
    return 0


if __name__ == "__main__":
    sys.exit(main())
