"""
전략 전체 검정 — 사전 등록 2(report/preregistration_full.md) 그대로 (2026-11-16).
후보 = 코스피 몫 종류(적응형 · 지수 보유 · 지수 60일선 필터) × 비중 a × 역추세 r × 비트코인 b (나머지 현금).
점수 = 11거래일 수익 − 0.75×MDD. (가) 워크포워드 (나) 핸슨 SPA (다) 현행 vs 현금·코스피 보유.
  python tools/backtest_oos_full.py → report/backtest_oos_full.md
"""
from __future__ import annotations

import bisect
import datetime as dt
import math
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import backtest_multi as bm  # noqa: E402
from backtest_endgame_grid import FXC, download  # noqa: E402

WIN, LAM, BLOCK, NB = 11, 0.75, 22, 5000
KO = {"ad": "적응형", "kh": "코스피 보유", "k60": "코스피 60일선"}


def main() -> int:
    from strategy_engine import Engine, load_config
    cfg = load_config()
    D, _HL = download()
    ser = lambda s: D.get(s) or {}  # noqa: E731
    NAN = bm.NAN
    kcal = sorted(ser("^KS11"))
    kcodes = sorted(k[:-3] for k in D if k.endswith(".KS"))
    KS = bm.Market(kcal, {**{c: ser(c + ".KS") for c in kcodes}, "KS11": ser("^KS11"),
                          "UP": {d: float(i + 1) for i, d in enumerate(kcal)}})
    EP = dt.date(1970, 1, 1)
    eng = Engine([(dt.date.fromisoformat(d) - EP).days for d in kcal],
                 [[ser(c + ".KS").get(d, NAN) for d in kcal] for c in kcodes], KS.P["KS11"], cfg)
    RK = eng.run()
    kad = {kcal[RK["s0"] + k]: RK["eq"][k] for k in range(RK["len"])}
    kreg = {kcal[i]: eng.REG[i] for i in range(len(kcal))}
    KI = bm.ffill(kcal, ser("^KS11"))
    m60 = bm.ma(KI, 60)
    kh, k60, pos = {}, {}, 0
    vh, vf = 1.0, 1.0
    for i, d in enumerate(kcal):
        if i:
            vh *= KI[i] / KI[i - 1]
            vf *= 1 + pos * (KI[i] / KI[i - 1] - 1)
            w_ = 1 if (m60[i] == m60[i] and KI[i] > m60[i]) else 0
            if w_ != pos:
                vf *= 1 - bm.FEE["kospi"]
                pos = w_
        kh[d], k60[d] = vh, vf

    def rev_score(s, j):
        p = KS.P[s]
        if j < 64 or p[j] != p[j] or p[j - 21] != p[j - 21]:
            return None
        return -(p[j] / p[j - 21] - 1)

    REV = dict(zip(kcal, bm.xs_mom(KS, lambda i: kcodes, "UP", 2, 10, 1.0, bm.FEE["kospi"], rev_score, lambda s, j: True)))
    B = "BTC-USD"
    ccal = sorted(d for d in ser(B) if d >= "2014-09-17")
    P = bm.ffill(ccal, ser(B))
    ma50 = bm.ma(P, 50)
    fxd = ser("KRW=X")
    fxc = sorted(fxd)
    fx = bm.asof(fxc, [fxd[d] for d in fxc])
    ci = lambda d: bisect.bisect_right(ccal, d) - 1  # noqa: E731

    def crash(t):
        m = ma50[t]
        return m == m and t >= 30 and P[t] / m - 1 <= -0.15 and P[t] / P[t - 30] - 1 <= -0.15

    E, ps = [1.0], 0
    for t in range(1, len(ccal)):
        v = E[-1] * (1 + ps * (P[t] / P[t - 1] - 1))
        m = ma50[t]
        w_ = 0 if m != m else (1 if P[t] > m else 0)
        if w_ != ps:
            v *= 1 - bm.FEE["coin"]
            ps = w_
        E.append(v)
    btc = bm.asof(ccal, E)

    EV = [d for d in kcal if d >= "2014-11-20" and d in kad and d in REV]
    n = len(EV)
    SER = {"ad": np.array([kad[d] for d in EV]), "kh": np.array([kh[d] for d in EV]), "k60": np.array([k60[d] for d in EV]),
           "rev": np.array([REV[d] for d in EV]), "btc": np.array([btc(d) * fx(d) for d in EV])}
    NS = n - WIN  # 구간 s: EV[s] 시작 ~ EV[s+WIN]
    J = np.arange(WIN + 1)
    REL = {k: v[np.arange(NS)[:, None] + J[None, :]] / v[:NS, None] for k, v in SER.items()}

    cands = []
    for typ in ("ad", "kh", "k60"):
        for a in (0, 0.25, 0.5, 0.55, 0.75, 1.0):
            if a == 0 and typ != "ad":
                continue
            for r in (0, 0.15, 0.25, 0.35, 0.5):
                for b in (0, 0.1, 0.2, 0.3):
                    if a + r + b <= 1 + 1e-9:
                        cands.append((typ, a, r, b))

    def nm(c):
        typ, a, r, b = c
        cash = 1 - a - r - b
        parts = ([f"{KO[typ]} {a*100:.0f}"] if a else []) + ([f"역추세 {r*100:.0f}"] if r else []) + ([f"비트코인 {b*100:.0f}"] if b else []) \
            + ([f"현금 {cash*100:.0f}"] if cash > 1e-9 else [])
        return " · ".join(parts) or "현금 100"
    names = [nm(c) for c in cands]
    CUR = cands.index(("ad", 0.55, 0.25, 0.2))
    CASH = cands.index(("ad", 0, 0, 0))
    KH = cands.index(("kh", 1.0, 0, 0))
    SC = np.empty((len(cands), NS))
    RT = np.empty((len(cands), NS))
    MD = np.empty((len(cands), NS))
    for k, (typ, a, r, b) in enumerate(cands):
        path = a * REL[typ] + r * REL["rev"] + b * (1 - FXC) * REL["btc"] + (1 - a - r - b)
        pk = np.maximum.accumulate(path, axis=1)
        mdd = (1 - path / pk).max(axis=1)
        ret = path[:, -1] / path[:, 0] - 1
        RT[k], MD[k], SC[k] = ret, mdd, ret - LAM * mdd

    START = np.array([EV[s] for s in range(NS)])
    END = np.array([EV[s + WIN] for s in range(NS)])
    MAIN = ["전체", "코스피 하락·급락장", "BTC 급락 국면", "2025년 이후"]
    FLG = {"전체": np.ones(NS, bool),
           "코스피 하락·급락장": np.array([kreg.get(EV[s]) in ("BEAR", "CRASH") for s in range(NS)]),
           "BTC 급락 국면": np.array([crash(ci(EV[s])) for s in range(NS)]),
           "2025년 이후": START >= "2025-01-01"}

    def crit(mask):
        vals = []
        for c in MAIN:
            m = mask & FLG[c]
            if m.sum() >= 5:
                vals.append(SC[:, m].mean(axis=1))
        return np.mean(vals, axis=0)

    rng = np.random.default_rng(20261116)

    def blocks(nn, nb):
        k_ = -(-nn // BLOCK)
        st = rng.integers(0, nn, (nb, k_))
        return ((st[:, :, None] + np.arange(BLOCK)[None, None, :]) % nn).reshape(nb, -1)[:, :nn]

    def boot_p(diff):
        diff = np.asarray(diff)
        mu = diff.mean()
        I = blocks(len(diff), NB)
        bm_ = (diff - mu)[I].mean(axis=1)
        return float(mu), float((bm_ >= mu).mean())

    # (가) 워크포워드
    wf_rows, diff = [], []
    for Y in range(2019, 2027):
        tr = END < f"{Y}-01-01"
        te = np.array([x[:4] == str(Y) for x in START])
        if tr.sum() == 0 or te.sum() == 0:
            continue
        k = int(np.argmax(crit(tr)))
        d = SC[k, te] - SC[CUR, te]
        wf_rows.append((Y, names[k], int(te.sum()), float(d.mean())))
        diff += list(d)
    wf_mu, wf_p = boot_p(diff)

    # (나) 핸슨 SPA (4조건 평균 가중)
    allm = np.ones(NS, bool)
    usec = [c for c in MAIN if FLG[c].sum() >= 5]
    w = np.zeros(NS)
    for c in usec:
        w += FLG[c] / FLG[c].sum()
    w /= len(usec)
    others = [k for k in range(len(cands)) if k != CUR]
    Dm = SC[others] - SC[CUR]
    mu = Dm @ w
    I = blocks(NS, NB)
    MUB = np.empty((NB, len(others)))
    for b_ in range(NB):
        wi = w[I[b_]]
        MUB[b_] = (Dm[:, I[b_]] @ wi) / wi.sum()
    om = np.sqrt(NS) * MUB.std(axis=0) + 1e-12
    t = np.sqrt(NS) * mu / om
    T = max(0.0, float(t.max()))
    muc = np.where(t >= -math.sqrt(2 * math.log(math.log(NS))), mu, 0.0)
    Tb = np.maximum(0, (np.sqrt(NS) * (MUB - mu + muc) / om).max(axis=1))
    spa_p = float((Tb >= T).mean())
    spa_best = names[others[int(np.argmax(t))]]

    # (다) 현행 vs 현금·코스피 보유
    def vs(k2):
        d = SC[CUR] - SC[k2]
        m_ = float(d @ w)
        Ib = blocks(NS, NB)
        bs = np.array([((d - m_)[Ib[i]] @ w[Ib[i]]) / w[Ib[i]].sum() for i in range(NB)])
        return m_, float((bs >= m_).mean())
    vcash, vkh = vs(CASH), vs(KH)

    full = crit(allm)
    order = np.argsort(-full)
    rank = {int(k): i + 1 for i, k in enumerate(order)}
    passA, passB = wf_mu > 0 and wf_p < 0.10, spa_p < 0.10
    best = names[int(order[0])]
    verdict = f"변경 → {best}" if (passA and passB and int(order[0]) != CUR) else "현행 유지"

    def pp(v):
        return f"{v*100:+.3f}%p"

    def row(k):
        m = FLG["전체"]
        return f"{full[k]*100:+.2f}% | {RT[k, m].mean()*100:+.2f}% | {MD[k, m].mean()*100:.1f}% | {RT[k, m].min()*100:+.1f}%"
    L = ["# 전략 전체 검정 결과 — 사전 등록 2(report/preregistration_full.md, 커밋 5cd1b1d) 그대로", "",
         f"실행 {dt.date.today()} · 후보 {len(cands)}개 · 구간 {NS}개(11거래일, {EV[0]}~) · 점수 = 수익 − {LAM}×MDD", "",
         f"## 판정: **{verdict}**", "",
         f"- (가) 워크포워드 표본 밖 차이 {pp(wf_mu)}, p = {wf_p:.3f} → {'통과' if passA else '실패'}",
         f"- (나) 핸슨 SPA: 가장 강한 후보 '{spa_best}', p = {spa_p:.3f} → {'통과' if passB else '실패'}",
         f"- (다) 현행 − 현금 100: {pp(vcash[0])} (p = {vcash[1]:.3f}) · 현행 − 코스피 보유 100: {pp(vkh[0])} (p = {vkh[1]:.3f})", "",
         "## (가) 워크포워드 — 해마다 그 전 데이터로만 고른 것", "", "| 시험 연도 | 고른 비중 | 구간 | 현행 대비 |", "|---:|---|---:|---:|"]
    L += [f"| {Y} | {nm_} | {c_} | {pp(d_)} |" for Y, nm_, c_, d_ in wf_rows]
    L += ["", "## 전체 기간 순위 (같은 표본 — 참고)", "", "| 순위 | 비중 | 4조건 점수 | 전체 평균 수익 | 평균 MDD | 최악 |", "|---:|---|---:|---:|---:|---:|"]
    for k in list(order[:12]):
        L.append(f"| {rank[int(k)]} | {names[int(k)]} | {row(int(k))} |")
    for k in (CUR, CASH, KH, cands.index(("ad", 1.0, 0, 0)), cands.index(("ad", 0.8, 0, 0.2)) if ("ad", 0.8, 0, 0.2) in cands else cands.index(("ad", 0.75, 0, 0.2)),
              cands.index(("k60", 0.55, 0.25, 0.2)), cands.index(("kh", 0.55, 0.25, 0.2))):
        if rank[k] > 12:
            L.append(f"| {rank[k]} | {'**' + names[k] + ' (현행)**' if k == CUR else names[k]} | {row(k)} |")
    L += ["", "## 한계", "- 적응형 코스피 규칙의 내부 값은 2000~2026 데이터로 골랐다 → 이 검정에서 '적응형' 몫은 표본 밖이 아니다. 비중·대안 비교만 표본 밖이다.",
          "- 생존 편향(지금 살아남은 대형주로 과거 시험), 배당 미포함, 금액 충격 슬리피지 제외.",
          "- 비트코인 데이터 때문에 2014-11 부터. 겹치는 구간은 블록 22로 묶어 검정했다."]
    (ROOT / "report" / "backtest_oos_full.md").write_text("\n".join(L) + "\n", encoding="utf-8")
    print("\n".join(L))
    return 0


if __name__ == "__main__":
    sys.exit(main())
