"""
마지막 주 6거래일, 수익만 기준 (사전 등록 5 report/preregistration_week.md 그대로). 기반: backtest_oos_ret.
수익만 기준 표본 밖 검증 (사전 등록 3 report/preregistration_return.md 그대로). 기반: backtest_oos.
표본 밖 검증 (사전 등록 report/preregistration_oos.md 를 그대로 따름) — 기반: backtest_final.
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
import datetime as dt
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import backtest_multi as bm  # noqa: E402
from backtest_endgame_grid import FD, FEE, FXC, MM, download, funding  # noqa: E402

WIN, LATE = 6, 6
LAM, LAMS, BLOCK, NB = 0.0, (0.0,), 12, 5000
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
    fd = FU["d"]
    F = lambda t: fd.get(ccal[t], FD)  # noqa: E731
    fxd = ser("KRW=X")
    fxc = sorted(fxd)
    fx = bm.asof(fxc, [fxd[d] for d in fxc])
    ci = lambda d: bisect.bisect_right(ccal, d) - 1  # noqa: E731

    def crash(t, th=0.15):
        m = ma50[t]
        return m == m and t >= 30 and P[t] / m - 1 <= -th and P[t] / P[t - 30] - 1 <= -th

    def spot_curve(rule, th=0.15):
        E, pos = [1.0], 0
        for t in range(1, len(ccal)):
            v = E[-1] * (1 + pos * (P[t] / P[t - 1] - 1))
            m = ma50[t]
            w_ = 0 if m != m else (1 if (P[t] > m or (rule == "crash" and crash(t, th))) else 0)
            if w_ != pos:
                v *= 1 - bm.FEE["coin"]
                pos = w_
            E.append(v)
        return bm.asof(ccal, E)

    def want(t, rule, th):
        m = ma50[t]
        if rule == "long":
            return 1
        if rule == "short":
            return -1
        if m != m:
            return 0
        if rule == "ls_flat" and crash(t, th):
            return 0
        if rule == "ls_long" and crash(t, th):
            return 1
        return 1 if P[t] > m else -1

    cache = {}

    def fut_path(i0, days, L, rule, th):
        key = (i0, days, L, rule, th)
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
                w_ = want(t, rule, th)
                if w_ != side:
                    V *= 1 - FEE * L * abs(w_ - side)
                    side = w_
            out.append(V)
        cache[key] = (out, dead)
        return cache[key]

    SP = {"ls": spot_curve("ls"), "crash": spot_curve("crash"), "crash10": spot_curve("crash", 0.10), "crash20": spot_curve("crash", 0.20)}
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

    opts = [o + (0.15,) for o in opts]
    for th in (0.10, 0.20):
        tag = f" (급락 기준 −{int(th*100)}%)"
        opts.append(("비트코인 현물 급락 보유" + tag, "현물 급락 보유", 0.25, 10, f"crash{int(th*100)}", 0, 0, "-", "처음부터", th))
        for w in (0.1, 0.2, 0.3):
            for L in (1, 2):
                for rule in ("ls_flat", "ls_long"):
                    opts.append((f"선물 {int(w*100)}% {L}배 {RULE_KO[rule]} · 처음부터" + tag, "선물 " + RULE_KO[rule], 0.25, 10, "ls", w, L, rule, "처음부터", th))

    def flags(d):
        i = ci(d)
        kr = kreg.get(d)
        return {"전체 (2014-11~)": True, "코스피 하락·급락장": kr in ("BEAR", "CRASH"), "BTC 급락 국면": crash(i),
                "2025년 이후": d >= "2025-01-01", "2026 급락장 (6/22~)": d >= "2026-06-22",
                "코스피 급락장 + BTC 급락 (지금과 같음)": kr == "CRASH" and crash(i)}
    MAIN = ["전체 (2014-11~)", "코스피 하락·급락장", "BTC 급락 국면", "2025년 이후"]

    NS = len(EV) - WIN
    RET = [[None] * NS for _ in opts]
    MDD = [[None] * NS for _ in opts]
    LIQ = [[False] * NS for _ in opts]
    FL = [None] * NS
    for s in range(1, len(EV) - WIN):
        fl = flags(EV[s - 1])
        FL[s] = fl
        b0 = BT["ls"]
        base = [W0[0] * AD[s - 1 + j] / AD[s - 1] + W0[1] * RV[10][s - 1 + j] / RV[10][s - 1]
                + W0[2] * (1 - FXC) * b0[s - 1 + j] / b0[s - 1] for j in range(WIN + 1)]
        for oi, (name, _, r, N, brule, w, L, rule, when, th) in enumerate(opts):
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
                fp, liq = fut_path(i0, days, L, rule, th)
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
            RET[oi][s] = path[-1] / path[0] - 1
            MDD[oi][s] = mdd
            LIQ[oi][s] = liq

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

    names = [o[0] for o in opts]
    CUR = names.index("현행")
    START = [None] + [EV[s - 1] for s in range(1, NS)]
    END = [None] + [EV[s - 1 + WIN] for s in range(1, NS)]

    def score(oi, s, lam):
        r = RET[oi][s]
        return None if r is None else r - lam * MDD[oi][s]

    def crit(oi, idx, lam):
        """주요 4조건 평균(조건별 구간 5개 미만이면 그 조건 뺌)."""
        vals = []
        for c in MAIN:
            xs = [score(oi, s, lam) for s in idx if FL[s][c]]
            xs = [x for x in xs if x is not None]
            if len(xs) >= 5:
                vals.append(sum(xs) / len(xs))
        return sum(vals) / len(vals) if vals else None

    def pick(idx, lam):
        best, bv = None, None
        for oi in range(len(opts)):
            v = crit(oi, idx, lam)
            if v is not None and (bv is None or v > bv):
                best, bv = oi, v
        return best

    rng = random.Random(20261116)

    def boot_p(diff, nb=NB):
        """원형 블록 부트스트랩, 한쪽(평균>0) p."""
        n = len(diff)
        mu = sum(diff) / n
        cen = [d - mu for d in diff]
        hit = 0
        nbk = -(-n // BLOCK)
        for _ in range(nb):
            tot, cnt = 0.0, 0
            for _b in range(nbk):
                st = rng.randrange(n)
                for q in range(BLOCK):
                    if cnt >= n:
                        break
                    tot += cen[(st + q) % n]
                    cnt += 1
            if tot / n >= mu:
                hit += 1
        return mu, hit / nb

    # ── (가) 워크포워드
    wf = {}
    OOSR = []
    for lam in LAMS:
        rows, diff = [], []
        for Y in range(2019, 2027):
            tr = [s for s in range(1, NS) if END[s] < f"{Y}-01-01"]
            te = [s for s in range(1, NS) if START[s][:4] == str(Y)]
            if not tr or not te:
                continue
            oi = pick(tr, lam)
            d = [score(oi, s, lam) - score(CUR, s, lam) for s in te if RET[oi][s] is not None]
            OOSR.extend((RET[oi][s], RET[CUR][s], LIQ[oi][s]) for s in te if RET[oi][s] is not None)
            rows.append((Y, names[oi], len(d), sum(d) / len(d) if d else 0.0))
            diff += d
        mu, p = boot_p(diff) if lam == LAM else (sum(diff) / len(diff), None)
        wf[lam] = (rows, mu, p, len(diff))

    # ── (나) 핸슨 SPA (전체 기간, 4조건 평균과 같은 가중)
    import math
    import numpy as np
    allidx = list(range(1, NS))
    ok = [oi for oi in range(len(opts)) if oi != CUR and sum(RET[oi][s] is None for s in allidx) < 30]
    ncond = {c: sum(FL[s][c] for s in allidx) for c in MAIN}
    usec = [c for c in MAIN if ncond[c] >= 5]
    wts = np.array([sum(FL[s][c] / ncond[c] for c in usec) / len(usec) for s in allidx])
    rc = {}
    for lam in LAMS:
        cur = np.array([score(CUR, s, lam) for s in allidx])
        Dm = np.array([[score(oi, s, lam) if RET[oi][s] is not None else score(CUR, s, lam) for s in allidx] for oi in ok]) - cur
        mu = Dm @ wts
        n = len(allidx)
        nr = np.random.default_rng(20261116)
        nbk = -(-n // BLOCK)
        MUB = np.empty((NB, len(ok)))
        for b_ in range(NB):
            st = nr.integers(0, n, nbk)
            I = ((st[:, None] + np.arange(BLOCK)[None, :]) % n).ravel()[:n]
            wI = wts[I]
            MUB[b_] = (Dm[:, I] @ wI) / wI.sum()
        om = np.sqrt(n) * MUB.std(axis=0) + 1e-12
        t = np.sqrt(n) * mu / om
        T = max(0.0, float(t.max()))
        muc = np.where(t >= -math.sqrt(2 * math.log(math.log(n))), mu, 0.0)
        Tb = np.maximum(0, (np.sqrt(n) * (MUB - mu + muc) / om).max(axis=1))
        kb = int(np.argmax(t))
        rc[lam] = (names[ok[kb]], float(mu[kb]), float((Tb >= T).mean()))

    full_pick = {lam: names[pick(allidx, lam)] for lam in LAMS}
    passA = wf[LAM][2] is not None and wf[LAM][1] > 0 and wf[LAM][2] < 0.10
    passB = rc[LAM][2] < 0.10
    verdict = "있다 → " + full_pick[LAM] if (passA and passB) else "마지막 주 수익률을 확실히 올리는 방법은 없다"

    def p(v):
        return f"{v*100:+.3f}%p"
    L_ = ["# 마지막 주(6거래일) 수익률 — 표본 밖 검증 (사전 등록 5, report/preregistration_week.md) 그대로", "",
          f"실행 {dt.date.today()} · 후보 {len(opts)}개 · 구간 {NS-1}개(6거래일) · 점수 = 6거래일 수익률 (MDD 판정 제외) · 블록 {BLOCK}, 부트스트랩 {NB}회", "",
          f"## 판정: **{verdict}**", "",
          f"- (가) 워크포워드 표본 밖 평균 차이 {p(wf[LAM][1])}, p = {wf[LAM][2]:.3f} → {'통과' if passA else '실패'}",
          f"- (나) 핸슨 SPA: 가장 강한 후보 '{rc[LAM][0]}' 차이 {p(rc[LAM][1])}, p = {rc[LAM][2]:.3f} → {'통과' if passB else '실패'}", "",
          "## (가) 워크포워드 — 해마다 그 전 데이터로만 고른 것", "",
          "| 시험 연도 | 고른 선택지 | 구간 | 현행 대비 차이 |", "|---:|---|---:|---:|"]
    for Y, nm, n, d in wf[LAM][0]:
        L_.append(f"| {Y} | {nm} | {n} | {p(d)} |")
    oo = sorted(x[0] for x in OOSR)
    oc = sorted(x[1] for x in OOSR)
    nn = len(oo)
    L_ += ["", "## 워크포워드로 고른 것의 표본 밖 성적 (현행과 같은 구간)", "",
           "| | 평균 | 중앙값 | −10% 넘게 잃을 확률 | 최악 | 강제청산 |", "|---|---:|---:|---:|---:|---:|",
           f"| 해마다 고른 것 | {sum(oo)/nn*100:+.2f}% | {oo[nn//2]*100:+.2f}% | {sum(v < -0.1 for v in oo)/nn*100:.1f}% | {oo[0]*100:+.1f}% | {sum(x[2] for x in OOSR)/nn*100:.1f}% |",
           f"| 현행 | {sum(oc)/nn*100:+.2f}% | {oc[nn//2]*100:+.2f}% | {sum(v < -0.1 for v in oc)/nn*100:.1f}% | {oc[0]*100:+.1f}% | 0% |"]
    L_ += ["", "## 참고", "",
           "| 무게 | 워크포워드 차이 | SPA 가장 강한 후보 | 차이 | p | 전체 기간 1등 |", "|---|---:|---|---:|---:|---|"]
    for lam in LAMS:
        L_.append(f"| 1:{lam} | {p(wf[lam][1])} | {rc[lam][0]} | {p(rc[lam][1])} | {rc[lam][2]:.3f} | {full_pick[lam]} |")
    L_ += ["", "## 읽는 법", "- (가) 미래를 모르는 상태에서 '1등 고르기'를 반복했을 때 현행보다 나았는지. 고르는 절차 자체를 시험한다(문제 3).",
           "- (나) 후보가 많으면 운 좋은 1등이 나온다. 모든 후보의 최고 차이가 운만으로 나올 확률(문제 1).",
           "- 기준은 결과 전에 커밋했다(문제 2). 둘 다 부트스트랩 p 값이다(문제 4). 겹치는 구간은 블록 12로 묶었다."]
    (ROOT / "report" / "backtest_oos_week.md").write_text("\n".join(L_) + "\n", encoding="utf-8")
    print("\n".join(L_))
    return 0


if __name__ == "__main__":
    sys.exit(main())
