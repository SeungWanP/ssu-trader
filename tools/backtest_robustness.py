"""
견고성 검증 — 백테스트 과최적화·작은 표본·효과 감소를 줄이기 위한 추가 검증 (2026-11-10, 주인 요청).

  1. 사전 검증(walk-forward): 앞 기간만 보고 가장 좋은 설정을 고른 뒤, 고르는 데 안 쓴 뒷 기간 성과를 본다.
     후보 135개 = 역추세 기간 {10, 21, 42}일 × 종목 {5, 10, 15} × 역추세 비중 {0, 15, 25, 35, 50}% × 비트코인 {0, 15, 20}%, 나머지 적응형.
     나눔 A: 고르기 2018-03~2021-12 → 확인 2022-01~2026-11 / 나눔 B: 고르기 2018-03~2023-12 → 확인 2024-01~2026-11
     과최적화 정도 = 앞 기간 순위와 뒷 기간 순위의 상관(스피어만). 높으면 앞에서 좋던 게 뒤에서도 좋다 = 과최적화 작음.
  2. 이웃 안정성: 채택 설정(21일·10종목·역추세 25·비트코인 15) 주변 값들의 샤프 — 한 점만 튀면 과최적화.
  3. 긴 역사(2001~2026, 코스피만): 역추세 25 + 적응형 75 의 급락·하락장 15거래일 구간 (2008·2011·2020·2022 포함).
  4. 효과 감소 확인: 역추세 21일·10종목 단독 매일 샤프를 2001~08 / 2009~16 / 2017~26 으로 나눠 본다.
  5. 표본 불확실성: 지금과 비슷한 장의 '겹치지 않는' 15거래일 구간으로 평균의 부트스트랩 90% 구간.
비용·환전 포함, 매수만, 코스피 101종목. 막바지 선물은 1·2·4 에서 뺀다 (5거래일 몫이라 매일 샤프 비교에 안 맞음).

  python tools/backtest_robustness.py     # data/multi_prices.json 필요
"""
from __future__ import annotations

import datetime as dt
import json
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import backtest_multi as bm  # noqa: E402

L15 = 15
LBS, NS = (10, 21, 42), (5, 10, 15)
WRS, WBS = (0.0, 0.15, 0.25, 0.35, 0.5), (0.0, 0.15, 0.2)
CHOSEN = (21, 10, 0.25, 0.15)
FX_B = 0.0105


