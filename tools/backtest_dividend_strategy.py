"""
배당락 피하기를 '전략 전체'에 넣었을 때와 뺐을 때 비교 (2026-11-11, 주인 질문).

지금 전략(적응형 55 · 역추세 25 · 비트코인 20)을 같은 데이터로 두 번 돌린다.
  - 기본: 배당락일에도 그냥 들고 있음 (서버는 배당을 주지 않으므로 배당락일 하락을 그대로 맞음)
  - 피하기: 시가배당률 ≥ 기준(%)인 종목을 배당락 전날 종가에 팔고 배당락일 종가에 다시 삼
           → 배당락일 하루 수익률이 0 이 되고, 대신 왕복 비용(0.20% × 2)을 냄
매매 신호(모멘텀·역추세 점수·이동평균)는 두 경우 모두 실제 종가로 계산한다 (피하기 때문에 신호가 바뀌지 않음).
단순화: 적응형 몫도 배당락일에 바로 다시 사는 것으로 계산 (실전은 다음 리밸런싱 때 사서 최대 며칠 현금 보유).
배당 이벤트: Yahoo Finance 배당(2011-12 이후, 배당락일·1주당 배당금) — 그래서 비교는 2012 년부터.

  브라우저(pyodide)에서 D(시세), DIV(배당 이벤트) 를 넣고 run(D, DIV, cfg, Engine) 호출
"""
from __future__ import annotations

import datetime as dt
import inspect
import re
import textwrap

import backtest_multi as bm

TH = (None, 0.005, 0.01, 0.02)          # None = 피하지 않음
LONG0, EV0 = "2012-01-01", bm.EV_START


def guarded_engine(Engine):
    """simulate 의 평가·체결 가격만 '배당락 하루를 지운' 가격(PV)으로 바꾸고, 신호는 실제 가격(PS)."""
    src = textwrap.dedent(inspect.getsource(Engine.simulate))
    src = re.sub(r"\(?P, M20, COST\)? = \(?self\.P, self\.M20, self\.cost\)?",
                 "P, M20, COST = self.PV, self.M20, self.cost\n    PS = self.P", src)
    src = src.replace("P[s][j] < M20[s][j]", "PS[s][j] < M20[s][j]")
    src = src.replace("        j = i - 1\n", "        j = i - 1\n        held0 = dict(q)\n", 1)
    src = src.replace("        v = val(i)\n",
                      "        for s, n in held0.items():\n"
                      "            if (s, i) in self.DX and s in q:\n"
                      "                cash -= 2 * COST * n * P[s][i]\n"
                      "        v = val(i)\n", 1)
    assert src.count("held0") == 2 and "PS[s][j]" in src and "PS = self.P" in src
    src = src.replace("self.P[s][last]", "self.PV[s][last]")
    ns = {}
    exec(src, {**vars(__import__(Engine.__module__)), "isnan": lambda x: x != x}, ns)

    class G(Engine):
        simulate = ns["simulate"]
    return G


def adjusted(P, ev):
    """ev: {(s, i)} 배당락 인덱스 → 그날 움직임을 지운 가격."""
    out = []
    for s, p in enumerate(P):
        q, f, last = [], 1.0, None
        for i, v in enumerate(p):
            if v == v and (s, i) in ev and last is not None and p[last] > 0:
                f *= p[last] / v
            q.append(v * f if v == v else v)
            if v == v:
                last = i
        out.append(q)
    return out


def stats(rr):
    n = len(rr)
    mu = sum(rr) / n
    sd = (sum((x - mu) ** 2 for x in rr) / (n - 1)) ** 0.5
    v, pk, mdd = 1.0, 1.0, 0.0
    for x in rr:
        v *= 1 + x
        pk = max(pk, v)
        mdd = max(mdd, 1 - v / pk)
    return {"sharpe": mu / sd * 252 ** 0.5, "ann": v ** (252 / n) - 1, "mdd": mdd, "n": n, "total": v - 1}


def months(rr, L=21, step=5):
    w = []
    for s in range(0, len(rr) - L, step):
        v = 1.0
        for x in rr[s:s + L]:
            v *= 1 + x
        w.append(v - 1)
    return {"mean": sum(w) / len(w), "worst": min(w), "pos": sum(1 for x in w if x > 0) / len(w)}


