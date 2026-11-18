"""
다시장 백테스트 — 코스피 / 나스닥 / 코인 / 무기한 선물을 원화 기준으로 같은 잣대에 놓고 비교한다.

  python tools/backtest_multi.py            # 시세 받기(yfinance + 바이낸스 펀딩비) → 백테스트 → report/multi_market_backtest.md
  python tools/backtest_multi.py --cached   # data/multi_prices.json 재사용

객관성 장치
- 대회 비용: 코스피 0.20% · 나스닥 0.08% · 코인 0.12% · 선물 0.07%, 진입 환전 KRW→USD 0.90% / KRW→USDT 1.05%
  (한 달 구간마다 새로 환전해 들어가는 것으로 계산 — 대회는 한 달 성적)
- 판단은 전일 종가, 체결은 당일 종가. 미래 정보 없음.
- 선물: 바이낸스 실제 펀딩비(2019-09~, 그 전은 0.01%/8h), 장중 고가·저가로 청산 판정(격리, 유지증거금 0.4%)
- 생존 편향: 코인은 '그해 1월 시가총액 상위 20(스테이블 제외)' 안에서만 고른다(POINT_IN_TIME).
  지금 서버 20개로 고른 결과와 나란히 보여 편향 크기를 드러낸다. 지수(코스피·나스닥100·BTC) 전략은 편향이 없다.
- 과최적화: 2018-03~2021 (앞 구간) / 2022~ (뒤 구간) 을 따로 보고, 파라미터 27조합 분포를 함께 본다.
"""
from __future__ import annotations

import bisect
import datetime as dt
import json
import math
import sys
from pathlib import Path

NAN = float("nan")
EV_START, SPLIT, CRASH26 = "2018-03-01", "2022-01-01", "2026-06-22"
FEE = {"kospi": 0.002, "us": 0.0008, "coin": 0.0012, "fut": 0.0007}
FX_IN = {"kospi": 0.0, "us": 0.009, "coin": 0.0105, "fut": 0.0105}
FUND_DEFAULT, MM = 0.0003, 0.004
YH = {"UNI": "UNI7083", "TON": "TON11419", "SUI": "SUI20947", "HYPE": "HYPE32196", "MATIC": "POL28321", "LUNA": "LUNC"}
SERVER_COINS = ["BTC", "ETH", "BNB", "XRP", "SOL", "ADA", "DOGE", "TRX", "AVAX", "LINK", "DOT", "LTC", "BCH",
                "XLM", "HBAR", "NEAR", "UNI", "TON", "SUI", "HYPE"]
# 그해 1월 시가총액 상위 20 (스테이블코인 제외, CoinMarketCap 기준 근사). 데이터가 없는 코인은 자동으로 빠진다.
POINT_IN_TIME = {
    2018: "BTC ETH XRP BCH ADA LTC XEM XLM IOTA DASH NEO TRX XMR EOS ETC QTUM ICX LSK BTG XNO",
    2019: "BTC XRP ETH EOS BCH LTC TRX XLM BNB BSV ADA XMR IOTA DASH XEM ETC NEO MKR ZEC WAVES",
    2020: "BTC ETH XRP BCH BSV LTC EOS BNB XTZ LINK ADA XLM XMR TRX LEO HT ETC DASH NEO ATOM",
    2021: "BTC ETH XRP LTC LINK BCH ADA DOT BNB XLM BSV EOS XMR TRX XEM XTZ THETA VET ATOM CRO",
    2022: "BTC ETH BNB SOL ADA XRP LUNA DOT AVAX DOGE SHIB MATIC CRO LTC UNI LINK ALGO ATOM FTT TRX",
    2023: "BTC ETH BNB XRP DOGE ADA MATIC DOT LTC SHIB TRX AVAX UNI ATOM LINK ETC XMR XLM TON LEO",
    2024: "BTC ETH BNB SOL XRP ADA AVAX DOGE TRX DOT LINK TON MATIC ICP SHIB LTC BCH UNI XLM ATOM",
    2025: "BTC ETH XRP SOL BNB DOGE ADA TRX AVAX LINK TON SUI XLM SHIB HBAR DOT BCH LTC UNI LEO",
    2026: "BTC ETH XRP BNB SOL DOGE ADA TRX HYPE LINK SUI XLM AVAX BCH HBAR LTC TON SHIB DOT UNI",
}
PERPS = ["BTC", "ETH", "SOL", "XRP"]


