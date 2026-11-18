"""backtest_ta 검증 (읽기만): ① A0(직접 구현한 현행 역추세)이 다른 백테스트의 역추세 곡선(bm.xs_mom)과 같은가 ② 걸러내기 후보가 실제로 몇 종목을 고르나 ③ 미래 데이터 사용 여부(신호일 < 체결일)."""
import sys
from pathlib import Path
import numpy as np
import pandas as pd
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import backtest_multi as bm  # noqa: E402
from backtest_endgame_grid import download  # noqa: E402
import backtest_ta as T  # noqa: E402

D, _ = download()
ser = lambda s: D.get(s) or {}  # noqa: E731
kcal = sorted(ser("^KS11"))
kc = sorted(k[:-3] for k in D if k.endswith(".KS"))
KS = bm.Market(kcal, {**{c: ser(c + ".KS") for c in kc}, "KS11": ser("^KS11"), "UP": {d: float(i + 1) for i, d in enumerate(kcal)}})


def rev_score(s, j):
    p = KS.P[s]
    if j < 64 or p[j] != p[j] or p[j - 21] != p[j - 21]:
        return None
    return -(p[j] / p[j - 21] - 1)


ref = np.array(bm.xs_mom(KS, lambda i: kc, "UP", 2, 10, 1.0, bm.FEE["kospi"], rev_score, lambda s, j: True))
IND = {}
for c in kc:
    p = pd.Series(KS.P[c], dtype=float)
    ma20, sd20 = p.rolling(20).mean(), p.rolling(20).std()
    _, _, h = T.macd_hist(p)
    IND[c] = {"p": p.values, "rsi": T.rsi(p).values, "bbl": (ma20 - 2 * sd20).values, "ma200": p.rolling(200).mean().values, "h": h.values}


def r21(c, j):
    p = KS.P[c]
    if j < 64 or p[j] != p[j] or p[j - 21] != p[j - 21] or p[j - 63] != p[j - 63]:
        return None
    return p[j] / p[j - 21] - 1


F = {"A1": lambda c, j: IND[c]["rsi"][j] < 30, "A2": lambda c, j: IND[c]["p"][j] < IND[c]["bbl"][j],
     "A3": lambda c, j: IND[c]["p"][j] > IND[c]["ma200"][j], "A5": lambda c, j: IND[c]["h"][j] > IND[c]["h"][j - 1]}
cnt = {k: [] for k in F}
picks0 = []
for i in range(1, KS.T):
    if not KS.wk[i] or kcal[i] < "2002-01-01":
        continue
    j = i - 1
    sc = sorted((v, c) for c in kc if (v := r21(c, j)) is not None)
    picks0.append(len(sc[:10]))
    for k, f in F.items():
        cnt[k].append(len([c for _, c in sc if f(c, j)][:10]))


def a0_tgt(i):
    if not KS.wk[i]:
        return None
    j = i - 1
    sc = sorted((v, c) for c in kc if (v := r21(c, j)) is not None)
    return {c: 0.1 for _, c in sc[:10]}


a0 = np.array(bm.sim(KS.T, KS.R, a0_tgt, {c: bm.FEE["kospi"] for c in KS.R}))
i02 = next(i for i, d in enumerate(kcal) if d >= "2002-01-01")
r_ref = ref[-1] / ref[i02] - 1
r_a0 = a0[-1] / a0[i02] - 1
print(f"① 현행 역추세 곡선 대조 (A0 직접 구현 vs 다른 백테스트가 쓰는 xs_mom) 2002~ 누적: 기준 {r_ref*100:,.0f}% · A0 {r_a0*100:,.0f}% · 일간 수익 상관 {np.corrcoef(np.diff(ref[i02:])/ref[i02:-1], np.diff(a0[i02:])/a0[i02:-1])[0,1]:.4f}")
print("② 걸러내기 후보가 매주 고른 종목 수 (10개가 목표): 평균 / 0개인 주 비율")
for k, v in cnt.items():
    v = np.array(v)
    print(f"   {k}: {v.mean():.1f}개 / {np.mean(v == 0)*100:.0f}%")
print("③ 미래 데이터: 모든 신호는 j = i−1(전날 종가)로 계산하고 i 날 수익에 적용 — 코드 확인 (rev_curve·ON 시프트)")
