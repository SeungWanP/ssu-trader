"""
최종 비교 — 지금까지 얘기한 모든 경우의 수를 같은 조건에서 (2026-11-16, 주인 요청).

점수 = 구간 수익률 − 그 구간 최대 낙폭(MDD), 구간 평균. (채점 = 수익률 + MDD, 가중 비공개 → 같은 무게)
구간 = 남은 11거래일(11/16~11/30), 2014-11 부터 매 거래일 시작.
경우의 수:
  · 현행 (적응형 55 · 역추세 10종목 25 · 비트코인 현물 50일선 20)
  · 역추세 비중 25/40/50/75/100% × 5·10종목 × 시기(처음부터 / 마지막 6거래일만)
  · 비트코인 현물: 50일선 위 또는 급락이면 보유
  · 선물 몫 w 10/20/30/50/100% × 1·2·3·5배 × 방향(50일선 롱숏 / 급락→쉼 / 급락→롱 / 롱만 / 숏만) × 시기
    (선물 몫 외 나머지 ×(1−w))
  · 조합: 역추세 50% + 선물, 현물 급락 보유 + 선물
데이터·비용은 backtest_competition 과 같음.
  python tools/backtest_final.py → report/backtest_final.md, .csv
"""
from __future__ import annotations

import bisect
import csv
import datetime as dt
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import backtest_multi as bm  # noqa: E402
from backtest_endgame_grid import FD, FEE, FXC, MM, download, funding  # noqa: E402

WIN = int(os.environ.get("WIN", "11"))
LATE = 6
TMA = int(os.environ.get("TMA", "50"))   # 추세 기준 N일선 (비트코인 현물·선물 방향). 급락 국면 정의는 50일선 그대로
TAG = ("" if TMA == 50 else f"_ma{TMA}") + ("" if WIN == 11 else f"_{WIN}d")
RULE_KO = {"ls": "50일선 롱숏", "ls_flat": "급락→쉼", "ls_long": "급락→롱", "long": "롱만", "short": "숏만"}