def run(D, cfg, Engine, end):
    ser = lambda s: {d: v for d, v in (D.get(s) or {}).items() if d < end}  # noqa: E731
    NAN = bm.NAN
    kcal = sorted(ser("^KS11"))
    kcodes = sorted(k[:-3] for k in D if k.endswith(".KS") and k[:-3] not in cfg.get("universe_exclude", []))
    KS = bm.Market(kcal, {**{c: ser(c + ".KS") for c in kcodes}, "KS11": ser("^KS11"),
                          "UP": {d: float(i + 1) for i, d in enumerate(kcal)}})
    EP = dt.date(1970, 1, 1)
    eng = Engine([(dt.date.fromisoformat(d) - EP).days for d in kcal],
                 [[ser(c + ".KS").get(d, NAN) for d in kcal] for c in kcodes], KS.P["KS11"], cfg)
    RK = eng.run()
    s0 = RK["s0"]
    kad = {kcal[s0 + k]: RK["eq"][k] for k in range(RK["len"])}
    kreg = {kcal[i]: eng.REG[i] for i in range(len(kcal))}
    ALL = [d for d in kcal if d in kad]                       # 2001~ (적응형 시작 이후)
    EV = [d for d in ALL if d >= bm.EV_START]                 # 2018~ (비트코인 포함 구간)

    def rev_score(L):
        def f(s, j):
            p = KS.P[s]
            if j < max(L + 1, 22) or p[j] != p[j] or p[j - L] != p[j - L] or p[j - L] <= 0:
                return None
            return -(p[j] / p[j - L] - 1)
        return f

    def on(cal, eq, days, fx=None):
        g = bm.asof(cal, eq)
        return [g(d) * (fx(d) if fx else 1.0) for d in days]

    revc = {(L, N): bm.xs_mom(KS, lambda i: kcodes, "UP", 2, N, 1.0, bm.FEE["kospi"], rev_score(L), lambda s, j: True)
            for L in LBS for N in NS}
    rev_all = {k: on(kcal, v, ALL) for k, v in revc.items()}
    rev_ev = {k: on(kcal, v, EV) for k, v in revc.items()}
    ad_all = [kad[d] for d in ALL]
    ad_ev = [kad[d] for d in EV]
    fxd = ser("KRW=X")
    fxc = sorted(fxd)
    fx = bm.asof(fxc, [fxd[d] for d in fxc])
    B = "BTC-USD"
    ccal = sorted(d for d in ser(B) if d >= "2017-06-01")
    CO = bm.Market(ccal, {B: ser(B)})
    btc_ev = on(ccal, bm.trend(CO, B, 50, bm.FEE["coin"], confirm=1), EV, fx)
    bmap, bma = bm.asof(ccal, CO.P[B]), bm.asof(ccal, CO.MA(B, 50))

    def daily(parts, days, lo, hi):
        rr = [sum(w * (e[t] / e[t - 1] - 1 if e[t - 1] > 0 else 0.0) for e, w in parts)
              for t in range(1, len(days)) if lo <= days[t] <= hi]
        n = len(rr)
        if n < 60:
            return None
        mu = sum(rr) / n
        sd = (sum((x - mu) ** 2 for x in rr) / (n - 1)) ** 0.5
        v, pk, mdd = 1.0, 1.0, 0.0
        for x in rr:
            v *= 1 + x
            pk = max(pk, v)
            mdd = max(mdd, 1 - v / pk)
        return {"sharpe": mu / sd * 252 ** 0.5 if sd > 0 else 0.0, "ann": v ** (252 / n) - 1, "mdd": mdd, "n": n}

    def parts_ev(L, N, wr, wb):
        return [(rev_ev[(L, N)], wr), (ad_ev, 1 - wr - wb), (btc_ev, wb)]

    grid = sorted({(L, N, wr, wb) if wr > 0 else (21, 10, 0.0, wb) for L in LBS for N in NS for wr in WRS for wb in WBS})

    def rank(xs):
        o = sorted(range(len(xs)), key=lambda i: xs[i])
        r = [0.0] * len(xs)
        for k, i in enumerate(o):
            r[i] = k
        return r

    def spearman(a, b):
        ra, rb = rank(a), rank(b)
        n = len(a)
        ma, mb = sum(ra) / n, sum(rb) / n
        num = sum((x - ma) * (y - mb) for x, y in zip(ra, rb))
        den = (sum((x - ma) ** 2 for x in ra) * sum((y - mb) ** 2 for y in rb)) ** 0.5
        return num / den if den else 0.0

    end_d = EV[-1]
    splits = {"A": (EV[0], "2021-12-31", "2022-01-01", end_d), "B": (EV[0], "2023-12-31", "2024-01-01", end_d)}
    wf = {}
    for name, (a0, a1, b0, b1) in splits.items():
        tr = {g: daily(parts_ev(*g), EV, a0, a1) for g in grid}
        te = {g: daily(parts_ev(*g), EV, b0, b1) for g in grid}
        best = max(grid, key=lambda g: tr[g]["sharpe"])
        te_sorted = sorted(grid, key=lambda g: -te[g]["sharpe"])
        wf[name] = {"train": [a0, a1], "test": [b0, b1], "n": len(grid),
                    "best_train": list(best), "best_train_train": tr[best], "best_train_test": te[best],
                    "best_train_test_rank": te_sorted.index(best) + 1,
                    "chosen_train": tr[CHOSEN], "chosen_test": te[CHOSEN], "chosen_test_rank": te_sorted.index(CHOSEN) + 1,
                    "best_test": list(te_sorted[0]), "best_test_test": te[te_sorted[0]],
                    "old_test": te[(21, 10, 0.0, 0.2)], "kospi_only_test": te[(21, 10, 0.0, 0.0)],
                    "spearman": spearman([tr[g]["sharpe"] for g in grid], [te[g]["sharpe"] for g in grid]),
                    "median_test_sharpe": sorted(te[g]["sharpe"] for g in grid)[len(grid) // 2]}

    full = {g: daily(parts_ev(*g), EV, EV[0], end_d) for g in grid}
    neigh = {"LxN": {f"{L}일·{N}종목": full[(L, N, 0.25, 0.15)]["sharpe"] for L in LBS for N in NS},
             "wr": {f"역추세 {int(wr*100)}%": full[(21, 10, wr, 0.15) if wr > 0 else (21, 10, 0.0, 0.15)]["sharpe"] for wr in WRS},
             "wb": {f"비트코인 {int(wb*100)}%": full[(21, 10, 0.25, wb)]["sharpe"] for wb in WBS}}

    # 3. 긴 역사: 코스피만 (역추세 25 + 적응형 75), 급락·하락장에서 시작한 15거래일
    def windows(series_parts, days, keep, step):
        out = []
        for s in range(1, len(days) - L15, step):
            if not keep(days[s]):
                continue
            v = sum(w * (e[s - 1 + L15] / e[s - 1] if e[s - 1] > 0 else 0.0) for e, w in series_parts)
            out.append((days[s], v - 1))
        return out

    def wstats(rs):
        r = sorted(x for _, x in rs)
        n = len(r)
        if n < 5:
            return None
        mu = sum(r) / n
        sd = (sum((x - mu) ** 2 for x in r) / (n - 1)) ** 0.5
        return {"n": n, "mean": mu, "sharpe_w": mu / sd * (252 / L15) ** 0.5 if sd > 0 else None,
                "pos": sum(x > 0 for x in r) / n, "loss10": sum(x < -0.10 for x in r) / n, "worst": r[0]}

    weak = lambda d: kreg.get(d) in ("CRASH", "BEAR")  # noqa: E731
    long_mix = {"역추세 25 + 적응형 75 (채택안의 코스피 부분)": [(rev_all[(21, 10)], 0.25), (ad_all, 0.75)],
                "적응형 100% (이전)": [(ad_all, 1.0)],
                "역추세 100%": [(rev_all[(21, 10)], 1.0)]}
    longh = {}
    for k, parts in long_mix.items():
        longh[k] = {"급락·하락장 시작 (2001~)": wstats(windows(parts, ALL, weak, 2)),
                    "전체 (2001~)": wstats(windows(parts, ALL, lambda d: True, 2))}
        for y0, y1 in (("2008-01-01", "2009-06-30"), ("2011-07-01", "2012-06-30"), ("2020-01-01", "2020-12-31"), ("2022-01-01", "2022-12-31")):
            longh[k][f"{y0[:7]}~{y1[:7]}"] = wstats(windows(parts, ALL, lambda d, a=y0, b=y1: a <= d <= b, 2))

    # 4. 효과 감소: 역추세 단독 · 채택 코스피 부분, 기간별 매일 샤프
    decay = {}
    for lbl, parts in (("역추세 21일·10종목 단독", [(rev_all[(21, 10)], 1.0)]),
                       ("역추세 25 + 적응형 75", long_mix["역추세 25 + 적응형 75 (채택안의 코스피 부분)"]),
                       ("적응형 100%", [(ad_all, 1.0)])):
        decay[lbl] = {f"{a[:4]}~{b[:4]}": daily(parts, ALL, a, b)
                      for a, b in (("2001-01-01", "2008-12-31"), ("2009-01-01", "2016-12-31"), ("2017-01-01", "2026-12-31"))}

    # 5. 지금과 비슷한 장, 겹치지 않는 15거래일 구간 부트스트랩 (채택안 2b, 막바지 제외)
    like = lambda d: weak(d) and bmap(d) < bma(d)  # noqa: E731
    nonover = windows([(rev_ev[(21, 10)], 0.25), (ad_ev, 0.60), (btc_ev, 0.15)], EV, like, L15)
    xs = [x for _, x in nonover]
    rnd = random.Random(2026)
    means = sorted(sum(rnd.choice(xs) for _ in xs) / len(xs) for _ in range(5000)) if xs else []
    boot = {"n": len(xs), "mean": sum(xs) / len(xs) if xs else None,
            "ci90": [means[int(0.05 * len(means))], means[int(0.95 * len(means)) - 1]] if means else None,
            "p_mean_pos": sum(m > 0 for m in means) / len(means) if means else None}
    return {"period": [ALL[0], ALL[-1]], "ev": [EV[0], EV[-1]], "wf": wf, "neigh": neigh, "long": longh, "decay": decay, "boot": boot,
            "chosen": list(CHOSEN)}


def pct(x):
    return "—" if x is None else f"{x*100:+.1f}%"


def gname(g):
    L, N, wr, wb = g
    return f"역추세 {int(wr*100)}%({L}일·{N}종목) · 비트코인 {int(wb*100)}% · 적응형 {round((1-wr-wb)*100)}%" if wr else \
        f"역추세 0% · 비트코인 {int(wb*100)}% · 적응형 {round((1-wb)*100)}%"


def report(res):
    L = ["# 견고성 검증 — 과최적화·표본·효과 감소 확인", "",
         f"데이터 {res['period'][0]} ~ {res['period'][1]} (비트코인 포함 구간 {res['ev'][0]}~) · 비용·환전 포함 · 코드 `tools/backtest_robustness.py`",
         f"채택 설정: {gname(res['chosen'])}", "",
         "## 1. 사전 검증 (앞 기간으로 고르고, 안 쓴 뒷 기간으로 확인)", "",
         "| 나눔 | 고른 기간 → 확인 기간 | 앞 기간 1등 설정 | 그 설정의 확인 기간 샤프 (순위) | 채택 설정의 확인 기간 샤프 (순위) | 이전 전략 | 후보 중앙값 | 앞·뒤 순위 상관 |",
         "|---|---|---|---:|---:|---:|---:|---:|"]
    for k, w in res["wf"].items():
        L.append(f"| {k} | {w['train'][0]}~{w['train'][1]} → {w['test'][0]}~{w['test'][1]} | {gname(w['best_train'])} | "
                 f"{w['best_train_test']['sharpe']:.2f} ({w['best_train_test_rank']}/{w['n']}) | {w['chosen_test']['sharpe']:.2f} ({w['chosen_test_rank']}/{w['n']}) | "
                 f"{w['old_test']['sharpe']:.2f} | {w['median_test_sharpe']:.2f} | {w['spearman']:.2f} |")
    L += ["", "## 2. 이웃 안정성 (2018~ 매일 샤프, 막바지 제외)", ""]
    for k, v in res["neigh"].items():
        L += ["| " + " | ".join(v) + " |", "|" + "---:|" * len(v), "| " + " | ".join(f"{x:.2f}" for x in v.values()) + " |", ""]
    L += ["## 3. 긴 역사 (2001~, 코스피만) — 15거래일 구간", "",
          "| 설정 | 구간 조건 | 구간 수 | 평균 | 3주 샤프 | 이길 확률 | −10% 넘게 잃을 | 최악 |", "|---|---|---:|---:|---:|---:|---:|---:|"]
    for k, v in res["long"].items():
        for c, x in v.items():
            if x:
                sw = "—" if x["sharpe_w"] is None else f"{x['sharpe_w']:.2f}"
                L.append(f"| {k} | {c} | {x['n']} | {pct(x['mean'])} | {sw} | {x['pos']*100:.0f}% | {x['loss10']*100:.0f}% | {pct(x['worst'])} |")
    L += ["", "## 4. 효과가 약해졌나 (매일 샤프 · 연 수익률 · MDD)", "", "| 설정 | 2001~2008 | 2009~2016 | 2017~2026 |", "|---|---:|---:|---:|"]
    for k, v in res["decay"].items():
        L.append(f"| {k} | " + " | ".join("—" if not x else f"{x['sharpe']:.2f} (연 {x['ann']*100:+.0f}%, MDD {x['mdd']*100:.0f}%)" for x in v.values()) + " |")
    b = res["boot"]
    L += ["", "## 5. 지금과 비슷한 장 — 겹치지 않는 15거래일 구간 (채택안, 막바지 제외)", "",
          f"- 구간 {b['n']}개, 평균 {pct(b['mean'])}, 부트스트랩 90% 구간 {pct(b['ci90'][0]) if b['ci90'] else '—'} ~ {pct(b['ci90'][1]) if b['ci90'] else '—'}, "
          f"평균이 0보다 클 확률 {b['p_mean_pos']*100:.0f}%" if b["n"] else "- 구간 없음", ""]
    return "\n".join(L) + "\n"


if __name__ == "__main__":
    ROOT = Path(__file__).resolve().parents[1]
    from strategy_engine import Engine, load_config
    D, HL, FUND = json.loads((ROOT / "data" / "multi_prices.json").read_text(encoding="utf-8"))
    res = run(D, load_config(), Engine, (dt.date.today() + dt.timedelta(days=1)).isoformat())
    (ROOT / "report" / "backtest_robustness.md").write_text(report(res), encoding="utf-8")
    (ROOT / "report" / "backtest_robustness.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    print(report(res))
