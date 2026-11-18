"""
막바지 선물 상품 비교 BTC·ETH·SOL·XRP — 사전 등록 14(report/preregistration_alt_futures.md) 그대로 (2026-11-16).
  계산 모델은 backtest_stoploss.py(사전 등록 13, 손절 없음)와 같고 선물 상품만 바꾼다. 신호는 그 코인 자기 가격.
  python tools/backtest_alt_futures.py → report/backtest_alt_futures.md
"""
from __future__ import annotations

import csv as _csv
import io
import urllib.request
import zipfile
import bisect
import datetime as dt
import os
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import backtest_multi as bm  # noqa: E402
from backtest_endgame_grid import FD, FEE, FXC, MM, download, funding  # noqa: E402

WIN, LATE, BLOCK, NB, TMA = 10, 6, 20, 5000, 100
W0 = (0.55, 0.25, 0.20)
RULES = {"cl": "급락→롱, 아니면 100일선 롱숏", "ls": "100일선 롱숏", "lo": "롱만"}
FULL = os.environ.get("FULL") == "1"          # 사전 등록 11: 전체 경우의 수
if FULL:
    RULES = {**RULES, "so": "숏만", "cf": "급락→쉼, 아니면 100일선 롱숏"}
WS = (0.1, 0.2, 0.3, 0.4, 0.5, 0.75, 1.0) if FULL else (0.1, 0.2, 0.3)
LS_ = (1, 2, 3, 5) if FULL else (1, 2, 3)
TAG = "_full" if FULL else ""
MAIN = ["전체", "코스피 하락·급락장", "BTC 급락 국면", "2025년 이후"]