def main() -> int:
    from strategy_engine import Engine, load_config
    cfg = load_config()
    D, HL = download()
    FU = funding()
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

    def rev_score(s, j):
        p = KS.P[s]
        if j < 64 or p[j] != p[j] or p[j - 21] != p[j - 21]:
            return None
        return -(p[j] / p[j - 21] - 1)

    REV = {N: dict(zip(kcal, bm.xs_mom(KS, lambda i: kcodes, "UP", 2, N, 1.0, bm.FEE["kospi"], rev_score, lambda s, j: True))) for N in (5, 10)}
    B = "BTC-USD"
    ccal = sorted(d for d in ser(B) if d >= "2014-09-17")
    P = bm.ffill(ccal, ser(B))
    H, Lo = bm.ffill(ccal, HL["h"]), bm.ffill(ccal, HL["l"])
    ma50 = bm.ma(P, 50)
    matr = bm.ma(P, TMA)
    fd = FU["d"]
    F = lambda t: fd.get(ccal[t], FD)  # noqa: E731
    fxd = ser("KRW=X")
    fxc = sorted(fxd)
    fx = bm.asof(fxc, [fxd[d] for d in fxc])
    ci = lambda d: bisect.bisect_right(ccal, d) - 1  # noqa: E731

    def crash(t):
        m = ma50[t]
        return m == m and t >= 30 and P[t] / m - 1 <= -0.15 and P[t] / P[t - 30] - 1 <= -0.15

    def spot_curve(rule):
        E, pos = [1.0], 0
        for t in range(1, len(ccal)):
            v = E[-1] * (1 + pos * (P[t] / P[t - 1] - 1))
            m = matr[t]
            w_ = 0 if m != m else (1 if (P[t] > m or (rule == "crash" and crash(t))) else 0)
            if w_ != pos:
                v *= 1 - bm.FEE["coin"]
                pos = w_
            E.append(v)
        return bm.asof(ccal, E)

    def want(t, rule):
        m = matr[t]
        if rule == "long":
            return 1
        if rule == "short":
            return -1
        if m != m:
            return 0
        if rule == "ls_flat" and crash(t):
            return 0
        if rule == "ls_long" and crash(t):
            return 1
        return 1 if P[t] > m else -1

    cache = {}

    def fut_path(i0, days, L, rule):
        key = (i0, days, L, rule)
        if key in cache:
            return cache[key]
        V, side, out, dead = 1 - FXC, 0, [], False
        for t in range(i0, i0 + days + 1):
            if t > i0 and side and not dead:
                adv = (1 - Lo[t] / P[t - 1]) if side > 0 else (H[t] / P[t - 1] - 1)
                if adv >= 1 / L - MM:
                    V, dead = 0.0, True
                else:
                    V *= 1 + side * L * (P[t] / P[t - 1] - 1) - side * L * F(t)
                    if V <= 0:
                        V, dead = 0.0, True
            if t == i0 + days:
                if not dead:
                    V *= 1 - FEE * L * abs(side)
                out.append(V)
                break
            if not dead:
                w_ = want(t, rule)
                if w_ != side:
                    V *= 1 - FEE * L * abs(w_ - side)
                    side = w_
            out.append(V)
        cache[key] = (out, dead)
        return cache[key]

    SP = {"ls": spot_curve("ls"), "crash": spot_curve("crash")}
    EV = [d for d in kcal if d >= "2014-11-20" and d in kad and d in REV[10]]
    AD = [kad[d] for d in EV]
    RV = {N: [REV[N][d] for d in EV] for N in REV}
    BT = {k: [f(d) * fx(d) for d in EV] for k, f in SP.items()}
    W0 = (0.55, 0.25, 0.20)

    def weights(r):
        k = (1 - r) / (W0[0] + W0[2])
        return W0[0] * k, r, W0[2] * k

    # (이름, 분류, 역추세 r, N, 현물 규칙, 선물 w, L, 방향, 시기)
    opts = [("현행", "현행", 0.25, 10, "ls", 0, 0, "-", "처음부터"),
            ("역추세 25% 5종목", "역추세 확대", 0.25, 5, "ls", 0, 0, "-", "처음부터"),
            ("비트코인 현물 급락 보유", "현물 급락 보유", 0.25, 10, "crash", 0, 0, "-", "처음부터")]
    for r in (0.4, 0.5, 0.75, 1.0):
        for N in (10, 5):
            for when in ("처음부터", "막바지"):
                opts.append((f"역추세 {int(r*100)}% {N}종목 · {when}", "역추세 확대", r, N, "ls", 0, 0, "-", when))
    for w in (0.1, 0.2, 0.3, 0.5, 1.0):
        for L in (1, 2, 3, 5):
            for rule in RULE_KO:
                for when in ("처음부터", "막바지"):
                    opts.append((f"선물 {int(w*100)}% {L}배 {RULE_KO[rule]} · {when}", "선물 " + RULE_KO[rule], 0.25, 10, "ls", w, L, rule, when))
    for w in (0.2, 0.3):
        for L in (2, 3):
            for rule in ("ls", "ls_long"):
                opts.append((f"역추세 50% + 선물 {int(w*100)}% {L}배 {RULE_KO[rule]} · 처음부터", "조합", 0.5, 10, "ls", w, L, rule, "처음부터"))
                opts.append((f"현물 급락 보유 + 선물 {int(w*100)}% {L}배 {RULE_KO[rule]} · 처음부터", "조합", 0.25, 10, "crash", w, L, rule, "처음부터"))

    def flags(d):
        i = ci(d)
        kr = kreg.get(d)
        return {"전체 (2014-11~)": True, "코스피 하락·급락장": kr in ("BEAR", "CRASH"), "BTC 급락 국면": crash(i),
                "2025년 이후": d >= "2025-01-01", "2026 급락장 (6/22~)": d >= "2026-06-22",
                "코스피 급락장 + BTC 급락 (지금과 같음)": kr == "CRASH" and crash(i)}
    MAIN = ["전체 (2014-11~)", "코스피 하락·급락장", "BTC 급락 국면", "2025년 이후"]

    res = {o[0]: {} for o in opts}
    for s in range(1, len(EV) - WIN):
        fl = flags(EV[s - 1])
        b0 = BT["ls"]
        base = [W0[0] * AD[s - 1 + j] / AD[s - 1] + W0[1] * RV[10][s - 1 + j] / RV[10][s - 1]
                + W0[2] * (1 - FXC) * b0[s - 1 + j] / b0[s - 1] for j in range(WIN + 1)]
        for name, _, r, N, brule, w, L, rule, when in opts:
            k = 0 if when == "처음부터" else WIN - LATE
            a, rr, bb = weights(r)
            rv, bt = RV[N], BT[brule]
            j0 = s - 1 + k
            cost = abs(r - 0.25) * 0.002 + (bm.FEE["coin"] * W0[2] if brule != "ls" and k == 0 else 0)
            new = [a * AD[s - 1 + j] / AD[j0] + rr * rv[s - 1 + j] / rv[j0] + bb * bt[s - 1 + j] / bt[j0] for j in range(k, WIN + 1)]
            fp, liq = None, False
            if w:
                d0 = EV[j0]
                i0 = ci(d0)
                days = (dt.date.fromisoformat(EV[s - 1 + WIN]) - dt.date.fromisoformat(d0)).days
                if i0 < 60 or i0 + days >= len(ccal):
                    continue
                fp, liq = fut_path(i0, days, L, rule)
            vk = base[k] * (1 - cost)
            tail = []
            for jj, j in enumerate(range(k, WIN + 1)):
                v = (1 - w) * new[jj]
                if w:
                    v += w * fp[(dt.date.fromisoformat(EV[s - 1 + j]) - dt.date.fromisoformat(EV[j0])).days]
                tail.append(vk * v)
            path = base[:k] + tail
            pk, mdd = path[0], 0.0
            for v in path:
                pk = max(pk, v)
                mdd = max(mdd, 1 - v / pk)
            ret = path[-1] - 1   # 시작 가치 1 기준 — 시작 때 낸 비용 반영 (11/16 07:50 수정)
            for c, ok in fl.items():
                if ok:
                    res[name].setdefault(c, []).append((ret, mdd, liq, s))
    conds = list(flags(EV[-2]).keys())
    if os.environ.get("DUMP"):          # 표본 밖 검정용 구간별 결과 (사전 등록 7)
        import numpy as np
        NS_ = len(EV) - WIN
        R_ = np.full((len(opts), NS_), np.nan)
        M_ = np.full((len(opts), NS_), np.nan)
        for oi, o in enumerate(opts):
            for ret, mdd, _liq, s_ in res[o[0]].get("전체 (2014-11~)", []):
                R_[oi, s_], M_[oi, s_] = ret, mdd
        F_ = {c: np.zeros(NS_, bool) for c in conds}
        for c in conds:
            for _r, _m, _l, s_ in res["현행"].get(c, []):
                F_[c][s_] = True
        np.savez(os.environ["DUMP"], names=np.array([o[0] for o in opts]), R=R_, M=M_,
                 start=np.array([EV[s_ - 1] if s_ >= 1 else "" for s_ in range(NS_)]),
                 end=np.array([EV[s_ - 1 + WIN] if s_ >= 1 else "" for s_ in range(NS_)]),
                 conds=np.array(conds), **{f"F{i}": F_[c] for i, c in enumerate(conds)})

    def summ(x):
        if len(x) < 5:
            return None
        r = sorted(v[0] for v in x)
        n = len(r)
        mu = sum(r) / n
        md = sum(v[1] for v in x) / n
        ep, prev = 0, -99
        for v in sorted(v[3] for v in x):
            if v - prev >= WIN:
                ep, prev = ep + 1, v
        return {"n": n, "ep": ep, "mean": mu, "med": r[n // 2], "mdd": md, "score": mu - md,
                "dn10": sum(v < -0.10 for v in r) / n, "worst": r[0], "liq": sum(v[2] for v in x) / n}

    S = {o[0]: {c: summ(res[o[0]].get(c, [])) for c in conds} for o in opts}
    fam = {o[0]: o[1] for o in opts}
    ok = [o[0] for o in opts if all(S[o[0]][c] for c in MAIN)]
    avg = {n_: sum(S[n_][c]["score"] for c in MAIN) / len(MAIN) for n_ in ok}
    low = {n_: min(S[n_][c]["score"] for c in MAIN) for n_ in ok}
    beat = {n_: sum(S[n_][c]["score"] > S["현행"][c]["score"] for c in MAIN) for n_ in ok}

    with (ROOT / "report" / f"backtest_final{TAG}.csv").open("w", encoding="utf-8", newline="") as f:
        wr = csv.writer(f)
        wr.writerow(["선택지", "분류", "조건", "구간", "겹치지않는구간", "평균수익", "중앙값", "평균MDD", "수익-MDD", "-10%확률", "최악", "강제청산"])
        for o in opts:
            for c in conds:
                x = S[o[0]][c]
                if x:
                    wr.writerow([o[0], o[1], c, x["n"], x["ep"], f"{x['mean']:.4f}", f"{x['med']:.4f}", f"{x['mdd']:.4f}", f"{x['score']:.4f}",
                                 f"{x['dn10']:.3f}", f"{x['worst']:.4f}", f"{x['liq']:.3f}"])

    def p(v):
        return f"{v*100:+.2f}%"
    L_ = ["# 최종 비교 — 수익 − MDD 기준, 모든 경우의 수 (남은 11거래일)", "",
          f"실행 {dt.date.today()} · 코스피 국면 {kreg.get(kcal[-1])} · BTC 급락 국면 {crash(len(ccal)-1)} · 경우의 수 {len(opts)}개 · 펀딩비 {FU['src']}",
          "점수 = 구간 수익률 − 구간 MDD (구간 평균). 종합 = 주요 4조건(전체·코스피 하락·급락장·BTC 급락 국면·2025년 이후) 점수의 평균.", ""]
    L_ += ["## 종합 순위 (주요 4조건 평균 점수)", "",
           "| 순위 | 선택지 | 종합 점수 | 가장 나쁜 조건 점수 | 현행보다 나은 조건 | 전체: 평균 수익 / MDD / 최악 |", "|---:|---|---:|---:|---:|---|"]
    ranked = sorted(ok, key=lambda n_: -avg[n_])
    for i, n_ in enumerate(ranked[:20], 1):
        x = S[n_]["전체 (2014-11~)"]
        L_.append(f"| {i} | {n_} | {p(avg[n_])} | {p(low[n_])} | {beat[n_]}/4 | {p(x['mean'])} / {x['mdd']*100:.1f}% / {p(x['worst'])} |")
    rk = {n_: i for i, n_ in enumerate(ranked, 1)}
    x = S["현행"]["전체 (2014-11~)"]
    L_ += [f"| {rk['현행']} | **현행** | {p(avg['현행'])} | {p(low['현행'])} | — | {p(x['mean'])} / {x['mdd']*100:.1f}% / {p(x['worst'])} |", ""]
    L_ += ["## 분류별 1등", "", "| 분류 | 1등 선택지 | 종합 순위 | 종합 점수 | 현행보다 나은 조건 |", "|---|---|---:|---:|---:|"]
    seen = set()
    for n_ in ranked:
        if fam[n_] not in seen:
            seen.add(fam[n_])
            L_.append(f"| {fam[n_]} | {n_} | {rk[n_]} | {p(avg[n_])} | {beat[n_] if n_ != '현행' else '—'}/4 |")
    L_.append("")
    head = ["| 선택지 | 수익−MDD | 평균 수익 | 중앙값 | 평균 MDD | −10% 확률 | 최악 | 강제청산 |", "|---|---:|---:|---:|---:|---:|---:|---:|"]
    for c in conds:
        b = S["현행"][c]
        if not b:
            continue
        rows = sorted([(o[0], S[o[0]][c]) for o in opts if S[o[0]][c]], key=lambda t: -t[1]["score"])
        L_ += [f"## {c} — 구간 {b['n']}개 (겹치지 않게 {b['ep']}개)", ""] + head
        top = rows[:10]
        if not any(n_ == "현행" for n_, _ in top):
            top.append(("현행", b))
        for n_, x in top:
            nm = f"**{n_}**" if n_ == "현행" else n_
            L_.append(f"| {nm} | {p(x['score'])} | {p(x['mean'])} | {p(x['med'])} | {x['mdd']*100:.1f}% | {x['dn10']*100:.0f}% | {p(x['worst'])} | {x['liq']*100:.0f}% |")
        L_.append("")
    L_ += ["## 한계", "- 채점 가중이 비공개라 수익과 MDD 를 같은 무게로 봤다.",
           "- 조건이 좁을수록 겹치지 않는 구간이 적다. '지금과 같음'(2개)·'2026 급락장'(8개)은 종합에서 뺐다.",
           "- 비트코인 데이터 2014년부터, 2019-09 전 펀딩비는 하루 0.03% 가정. 금액 충격 슬리피지 제외."]
    (ROOT / "report" / f"backtest_final{TAG}.md").write_text("\n".join(L_) + "\n", encoding="utf-8")
    print("\n".join(L_))
    return 0


if __name__ == "__main__":
    sys.exit(main())
