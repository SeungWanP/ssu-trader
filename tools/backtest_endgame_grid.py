"""
남은 기간(11거래일) 선택지 전수 비교 — 기존 전략 vs 기존 전략 + 비트코인 선물(비중·배수·방향·기간), 지금과 비슷한 국면에서 (2026-11-16, 주인 요청).

  기존 전략 = 적응형 코스피 55 + 역추세 10종목 25 + 비트코인 현물 50일선 20 (지금 설정)
  + 선물: 총자산의 w 를 떼어(나머지 몫은 ×(1−w)) BTCUSDT.P 격리 증거금 L배
          방향 long / short / ls(50일선 위 롱·아래 숏, 매일 다시 봄) · 기간 '막바지 7일'(마지막 6거래일) 또는 '처음부터'
  선물 규칙은 backtest_endgame.one 과 같음: KRW→USDT 1.05%, 수수료 0.07%×배수, 장중 고가·저가가 청산선 건드리면 증거금 0, 펀딩비.
데이터: 코스피 101종목·지수 2000~ (Yahoo), BTC 2014-09~ (Yahoo, 고가·저가), 펀딩비 바이낸스(2019-09~, 그 전은 하루 0.03%).
비트코인이 들어가므로 비교 구간은 2014-10 부터 (그 전 코스피만의 기록은 이 질문에 못 씀).
  python tools/backtest_endgame_grid.py   → report/backtest_endgame_grid.md, report/backtest_endgame_grid.csv
"""
from __future__ import annotations

import bisect
import csv
import datetime as dt
import io
import json
import sys
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import backtest_multi as bm  # noqa: E402

WIN, EG_TD = 11, 6                      # 남은 거래일 11 (11/16~11/30), 막바지 = 마지막 6거래일 (11/23~11/30)
FXC, FEE, MM, FD = 0.0105, 0.0007, 0.004, 0.0003
WS = (0.0, 0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 1.0)
LS = (1, 2, 3, 5)
DIRS = ("ls", "long", "short")


def download():
    import yfinance as yf
    uni = json.loads((ROOT / "state" / "universe_kospi.json").read_text(encoding="utf-8"))
    ex = set(json.loads((ROOT / "config" / "strategy.json").read_text(encoding="utf-8")).get("universe_exclude", []))
    codes = sorted(c for c in uni if c not in ex)
    tick = ["^KS11", "KRW=X", "BTC-USD"] + [c + ".KS" for c in codes]
    df = yf.download(tick, start="2000-01-01", auto_adjust=False, actions=False, group_by="ticker", threads=True, progress=False)
    D = {}
    for t in tick:
        try:
            s = df[t]["Close"].dropna()
        except KeyError:
            continue
        D[t] = {d.strftime("%Y-%m-%d"): float(v) for d, v in s.items() if v > 0}
    HL = {k: {d.strftime("%Y-%m-%d"): float(v) for d, v in df["BTC-USD"][col].dropna().items()} for k, col in (("h", "High"), ("l", "Low"))}
    return D, HL


def funding() -> dict:
    """바이낸스 BTCUSDT 펀딩비 (KST 날짜별 합). API 가 막히면 공개 월별 파일, 그것도 안 되면 빈 값(=하루 0.03%)."""
    day = {}
    try:
        st = 1567296000000
        for _ in range(30):
            a = json.loads(urllib.request.urlopen(f"https://fapi.binance.com/fapi/v1/fundingRate?symbol=BTCUSDT&startTime={st}&limit=1000", timeout=20).read())
            if not a:
                break
            for x in a:
                d = (dt.datetime.utcfromtimestamp(x["fundingTime"] / 1000) + dt.timedelta(hours=9)).strftime("%Y-%m-%d")
                day[d] = day.get(d, 0.0) + float(x["fundingRate"])
            st = a[-1]["fundingTime"] + 1
            if len(a) < 1000:
                break
        if day:
            return {"src": "fapi", "d": day}
    except Exception as e:  # noqa: BLE001
        print("fapi 실패:", e)
    y, m = 2019, 9
    today = dt.date.today()
    while (y, m) <= (today.year, today.month):
        url = f"https://data.binance.vision/data/futures/um/monthly/fundingRate/BTCUSDT/BTCUSDT-fundingRate-{y}-{m:02d}.zip"
        try:
            z = zipfile.ZipFile(io.BytesIO(urllib.request.urlopen(url, timeout=20).read()))
            for row in csv.reader(io.TextIOWrapper(z.open(z.namelist()[0]), encoding="utf-8")):
                if not row or not row[0].isdigit():
                    continue
                d = (dt.datetime.utcfromtimestamp(int(row[0]) / 1000) + dt.timedelta(hours=9)).strftime("%Y-%m-%d")
                day[d] = day.get(d, 0.0) + float(row[2])
        except Exception:  # noqa: BLE001
            pass
        m += 1
        if m == 13:
            y, m = y + 1, 1
    return {"src": "binance.vision" if day else "기본값", "d": day}