def main() -> int:
    from strategy_engine import Engine, load_config
    cfg = load_config()
    D, HL = download()
    FU = funding()
    ser = lambda s: D.get(s) or {}  # noqa: E731
    NAN = bm.NAN
    kcal = sorted(ser("^KS11"))
    kc = sorted(k[:-3] for k in D if k.endswith(".KS"))
    KS = bm.Market(kcal, {**{c: ser(c + ".KS") for c in kc}, "KS11": ser("^KS11"), "UP": {d: float(i + 1) for i, d in enumerate(kcal)}})
    EP = dt.date(1970, 1, 1)
    eng = Engine([(dt.date.fromisoformat(d) - EP).days for d in kcal], [[ser(c + ".KS").get(d, NAN) for d in kcal] for c in kc], KS.P["KS11"], cfg)
    RK = eng.run()
    kad = {kcal[RK["s0"] + k]: RK["eq"][k] for k in range(RK["len"])}
    kreg = {kcal[i]: eng.REG[i] for i in range(len(kcal))}

    def rev_score(s, j):
        p = KS.P[s]
        if j < 64 or p[j] != p[j] or p[j - 21] != p[j - 21]:
            return None
        return -(p[j] / p[j - 21] - 1)
    REV = dict(zip(kcal, bm.xs_mom(KS, lambda i: kc, "UP", 2, 10, 1.0, bm.FEE["kospi"], rev_score, lambda s, j: True)))
    B = "BTC-USD"
    ccal = sorted(d for d in ser(B) if d >= "2014-09-17")
    P = bm.ffill(ccal, ser(B))
    H, Lo = bm.ffill(ccal, HL["h"]), bm.ffill(ccal, HL["l"])
    fd = FU["d"]
    Fd = lambda t: fd.get(ccal[t], FD)  # noqa: E731
    fxd = ser("KRW=X")
    fxc = sorted(fxd)
    fx = bm.asof(fxc, [fxd[d] for d in fxc])
    ci = lambda d: bisect.bisect_right(ccal, d) - 1  # noqa: E731

    MA100 = bm.ma(P, 100)

    def trend(t):
        m = MA100[t]
        return None if m != m else (1 if P[t] > m else -1)

    def vision(sym):
        day = {}
        y, m = 2019, 9
        today = dt.date.today()
        while (y, m) <= (today.year, today.month):
            url = f"https://data.binance.vision/data/futures/um/monthly/fundingRate/{sym}/{sym}-fundingRate-{y}-{m:02d}.zip"
            try:
                z = zipfile.ZipFile(io.BytesIO(urllib.request.urlopen(url, timeout=20).read()))
                for row in _csv.reader(io.TextIOWrapper(z.open(z.namelist()[0]), encoding="utf-8")):
                    if not row or not row[0].isdigit():
                        continue
                    d = (dt.datetime.utcfromtimestamp(int(row[0]) / 1000) + dt.timedelta(hours=9)).strftime("%Y-%m-%d")
                    day[d] = day.get(d, 0.0) + float(row[2])
            except Exception:  # noqa: BLE001
                pass
            m += 1
            if m == 13:
                y, m = y + 1, 1
        return day

    import yfinance as yf
    COINS = {"BTC": ("BTCUSDT", MM), "ETH": ("ETHUSDT", 0.005), "SOL": ("SOLUSDT", 0.005), "XRP": ("XRPUSDT", 0.005)}
    CD = {}
    for c, (sym, mm) in COINS.items():
        if c == "BTC":
            CD[c] = (np.array(P, float), np.array(H, float), np.array(Lo, float), lambda t: Fd(t), mm, "BTC 공통 펀딩")
            continue
        df = yf.download(f"{c}-USD", start="2014-09-17", auto_adjust=False, progress=False)
        def col(k):
            s_ = df[k].squeeze().dropna()
            return {d.strftime("%Y-%m-%d"): float(v) for d, v in s_.items() if v > 0}
        cc, hh, ll = col("Close"), col("High"), col("Low")
        first = min(cc)
        Pc = np.array([cc.get(d, np.nan) if d >= first else np.nan for d in ccal], float)
        for i in range(1, len(Pc)):                            # 빠진 날만 앞값으로
            if Pc[i] != Pc[i] and ccal[i] >= first:
                Pc[i] = Pc[i - 1]
        Hc = np.array([hh.get(d, Pc[i]) for i, d in enumerate(ccal)], float)
        Lc = np.array([ll.get(d, Pc[i]) for i, d in enumerate(ccal)], float)
        fdc = vision(sym)
        CD[c] = (Pc, Hc, Lc, (lambda fdc_: (lambda t: fdc_.get(ccal[t], FD)))(fdc), mm, f"펀딩 {len(fdc)}일")

    def series_ma(x, n):
        out = np.full(len(x), np.nan)
        cs = np.cumsum(np.where(np.isnan(x), 0, x))
        cn = np.cumsum(~np.isnan(x))
        for i in range(n - 1, len(x)):
            if cn[i] - (cn[i - n] if i >= n else 0) == n:
                out[i] = (cs[i] - (cs[i - n] if i >= n else 0)) / n
        return out
    SIG = {}
    for c, (Pc, *_r) in CD.items():
        m50, m100 = series_ma(Pc, 50), series_ma(Pc, 100)
        SIG[c] = (m50, m100)

    def want(c, t):
        Pc = CD[c][0]
        m50, m100 = SIG[c]
        if m100[t] != m100[t]:
            return None
        if m50[t] == m50[t] and t >= 30 and Pc[t] / m50[t] - 1 <= -0.15 and Pc[t] / Pc[t - 30] - 1 <= -0.15:
            return 1
        return 1 if Pc[t] > m100[t] else -1

    def fut(c, i0, i1, L=2):
        Pc, Hc, Lc, Fc, mm, _ = CD[c]
        if want(c, i0) is None:
            return None
        V, side, qty, Vm, out, dead, converted = 1.0, 0, 0.0, 1.0, [], False, False
        for t in range(i0, i1 + 1):
            if t > i0 and side and not dead:
                m0, ref = Vm, Pc[t - 1]
                if side > 0:
                    hit = Lc[t] <= (qty * ref - m0) / (qty * (1 - mm))
                else:
                    hit = Hc[t] >= (qty * ref + m0) / (qty * (1 + mm))
                if hit:
                    V, dead, side = 0.0, True, 0
                else:
                    pnl = side * qty * (Pc[t] - Pc[t - 1])
                    fund = side * qty * Pc[t - 1] * Fc(t)
                    V += pnl - fund
                    Vm = m0 + pnl - fund
            if dead:
                out.append(V)
                continue
            if t == i1:
                if side:
                    V -= FEE * qty * Pc[t]
                out.append(V)
                break
            w_ = want(c, t) or 0
            if w_ != side:
                if side:
                    V -= FEE * qty * Pc[t]
                if w_ and not converted:
                    V *= 1 - FXC
                    converted = True
                side = w_
                if side:
                    qty = V * L / Pc[t]
                    V -= FEE * qty * Pc[t]
                    Vm = V
            out.append(V)
        return out

    # 비트코인 현물 몫(100일선, 켜질 때만 환전) — 원화
    on = [False] * len(ccal)
    for t in range(1, len(ccal)):
        on[t] = trend(t - 1) == 1
    EV = [d for d in kcal if d >= "2014-12-01" and d in kad and d in REV]
    n = len(EV)
    AD = np.array([kad[d] for d in EV])
    RV = np.array([REV[d] for d in EV])
    bk = np.array([P[ci(d)] * fx(d) for d in EV])
    onk = np.array([on[ci(d)] for d in EV])
    NS = n - WIN

    def base_path(s, j0, j1, scale):
        """j0..j1 동안 바탕 3몫 가치(시작 = scale)."""
        a, r, bv = W0[0] * scale, W0[1] * scale, W0[2] * scale
        held, conv = bool(onk[s + j0]), False
        if held:
            bv *= 1 - FXC - bm.FEE["coin"]
            conv = True
        out = [a + r + bv]
        for j in range(j0 + 1, j1 + 1):
            t = s + j
            a *= AD[t] / AD[t - 1]
            r *= RV[t] / RV[t - 1]
            if held:
                bv *= bk[t] / bk[t - 1]
            if bool(onk[t]) != held:
                bv *= 1 - bm.FEE["coin"] - (0 if (conv or held) else FXC)
                conv = conv or not held
                held = not held
            out.append(a + r + bv)
        return out



    names = ["현행(선물 없음)"] + list(COINS)
    K = len(names)
    R = np.full((K, NS), np.nan)
    LQ = np.zeros((K, NS))
    for s in range(NS):
        bp = base_path(s, 0, WIN, 1.0)
        i0, i1 = ci(EV[s]), ci(EV[s + WIN])
        R[0, s] = bp[-1] - 1
        if i0 < 130:
            continue
        for k, c in enumerate(COINS, 1):
            fp = fut(c, i0, i1)
            if fp is None:
                continue
            R[k, s] = bp[-1] * 0.8 + 0.2 * fp[-1] - 1
            LQ[k, s] = 1.0 if fp[-1] == 0 else 0.0
    START = np.array(EV[:NS])
    m50b = SIG["BTC"][0]
    def crash_d(t):
        return m50b[t] == m50b[t] and t >= 30 and P[t] / m50b[t] - 1 <= -0.15 and P[t] / P[t - 30] - 1 <= -0.15
    FL = {"전체": np.ones(NS, bool), "코스피 하락·급락장": np.array([kreg.get(EV[s]) in ("BEAR", "CRASH") for s in range(NS)]),
          "BTC 급락 국면": np.array([crash_d(ci(EV[s])) for s in range(NS)]), "2025년 이후": START >= "2025-01-01"}
    common = ~np.isnan(R).any(axis=0)

    def stat(k, ok):
        rs, tl = [], []
        for c in MAIN:
            m = FL[c] & ok & ~np.isnan(R[k])
            if m.sum() >= 5:
                rs.append(R[k, m].mean())
                tl.append((R[k, m] < -0.10).mean())
        return float(np.mean(rs)), float(np.mean(tl))
    S = [stat(k, common) for k in range(K)]
    rng = np.random.default_rng(20261116)
    rows, verdicts = [], []
    kb = 1
    for k, c in enumerate(COINS, 1):
        if c == "BTC":
            continue
        d = (R[k] - R[1])[common]
        mu = float(d.mean())
        n = len(d)
        kb = -(-n // BLOCK)
        I = ((rng.integers(0, n, (NB, kb))[:, :, None] + np.arange(BLOCK)) % n).reshape(NB, -1)[:, :n]
        p = float(((d - mu)[I].mean(axis=1) >= mu).mean())
        yrs = sorted({x[:4] for x in START[common]})
        wins = sum(1 for y in yrs if (R[k] - R[1])[common & np.array([x[:4] == y for x in START])].mean() > 0)
        c1 = S[k][0] > S[1][0] and S[k][1] <= 0.05
        c2 = mu > 0 and p < 0.10 / 3
        c3 = wins >= len(yrs) / 2
        rows.append((c, mu, p, wins, len(yrs), c1, c2, c3))
        if c1 and c2 and c3:
            verdicts.append((S[k][0], c))
    pick = max(verdicts)[1] if verdicts else None
    pc = lambda v: f"{v*100:+.2f}%"  # noqa: E731
    cs = START[common]
    L_ = ["# 막바지 선물 상품 비교 — 사전 등록 14 그대로 (report/preregistration_alt_futures.md)", "",
          f"실행 {dt.date.today()} · 공통 기간 10거래일 구간 {int(common.sum())}개 ({cs[0]}~{cs[-1]}) · 선물 20% 2배, 급락→롱 아니면 100일선 롱숏(신호는 각 코인 자기 가격)", "",
          f"## 판정: **{pick + 'USDT 로 바꾸자고 제안' if pick else 'BTCUSDT.P 유지'}**", "",
          "| 상품 | 4조건 평균 수익 | −10% 확률 | 전체 중앙값 | 전체 최악 | 강제청산 | 데이터 |", "|---|---:|---:|---:|---:|---:|---|"]
    for k, nm in enumerate(names):
        m = common
        extra = CD[nm][5] if nm in CD else ""
        L_.append(f"| {nm} | {pc(S[k][0])} | {S[k][1]:.1%} | {pc(np.median(R[k, m]))} | {pc(R[k, m].min())} | {LQ[k, m].mean():.1%} | {extra} |")
    L_ += ["", "## 판정 (BTC 대비)", "", "| 상품 | 평균 차이 | p (기준 < 0.033) | BTC 보다 나은 해 | 1 | 2 | 3 |", "|---|---:|---:|---:|:-:|:-:|:-:|"]
    for c, mu, p, w, ny, c1, c2, c3 in rows:
        L_.append(f"| {c} | {mu*100:+.2f}%p | {p:.3f} | {w}/{ny} | {'O' if c1 else 'X'} | {'O' if c2 else 'X'} | {'O' if c3 else 'X'} |")
    L_ += ["", "## 참고: 코인별 자기 기간 (판정 제외)", "", "| 상품 | 구간 | 4조건 평균 | −10% 확률 |", "|---|---:|---:|---:|"]
    for k, nm in enumerate(names[1:], 1):
        ok = ~np.isnan(R[k])
        r_, t_ = stat(k, ok)
        L_.append(f"| {nm} | {int(ok.sum())} ({START[ok][0]}~) | {pc(r_)} | {t_:.1%} |")
    L_ += ["", "## 한계", "- Yahoo 일봉(현물) 고가·저가로 청산 판정, 유지증거금 1티어 근사, 펀딩 자료 없는 달은 하루 0.03%. 금액 충격 슬리피지 제외. 10거래일 구간은 겹친다(블록 20 부트스트랩)."]
    (ROOT / "report" / "backtest_alt_futures.md").write_text("\n".join(L_) + "\n", encoding="utf-8")
    print("\n".join(L_))
    return 0


if __name__ == "__main__":
    sys.exit(main())
