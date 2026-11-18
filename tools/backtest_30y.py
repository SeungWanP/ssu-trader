"""
30년 전수 백테스트 — 수익률과 MDD 같은 무게 (2026-11-16, 주인 요청).

점수 = 21거래일(대회 한 달) 구간 수익률 − 그 구간 MDD, 매 거래일 시작 구간의 평균. 현금 = 0 (서버는 이자 없음).
전략 몫(원화 기준 매일 가치):
  코스피 지수 보유 · 60일선 필터 · 200일선 필터                 (1997~)
  적응형(지금 규칙) · 역추세 10(21일) · 모멘텀 10(63+126일) · 저변동성 10(63일)   (2000~, 매주 교체, 비용 0.2%)
  나스닥100 보유 · 200일선 필터 · 미국 중기국채(IEF)            (2004~, 원화 환산, 시작 때 환전 0.9%)
  비트코인 보유 · 50일선 필터                                    (2014~, 시작 때 환전 1.05%)
조합 = 몫 1~3개 × 비중 25% 단위(합 ≤100%, 나머지 현금) + 현행(55/25/20) · 이전(적응형 80 + 비트코인 20).
데이터가 있는 기간이 달라, 기간 네 개로 나눠 그 기간에 다 있는 후보끼리 같은 구간에서 비교.
  python tools/backtest_30y.py → report/backtest_30y.md, .csv
"""
from __future__ import annotations

import bisect
import csv
import datetime as dt
import itertools
import json
import sys
from pathlib import Path

import os

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import backtest_multi as bm  # noqa: E402

WIN = int(os.environ.get("WIN", "21"))
TAG = "" if WIN == 21 else f"_{WIN}d"
FX_USD, FX_USDT = 0.009, 0.0105
KO = {"kh": "코스피 보유", "k60": "코스피 60일선", "k200": "코스피 200일선", "ad": "적응형", "rev": "역추세10", "mom": "모멘텀10",
      "lv": "저변동성10", "nh": "나스닥 보유", "n200": "나스닥 200일선", "ief": "미국국채", "bh": "비트코인 보유", "b50": "비트코인 50일선"}
PERIODS = [("1997~ (29년, 코스피 지수)", "1997-11-01", ["kh", "k60", "k200"]),
           ("2000~ (+코스피 종목 전략)", "2000-10-01", ["kh", "k60", "k200", "ad", "rev", "mom", "lv"]),
           ("2004~ (+나스닥·국채)", "2004-06-01", ["kh", "k60", "k200", "ad", "rev", "mom", "lv", "nh", "n200", "ief"]),
           ("2014~ (+비트코인)", "2014-12-01", list(KO))]