def fut(P, H, Lo, F, ma50, s, days, L, mode):
    """선물 몫(증거금) 수익률, 청산 여부. s 종가 진입, days 일 뒤 종가 청산."""
    V, side = 1 - FXC, 0
    for t in range(s, s + days + 1):
        if t > s and side:
            adv = (1 - Lo[t] / P[t - 1]) if side > 0 else (H[t] / P[t - 1] - 1)
            if adv >= 1 / L - MM:
                return -1.0, True
            V *= 1 + side * L * (P[t] / P[t - 1] - 1) - side * L * F(t)
            if V <= 0:
                return -1.0, True
        if t == s + days:
            break
        m = ma50[t]
        want = 1 if mode == "long" else (-1 if mode == "short" else (0 if m != m else (1 if P[t] > m else -1)))
        if want != side:
            V *= 1 - FEE * L * abs(want - side)
            side = want
    V *= 1 - FEE * L * abs(side)
    return V - 1, False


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
    EV = [d for d in kcal if d >= "2014-11-20" and d in kad and d in rev]
    ad = [kad[d] for d in EV]
    rv = [rev[d] for d in EV]
    bt = [btc_eq(d) * fx(d) for d in EV]
    sl = cfg["sleeves"]
    W0 = (float(sl["kospi"]), float(sl["rev"]["weight"]), float(sl["btc"]["weight"]))

    def base_path(s):
        """기존 전략(3몫) 가치, 시작 = 1. 시작할 때 비트코인 몫 환전 1.05%."""
        a0, r0, b0 = ad[s - 1], rv[s - 1], bt[s - 1]
        return [W0[0] * ad[s - 1 + j] / a0 + W0[1] * rv[s - 1 + j] / r0 + W0[2] * (1 - FXC) * bt[s - 1 + j] / b0 for j in range(WIN + 1)]

    ci = lambda d: bisect.bisect_right(ccal, d) - 1  # noqa: E731

    def cond_flags(d):
        i = ci(d)
        r50 = P[i] / ma50[i] - 1 if ma50[i] == ma50[i] else 0
        r30 = P[i] / P[i - 30] - 1 if i >= 30 else 0
        deep = r50 <= -0.15 and r30 <= -0.15
        kbear = kreg.get(d) in ("BEAR", "CRASH")
        return {"전체 (2014-11~)": True, "BTC 50일선 아래": r50 < 0, "BTC 깊은 하락 (50일선 −15%·30일 −15%)": deep,
                "깊은 하락 + 코스피 하락·급락장 (지금과 가장 비슷)": deep and kbear, "2025년 이후": d >= "2025-01-01"}

    opts = [("기존 전략", 0.0, 0, "-", "-")]
    for per in ("막바지 7일", "처음부터"):
        for w in WS[1:]:
            for L in LS:
                for dr in DIRS:
                    opts.append((f"+선물 {per} {w*100:.0f}% {L}배 {dr}", w, L, dr, per))
    res = {o[0]: {} for o in opts}
    starts = range(1, len(EV) - WIN)
    flags = {s: cond_flags(EV[s - 1]) for s in starts}
    for s in starts:
        bp_ = base_path(s)
        for name, w, L, dr, per in opts:
            if w == 0:
                path = bp_
                liq = False
            else:
                k = 0 if per == "처음부터" else WIN - EG_TD
                d0, d1 = EV[s - 1 + k], EV[s - 1 + WIN]
                i0 = ci(d0)
                days = (dt.date.fromisoformat(d1) - dt.date.fromisoformat(d0)).days
                if i0 < 60 or i0 + days >= len(ccal):
                    continue
                r, liq = fut(P, H, Lo, F, ma50, i0, days, L, dr)
                vk = bp_[k]
                path = bp_[:k] + [vk * ((1 - w) * bp_[j] / bp_[k] + w) for j in range(k, WIN)] + [vk * ((1 - w) * bp_[WIN] / bp_[k] + w * (1 + r))]
            pk, mdd = path[0], 0.0
            for v in path:
                pk = max(pk, v)
                mdd = max(mdd, 1 - v / pk)
            for c, ok in flags[s].items():
                if ok:
                    res[name].setdefault(c, []).append((path[-1] - 1, mdd, liq, s))
    conds = list(next(iter(flags.values())).keys())

    def summ(x):
        if len(x) < 5:
            return None
        r = sorted(v[0] for v in x)
        n = len(r)
        mu = sum(r) / n
        sd = (sum((v - mu) ** 2 for v in r) / (n - 1)) ** 0.5
        ep, prev = 0, -99                                   # 겹치지 않게 고를 수 있는 구간 수 (실제 독립 표본에 가까움)
        for v in sorted(v[3] for v in x):
            if v - prev >= WIN:
                ep += 1
                prev = v
        return {"n": n, "ep": ep, "mean": mu, "med": r[n // 2], "sd": sd, "sh": mu / sd if sd else 0,
                "up10": sum(v > 0.10 for v in r) / n, "dn10": sum(v < -0.10 for v in r) / n,
                "p5": r[int(n * 0.05)], "worst": r[0], "mdd": sum(v[1] for v in x) / n, "liq": sum(v[2] for v in x) / n}

    S = {o[0]: {c: summ(res[o[0]].get(c, [])) for c in conds} for o in opts}
    with (ROOT / "report" / "backtest_endgame_grid.csv").open("w", encoding="utf-8", newline="") as f:
        wr = csv.writer(f)
        wr.writerow(["선택지", "조건", "구간", "따로 떨어진 시기", "평균", "중앙값", "평균/표준편차", "+10%확률", "-10%확률", "하위5%", "최악", "평균MDD", "강제청산"])
        for o in opts:
            for c in conds:
                x = S[o[0]][c]
                if x:
                    wr.writerow([o[0], c, x["n"], x["ep"], f"{x['mean']:.4f}", f"{x['med']:.4f}", f"{x['sh']:.3f}", f"{x['up10']:.3f}",
                                 f"{x['dn10']:.3f}", f"{x['p5']:.4f}", f"{x['worst']:.4f}", f"{x['mdd']:.4f}", f"{x['liq']:.3f}"])

    def p(v):
        return f"{v*100:+.2f}%"

    def row(name, x):
        return (f"| {name} | {x['n']} ({x['ep']}) | {p(x['mean'])} | {p(x['med'])} | {x['sh']:.2f} | {x['up10']*100:.0f}% | {x['dn10']*100:.0f}% | "
                f"{p(x['worst'])} | {x['mdd']*100:.1f}% | {x['liq']*100:.1f}% |")
    head = ["| 선택지 | 구간 (시기) | 평균 | 중앙값 | 평균/변동 | +10% 확률 | −10% 확률 | 최악 | 평균 MDD | 강제청산 |", "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
    i_now = len(ccal) - 1
    now = {"date": ccal[i_now], "btc": P[i_now], "ma50": ma50[i_now], "r30": P[i_now] / P[i_now - 30] - 1, "kreg": kreg.get(kcal[-1]), "kdate": kcal[-1]}
    L_ = ["# 남은 11거래일 선택지 전수 비교 — 기존 전략 vs 비트코인 선물 (비중·배수·방향·기간)", "",
          f"실행 {dt.date.today()} · 지금: BTC {now['btc']:,.0f} (50일선 {now['ma50']:,.0f}, {(now['btc']/now['ma50']-1)*100:+.1f}%, 30일 {now['r30']*100:+.1f}%) · 코스피 국면 {now['kreg']} ({now['kdate']})",
          f"펀딩비 출처: {FU['src']} · 구간 = 11거래일(지금 남은 기간), 이틀마다가 아니라 매 거래일 시작. '시기' = 서로 겹치지 않게 고를 수 있는 구간 수(실제 독립 표본에 가까움).",
          "선물을 넣으면 나머지 몫은 ×(1−비중). 숫자는 총자산 기준. 평균/변동 = 평균 ÷ 표준편차(구간 샤프).", ""]
    for c in conds:
        rows = [(o[0], S[o[0]][c]) for o in opts if S[o[0]][c]]
        if not rows:
            continue
        base = S["기존 전략"][c]
        L_ += [f"## {c}", ""] + head
        if base:
            L_.append(row("**기존 전략 (선물 없음)**", base))
        top = sorted(rows, key=lambda t: -t[1]["mean"])[:10]
        L_ += [row(n_, x) for n_, x in top if n_ != "기존 전략"]
        L_ += ["", "평균 상위 10개. 평균/변동(샤프) 상위 5개:", ""] + head
        L_ += [row(n_, x) for n_, x in sorted(rows, key=lambda t: -t[1]["sh"])[:5]]
        L_.append("")
        L_ += ["방향별·배수별 (막바지 7일 · 비중 20%):", "", "| 방향 \\ 배수 | " + " | ".join(f"{L}배" for L in LS) + " |", "|---|" + "---:|" * len(LS)]
        for dr in DIRS:
            cells = []
            for L in LS:
                x = S[f"+선물 막바지 7일 20% {L}배 {dr}"][c]
                cells.append("—" if not x else f"{p(x['mean'])} (−10% {x['dn10']*100:.0f}%)")
            L_.append(f"| {dr} | " + " | ".join(cells) + " |")
        L_.append("")
    L_ += ["## 한계", "- 비트코인 데이터가 2014년부터라 비트코인이 들어간 비교는 약 12년. 2019-09 전 펀딩비는 하루 0.03% 가정.",
           "- 구간이 매일 시작해 서로 겹친다 — '시기' 수가 실제 표본 크기에 가깝다. 조건이 좁을수록 시기가 적어 숫자가 거칠다.",
           "- 과거 반등·하락 패턴이 앞으로도 같다는 보장은 없다. 조건을 결과 보고 고르면 과적합된다."]
    (ROOT / "report" / "backtest_endgame_grid.md").write_text("\n".join(L_) + "\n", encoding="utf-8")
    print("\n".join(L_))
    return 0


if __name__ == "__main__":
    sys.exit(main())
