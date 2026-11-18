"""
기술적 분석 기준 넣기 — 사전 등록 10(report/preregistration_ta.md, 커밋 96b1fe9) 그대로 (2026-11-16).
  python tools/backtest_ta.py → report/backtest_ta.md
SPA 는 후보 9개가 모두 있는 공통 기간(비트코인 200일선 준비 뒤, 2015-05~)에서 한 번에 한다. 각 후보의 MDD·해마다 일관성은 그 후보 기간(A: 2002~, B: 2015-05~)으로 본다.
"""
from __future__ import annotations

import bisect
import datetime as dt
import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import backtest_multi as bm  # noqa: E402
from backtest_endgame_grid import download  # noqa: E402

WIN, BLOCK, NB, N_REV, FXC = 10, 20, 5000, 10, 0.0105
W0 = (0.55, 0.25, 0.20)


def rsi(s: pd.Series, n=14) -> pd.Series:
    d = s.diff()
    up = d.clip(lower=0).ewm(alpha=1 / n, adjust=False, min_periods=n).mean()
    dn = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False, min_periods=n).mean()
    return 100 - 100 / (1 + up / dn)


def macd_hist(s: pd.Series):
    m = s.ewm(span=12, adjust=False, min_periods=26).mean() - s.ewm(span=26, adjust=False, min_periods=26).mean()
    sig = m.ewm(span=9, adjust=False, min_periods=9).mean()
    return m, sig, m - sig


