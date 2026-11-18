"""
지금 전략 + 비트코인 선물 얹기 — 사전 등록 9(report/preregistration_overlay.md, 커밋 f051e4d) 그대로 (2026-11-16).
  python tools/backtest_overlay.py → report/backtest_overlay.md, .csv
"""
from __future__ import annotations

import bisect
import csv
import datetime as dt
import math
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
    ma50, matr = bm.ma(P, 50), bm.ma(P, TMA)
    fd = FU["d"]
    Fd = lambda t: fd.get(ccal[t], FD)  # noqa: E731
    fxd = ser("KRW=X")
    fxc = sorted(fxd)
    fx = bm.asof(fxc, [fxd[d] for d in fxc])
    ci = lambda d: bisect.bisect_right(ccal, d) - 1  # noqa: E731

    def crash(t):
        m = ma50[t]
        return m == m and t >= 30 and P[t] / m - 1 <= -0.15 and P[t] / P[t - 30] - 1 <= -0.15

    def trend(t):
        m = matr[t]
        return None if m != m else (1 if P[t] > m else -1)

    def want(t, rule):
        if rule == "lo":
            return 1
        if rule == "so":
            return -1
        tr = trend(t)
        if tr is None:
            return 0
        if rule == "cl" and crash(t):
            return 1
        if rule == "cf" and crash(t):
            return 0
        return tr

    def fut(i0, i1, L, rule):
        """선물 몫 가치(달력일별, 시작 1). 진입 수량 고정, 진입가 기준 청산."""
        V, side, qty, Vm, out, dead = 1.0, 0, 0.0, 1.0, [], False
        converted = False
        for t in range(i0, i1 + 1):
            if t > i0 and side and not dead:
                # 청산가: 어제 종가 기준 증거금 Vm + side*qty*(px-어제 종가) = MM*qty*px  →  px_liq (진입 수량 고정이라 손실이 쌓이면 청산가가 다가옴)
                m0, ref = Vm, P[t - 1]
                if side > 0:
                    liq = (qty * ref - m0) / (qty * (1 - MM))
                    hit = Lo[t] <= liq
                else:
                    liq = (qty * ref + m0) / (qty * (1 + MM))
                    hit = H[t] >= liq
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
                if side:
                    V -= FEE * qty * P[t]
                out.append(V)
                break
            w_ = want(t, rule)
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

    cands = [("현행", 0, 0, None, None)]
    for w in WS:
        for L in LS_:
            for rule in RULES:
                for when in ("지금부터", "막바지"):
                    cands.append((f"선물 {int(w*100)}% {L}배 {RULES[rule]} · {when}", w, L, rule, when))
    K = len(cands)
    R = np.full((K, NS), np.nan)
    M = np.full((K, NS), np.nan)
    LQ = np.zeros((K, NS))
    for s in range(NS):
        bp = base_path(s, 0, WIN, 1.0)
        fcache, rcache = {}, {}
        for k, (name, w, L, rule, when) in enumerate(cands):
            if not w:
                path = bp
            else:
                k0 = 0 if when == "지금부터" else WIN - LATE
                i0, i1 = ci(EV[s + k0]), ci(EV[s + WIN])
                if i0 < 120:
                    continue
                key = (L, rule, k0)
                if key not in fcache:
                    fcache[key] = fut(i0, i1, L, rule)
                fp = fcache[key]
                pre = [bp[j] for j in range(k0)]
                # 막바지 시작 시점의 총자산에서 w 를 떼어 선물로
                tot = bp[k0]
                if k0 not in rcache:
                    rcache[k0] = base_path(s, k0, WIN, 1.0)
                rest = rcache[k0]
                rest = [x / rest[0] * tot * (1 - w) for x in rest]
                post = [rest[jj] + tot * w * fp[ci(EV[s + k0 + jj]) - i0] for jj in range(WIN - k0 + 1)]   # 비트코인 달력 위치로 (빠진 날짜가 있어 일수 차이를 쓰면 어긋남)
                path = pre + post
                LQ[k, s] = 1.0 if fp[-1] == 0 else 0.0
            arr = np.array(path)
            pk = np.maximum.accumulate(arr)
            M[k, s] = float((1 - arr / pk).max())
            R[k, s] = float(arr[-1] - 1)
    START = np.array(EV[:NS])
    END = np.array([EV[s + WIN] for s in range(NS)])
    FL = {"전체": np.ones(NS, bool), "코스피 하락·급락장": np.array([kreg.get(EV[s]) in ("BEAR", "CRASH") for s in range(NS)]),
          "BTC 급락 국면": np.array([crash(ci(EV[s])) for s in range(NS)]), "2025년 이후": START >= "2025-01-01"}
    okc = np.isnan(R).mean(axis=1) < 0.05

    def stat(mask):
        rs, tl = [], []
        for c in MAIN:
            m = mask & FL[c]
            if m.sum() >= 5:
                rs.append(np.nanmean(R[:, m], axis=1))
                tl.append(np.nanmean(np.where(np.isnan(R[:, m]), np.nan, (R[:, m] < -0.10).astype(float)), axis=1))
        return np.mean(rs, axis=0), np.mean(tl, axis=0)

    def pick(mask):
        r, tl = stat(mask)
        return int(np.argmax(np.where(okc & (tl <= 0.05), r, -np.inf)))

    rng = np.random.default_rng(20261116)
    rows, A, C = [], [], []
    for Y in range(2019, 2027):
        tr = np.array([e < f"{Y}-01-01" for e in END])
        te = np.array([x[:4] == str(Y) for x in START])
        if not tr.any() or not te.any():
            continue
        k = pick(tr)
        te = te & ~np.isnan(R[k])
        rows.append((Y, cands[k][0], int(te.sum()), float(np.mean(R[k, te] - R[0, te]))))
        A += list(R[k, te]); C += list(R[0, te])
    A, C = np.array(A), np.array(C)
    d = A - C
    mu = float(d.mean())
    nn = len(d)
    kb = -(-nn // BLOCK)
    I = ((rng.integers(0, nn, (NB, kb))[:, :, None] + np.arange(BLOCK)) % nn).reshape(NB, -1)[:, :nn]
    pA = float(((d - mu)[I].mean(axis=1) >= mu).mean())
    passA = mu > 0 and pA < 0.10

    allm = np.ones(NS, bool)
    r_all, tl_all = stat(allm)
    cs = [k for k in range(1, K) if okc[k] and tl_all[k] <= 0.05]
    w8 = np.zeros(NS)
    usec = [c for c in MAIN if FL[c].sum() >= 5]
    for c in usec:
        w8 += FL[c] / FL[c].sum()
    w8 /= len(usec)
    Dm = np.nan_to_num(R[cs] - R[0], nan=0.0)
    mus = Dm @ w8
    kb2 = -(-NS // BLOCK)
    I2 = ((rng.integers(0, NS, (NB, kb2))[:, :, None] + np.arange(BLOCK)) % NS).reshape(NB, -1)[:, :NS]
    MUB = np.array([(Dm[:, I2[b]] @ w8[I2[b]]) / w8[I2[b]].sum() for b in range(NB)])
    om = np.sqrt(NS) * MUB.std(axis=0) + 1e-12
    t = np.sqrt(NS) * mus / om
    T = max(0.0, float(t.max()))
    muc = np.where(t >= -math.sqrt(2 * math.log(math.log(NS))), mus, 0.0)
    Tb = np.maximum(0, (np.sqrt(NS) * (MUB - mus + muc) / om).max(axis=1))
    pB = float((Tb >= T).mean())
    passB = pB < 0.10

    best = pick(allm)
    bn, bw, bL, brule, bwhen = cands[best]
    def adj(a, b, seq):
        return a in seq and b in seq and abs(seq.index(a) - seq.index(b)) == 1
    nb = [k for k, c in enumerate(cands) if c[3] == brule and c[4] == bwhen and k != best and
          ((c[1] == bw and adj(c[2], bL, LS_)) or (c[2] == bL and adj(c[1], bw, WS)))] if bw else []
    passC = bool(bw) and all(r_all[k] > r_all[0] for k in nb) and len(nb) > 0
    verdict = f"근거 있음 → '{bn}'" if (passA and passB and passC) else "근거 없음 → 선물 안 씀, 현행 유지"

    def pc(v):
        return f"{v*100:+.2f}%"
    head = ("# 선물 얹기 전체 경우의 수 — 사전 등록 11 그대로 (report/preregistration_overlay_full.md, 커밋 7514d3c)" if FULL
            else "# 지금 전략 + 비트코인 선물 얹기 — 사전 등록 9 그대로 (report/preregistration_overlay.md, 커밋 f051e4d)")
    Lines = [head, "",
             f"실행 {dt.date.today()} · 10거래일 구간 {NS}개 ({EV[0]}~) · 후보 {K-1}개 + 현행 · 펀딩비 {FU['src']}", "",
             f"## 판정: **{verdict}**", "",
             f"- (가) 워크포워드 표본 밖 평균 수익 차이 {mu*100:+.3f}%p, p = {pA:.3f} → {'통과' if passA else '실패'}",
             f"- (나) 핸슨 SPA (−10% 확률 ≤5% 후보 {len(cs)}개) p = {pB:.3f} → {'통과' if passB else '실패'}",
             f"- (다) 이웃 안정성: 1등 '{bn}' 의 이웃 {len(nb)}개 " + ("모두 현행보다 높음 → 통과" if passC else "중 현행보다 낮은 것 있음(또는 이웃 없음) → 실패"), "",
             "## 워크포워드", "", "| 연도 | 고른 것 | 구간 | 현행 대비 평균 |", "|---:|---|---:|---:|"]
    Lines += [f"| {Y} | {nm} | {c} | {dd*100:+.3f}%p |" for Y, nm, c, dd in rows]
    Lines += ["", f"표본 밖 이어 붙인 성적: 고른 것 평균 {pc(A.mean())} · 중앙값 {pc(np.median(A))} · −10% {np.mean(A < -0.1)*100:.1f}% · 최악 {pc(A.min())} / "
              f"현행 {pc(C.mean())} · {pc(np.median(C))} · {np.mean(C < -0.1)*100:.1f}% · {pc(C.min())}", ""]
    order = np.argsort(-np.where(okc, r_all, -np.inf))
    Lines += ["## 전체 기간 (같은 표본, 4조건 평균)", "", "| 순위 | 선택지 | 평균 수익 | −10% 확률 | 전체 중앙값 | 전체 평균 MDD | 전체 최악 | BTC 급락 국면 평균 | 강제청산 |",
              "|---:|---|---:|---:|---:|---:|---:|---:|---:|"]
    for i, k in enumerate(order[:(25 if FULL else 15)], 1):
        m = FL["전체"] & ~np.isnan(R[k])
        mb = FL["BTC 급락 국면"] & ~np.isnan(R[k])
        Lines.append(f"| {i} | {cands[k][0]} | {pc(r_all[k])} | {tl_all[k]*100:.1f}% | {pc(np.median(R[k, m]))} | {np.mean(M[k, m])*100:.2f}% | {pc(np.min(R[k, m]))} | "
                     f"{pc(np.mean(R[k, mb]))} | {LQ[k, m].mean()*100:.1f}% |")
    r0 = int(np.where(order == 0)[0][0]) + 1
    m = FL["전체"]
    Lines.append(f"| {r0} | **현행** | {pc(r_all[0])} | {tl_all[0]*100:.1f}% | {pc(np.median(R[0, m]))} | {np.mean(M[0, m])*100:.2f}% | {pc(np.min(R[0, m]))} | "
                 f"{pc(np.mean(R[0, FL['BTC 급락 국면']]))} | 0% |")
    ku = int(np.argmax(np.where(okc, r_all, -np.inf)))
    mu_ = FL["전체"] & ~np.isnan(R[ku])
    Lines += ["", f"참고(판정 제외) — −10% 확률 조건 없이 평균 수익 1등: {cands[ku][0]} · 평균 {pc(r_all[ku])} · −10% 확률 {tl_all[ku]*100:.1f}% · 전체 중앙값 {pc(np.median(R[ku, mu_]))} · 최악 {pc(np.min(R[ku, mu_]))} · 강제청산 {LQ[ku, mu_].mean()*100:.1f}%"]
    Lines += ["", "## 한계", "- 선물 청산은 일봉 고가·저가로 판정(장중 순서 모름). 금액 충격 슬리피지 제외. 생존 편향(지금 코스피 101종목).",
              "- 10거래일 구간은 겹친다(블록 20 부트스트랩으로 보정)."]
    (ROOT / "report" / f"backtest_overlay{TAG}.md").write_text("\n".join(Lines) + "\n", encoding="utf-8")
    with (ROOT / "report" / f"backtest_overlay{TAG}.csv").open("w", encoding="utf-8", newline="") as f:
        wr = csv.writer(f)
        wr.writerow(["선택지", "4조건평균수익", "-10%확률"])
        for k in range(K):
            wr.writerow([cands[k][0], f"{r_all[k]:.5f}", f"{tl_all[k]:.4f}"])
    print("\n".join(Lines))
    return 0


if __name__ == "__main__":
    sys.exit(main())