def ytk(c: str) -> str:
    return YH.get(c, c) + "-USD"


# ── 기본 도구 ─────────────────────────────────────────────
def ffill(cal, o):
    out, last = [], NAN
    for d in cal:
        v = o.get(d, NAN)
        if v != v:
            v = last
        out.append(v)
        last = v
    return out


def ma(p, n):
    out, s, q = [NAN] * len(p), 0.0, []
    for i, v in enumerate(p):
        if v != v:
            q, s = [], 0.0
            continue
        q.append(v)
        s += v
        if len(q) > n:
            s -= q.pop(0)
        if len(q) == n:
            out[i] = s / n
    return out


def rets(p):
    return [0.0] + [(p[i] / p[i - 1] - 1) if (p[i] == p[i] and p[i - 1] == p[i - 1] and p[i - 1] > 0) else 0.0
                    for i in range(1, len(p))]


def vol(r, n, i):
    x = r[i - n + 1:i + 1]
    m = sum(x) / n
    return math.sqrt(sum((a - m) ** 2 for a in x) / (n - 1)) or 1e-9


def weekly(cal):
    wk = [(dt.date.fromisoformat(d) - dt.date(2000, 1, 3)).days // 7 for d in cal]
    return [i > 0 and wk[i] != wk[i - 1] for i in range(len(cal))]


def asof(cal, vals):
    def f(d):
        k = bisect.bisect_right(cal, d) - 1
        return vals[k] if k >= 0 else NAN
    return f


# ── 시뮬레이터: t 의 목표 비중은 t-1 까지로 정하고 t 종가에 체결 ─────
def sim(T, R, target, fee, fund=None, lev=None, adverse=None):
    """R: 자산별 일간 수익률, fee: 자산별 편도 비용, fund(a,t): 롱이 내는 일간 펀딩(숏은 받음),
    lev: 자산별 레버리지(격리), adverse(a,t,side): 그날 장중 최대 불리 변동(양수)."""
    V, w, eq = 1.0, {}, [1.0]
    lev = lev or {}
    for t in range(1, T):
        if V <= 1e-6:
            eq.append(0.0)
            continue
        g, dead = 0.0, []
        for a, x in w.items():
            L = lev.get(a)
            if L and adverse:
                if adverse(a, t, 1 if x > 0 else -1) >= 1 / L - MM:
                    g -= abs(x) / L      # 청산: 넣은 증거금 전부 잃음
                    dead.append(a)
                    continue
            g += x * R[a][t]
            if fund:
                g -= x * fund(a, t)       # 롱(+)은 내고 숏(−)은 받는다
        nw = {a: x * (1 + R[a][t]) / (1 + g) for a, x in w.items() if a not in dead} if 1 + g > 0 else {}
        V *= max(0.0, 1 + g)
        w = nw
        tw = target(t) if V > 1e-6 else None
        if tw is not None:
            cost = sum(fee.get(a, 0.0) * abs(tw.get(a, 0.0) - w.get(a, 0.0)) for a in set(w) | set(tw))
            V *= 1 - cost
            w = {a: x for a, x in tw.items() if x}
        eq.append(V)
    return eq


# ── 전략 만들기 ───────────────────────────────────────────
class Market:
    def __init__(self, cal, prices: dict):
        self.cal, self.T = cal, len(cal)
        self.P = {s: ffill(cal, o) for s, o in prices.items()}
        self.R = {s: rets(p) for s, p in self.P.items()}
        self.wk = weekly(cal)
        self._ma = {}

    def MA(self, s, n):
        k = (s, n)
        if k not in self._ma:
            self._ma[k] = ma(self.P[s], n)
        return self._ma[k]

    def above(self, s, n, i, confirm=1):
        m = self.MA(s, n)
        return all(m[j] == m[j] and self.P[s][j] > m[j] for j in range(i - confirm, i)) if i > n + confirm else False


def hold(M, s, fee):
    return sim(M.T, M.R, lambda i: {s: 1.0} if i == 1 else None, {s: fee})


def trend(M, s, n, fee, w=1.0, confirm=3):
    st = {"on": None}

    def tgt(i):
        on = M.above(s, n, i, confirm)
        if on == st["on"]:
            return None
        st["on"] = on
        return {s: w} if on else {}
    return sim(M.T, M.R, tgt, {s: fee})


def xs_mom(M, universe, idx, n_idx, N, w, fee, score, ok, short=0.0, confirm=1):
    """횡단면 모멘텀: idx 가 n_idx 일선 위면 universe(i) 중 score 상위 N 개 동일가중 w, 아니면 현금(또는 하위 N 공매도)."""
    st = {"on": None}

    def tgt(i):
        on = M.above(idx, n_idx, i, confirm)
        if not (M.wk[i] or on != st["on"]):
            return None
        st["on"] = on
        j = i - 1
        sc = []
        for s in universe(i):
            p = M.P.get(s)
            if p is None:
                continue
            v = score(s, j)
            if v is not None:
                sc.append((v, s))
        sc.sort(reverse=True)
        if on:
            pick = [s for v, s in sc if ok(s, j)][:N]
            return {s: w / len(pick) for s in pick} if pick else {}
        if short and sc:
            bad = [s for _, s in sc[-N:]]
            return {s: -short / len(bad) for s in bad}
        return {}
    return sim(M.T, M.R, tgt, {s: fee for s in M.R})


def fut_trend(M, assets, L, n, fund, adverse):
    st = {}

    def tgt(i):
        sig, ch = {}, False
        for s in assets:
            m, p = M.MA(s, n)[i - 1], M.P[s][i - 1]
            sig[s] = 0 if (m != m or p != p) else (1 if p > m else -1)
            ch |= st.get(s) != sig[s]
        if not (ch or M.wk[i]):
            return None
        st.update(sig)
        live = [s for s in assets if sig[s]]
        return {s: sig[s] * L / len(live) for s in live} if live else {}
    return sim(M.T, M.R, tgt, {s: FEE["fut"] for s in assets}, fund, {s: L for s in assets}, adverse)


# ── 평가 (원화, 코스피 거래일) ───────────────────────────────
def longrun(EV, eq, lo="0", hi="9"):
    ks = [k for k in range(1, len(EV)) if lo <= EV[k] < hi]
    if len(ks) < 30:
        return None
    r = [(eq[k] / eq[k - 1] - 1) if eq[k - 1] > 0 else 0.0 for k in ks]
    n = len(r)
    m = sum(r) / n
    sd = math.sqrt(sum((x - m) ** 2 for x in r) / (n - 1))
    a0 = eq[ks[0] - 1]
    tot = eq[ks[-1]] / a0 if a0 > 0 else 0.0
    pk = dd = 0.0
    for k in [ks[0] - 1] + ks:
        pk = max(pk, eq[k])
        dd = max(dd, 1 - eq[k] / pk) if pk > 0 else 1.0
    yrs = n / 250
    return {"sharpe": m / sd * math.sqrt(250) if sd else 0.0, "cagr": tot ** (1 / yrs) - 1 if tot > 0 else -1.0,
            "mdd": dd, "tot": tot - 1}


def windows(EV, parts, keep, step=5, length=21):
    """parts: [(곡선, 비중, 진입 환전비용)]. 한 달(21거래일)마다 원화로 새로 들어가는 방식."""
    rs = []
    for s in range(1, len(EV) - length, step):
        if not keep(EV[s]):
            continue
        path = [0.0] * (length + 1)
        for e, w, fx in parts:
            a = e[s - 1]
            for j in range(length + 1):
                path[j] += w * (1 - fx) * (e[s - 1 + j] / a if a > 0 else 0.0)
        pk = path[0]
        m = 0.0
        for v in path:
            pk = max(pk, v)
            m = max(m, 1 - v / pk) if pk > 0 else 1.0
        rs.append((path[-1] - 1, m))
    if not rs:
        return None
    r = sorted(x[0] for x in rs)
    n = len(r)
    return {"n": n, "mean": sum(r) / n, "median": r[n // 2], "p5": r[int(n * 0.05)], "worst": r[0],
            "pos": sum(1 for x in r if x > 0) / n, "mdd": sum(x[1] for x in rs) / n}


def combo_curve(EV, parts, block=21):
    """비중을 21거래일마다 원래대로 되돌리는 조합 곡선 (되돌릴 때 옮기는 몫만큼 환전비용)."""
    eq = [1.0 - sum(w * fx for _, w, fx in parts)]          # 처음 환전
    k0, base = 0, [w * eq[0] for _, w, _ in parts]

    def grow(i, k):
        e = parts[i][0]
        return e[k] / e[k0] if e[k0] > 0 else 0.0
    for k in range(1, len(EV)):
        vals = [base[i] * grow(i, k) for i in range(len(parts))]
        v = sum(vals)
        if k % block == 0 and v > 0:
            cost = sum(abs(vals[i] / v - parts[i][1]) / 2 * parts[i][2] for i in range(len(parts)))
            v *= 1 - cost
            k0, base = k, [w * v for _, w, _ in parts]
        eq.append(v)
    return eq


# ── 전체 실행 ─────────────────────────────────────────────
def run(D: dict, HL: dict, FUND: dict, cfg: dict, Engine, end: str) -> dict:
    ser = lambda s: {d: v for d, v in (D.get(s) or {}).items() if d < end}  # noqa: E731
    # 코스피
    kcal = sorted(ser("^KS11"))
    KS = Market(kcal, {"KS11": ser("^KS11")})
    kcodes = sorted(k[:-3] for k in D if k.endswith(".KS") and k[:-3] not in cfg.get("universe_exclude", []))
    EP = dt.date(1970, 1, 1)
    eng = Engine([(dt.date.fromisoformat(d) - EP).days for d in kcal],
                 [[ser(c + ".KS").get(d, NAN) for d in kcal] for c in kcodes], KS.P["KS11"], cfg)
    RK = eng.run()
    s0 = RK["s0"]
    kad = {kcal[s0 + k]: RK["eq"][k] for k in range(RK["len"])}
    kreg = {kcal[i]: eng.REG[i] for i in range(len(kcal))}
    EV = [d for d in kcal if d >= EV_START and d in kad]
    fxd = ser("KRW=X")
    fxc = sorted(fxd)
    fx = asof(fxc, [fxd[d] for d in fxc])

    def krw(cal, eq, usd):
        g = asof(cal, eq)
        return [g(d) * (fx(d) if usd else 1.0) for d in EV]

    S = {}   # 이름 → (원화 곡선, 시장, 그룹)
    S["코스피 적응형 (지금 전략)"] = (krw(EV, [kad[d] for d in EV], False), "kospi", "편향 있음")
    S["코스피 지수 보유"] = (krw(kcal, hold(KS, "KS11", 0.0), False), "kospi", "편향 없음")
    S["코스피 지수 추세 (60일선)"] = (krw(kcal, trend(KS, "KS11", 60, FEE["kospi"]), False), "kospi", "편향 없음")

    # 나스닥
    NQ = [s for s in D if D.get(s) and "." not in s and not s.startswith("^") and "-" not in s and s != "KRW=X"]
    ucal = sorted(ser("^NDX"))
    US = Market(ucal, {**{s: ser(s) for s in NQ}, "NDX": ser("^NDX")})

    def nq_score(s, j):
        p = US.P[s]
        if j < 127 or p[j] != p[j] or p[j - 126] != p[j - 126] or p[j - 126] <= 0:
            return None
        return ((p[j] / p[j - 63] - 1) + (p[j] / p[j - 126] - 1)) / 2 / vol(US.R[s], 63, j)

    def nq_ok(s, j):
        m20, m60 = US.MA(s, 20)[j], US.MA(s, 60)[j]
        return US.P[s][j] > m60 and m20 > m60

    S["나스닥100 보유"] = (krw(ucal, hold(US, "NDX", FEE["us"]), True), "us", "편향 없음")
    S["나스닥100 추세 (60일선)"] = (krw(ucal, trend(US, "NDX", 60, FEE["us"]), True), "us", "편향 없음")
    S["나스닥 모멘텀 10종목 65%"] = (krw(ucal, xs_mom(US, lambda i: NQ, "NDX", 60, 10, 0.65, FEE["us"], nq_score, nq_ok, confirm=3), True), "us", "편향 있음")

    # 코인
    allc = sorted({c for v in POINT_IN_TIME.values() for c in v.split()} | set(SERVER_COINS))
    ccal = sorted(d for d in ser("BTC-USD") if d >= "2017-06-01")
    CO = Market(ccal, {ytk(c): ser(ytk(c)) for c in allc if D.get(ytk(c))})
    years = [int(d[:4]) for d in ccal]
    pit = {y: [ytk(c) for c in v.split() if ytk(c) in CO.P] for y, v in POINT_IN_TIME.items()}
    srv = [ytk(c) for c in SERVER_COINS if ytk(c) in CO.P]

    def c_score(s, j):
        p = CO.P[s]
        if j < 64 or p[j] != p[j] or p[j - 63] != p[j - 63]:
            return None
        return (p[j] / p[j - 30] - 1) / vol(CO.R[s], 30, j)

    def c_ok(s, j):
        m = CO.MA(s, 20)[j]
        return m == m and CO.P[s][j] > m

    U_pit = lambda i: pit.get(years[i], pit[2018])  # noqa: E731
    U_srv = lambda i: srv  # noqa: E731
    B = "BTC-USD"
    S["비트코인 보유"] = (krw(ccal, hold(CO, B, FEE["coin"]), True), "coin", "편향 없음")
    S["비트코인 추세 (50일선)"] = (krw(ccal, trend(CO, B, 50, FEE["coin"], confirm=1), True), "coin", "편향 없음")
    S["코인 추세 5종목 65% (그해 상위 20)"] = (krw(ccal, xs_mom(CO, U_pit, B, 50, 5, 0.65, FEE["coin"], c_score, c_ok), True), "coin", "편향 줄임")
    S["코인 추세 5종목 65% (지금 서버 20)"] = (krw(ccal, xs_mom(CO, U_srv, B, 50, 5, 0.65, FEE["coin"], c_score, c_ok), True), "coin", "편향 있음")

    # 무기한 선물 (실제 펀딩비, 장중 청산)
    def fund(a, t):
        return FUND.get(a, {}).get(ccal[t], FUND_DEFAULT)

    hl = {}
    for c in PERPS:
        s = ytk(c)
        if s in HL and s in CO.P:
            hi, lo = ffill(ccal, HL[s]["h"]), ffill(ccal, HL[s]["l"])
            pc = CO.P[s]
            hl[s] = ([0.0] + [max(0.0, hi[t] / pc[t - 1] - 1) if pc[t - 1] == pc[t - 1] and hi[t] == hi[t] else 0.0 for t in range(1, len(ccal))],
                     [0.0] + [max(0.0, 1 - lo[t] / pc[t - 1]) if pc[t - 1] == pc[t - 1] and lo[t] == lo[t] else 0.0 for t in range(1, len(ccal))])

    def adverse(a, t, side):
        h = hl.get(a)
        return 0.0 if h is None else (h[1][t] if side > 0 else h[0][t])
    for L in (1, 2, 3):
        S[f"BTC 선물 추세 롱/숏 {L}배"] = (krw(ccal, fut_trend(CO, [B], L, 50, fund, adverse), True), "fut", "편향 없음")
    S["4종 선물 추세 롱/숏 1배"] = (krw(ccal, fut_trend(CO, [ytk(c) for c in PERPS if ytk(c) in CO.P], 1, 50, fund, adverse), True), "fut", "편향 있음")

    # 조합
    def part(n, w):
        e, mk, _ = S[n]
        return (e, w, FX_IN[mk])
    K = "코스피 적응형 (지금 전략)"
    C = {
        "코스피 적응형 100": [part(K, 1.0)],
        "코스피 80 + 코인 추세(그해 상위) 20": [part(K, .8), part("코인 추세 5종목 65% (그해 상위 20)", .2)],
        "코스피 70 + 코인 추세(그해 상위) 30": [part(K, .7), part("코인 추세 5종목 65% (그해 상위 20)", .3)],
        "코스피 80 + 비트코인 추세 20": [part(K, .8), part("비트코인 추세 (50일선)", .2)],
        "코스피 70 + 나스닥100 추세 30": [part(K, .7), part("나스닥100 추세 (60일선)", .3)],
        "코스피 80 + BTC 선물 1배 20": [part(K, .8), part("BTC 선물 추세 롱/숏 1배", .2)],
    }

    def evaluate(eq, parts):
        return {
            "all": longrun(EV, eq), "is": longrun(EV, eq, "0", SPLIT), "oos": longrun(EV, eq, SPLIT),
            "c26": longrun(EV, eq, CRASH26),
            "w": windows(EV, parts, lambda d: True),
            "w_is": windows(EV, parts, lambda d: d < SPLIT), "w_oos": windows(EV, parts, lambda d: d >= SPLIT),
            "w_crash": windows(EV, parts, lambda d: kreg.get(d) == "CRASH"),
            "w26": windows(EV, parts, lambda d: d >= CRASH26),
        }
    rows = {n: {"group": g, "market": mk, **evaluate(e, [(e, 1.0, FX_IN[mk])])} for n, (e, mk, g) in S.items()}
    combos = {n: evaluate(combo_curve(EV, p), p) for n, p in C.items()}

    # 파라미터 민감도 (27 조합씩)
    grid = {"코인 추세 (그해 상위 20)": [], "나스닥 모멘텀": []}
    for N in (3, 5, 10):
        for n_idx in (20, 50, 100):
            for w in (0.5, 0.65, 0.8):
                e = krw(ccal, xs_mom(CO, U_pit, B, n_idx, N, w, FEE["coin"], c_score, c_ok), True)
                grid["코인 추세 (그해 상위 20)"].append({"N": N, "ma": n_idx, "w": w, **_g(EV, e, FX_IN["coin"])})
    for N in (5, 10, 15):
        for n_idx in (20, 60, 100):
            for w in (0.5, 0.65, 0.8):
                e = krw(ucal, xs_mom(US, lambda i: NQ, "NDX", n_idx, N, w, FEE["us"], nq_score, nq_ok, confirm=3), True)
                grid["나스닥 모멘텀"].append({"N": N, "ma": n_idx, "w": w, **_g(EV, e, FX_IN["us"])})
    return {"period": [EV[0], EV[-1]], "split": SPLIT, "n_kospi": len(kcodes), "n_nasdaq": len(NQ),
            "n_coins": len(CO.P), "kospi_cagr_full": RK["eq"][-1] ** (252 / RK["len"]) - 1,
            "rows": rows, "combos": combos, "grid": grid,
            "funding_avg": {a: sum(v.values()) / len(v) * 365 for a, v in FUND.items() if v}}


def _g(EV, e, fx):
    w = windows(EV, [(e, 1.0, fx)], lambda d: True)
    wi = windows(EV, [(e, 1.0, fx)], lambda d: d < SPLIT)
    wo = windows(EV, [(e, 1.0, fx)], lambda d: d >= SPLIT)
    lr = longrun(EV, e)
    return {"mean": w["mean"], "worst": w["worst"], "is": wi["mean"], "oos": wo["mean"], "sharpe": lr["sharpe"]}


# ── 보고서 ────────────────────────────────────────────────
def pct(x, d=1):
    return "—" if x is None else f"{x*100:+.{d}f}%"


def report(res: dict) -> str:
    L = ["# 다시장 백테스트 — 코스피 · 나스닥 · 코인 · 무기한 선물", "",
         f"- 평가 기간 {res['period'][0]} ~ {res['period'][1]} (코스피 거래일, 원화 환산) · 앞 구간 = {res['period'][0][:4]}~{int(res['split'][:4]) - 1}년 / 뒤 구간 = {res['split'][:4]}년~",
         f"- 종목: 코스피 {res['n_kospi']} · 나스닥 {res['n_nasdaq']} · 코인 {res['n_coins']} (서버 20개 + 과거 상위 코인) · 선물 BTC/ETH/SOL/XRP",
         "- 비용: 코스피 0.20% · 나스닥 0.08% · 코인 0.12% · 선물 0.07% (편도). 한 달 구간마다 KRW→USD 0.90% / KRW→USDT 1.05% 환전 부과",
         "- 선물: 바이낸스 실제 펀딩비 (연평균 " + ", ".join(f"{a.split('-')[0]} {v*100:.1f}%" for a, v in res["funding_avg"].items()) + "), 장중 고가·저가로 청산 판정",
         f"- 검산: 코스피 적응형 2001~ 연평균 {res['kospi_cagr_full']*100:.1f}% (기존 백테스트 11.9% 와 일치해야 함)",
         "- '편향 없음' = 지수·비트코인처럼 미래를 몰라도 고를 수 있는 대상. '편향 있음' = 지금 살아남은 종목 목록으로 과거를 시험(실제보다 좋게 나옴).", "",
         "## 1. 시장별 전략", "",
         "| 전략 | 구분 | 샤프 | 연평균 | 최대 낙폭 | 한 달 평균 | 한 달 중앙값 | 최악의 한 달 | 수익 낸 달 | 한 달 MDD | 앞 구간 한 달 | 뒤 구간 한 달 | 2026 급락장 누적 |",
         "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for n, r in res["rows"].items():
        a, w = r["all"], r["w"]
        L.append(f"| {n} | {r['group']} | {a['sharpe']:.2f} | {pct(a['cagr'])} | {a['mdd']*100:.1f}% | {pct(w['mean'])} | {pct(w['median'])} | {pct(w['worst'])} | "
                 f"{w['pos']*100:.0f}% | {w['mdd']*100:.1f}% | {pct(r['w_is']['mean'])} | {pct(r['w_oos']['mean'])} | {pct(r['c26']['tot']) if r['c26'] else '—'} |")
    L += ["", "## 2. 코스피와 섞기 (21거래일마다 비중 복원)", "",
          "| 조합 | 샤프 | 연평균 | 최대 낙폭 | 한 달 평균 | 한 달 중앙값 | 최악의 한 달 | 수익 낸 달 | 앞 구간 한 달 | 뒤 구간 한 달 | 급락장 한 달 평균 / 최악 | 2026 급락장 한 달 평균 / 최악 |",
          "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for n, r in res["combos"].items():
        a, w, wc, w26 = r["all"], r["w"], r["w_crash"], r["w26"]
        L.append(f"| {n} | {a['sharpe']:.2f} | {pct(a['cagr'])} | {a['mdd']*100:.1f}% | {pct(w['mean'])} | {pct(w['median'])} | {pct(w['worst'])} | {w['pos']*100:.0f}% | "
                 f"{pct(r['w_is']['mean'])} | {pct(r['w_oos']['mean'])} | {pct(wc['mean']) if wc else '—'} / {pct(wc['worst']) if wc else '—'} | "
                 f"{pct(w26['mean']) if w26 else '—'} / {pct(w26['worst']) if w26 else '—'} |")
    L += ["", "## 3. 파라미터 민감도 (각 27조합: 종목 수 × 시장 필터 이동평균 × 비중)", ""]
    for g, rows in res["grid"].items():
        ms = sorted(x["mean"] for x in rows)
        os_ = sorted(x["oos"] for x in rows)
        wo = sorted(x["worst"] for x in rows)
        sh = sorted(x["sharpe"] for x in rows)
        L += [f"**{g}** — 한 달 평균 최소 {pct(ms[0])} · 중앙 {pct(ms[13])} · 최대 {pct(ms[-1])} / 뒤 구간 한 달 평균 최소 {pct(os_[0])} · 중앙 {pct(os_[13])} / "
              f"최악의 한 달 중앙 {pct(wo[13])} · 가장 나쁜 조합 {pct(wo[0])} / 샤프 중앙 {sh[13]:.2f}", ""]
        L += ["| 종목 수 | 이동평균 | 비중 | 한 달 평균 | 최악 | 앞 구간 | 뒤 구간 | 샤프 |", "|---:|---:|---:|---:|---:|---:|---:|---:|"]
        for x in rows:
            L.append(f"| {x['N']} | {x['ma']} | {x['w']:.0%} | {pct(x['mean'])} | {pct(x['worst'])} | {pct(x['is'])} | {pct(x['oos'])} | {x['sharpe']:.2f} |")
        L.append("")
    L += ["## 한계", "",
          "- 코스피·나스닥 개별 종목 전략은 지금 서버 종목으로 과거를 시험했다 (생존 편향). 코인은 '그해 상위 20' 으로 줄였지만 목록은 근사이고, 데이터가 없는 코인(2018~22 IOTA, MATIC 등)은 빠진다.",
          "- 코인 시세는 Yahoo(여러 거래소 평균), 서버는 바이낸스 시세 — 작은 차이가 있다. USDT = 1달러로 본다.",
          "- 나스닥 체결 시각(한국 새벽)과 코스피 종가 시각이 달라 조합의 날짜 맞춤은 근사다.",
          "- 과거 성과는 미래를 보장하지 않는다. 특히 표본이 적은 '2026 급락장' 숫자는 참고용이다."]
    return "\n".join(L) + "\n"


# ── PC 에서 직접 실행 ─────────────────────────────────────
def _download():
    import urllib.request
    import yfinance as yf
    ROOT = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(ROOT / "tools"))
    q = json.loads(urllib.request.urlopen("https://ssu-vibecoding-pnl-rank.lazzy.chat/api/quotes", timeout=15).read())
    bonds = {"114260", "365780", "385560", "SHY", "IEF", "TLT"}
    ks = [x["symbol"] + ".KS" for x in q if x["market"] == "kospi" and x["symbol"] not in bonds]
    nq = [x["symbol"] for x in q if x["market"] == "nasdaq" and x["symbol"] not in bonds]
    allc = sorted({c for v in POINT_IN_TIME.values() for c in v.split()} | set(SERVER_COINS))
    tick = ["^KS11", "^NDX", "KRW=X"] + ks + nq + [ytk(c) for c in allc]
    df = yf.download(tick, start="2000-01-01", auto_adjust=False, actions=False, group_by="ticker", threads=True, progress=False)
    D, HL = {}, {}
    for t in tick:
        try:
            s = df[t]["Close"].dropna()
        except KeyError:
            continue
        D[t] = {d.strftime("%Y-%m-%d"): float(v) for d, v in s.items() if v > 0}
    for c in PERPS:
        t = ytk(c)
        HL[t] = {k: {d.strftime("%Y-%m-%d"): float(v) for d, v in df[t][col].dropna().items()} for k, col in (("h", "High"), ("l", "Low"))}
    FUND = {}
    for c in PERPS:
        day, st = {}, 1567296000000
        for _ in range(30):
            a = json.loads(urllib.request.urlopen(f"https://fapi.binance.com/fapi/v1/fundingRate?symbol={c}USDT&startTime={st}&limit=1000", timeout=15).read())
            if not a:
                break
            for x in a:
                d = (dt.datetime.utcfromtimestamp(x["fundingTime"] / 1000) + dt.timedelta(hours=9)).strftime("%Y-%m-%d")
                day[d] = day.get(d, 0.0) + float(x["fundingRate"])
            st = a[-1]["fundingTime"] + 1
            if len(a) < 1000:
                break
        FUND[ytk(c)] = day
    return D, HL, FUND


def main():
    import argparse
    ROOT = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(ROOT / "tools"))
    from strategy_engine import Engine, load_config
    ap = argparse.ArgumentParser()
    ap.add_argument("--cached", action="store_true")
    ap.add_argument("--from-json", action="store_true", help="저장된 결과(report/multi_market_backtest.json)로 보고서만 다시 쓴다")
    a = ap.parse_args()
    if a.from_json:
        res = json.loads((ROOT / "report" / "multi_market_backtest.json").read_text(encoding="utf-8"))
        (ROOT / "report" / "multi_market_backtest.md").write_text(report(res), encoding="utf-8")
        print("→ report/multi_market_backtest.md")
        return
    cache = ROOT / "data" / "multi_prices.json"
    if a.cached and cache.exists():
        D, HL, FUND = json.loads(cache.read_text(encoding="utf-8"))
    else:
        print("시세 받는 중 (처음엔 수 분)…")
        D, HL, FUND = _download()
        cache.parent.mkdir(exist_ok=True)
        cache.write_text(json.dumps([D, HL, FUND]), encoding="utf-8")
    print("백테스트 중 (수 분)…")
    res = run(D, HL, FUND, load_config(), Engine, dt.date.today().isoformat())
    (ROOT / "report").mkdir(exist_ok=True)
    (ROOT / "report" / "multi_market_backtest.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    (ROOT / "report" / "multi_market_backtest.md").write_text(report(res), encoding="utf-8")
    print("→ report/multi_market_backtest.md")


if __name__ == "__main__":
    main()