def main() -> int:
    import yfinance as yf
    from strategy_engine import Engine, load_config
    cfg = load_config()
    uni = json.loads((ROOT / "state" / "universe_kospi.json").read_text(encoding="utf-8"))
    ex = set(cfg.get("universe_exclude", []))
    codes = sorted(c for c in uni if c not in ex)
    tick = ["^KS11", "KRW=X", "BTC-USD", "^NDX", "IEF"] + [c + ".KS" for c in codes]
    df = yf.download(tick, start="1996-01-01", auto_adjust=False, actions=False, group_by="ticker", threads=True, progress=False)
    D = {}
    for t in tick:
        try:
            s = df[t]["Close"].dropna()
        except KeyError:
            continue
        D[t] = {d.strftime("%Y-%m-%d"): float(v) for d, v in s.items() if v > 0}
    ser = lambda s: D.get(s) or {}  # noqa: E731
    NAN = bm.NAN
    kcal = sorted(ser("^KS11"))
    kc = [c for c in codes if ser(c + ".KS")]
    KS = bm.Market(kcal, {**{c: ser(c + ".KS") for c in kc}, "KS11": ser("^KS11"), "UP": {d: float(i + 1) for i, d in enumerate(kcal)}})
    fee = bm.FEE["kospi"]
    C = {}
    C["kh"] = KS.P["KS11"]
    C["k60"] = bm.trend(KS, "KS11", 60, fee, confirm=3)
    C["k200"] = bm.trend(KS, "KS11", 200, fee, confirm=3)

    def rev_score(s, j):
        p = KS.P[s]
        if j < 64 or p[j] != p[j] or p[j - 21] != p[j - 21] or p[j - 63] != p[j - 63]:
            return None
        return -(p[j] / p[j - 21] - 1)

    def mom_score(s, j):
        p = KS.P[s]
        if j < 127 or p[j] != p[j] or p[j - 63] != p[j - 63] or p[j - 126] != p[j - 126]:
            return None
        r = [p[k] / p[k - 1] - 1 for k in range(j - 62, j + 1) if p[k] == p[k] and p[k - 1] == p[k - 1]]
        sd = (sum(x * x for x in r) / max(1, len(r))) ** 0.5 or 1e-9
        return ((p[j] / p[j - 63] - 1) + (p[j] / p[j - 126] - 1)) / 2 / sd

    def lv_score(s, j):
        p = KS.P[s]
        if j < 64 or p[j] != p[j] or p[j - 63] != p[j - 63]:
            return None
        r = [p[k] / p[k - 1] - 1 for k in range(j - 62, j + 1) if p[k] == p[k] and p[k - 1] == p[k - 1]]
        return -((sum(x * x for x in r) / max(1, len(r))) ** 0.5)

    for k, f in (("rev", rev_score), ("mom", mom_score), ("lv", lv_score)):
        C[k] = bm.xs_mom(KS, lambda i: kc, "UP", 2, 10, 1.0, fee, f, lambda s, j: True)
    EP = dt.date(1970, 1, 1)
    i00 = bisect.bisect_left(kcal, "2000-01-01")
    cal2 = kcal[i00:]
    eng = Engine([(dt.date.fromisoformat(d) - EP).days for d in cal2], [[ser(c + ".KS").get(d, NAN) for d in cal2] for c in kc],
                 KS.P["KS11"][i00:], cfg)
    RK = eng.run()
    kad = {cal2[RK["s0"] + k]: RK["eq"][k] for k in range(RK["len"])}
    C["ad"] = [kad.get(d, NAN) for d in kcal]
    kreg = {cal2[i]: eng.REG[i] for i in range(len(cal2))}

    fxd = ser("KRW=X")
    fxc = sorted(fxd)
    fx = bm.asof(fxc, [fxd[d] for d in fxc])
    fx0 = fxc[0] if fxc else "9999"

    def foreign(sym, n, confirm, cal_src):
        cal = sorted(ser(sym))
        M = bm.Market(cal, {sym: ser(sym)})
        hold = M.P[sym]
        tr = bm.trend(M, sym, n, bm.FEE["coin" if sym == "BTC-USD" else "us"], confirm=confirm) if n else None
        fh = bm.asof(cal, hold)
        ft = bm.asof(cal, tr) if tr else None
        return ([fh(d) * fx(d) if d >= fx0 and d >= cal[0] else NAN for d in kcal],
                [ft(d) * fx(d) if (ft and d >= fx0 and d >= cal[0]) else NAN for d in kcal])
    C["nh"], C["n200"] = foreign("^NDX", 200, 3, None)
    C["ief"], _ = foreign("IEF", 0, 1, None)
    C["bh"], C["b50"] = foreign("BTC-USD", 50, 1, None)
    FXC = {"nh": FX_USD, "n200": FX_USD, "ief": FX_USD, "bh": FX_USDT, "b50": FX_USDT}

    A = {k: np.array([v if v == v else np.nan for v in C[k]], dtype=float) for k in KO}
    T = len(kcal)
    starts = np.arange(T - WIN)
    J = np.arange(WIN + 1)

    def rel(k):
        x = A[k][starts[:, None] + J[None, :]]
        return x / x[:, :1]
    R = {k: rel(k) for k in KO}
    crash_k = np.array([kreg.get(kcal[s]) in ("BEAR", "CRASH") for s in starts])

    rows_out, md = [], [f"# 30년 전수 백테스트 — 수익률과 MDD 같은 무게 ({WIN}거래일 구간)", "",
                        f"실행 {dt.date.today()} · 점수 = 구간 수익률 − 구간 MDD (평균). 현금 = 0. 비중 25% 단위 1~3개 몫 + 현행·이전 설정.",
                        "기간마다 그 기간에 데이터가 다 있는 전략끼리 같은 구간에서 비교한다.", ""]
    for title, d0, sl in PERIODS:
        s_ok = np.array([kcal[s] >= d0 for s in starts])
        for k in sl:
            s_ok &= ~np.isnan(R[k]).any(axis=1)
        idx = np.where(s_ok)[0]
        cands = [("현금 100", {})]
        for m in (1, 2, 3):
            for combo in itertools.combinations(sl, m):
                for ws in itertools.product((0.25, 0.5, 0.75, 1.0), repeat=m):
                    if sum(ws) <= 1 + 1e-9:
                        w = dict(zip(combo, ws))
                        cands.append((" · ".join(f"{KO[k]} {int(v*100)}" for k, v in w.items()) + (f" · 현금 {int((1-sum(ws))*100)}" if sum(ws) < 1 - 1e-9 else ""), w))
        if "ad" in sl and "rev" in sl and "b50" in sl:
            cands.append(("**현행: 적응형 55 · 역추세10 25 · 비트코인 50일선 20**", {"ad": 0.55, "rev": 0.25, "b50": 0.2}))
        if "ad" in sl and "b50" in sl:
            cands.append(("이전: 적응형 80 · 비트코인 50일선 20", {"ad": 0.8, "b50": 0.2}))
        res = []
        for name, w in cands:
            path = np.full((len(idx), WIN + 1), 1 - sum(w.values()))
            for k, v in w.items():
                path = path + v * (1 - FXC.get(k, 0.0)) * R[k][idx]
            pk = np.maximum.accumulate(path, axis=1)
            mdd = (1 - path / pk).max(axis=1)
            ret = path[:, -1] - 1   # 시작 가치 1 기준 — 시작 때 낸 환전 비용을 수익에 반영 (11/16 03:10 수정: 전엔 path[:,0] 으로 나눠 비용이 지워졌음)
            sc = ret - mdd
            bear = crash_k[idx]
            res.append((name, float(sc.mean()), float(ret.mean()), float(np.median(ret)), float(mdd.mean()), float(ret.min()),
                        float(sc[bear].mean()) if bear.any() else float("nan"), float((sc > 0).mean())))
            rows_out.append([title, name.replace("**", "")] + [f"{x:.5f}" for x in res[-1][1:]])
        res.sort(key=lambda r: -r[1])
        rank = {r[0]: i + 1 for i, r in enumerate(res)}
        inv = [r for r in res if r[0] != "현금 100"]
        md += [f"## {title} — 구간 {len(idx)}개 ({kcal[starts[idx[0]]]}~), 후보 {len(res)}개", "",
               "| 순위 | 전략 | 점수(수익−MDD) | 평균 수익 | 중앙값 | 평균 MDD | 최악 | 코스피 하락·급락장 점수 | 점수>0 비율 |", "|---:|---|---:|---:|---:|---:|---:|---:|---:|"]

        def line(r):
            return (f"| {rank[r[0]]} | {r[0]} | {r[1]*100:+.2f}% | {r[2]*100:+.2f}% | {r[3]*100:+.2f}% | {r[4]*100:.1f}% | {r[5]*100:+.1f}% | "
                    f"{r[6]*100:+.2f}% | {r[7]*100:.0f}% |")
        shown = res[:10]
        md += [line(r) for r in shown]
        md += ["| | *현금 제외 상위* | | | | | | | |"] + [line(r) for r in inv[:10] if r not in shown]
        for key in ("현행", "이전", "코스피 보유 100", "적응형 100", "나스닥 보유 100", "비트코인 보유 100", "비트코인 50일선 100"):
            for r in res:
                if (r[0].startswith(key) or r[0].strip("*").startswith(key)) and r not in shown and r not in inv[:10]:
                    md.append(line(r))
                    break
        md.append("")
    md += ["## 한계",
           "- 생존 편향: 지금 남은 코스피 대형주로 과거를 시험 → 종목 전략(역추세·모멘텀·저변동성·적응형) 성과가 부풀려졌을 수 있다.",
           "- 배당 미포함(서버도 배당 없음). 적응형 규칙은 이 데이터로 고른 것이라 이 표에서 유리하다. 선물·레버리지는 제외(오늘 검정에서 근거 없음).",
           "- 해외 자산은 구간 시작에 환전 비용(편도)을 한 번 뺐다. 금액 충격 슬리피지는 뺐다."]
    (ROOT / "report" / f"backtest_30y{TAG}.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    with (ROOT / "report" / f"backtest_30y{TAG}.csv").open("w", encoding="utf-8", newline="") as f:
        w_ = csv.writer(f)
        w_.writerow(["기간", "전략", "점수", "평균수익", "중앙값", "평균MDD", "최악", "하락급락장점수", "점수양수비율"])
        w_.writerows(rows_out)
    print("\n".join(md))
    return 0


if __name__ == "__main__":
    sys.exit(main())
