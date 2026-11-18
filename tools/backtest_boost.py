"""
막판에 절대수익률을 올리는 방법 비교 — 백테스트만으로 (2026-11-16, 주인 요청).

기준: 절대수익률(평균) 우선, 같으면 MDD 낮은 쪽. 구간 = 남은 11거래일(11/16~11/30).
바꿔 보는 것 (나머지 몫은 합이 100% 가 되게 비례로 줄임):
  · 역추세 몫 비중 r ∈ {25(지금), 40, 50, 75, 100}% × 종목 수 N ∈ {5, 10}
  · 시기: 처음부터 / 마지막 6거래일만(그 전엔 지금 비중)
  · 비트코인: 현물 50일선(지금) · 현물 급락 보유 · 선물 20% 2배 급락→롱(처음부터) — 역추세 25/50% 와 조합
데이터·비용은 backtest_competition 과 같음.
  python tools/backtest_boost.py → report/backtest_boost.md, .csv
"""
from __future__ import annotations

import bisect
import csv
import datetime as dt
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import backtest_multi as bm  # noqa: E402
from backtest_endgame_grid import FD, FEE, FXC, MM, download, funding  # noqa: E402

WIN, LATE = 11, 6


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
            m = ma50[t]
            w_ = 0 if m != m else (1 if (P[t] > m or (rule == "crash" and crash(t))) else 0)
            if w_ != pos:
                v *= 1 - bm.FEE["coin"]
                pos = w_
            E.append(v)
        return bm.asof(ccal, E)

    def fut_path(i0, days, L):
        """선물 몫 가치(달력일별). 급락이면 롱, 아니면 50일선 롱숏."""
        V, side, out, dead = 1 - FXC, 0, [], False
        for t in range(i0, i0 + days + 1):
            if t > i0 and side and not dead:
                adv = (1 - Lo[t] / P[t - 1]) if side > 0 else (H[t] / P[t - 1] - 1)
                if adv >= 1 / L - MM:
                    V, dead = 0.0, True
                else:
                    V *= 1 + side * L * (P[t] / P[t - 1] - 1) - side * L * F(t)
            if t == i0 + days:
                if not dead:
                    V *= 1 - FEE * L * abs(side)
                out.append(V)
                break
            if not dead:
                m = ma50[t]
                w_ = 1 if crash(t) else (0 if m != m else (1 if P[t] > m else -1))
                if w_ != side:
                    V *= 1 - FEE * L * abs(w_ - side)
                    side = w_
            out.append(V)
        return out

    SP = {"ls": spot_curve("ls"), "crash": spot_curve("crash")}
    EV = [d for d in kcal if d >= "2014-11-20" and d in kad and d in REV[10]]
    AD = [kad[d] for d in EV]
    RV = {N: [REV[N][d] for d in EV] for N in REV}
    BT = {k: [f(d) * fx(d) for d in EV] for k, f in SP.items()}
    W0 = (0.55, 0.25, 0.20)

    def weights(r):
        """역추세 r, 나머지(적응형·비트코인)는 지금 비율대로 (1−r) 를 나눔."""
        k = (1 - r) / (W0[0] + W0[2])
        return W0[0] * k, r, W0[2] * k

    # 선택지: (이름, 역추세 비중, N, 시기, 비트코인 규칙, 선물 비중)
    opts = []
    for r in (0.25, 0.4, 0.5, 0.75, 1.0):
        for N in (10, 5):
            for when in (("처음부터", "마지막 주만") if r != 0.25 else ("처음부터",)):
                opts.append((f"역추세 {int(r*100)}% {N}종목" + ("" if r == 0.25 else f" · {when}"), r, N, when, "ls", 0.0))
    for r in (0.25, 0.5):
        opts.append((f"역추세 {int(r*100)}% 10종목 + 비트코인 현물 급락 보유", r, 10, "처음부터", "crash", 0.0))
        opts.append((f"역추세 {int(r*100)}% 10종목 + 선물 20% 2배 급락→롱", r, 10, "처음부터", "ls", 0.2))
    BASE = opts[0][0]

    def flags(d):
        i = ci(d)
        kr = kreg.get(d)
        return {"전체 (2014-11~)": True, "코스피 하락·급락장": kr in ("BEAR", "CRASH"),
                "코스피 급락장 + BTC 급락 (지금과 같음)": kr == "CRASH" and crash(i),
                "2026 급락장 (6/22~)": d >= "2026-06-22", "2025년 이후": d >= "2025-01-01"}

    res = {o[0]: {} for o in opts}
    for s in range(1, len(EV) - WIN):
        fl = flags(EV[s - 1])
        for name, r, N, when, brule, fw in opts:
            rv, bt = RV[N], BT[brule]

            def val(j, wts):
                a, rr, b = wts
                return a * AD[s - 1 + j] / AD[s - 1] + rr * rv[s - 1 + j] / rv[s - 1] + b * (1 - FXC) * bt[s - 1 + j] / bt[s - 1]
            if when == "마지막 주만":
                k = WIN - LATE
                p1 = [val(j, weights(0.25)) for j in range(WIN + 1)]
                vk = p1[k]
                wts = weights(r)
                # k 시점에 비중을 바꿈 (바꾸는 역추세 몫 만큼 매매 비용 0.4% 왕복 중 편도 0.2%)
                cost = abs(r - 0.25) * 0.002
                path = p1[:k] + [vk * (1 - cost) * (wts[0] * AD[s - 1 + j] / AD[s - 1 + k] + wts[1] * rv[s - 1 + j] / rv[s - 1 + k]
                                                    + wts[2] * bt[s - 1 + j] / bt[s - 1 + k]) for j in range(k, WIN + 1)]
            else:
                wts = weights(r)
                cost = abs(r - 0.25) * 0.002
                path = [(1 - cost) * val(j, wts) for j in range(WIN + 1)]
            if fw:
                d0 = EV[s - 1]
                i0 = ci(d0)
                days = (dt.date.fromisoformat(EV[s - 1 + WIN]) - dt.date.fromisoformat(d0)).days
                if i0 < 60 or i0 + days >= len(ccal):
                    continue
                fp = fut_path(i0, days, 2)
                path = [(1 - fw) * path[j] + fw * fp[(dt.date.fromisoformat(EV[s - 1 + j]) - dt.date.fromisoformat(d0)).days] for j in range(WIN + 1)]
            pk, mdd = path[0], 0.0
            for v in path:
                pk = max(pk, v)
                mdd = max(mdd, 1 - v / pk)
            for c, ok in fl.items():
                if ok:
                    res[name].setdefault(c, []).append((path[-1] / path[0] - 1, mdd, s))
    conds = list(flags(EV[-2]).keys())

    def summ(x):
        if len(x) < 5:
            return None
        r = sorted(v[0] for v in x)
        n = len(r)
        mu = sum(r) / n
        sd = (sum((v - mu) ** 2 for v in r) / (n - 1)) ** 0.5
        ep, prev = 0, -99
        for v in sorted(v[2] for v in x):
            if v - prev >= WIN:
                ep, prev = ep + 1, v
        return {"n": n, "ep": ep, "mean": mu, "med": r[n // 2], "sh": mu / sd if sd else 0, "mdd": sum(v[1] for v in x) / n,
                "dn10": sum(v < -0.10 for v in r) / n, "up10": sum(v > 0.10 for v in r) / n, "worst": r[0], "pos": sum(v > 0 for v in r) / n}

    S = {o[0]: {c: summ(res[o[0]].get(c, [])) for c in conds} for o in opts}
    with (ROOT / "report" / "backtest_boost.csv").open("w", encoding="utf-8", newline="") as f:
        wr = csv.writer(f)
        wr.writerow(["선택지", "조건", "구간", "겹치지않는구간", "평균", "중앙값", "이길확률", "평균MDD", "샤프", "+10%확률", "-10%확률", "최악"])
        for o in opts:
            for c in conds:
                x = S[o[0]][c]
                if x:
                    wr.writerow([o[0], c, x["n"], x["ep"], f"{x['mean']:.4f}", f"{x['med']:.4f}", f"{x['pos']:.3f}", f"{x['mdd']:.4f}", f"{x['sh']:.3f}",
                                 f"{x['up10']:.3f}", f"{x['dn10']:.3f}", f"{x['worst']:.4f}"])

    def p(v):
        return f"{v*100:+.2f}%"
    L_ = ["# 막판 절대수익률 올리기 — 백테스트 비교 (남은 11거래일)", "",
          f"실행 {dt.date.today()} · 코스피 국면 {kreg.get(kcal[-1])} · BTC 급락 국면 {crash(len(ccal)-1)}",
          "정렬: 평균 수익 높은 순 (같으면 MDD 낮은 쪽). 나머지 몫은 합이 100% 가 되게 비례로 줄임. 역추세 비중을 바꾸는 매매 비용 포함.", ""]
    head = ["| 선택지 | 평균 | 중앙값 | 이길 확률 | 평균 MDD | +10% | −10% | 최악 | 샤프 |", "|---|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for c in conds:
        rows = [(o[0], S[o[0]][c]) for o in opts if S[o[0]][c]]
        if not rows:
            continue
        b = S[BASE][c]
        L_ += [f"## {c} — 구간 {b['n']}개 (겹치지 않게 {b['ep']}개)", ""] + head
        for n_, x in sorted(rows, key=lambda t: (-round(t[1]["mean"], 3), t[1]["mdd"])):
            nm = f"**{n_} (지금)**" if n_ == BASE else n_
            L_.append(f"| {nm} | {p(x['mean'])} | {p(x['med'])} | {x['pos']*100:.0f}% | {x['mdd']*100:.1f}% | {x['up10']*100:.0f}% | {x['dn10']*100:.0f}% | {p(x['worst'])} | {x['sh']:.2f} |")
        L_.append("")
    L_ += ["## 한계", "- 조건이 좁을수록 겹치지 않는 구간이 적어 숫자가 거칠다. 2026 급락장은 사실상 한 번의 사건이다.",
           "- 역추세 비중을 바꾸는 날의 비용은 편도 0.2% 로 넣었고, 금액 충격(1억당 약 0.03%)은 뺐다."]
    (ROOT / "report" / "backtest_boost.md").write_text("\n".join(L_) + "\n", encoding="utf-8")
    print("\n".join(L_))
    return 0


if __name__ == "__main__":
    sys.exit(main())
