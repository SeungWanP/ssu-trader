"""
대회 채점 기준(한 달 수익률 + 최대 낙폭)으로 본 결합 백테스트 (2026-11-16, 주인 요청).

  기존 전략 = 적응형 코스피 55 + 역추세 10종목 25 + 비트코인 현물 50일선 20 (지금 설정)
  + 비트코인 선물 몫: 총자산 w (나머지 ×(1−w)), 격리 L배, 방향 규칙:
      ls        50일선 위 롱 / 아래 숏 (지금 막바지 규칙)
      ls_flat   비트코인 '급락'(50일선 −15% 이하 & 30일 −15% 이하)이면 쉼, 아니면 ls
      ls_long   '급락'이면 롱, 아니면 ls
      long      늘 롱
    기간: 구간 전체(처음부터) 또는 마지막 6거래일(막바지)
  구간: 21거래일(=대회 한 달) · 11거래일(=지금 남은 기간). 매 거래일 시작.
  선물 몫 가치를 매일(달력일) 따라가 총자산 경로를 만들고, 그 경로의 최대 낙폭(MDD)을 잰다 — 채점의 MDD 와 같은 방식.
데이터·비용은 backtest_endgame_grid 와 같음 (Yahoo, 바이낸스 펀딩비, KRW→USDT 1.05%, 수수료 0.07%×배수, 장중 청산).
  python tools/backtest_competition.py → report/backtest_competition.md, .csv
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

WINS = (21, 11)
EG_TD = 6
WS = (0.1, 0.2, 0.3, 0.5)
LS = (1, 2, 3)
RULES = ("ls", "ls_flat", "ls_long", "long")
RULE_KO = {"ls": "50일선 롱숏(지금)", "ls_flat": "급락→쉼", "ls_long": "급락→롱", "long": "롱만"}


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

    rev = dict(zip(kcal, bm.xs_mom(KS, lambda i: kcodes, "UP", 2, int(cfg["sleeves"]["rev"]["N"]), 1.0, bm.FEE["kospi"], rev_score, lambda s, j: True)))
    B = "BTC-USD"
    ccal = sorted(d for d in ser(B) if d >= "2014-09-17")
    P = bm.ffill(ccal, ser(B))
    H, Lo = bm.ffill(ccal, HL["h"]), bm.ffill(ccal, HL["l"])
    ma50 = bm.ma(P, 50)
    fd = FU["d"]
    F = lambda t: fd.get(ccal[t], FD)  # noqa: E731
    CO = bm.Market(ccal, {B: ser(B)})
    fxd = ser("KRW=X")
    fxc = sorted(fxd)
    fx = bm.asof(fxc, [fxd[d] for d in fxc])
    btc_eq = bm.asof(ccal, bm.trend(CO, B, 50, bm.FEE["coin"], confirm=1))
    def crash(t):
        m = ma50[t]
        return m == m and t >= 30 and P[t] / m - 1 <= -0.15 and P[t] / P[t - 30] - 1 <= -0.15

    def spot_curve(rule):
        """비트코인 현물 몫(달러 기준 가치). 그날 종가로 보유 여부를 정해 다음 날부터 반영. 사고팔 때 bm.FEE['coin']."""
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
    SPOT = {"spot_ls": spot_curve("ls"), "spot_crash": spot_curve("crash")}
    EV = [d for d in kcal if d >= "2014-11-20" and d in kad and d in rev]
    ad = [kad[d] for d in EV]
    rv = [rev[d] for d in EV]
    bt = [btc_eq(d) * fx(d) for d in EV]
    BTS = {k: [f(d) * fx(d) for d in EV] for k, f in SPOT.items()}
    sl = cfg["sleeves"]
    W0 = (float(sl["kospi"]), float(sl["rev"]["weight"]), float(sl["btc"]["weight"]))
    ci = lambda d: bisect.bisect_right(ccal, d) - 1  # noqa: E731

    def want(t, rule):
        m = ma50[t]
        if rule == "long":
            return 1
        if m != m:
            return 0
        if rule == "ls_flat" and crash(t):
            return 0
        if rule == "ls_long" and crash(t):
            return 1
        return 1 if P[t] > m else -1

    cache = {}

    def fut_path(i0, days, L, rule):
        """달력일마다 선물 몫 가치 (시작 1). 청산되면 그 뒤 0."""
        key = (i0, days, L, rule)
        if key in cache:
            return cache[key]
        V, side, out = 1 - FXC, 0, []
        dead = False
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

    def flags(d):
        i = ci(d)
        return {"전체 (2014-11~)": True, "BTC 급락 국면에서 시작": crash(i),
                "BTC 급락 + 코스피 하락·급락장 (지금과 같음)": crash(i) and kreg.get(d) in ("BEAR", "CRASH"),
                "2025년 이후": d >= "2025-01-01"}

    opts = [("기존 전략", 0, 0, "-", "-"),
            ("현물 규칙 그대로 (직접 계산, 확인용)", 0, 0, "spot_ls", "-"),
            ("현물: 50일선 위 또는 급락이면 보유", 0, 0, "spot_crash", "-")]
    for per in ("처음부터", "막바지"):
        for w in WS:
            for L in LS:
                for r in RULES:
                    opts.append((f"+선물 {per} {int(w*100)}% {L}배 {RULE_KO[r]}", w, L, r, per))
    out = {}
    for WIN in WINS:
        res = {o[0]: {} for o in opts}
        for s in range(1, len(EV) - WIN):
            a0, r0, b0 = ad[s - 1], rv[s - 1], bt[s - 1]
            base = [W0[0] * ad[s - 1 + j] / a0 + W0[1] * rv[s - 1 + j] / r0 + W0[2] * (1 - FXC) * bt[s - 1 + j] / b0 for j in range(WIN + 1)]
            fl = flags(EV[s - 1])
            for name, w, L, rule, per in opts:
                if rule in BTS:
                    b2 = BTS[rule]
                    path = [W0[0] * ad[s - 1 + j] / a0 + W0[1] * rv[s - 1 + j] / r0 + W0[2] * (1 - FXC) * b2[s - 1 + j] / b2[s - 1] for j in range(WIN + 1)]
                    liq = False
                elif not w:
                    path, liq = base, False
                else:
                    k = 0 if per == "처음부터" else WIN - EG_TD
                    d0 = EV[s - 1 + k]
                    i0 = ci(d0)
                    days = (dt.date.fromisoformat(EV[s - 1 + WIN]) - dt.date.fromisoformat(d0)).days
                    if i0 < 60 or i0 + days >= len(ccal):
                        continue
                    fp, liq = fut_path(i0, days, L, rule)
                    vk = base[k]
                    path = base[:k] + [vk * ((1 - w) * base[j] / base[k] + w * fp[(dt.date.fromisoformat(EV[s - 1 + j]) - dt.date.fromisoformat(d0)).days])
                                       for j in range(k, WIN + 1)]
                pk, mdd = path[0], 0.0
                for v in path:
                    pk = max(pk, v)
                    mdd = max(mdd, 1 - v / pk)
                for c, ok in fl.items():
                    if ok:
                        res[name].setdefault(c, []).append((path[-1] - 1, mdd, liq, s))
        out[WIN] = res
    conds = list(flags(EV[-2]).keys())

    def summ(x, WIN):
        if len(x) < 5:
            return None
        r = sorted(v[0] for v in x)
        n = len(r)
        mu = sum(r) / n
        sd = (sum((v - mu) ** 2 for v in r) / (n - 1)) ** 0.5
        md = sum(v[1] for v in x) / n
        ep, prev = 0, -99
        for v in sorted(v[3] for v in x):
            if v - prev >= WIN:
                ep, prev = ep + 1, v
        return {"n": n, "ep": ep, "mean": mu, "med": r[n // 2], "sh": mu / sd if sd else 0, "mdd": md,
                "mdd90": sorted(v[1] for v in x)[int(n * 0.9)], "score": sum(v[0] - v[1] for v in x) / n,
                "dn5": sum(v < -0.05 for v in r) / n, "dn10": sum(v < -0.10 for v in r) / n, "up10": sum(v > 0.10 for v in r) / n,
                "worst": r[0], "liq": sum(v[2] for v in x) / n}

    S = {W: {o[0]: {c: summ(out[W][o[0]].get(c, []), W) for c in conds} for o in opts} for W in WINS}
    with (ROOT / "report" / "backtest_competition.csv").open("w", encoding="utf-8", newline="") as f:
        wr = csv.writer(f)
        wr.writerow(["구간(거래일)", "선택지", "조건", "구간수", "겹치지않는구간", "평균수익", "중앙값", "평균MDD", "MDD상위10%", "수익-MDD", "샤프(구간)",
                     "-5%확률", "-10%확률", "+10%확률", "최악", "강제청산"])
        for W in WINS:
            for o in opts:
                for c in conds:
                    x = S[W][o[0]][c]
                    if x:
                        wr.writerow([W, o[0], c, x["n"], x["ep"], f"{x['mean']:.4f}", f"{x['med']:.4f}", f"{x['mdd']:.4f}", f"{x['mdd90']:.4f}",
                                     f"{x['score']:.4f}", f"{x['sh']:.3f}", f"{x['dn5']:.3f}", f"{x['dn10']:.3f}", f"{x['up10']:.3f}", f"{x['worst']:.4f}", f"{x['liq']:.3f}"])

    def p(v):
        return f"{v*100:+.2f}%"
    head = ["| 선택지 | 평균 수익 | 중앙값 | 평균 MDD | MDD 나쁜 10% | 수익−MDD | 샤프 | −5% 확률 | −10% 확률 | 최악 |",
            "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]

    def row(n_, x, bold=False):
        n_ = f"**{n_}**" if bold else n_
        return (f"| {n_} | {p(x['mean'])} | {p(x['med'])} | {x['mdd']*100:.1f}% | {x['mdd90']*100:.1f}% | {p(x['score'])} | {x['sh']:.2f} | "
                f"{x['dn5']*100:.0f}% | {x['dn10']*100:.0f}% | {p(x['worst'])} |")
    i_now = len(ccal) - 1
    L_ = ["# 대회 채점 기준으로 본 결합 백테스트 — 기존 전략 + 비트코인 선물(국면 규칙)", "",
          f"실행 {dt.date.today()} · 지금: BTC {P[i_now]:,.0f} (50일선 대비 {(P[i_now]/ma50[i_now]-1)*100:+.1f}%, 30일 {(P[i_now]/P[i_now-30]-1)*100:+.1f}%, 급락 국면={crash(i_now)}) · 코스피 {kreg.get(kcal[-1])}",
          "채점: 한 달(21거래일) 수익률과 그 기간 최대 낙폭(MDD). 정확한 가중은 공개되지 않아 '평균 수익', '평균 MDD', '수익−MDD'(둘을 같은 무게로 본 단순 점수)를 함께 본다.",
          "선물 몫 가치를 매일 따라가 총자산 경로의 MDD 를 잰다. 펀딩비 출처: " + FU["src"], ""]
    for W in WINS:
        L_ += [f"# {W}거래일 구간 ({'대회 한 달' if W == 21 else '지금 남은 기간'})", ""]
        for c in conds:
            base = S[W]["기존 전략"][c]
            if not base:
                continue
            rows = [(o[0], S[W][o[0]][c]) for o in opts if S[W][o[0]][c] and o[1]]
            L_ += [f"## {c} — 구간 {base['n']}개 (겹치지 않게 {base['ep']}개)", ""] + head + [row("기존 전략 (선물 없음)", base, True)]
            for sn in ("현물 규칙 그대로 (직접 계산, 확인용)", "현물: 50일선 위 또는 급락이면 보유"):
                if S[W][sn][c]:
                    L_.append(row(sn, S[W][sn][c], sn.startswith("현물: ")))
            L_.append("| *수익−MDD 상위 8* | | | | | | | | | |")
            L_ += [row(n_, x) for n_, x in sorted(rows, key=lambda t: -t[1]["score"])[:8]]
            L_.append("| *규칙별 (처음부터 20% 2배)* | | | | | | | | | |")
            for r in RULES:
                x = S[W][f"+선물 처음부터 20% 2배 {RULE_KO[r]}"][c]
                if x:
                    L_.append(row(f"20% 2배 {RULE_KO[r]}", x))
            L_.append("")
    L_ += ["## 한계", "- 비트코인 데이터가 2014년부터라 약 12년. 2019-09 전 펀딩비는 하루 0.03% 가정. 조건이 좁을수록 겹치지 않는 구간이 적어 숫자가 거칠다.",
           "- 채점 공식(수익과 MDD 의 가중)이 공개되지 않아 '수익−MDD'는 참고용 단순 점수다.",
           "- 급락 기준(−15%·−15%)은 이웃 값(−10~−20%)에서도 같은 방향인지 따로 확인했다(report/backtest_endgame_grid.md)."]
    (ROOT / "report" / "backtest_competition.md").write_text("\n".join(L_) + "\n", encoding="utf-8")
    print("\n".join(L_))
    return 0


if __name__ == "__main__":
    sys.exit(main())