def main() -> int:
    from strategy_engine import Engine, load_config
    cfg = load_config()
    D, HL = download()
    ser = lambda s: D.get(s) or {}  # noqa: E731
    NAN = bm.NAN
    kcal = sorted(ser("^KS11"))
    kc = sorted(k[:-3] for k in D if k.endswith(".KS"))
    KS = bm.Market(kcal, {**{c: ser(c + ".KS") for c in kc}, "KS11": ser("^KS11"), "UP": {d: float(i + 1) for i, d in enumerate(kcal)}})
    EP = dt.date(1970, 1, 1)
    eng = Engine([(dt.date.fromisoformat(d) - EP).days for d in kcal], [[ser(c + ".KS").get(d, NAN) for d in kcal] for c in kc], KS.P["KS11"], cfg)
    RK = eng.run()
    kad = {kcal[RK["s0"] + k]: RK["eq"][k] for k in range(RK["len"])}

    # ── 종목 지표 (기본값 고정)
    IND = {}
    for c in kc:
        p = pd.Series(KS.P[c], dtype=float)
        ma20, sd20 = p.rolling(20).mean(), p.rolling(20).std()
        _, _, h = macd_hist(p)
        IND[c] = {"p": p.values, "rsi": rsi(p).values, "bbl": (ma20 - 2 * sd20).values, "ma200": p.rolling(200).mean().values,
                  "h": h.values}

    def r21(c, j):
        p = KS.P[c]
        if j < 64 or p[j] != p[j] or p[j - 21] != p[j - 21] or p[j - 63] != p[j - 63]:
            return None
        return p[j] / p[j - 21] - 1

    def ok_finite(x):
        return x == x

    FILT = {
        "A0": lambda c, j: True,
        "A1": lambda c, j: ok_finite(IND[c]["rsi"][j]) and IND[c]["rsi"][j] < 30,
        "A2": lambda c, j: ok_finite(IND[c]["bbl"][j]) and IND[c]["p"][j] < IND[c]["bbl"][j],
        "A3": lambda c, j: ok_finite(IND[c]["ma200"][j]) and IND[c]["p"][j] > IND[c]["ma200"][j],
        "A4": lambda c, j: True,
        "A5": lambda c, j: j >= 1 and ok_finite(IND[c]["h"][j]) and ok_finite(IND[c]["h"][j - 1]) and IND[c]["h"][j] > IND[c]["h"][j - 1],
    }

    def rev_curve(key):
        def tgt(i):
            if not KS.wk[i]:
                return None
            j = i - 1
            sc = []
            for c in kc:
                v = r21(c, j)
                if v is None:
                    continue
                if key == "A4":
                    rv = IND[c]["rsi"][j]
                    if rv != rv:
                        continue
                    sc.append((rv, c))
                else:
                    sc.append((v, c))
            sc.sort()
            pick = [c for _, c in sc if FILT[key](c, j)][:N_REV]
            return {c: 1.0 / N_REV for c in pick}
        return bm.sim(KS.T, KS.R, tgt, {c: bm.FEE["kospi"] for c in KS.R})

    REVC = {k: dict(zip(kcal, rev_curve(k))) for k in ("A0", "A1", "A2", "A3", "A4", "A5")}

    # ── 비트코인 신호 (전날 종가 기준)
    B = "BTC-USD"
    ccal = sorted(d for d in ser(B) if d >= "2014-09-17")
    P = pd.Series(bm.ffill(ccal, ser(B)), dtype=float)
    ma100, ma50, ma200 = P.rolling(100).mean(), P.rolling(50).mean(), P.rolling(200).mean()
    m, sg, _ = macd_hist(P)
    r14 = rsi(P)
    hi20, lo10 = P.rolling(20).max().shift(1), P.rolling(10).min().shift(1)
    don = np.zeros(len(P), bool)
    for t in range(1, len(P)):
        don[t] = don[t - 1]
        if P[t] > hi20[t]:
            don[t] = True
        elif P[t] < lo10[t]:
            don[t] = False
    SIG = {"B0": (P > ma100).values, "B1": (m > sg).values, "B2": (ma50 > ma200).values, "B3": don, "B4": (r14 > 50).values}
    ON = {}
    for k, s in SIG.items():
        on = np.zeros(len(P), bool)
        on[1:] = s[:-1]
        ON[k] = on
    fxd = ser("KRW=X")
    fxc = sorted(fxd)
    fx = bm.asof(fxc, [fxd[d] for d in fxc])
    ci = lambda d: bisect.bisect_right(ccal, d) - 1  # noqa: E731

    EV = [d for d in kcal if d >= "2002-01-01" and d in kad]
    n = len(EV)
    AD = np.array([kad[d] for d in EV])
    RVA = {k: np.array([REVC[k][d] for d in EV]) for k in REVC}
    has_btc = np.array([d >= ccal[0] for d in EV])
    bk = np.array([P[ci(d)] * fx(d) if h else 1.0 for d, h in zip(EV, has_btc)])
    ONK = {k: np.array([bool(ON[k][ci(d)]) if h else False for d, h in zip(EV, has_btc)]) for k in ON}
    NS = n - WIN

    def window(s, rv, onk):
        a, r, bv = W0[0], W0[1], W0[2]
        held, conv = bool(onk[s]), False
        if held:
            bv *= 1 - FXC - bm.FEE["coin"]
            conv = True
        path = [a + r + bv]
        for j in range(1, WIN + 1):
            t = s + j
            a *= AD[t] / AD[t - 1]
            r *= rv[t] / rv[t - 1]
            if held:
                bv *= bk[t] / bk[t - 1]
            if bool(onk[t]) != held:
                bv *= 1 - bm.FEE["coin"] - (0 if (conv or held) else FXC)
                conv = conv or not held
                held = not held
            path.append(a + r + bv)
        x = np.array(path)
        return x[-1] - 1, float((1 - x / np.maximum.accumulate(x)).max())

    cands = [("현행", "A0", "B0")] + [(k, k, "B0") for k in ("A1", "A2", "A3", "A4", "A5")] + [(k, "A0", k) for k in ("B1", "B2", "B3", "B4")]
    NAME = {"현행": "현행 (21일 낙폭 10종목 · 비트코인 100일선)", "A1": "역추세 + RSI(14)<30 만", "A2": "역추세 + 볼린저 하단 아래만",
            "A3": "역추세 + 200일선 위만", "A4": "역추세 대신 RSI(14) 낮은 순", "A5": "역추세 + MACD 히스토그램 반등만",
            "B1": "비트코인 MACD > 신호선", "B2": "비트코인 50일선 > 200일선", "B3": "비트코인 돈치안 20/10", "B4": "비트코인 RSI(14) > 50"}
    R = np.zeros((len(cands), NS))
    M = np.zeros((len(cands), NS))
    for k, (_, a, b) in enumerate(cands):
        for s in range(NS):
            R[k, s], M[k, s] = window(s, RVA[a], ONK[b])
    START = np.array(EV[:NS])
    own = {k: (START >= "2002-01-01") if c[0].startswith("A") or c[0] == "현행" else (START >= "2015-05-01") for k, c in enumerate(cands)}
    common = START >= "2015-05-01"
    for k, c in enumerate(cands):
        if c[0].startswith("B"):
            own[k] = common

    rng = np.random.default_rng(20261116)
    idx = np.where(common)[0]
    Dm = R[1:, idx] - R[0, idx]
    mus = Dm.mean(axis=1)
    nn = len(idx)
    kb = -(-nn // BLOCK)
    I = ((rng.integers(0, nn, (NB, kb))[:, :, None] + np.arange(BLOCK)) % nn).reshape(NB, -1)[:, :nn]
    MUB = np.array([Dm[:, I[b]].mean(axis=1) for b in range(NB)])
    om = np.sqrt(nn) * MUB.std(axis=0) + 1e-12
    t = np.sqrt(nn) * mus / om
    T = max(0.0, float(t.max()))
    muc = np.where(t >= -math.sqrt(2 * math.log(math.log(nn))), mus, 0.0)
    Tb = np.maximum(0, (np.sqrt(nn) * (MUB - mus + muc) / om).max(axis=1))
    pS = float((Tb >= T).mean())
    kbest = int(np.argmax(t)) + 1
    m_own = own[kbest]
    mdd_ratio = M[kbest, m_own].mean() / M[0, m_own].mean()
    years = sorted({x[:4] for x in START[m_own]})
    wins = sum(R[kbest, m_own & (np.char.startswith(START.astype(str), y))].mean() > R[0, m_own & (np.char.startswith(START.astype(str), y))].mean() for y in years)
    c1, c2, c3 = pS < 0.10 and mus[kbest - 1] > 0, mdd_ratio <= 1.25, wins >= len(years) * 2 / 3
    verdict = f"채택 제안 → {NAME[cands[kbest][0]]}" if (c1 and c2 and c3) else "지금 기준 유지 (기술적 지표를 넣어 확실히 나아지는 것 없음)"

    def pc(v):
        return f"{v*100:+.2f}%"
    L = ["# 기술적 분석 기준 넣기 — 사전 등록 10 그대로 (report/preregistration_ta.md, 커밋 96b1fe9)", "",
         f"실행 {dt.date.today()} · 10거래일 구간 · 지표 값 기본값 고정 · 후보 9개", "",
         f"## 판정: **{verdict}**", "",
         f"- 가장 강한 후보: {NAME[cands[kbest][0]]}",
         f"- (1) 핸슨 SPA (공통 기간 2015-05~, 구간 {nn}개) p = {pS:.3f}, 차이 {mus[kbest-1]*100:+.3f}%p → {'통과' if c1 else '실패'}",
         f"- (2) 평균 MDD 비 {mdd_ratio:.2f}배 (≤1.25) → {'통과' if c2 else '실패'}",
         f"- (3) 해마다 일관: {wins}/{len(years)}해에서 현행보다 높음 (3분의 2 이상) → {'통과' if c3 else '실패'}", "",
         "## 후보별 (각자 기간: A = 2002~, B = 2015-05~)", "",
         "| 후보 | 평균 수익 | 현행 대비 | 중앙값 | 평균 MDD | 최악 | 이긴 해 | 공통 기간 차이 |", "|---|---:|---:|---:|---:|---:|---:|---:|"]
    for k, c in enumerate(cands):
        mo = own[k]
        ys = sorted({x[:4] for x in START[mo]})
        wk = sum(R[k, mo & np.char.startswith(START.astype(str), y)].mean() > R[0, mo & np.char.startswith(START.astype(str), y)].mean() for y in ys) if k else 0
        L.append(f"| {NAME[c[0]]} | {pc(R[k, mo].mean())} | {pc(R[k, mo].mean() - R[0, mo].mean()) if k else '—'} | {pc(np.median(R[k, mo]))} | "
                 f"{M[k, mo].mean()*100:.2f}% | {pc(R[k, mo].min())} | {f'{wk}/{len(ys)}' if k else '—'} | {pc(mus[k-1]) if k else '—'} |")
    L += ["", "## 한계", "- 생존 편향(지금 코스피 101종목), 배당 미포함, 금액 충격 슬리피지 제외. 10거래일 구간은 겹친다(블록 20).",
          "- 걸러내기 후보(A1·A2·A3·A5)는 10종목을 못 채우면 남는 몫을 현금으로 둔다(종목당 2.5% 고정) — 그래서 위험과 수익이 함께 줄 수 있다."]
    (ROOT / "report" / "backtest_ta.md").write_text("\n".join(L) + "\n", encoding="utf-8")
    print("\n".join(L))
    return 0


if __name__ == "__main__":
    sys.exit(main())
