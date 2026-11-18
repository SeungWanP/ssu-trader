"""
사전 등록 7(report/preregistration_final_week.md, 커밋 27691bd) 그대로 — 주인의 마지막 주 기준으로 고르는 방식의 표본 밖 검정.
입력: WIN=6 TMA=100 DUMP=... python tools/backtest_final.py 가 만든 구간별 결과(npz).
  python tools/backtest_oos_constrained.py <npz> → report/backtest_oos_constrained.md
"""
from __future__ import annotations

import datetime as dt
import math
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
BLOCK, NB, CAP = 12, 5000, 1.5
MAIN = ["전체 (2014-11~)", "코스피 하락·급락장", "BTC 급락 국면", "2025년 이후"]


def main() -> int:
    z = np.load(sys.argv[1], allow_pickle=False)
    names = list(z["names"])
    R, M = z["R"], z["M"]
    conds = list(z["conds"])
    F = {c: z[f"F{i}"] for i, c in enumerate(conds)}
    start, end = z["start"], z["end"]
    NS = R.shape[1]
    valid = np.array([bool(x) for x in start])
    CUR = names.index("현행")
    ok = np.isnan(R[:, valid]).mean(axis=1) < 0.05   # 값이 빠진 구간이 5% 미만인 후보(선물은 데이터 앞 60일이 빔) — 08:20 수정: 처음엔 하나라도 비면 뺐다

    def stats(mask):
        """4조건 평균 수익·MDD (후보별)."""
        rs, ms = [], []
        for c in MAIN:
            m = mask & F[c] & valid
            if m.sum() >= 5:
                rs.append(np.nanmean(R[:, m], axis=1))
                ms.append(np.nanmean(M[:, m], axis=1))
        return np.mean(rs, axis=0), np.mean(ms, axis=0)

    def pick(mask):
        r, m = stats(mask)
        cand = ok & (m <= m[CUR] * CAP)
        r2 = np.where(cand, r, -np.inf)
        return int(np.argmax(r2))

    rows, A, C, AM, CM = [], [], [], [], []
    for Y in range(2019, 2027):
        tr = valid & np.array([e < f"{Y}-01-01" for e in end])
        te = valid & np.array([x[:4] == str(Y) for x in start])
        if not tr.any() or not te.any():
            continue
        k = pick(tr)
        te = te & ~np.isnan(R[k])
        rows.append((Y, names[k], int(te.sum()), float(np.mean(R[k, te] - R[CUR, te])), float(np.mean(M[k, te])), float(np.mean(M[CUR, te]))))
        A += list(R[k, te]); C += list(R[CUR, te]); AM += list(M[k, te]); CM += list(M[CUR, te])
    A, C = np.array(A), np.array(C)
    d = A - C
    rng = np.random.default_rng(20261116)
    n = len(d)
    kb = -(-n // BLOCK)
    I = ((rng.integers(0, n, (NB, kb))[:, :, None] + np.arange(BLOCK)) % n).reshape(NB, -1)[:, :n]
    mu = float(d.mean())
    pA = float(((d - mu)[I].mean(axis=1) >= mu).mean())
    passA = mu > 0 and pA < 0.10
    mA, mC = float(np.mean(AM)), float(np.mean(CM))
    passB = mA <= mC * CAP

    # (다) 핸슨 SPA — 전체 기간에서 MDD 조건을 만족하는 후보
    allm = valid.copy()
    r_all, m_all = stats(allm)
    cands = [k for k in range(len(names)) if k != CUR and ok[k] and m_all[k] <= m_all[CUR] * CAP]
    w = np.zeros(NS)
    usec = [c for c in MAIN if (F[c] & valid).sum() >= 5]
    for c in usec:
        mm = F[c] & valid
        w[mm] += 1 / mm.sum()
    w /= len(usec)
    idx = np.where(valid)[0]
    Dm = np.nan_to_num(R[cands][:, idx] - R[CUR, idx], nan=0.0)   # 빈 구간은 차이 0
    ww = w[idx]
    mus = Dm @ ww
    nn = len(idx)
    kb2 = -(-nn // BLOCK)
    I2 = ((rng.integers(0, nn, (NB, kb2))[:, :, None] + np.arange(BLOCK)) % nn).reshape(NB, -1)[:, :nn]
    MUB = np.array([(Dm[:, I2[b]] @ ww[I2[b]]) / ww[I2[b]].sum() for b in range(NB)])
    om = np.sqrt(nn) * MUB.std(axis=0) + 1e-12
    t = np.sqrt(nn) * mus / om
    T = max(0.0, float(t.max()))
    muc = np.where(t >= -math.sqrt(2 * math.log(math.log(nn))), mus, 0.0)
    Tb = np.maximum(0, (np.sqrt(nn) * (MUB - mus + muc) / om).max(axis=1))
    pC = float((Tb >= T).mean())
    passC = pC < 0.10
    full = names[pick(allm)]
    verdict = f"세 시험 통과 → '{full}' 을 막바지에 쓰자고 제안" if (passA and passB and passC) else "현행 유지, 막바지 선물 /deny"

    def p(v):
        return f"{v*100:+.3f}%p"
    L = ["# 주인 마지막 주 기준(MDD 1.5배 이내 최대 수익)으로 고르는 방식 — 표본 밖 검정 (사전 등록 7, 커밋 27691bd)", "",
         f"실행 {dt.date.today()} · 6거래일 구간 · 비트코인 100일선 · 후보 {int(ok.sum())}개", "",
         f"## 판정: **{verdict}**", "",
         f"- (가) 표본 밖 평균 수익 차이 {p(mu)}, p = {pA:.3f} → {'통과' if passA else '실패'}",
         f"- (나) 표본 밖 평균 MDD {mA*100:.2f}% vs 현행 {mC*100:.2f}% × 1.5 = {mC*150:.2f}% → {'통과' if passB else '실패'}",
         f"- (다) 핸슨 SPA (MDD 조건 만족 후보 {len(cands)}개) p = {pC:.3f} → {'통과' if passC else '실패'}",
         f"- 전체 기간에 같은 방식으로 고르면: {full}", "",
         "## 워크포워드 — 해마다 그 전 데이터로 고른 것", "", "| 연도 | 고른 것 | 구간 | 평균 수익 차이 | MDD (고른 것 / 현행) |", "|---:|---|---:|---:|---|"]
    L += [f"| {Y} | {nm} | {c} | {p(dd)} | {a*100:.2f}% / {b*100:.2f}% |" for Y, nm, c, dd, a, b in rows]
    L += ["", "## 표본 밖 성적 (해마다 고른 것을 이어 붙임)", "", "| | 평균 | 중앙값 | 평균 MDD | 최악 |", "|---|---:|---:|---:|---:|",
          f"| 고른 것 | {A.mean()*100:+.2f}% | {np.median(A)*100:+.2f}% | {mA*100:.2f}% | {A.min()*100:+.1f}% |",
          f"| 현행 | {C.mean()*100:+.2f}% | {np.median(C)*100:+.2f}% | {mC*100:.2f}% | {C.min()*100:+.1f}% |"]
    (ROOT / "report" / "backtest_oos_constrained.md").write_text("\n".join(L) + "\n", encoding="utf-8")
    print("\n".join(L))
    return 0


if __name__ == "__main__":
    sys.exit(main())