def run(D, DIV, cfg, Engine, end):
    ser = lambda s: {d: v for d, v in (D.get(s) or {}).items() if d < end}  # noqa: E731
    NAN = bm.NAN
    kcal = sorted(ser("^KS11"))
    pos = {d: i for i, d in enumerate(kcal)}
    kcodes = sorted(k[:-3] for k in D if k.endswith(".KS") and k[:-3] not in cfg.get("universe_exclude", []))
    cidx = {c: n for n, c in enumerate(kcodes)}
    PX = [[ser(c + ".KS").get(d, NAN) for d in kcal] for c in kcodes]
    KS = bm.Market(kcal, {**{c: ser(c + ".KS") for c in kcodes}, "KS11": ser("^KS11"),
                          "UP": {d: float(i + 1) for i, d in enumerate(kcal)}})
    EP = dt.date(1970, 1, 1)
    days = [(dt.date.fromisoformat(d) - EP).days for d in kcal]
    fee = bm.FEE["kospi"]

    evs = [e for e in DIV if e["c"] in cidx and e["ed"] in pos and e["prev"] > 0]
    B = "BTC-USD"
    fxd = ser("KRW=X")
    fxc = sorted(fxd)
    fx = bm.asof(fxc, [fxd[d] for d in fxc])
    ccal = sorted(d for d in ser(B) if d >= "2017-06-01")
    CO = bm.Market(ccal, {B: ser(B)})
    btc = bm.asof(ccal, [x * fx(d) for x, d in zip(bm.trend(CO, B, 50, bm.FEE["coin"], confirm=1), ccal)])

    def rev_score(s, j):
        p = KS.P[s]
        L = 21
        if j < 64 or p[j] != p[j] or p[j - L] != p[j - L] or p[j - L] <= 0:
            return None
        return -(p[j] / p[j - L] - 1)

    res = {}
    for th in TH:
        ev = {(cidx[e["c"]], pos[e["ed"]]) for e in evs if th is not None and e["amt"] / e["prev"] >= th}
        if th is None:
            eng = Engine(days, PX, KS.P["KS11"], cfg)
        else:
            eng = guarded_engine(Engine)(days, PX, KS.P["KS11"], cfg)
            eng.PV = adjusted(eng.P, ev)
            eng.DX = ev
        RK = eng.run()
        kad = {kcal[RK["s0"] + k]: RK["eq"][k] for k in range(RK["len"])}
        # 역추세 몫: 배당락일 수익률을 왕복 비용으로 바꾼 수익률로 시뮬레이션
        M = KS
        if th is not None:
            R2 = {s: list(r) for s, r in KS.R.items()}
            for (si, i) in ev:
                R2[kcodes[si]][i] = -2 * fee
            M = bm.Market.__new__(bm.Market)
            M.__dict__.update(KS.__dict__)
            M.R = R2
        rev = bm.xs_mom(M, lambda i: kcodes, "UP", 2, 10, 1.0, fee, rev_score, lambda s, j: True)
        revd = dict(zip(kcal, rev))

        def rr(parts, lo):
            D_ = [d for d in kcal if d in kad and d >= lo]
            return [sum(w * (f(D_[t]) / f(D_[t - 1]) - 1) for f, w in parts) for t in range(1, len(D_))]

        fa, fr = kad.__getitem__, revd.__getitem__
        full = rr([(fa, 0.55), (fr, 0.25), (btc, 0.20)], EV0)
        kos = rr([(fa, 0.55 / 0.8), (fr, 0.25 / 0.8)], LONG0)
        key = "없음" if th is None else f"{th*100:.1f}%"
        res[key] = {"events": len(ev), "full": {**stats(full), **months(full)}, "kospi": {**stats(kos), **months(kos)}}
    return res


def report(res):
    def row(name, x):
        return (f"| {name} | {x['sharpe']:.2f} | {x['ann']*100:+.1f}% | {x['mdd']*100:.1f}% | "
                f"{x['mean']*100:+.2f}% | {x['worst']*100:+.1f}% | {x['pos']*100:.0f}% |")
    L = ["| 배당락 피하기 기준 | 샤프 | 연 수익률 | 최대 낙폭 | 한 달 평균 | 최악의 한 달 | 한 달 이길 확률 |",
         "|---|---:|---:|---:|---:|---:|---:|"]
    out = ["### 전략 전체 (적응형 55 · 역추세 25 · 비트코인 20), 2018-03 ~ 2026-11", ""] + L
    out += [row(k, v["full"]) for k, v in res.items()]
    out += ["", "### 코스피 부분만 (적응형 55 : 역추세 25 비율), 2012 ~ 2026-11", ""] + L
    out += [row(k + f" ({v['events']}건)" if v["events"] else k, v["kospi"]) for k, v in res.items()]
    return "\n".join(out) + "\n"
