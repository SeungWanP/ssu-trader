"""사전 등록 16-24: 방향 × 명목 × 배수 × 들어가는 시각 전부 (읽기만). python tools/grid_all.py
같이: 우리·다른 계좌가 비트코인 오를 때/내릴 때 얼마나 움직이나 (주인 요청 ASYM_NICK 로 상대 닉네임 일부)."""
from __future__ import annotations

import datetime as dt
import json
import os
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import yfinance as yf

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ssu_api as api  # noqa: E402

KST = dt.timezone(dt.timedelta(hours=9))
HB, PB = 2.9, 0.73
FEE = 0.0010                     # 수수료 5 + 슬리피지 2 + 금액충격 3 bp
CONV = 0.0105
SIMS = 20000
FLOOR = None
NS = [float(x) for x in os.environ.get("NS", "1,2,3,4,6,8,10,12,16").split(",")]
LS = [float(x) for x in os.environ.get("LS", "2,3,5,10,15,20,25,50").split(",")]
SIDES = [int(x) for x in os.environ.get("SIDES", "-1,1").split(",")]
LIMIT = int(os.environ.get("ORDER_LIMIT", "380"))
# 바이낸스 BTCUSDT 티어 (명목 USDT 상한, 유지증거금률, 최대 배수)
TIERS = [(3e5, .004, 125), (8e5, .005, 100), (3e6, .0065, 75), (1.2e7, .01, 50), (7e7, .02, 25), (1e8, .025, 20),
         (2.3e8, .05, 10), (4.8e8, .10, 5), (6e8, .125, 4), (8e8, .15, 3), (1.2e9, .25, 2), (1e12, .5, 1)]


def tier(n_usdt):
    for cap, mm, mx in TIERS:
        if n_usdt <= cap:
            return mm, mx
    return .5, 1


def live():
    lb = api.get("/api/leaderboard", auth=False)
    rows = lb if isinstance(lb, list) else (lb.get("rows") or lb.get("leaderboard") or [])
    nick = json.loads((Path(__file__).resolve().parents[1] / "risk.json").read_text(encoding="utf-8"))["nickname"]
    us = next(r for r in rows if r.get("nickname") == nick)
    hun = next(r for r in rows if r.get("id") == "s43")
    prof = next(r for r in rows if r.get("id") == "testcrew")
    others = [float(r["returnPct"]) for r in rows if r.get("id") not in (us.get("id"), "s43")]
    f = api.get("/api/futures")
    pos = next((p for p in (f.get("positions") or []) if p.get("symbol") == "BTCUSDT.P"), None)
    krw = None
    try:
        fx = json.loads((Path(__file__).resolve().parents[1] / "state" / "rules.json").read_text(encoding="utf-8")).get("fxNow") or {}
        krw = float(fx.get("krwPerUsdt") or 0) or None
    except (OSError, ValueError):
        pass
    return rows, us, hun, prof, others, pos, krw or 1336.0


def asym(rows, curves, bt, ids):
    print("\n## 오를 때 vs 내릴 때 (11/29 23:40 이후 포지션 그대로인 구간, 1시간 단위, 총자산 변화 %p ÷ 비트코인 %)")
    for pid, label in ids:
        cur = curves.get(pid) if isinstance(curves, dict) else None
        if not cur:
            print(f"- {label}: 곡선 없음")
            continue
        pts = [(p["t"], p["v"]) if isinstance(p, dict) else (p[0], p[1]) for p in cur]
        s = pd.Series([v for _, v in pts], index=pd.to_datetime([t for t, _ in pts], unit="ms", utc=True)).sort_index()
        s = s[~s.index.duplicated()]
        j = pd.concat([s.rename("e"), bt.rename("b")], axis=1).sort_index().ffill().dropna()
        since = pd.Timestamp(os.environ.get("ASYM_SINCE", "2026-11-29T23:40:00+09:00")).tz_convert("UTC")
        j = j[j.index >= since]                        # 포지션이 그대로인 구간만 (11/29 23:35 10배 다시 잡은 뒤)
        h = j.resample("1h").last().dropna()
        r = pd.DataFrame({"e": h.e.diff() / 1e8, "b": h.b.pct_change() * 100}).dropna()
        up, dn = r[r.b > 0], r[r.b < 0]
        bu = np.polyfit(up.b, up.e, 1)[0] if len(up) >= 3 else float("nan")
        bd = np.polyfit(dn.b, dn.e, 1)[0] if len(dn) >= 3 else float("nan")
        ball = np.polyfit(r.b, r.e, 1)[0] if len(r) >= 3 else float("nan")
        eu, ed = r.e[r.e > 0], r.e[r.e < 0]
        print(f"- {label}: 전체 {ball:+.2f} · 비트코인 오른 시간 {bu:+.2f} ({len(up)}h) · 내린 시간 {bd:+.2f} ({len(dn)}h) · "
              f"총자산 오른 시간 평균 {eu.mean() if len(eu) else 0:+.3f}%p ({len(eu)}h) · 내린 시간 평균 {ed.mean() if len(ed) else 0:+.3f}%p ({len(ed)}h) · "
              f"구간 합 {r.e.sum():+.2f}%p · 같은 기간 비트코인 {(h.b.iloc[-1]/h.b.iloc[0]-1)*100:+.2f}%")


def main() -> int:
    rows, us, hun, prof, others, pos, krw = live()
    OUR, HUN0, PROF0 = float(us["returnPct"]), float(hun["returnPct"]), float(prof["returnPct"])
    E = 100 + OUR                                        # 총자산 %p (100억 = 100)
    P0 = float(pos.get("mark") or pos.get("entry")) if pos else 60000.0
    q = float(pos.get("qty") or 0) if pos else 0.0
    side0 = 0 if not q else (-1 if (q < 0 or str(pos.get("side", "")).lower() in ("short", "sell")) else 1)
    q = abs(q)
    n0 = q * P0 * krw / 1e8                              # 지금 명목 %p
    m0 = float(pos.get("isolatedMargin") or 0) * krw / 1e8 if pos else 0.0
    try:                                                   # 선물 지갑에 놀고 있는 USDT 도 환전 없이 증거금으로 쓸 수 있음
        fw = api.get("/api/futures")
        m0 += float(((fw.get("wallets") or fw.get("wallet") or {}).get("USDT")) or 0) * krw / 1e8
    except Exception:  # noqa: BLE001
        pass
    now = dt.datetime.now(KST)
    print(f"# 사전 등록 16-24 — {now:%m/%d %H:%M} · 우리 {OUR:+.2f}% · HUN {HUN0:+.2f}% · 교수님 {PROF0:+.2f}% · 비트코인 {P0:,.0f}")
    print(f"- 지금: {'숏' if side0 < 0 else '롱' if side0 > 0 else '없음'} {q:.3f} BTC · 명목 {n0:.0f}%p (총자산의 {n0/E:.1f}배) · 증거금 {m0:.1f}%p · USDT {krw:,.0f}원\n")

    m1 = yf.download("BTC-USD", period="1d", interval="1m", auto_adjust=False, progress=False)["Close"].squeeze().dropna()
    if len(m1) > 240:
        pm = float(m1.iloc[-1])
        chg = {k: (pm / float(m1.iloc[-1 - k]) - 1) * 100 for k in (15, 60, 240)}
        last = m1.tail(240)
        print(f"- 1분 봉 (지금 {m1.index[-1].tz_convert('Asia/Seoul'):%H:%M}): {pm:,.0f} · 15분 {chg[15]:+.2f}% · 1시간 {chg[60]:+.2f}% · 4시간 {chg[240]:+.2f}% · "
              f"4시간 고 {float(last.max()):,.0f} / 저 {float(last.min()):,.0f} · 20분 평균 {float(m1.tail(20).mean()):,.0f} · 60분 평균 {float(m1.tail(60).mean()):,.0f}\n")
    b1 = yf.download("BTC-USD", period="730d", interval="1h", auto_adjust=False, progress=False)
    b5 = yf.download("BTC-USD", period="60d", interval="5m", auto_adjust=False, progress=False)
    n5 = yf.download("^NDX", period="60d", interval="5m", auto_adjust=False, progress=False)
    c1, h1, l1 = (b1[k].squeeze().dropna() for k in ("Close", "High", "Low"))
    c5, h5, l5 = (b5[k].squeeze() for k in ("Close", "High", "Low"))
    nc = n5["Close"].squeeze().dropna()
    ny = nc.index.tz_convert("America/New_York")
    op = []                                               # 개장 30분: (비트코인 수익, 최고, 최저, 나스닥)
    for day in sorted(set(ny.date)):
        ix = nc.index[ny.date == day]
        if len(ix) < 7:
            continue
        o = float(n5["Open"].squeeze().reindex([ix[0]]).iloc[0])
        nd = float(nc.reindex([ix[5]]).iloc[0]) / o - 1
        w = c5[(c5.index >= ix[0]) & (c5.index <= ix[5] + pd.Timedelta(minutes=5))].dropna()
        pre = c5[c5.index < ix[0]].dropna()
        if len(w) < 5 or not len(pre):
            continue
        b0 = float(pre.iloc[-1])
        op.append((float(w.iloc[-1]) / b0 - 1, float(h5.reindex(w.index).max()) / b0 - 1, float(l5.reindex(w.index).min()) / b0 - 1, nd))
    op = np.array(op)
    rng = np.random.default_rng(16_24)
    t_open = now.replace(hour=23, minute=30, second=0, microsecond=0)
    cases = {"지금": max(0, round((t_open - now).total_seconds() / 3600)), "22:30": 1, "23:30": 0}
    print(f"- 표본: 개장 30분 {len(op)}일 · 1시간 봉 {len(c1)}개 · 시뮬레이션 {SIMS:,}번\n")

    global FLOOR
    if os.environ.get("FLOOR_RANK"):
        srt = sorted(rows, key=lambda r: -float(r.get("equityKrw") or 0))
        r22 = srt[int(os.environ["FLOOR_RANK"]) - 1]
        FLOOR = float(r22["returnPct"]) + float(os.environ.get("FLOOR_GAP", "0.6"))
        print(f"- 손절선: {os.environ['FLOOR_RANK']}등 {r22.get('nickname')} {float(r22['returnPct']):+.2f}% + {os.environ.get('FLOOR_GAP', '0.6')}%p = **{FLOOR:+.2f}%**\n")
    self_hit: list = []
    lock_hit: list = []
    cv = c1.values
    hv, lv = h1.reindex(c1.index).values, l1.reindex(c1.index).values
    others = np.array(others)
    results = []
    for label, H in cases.items():
        if H > 0:
            st = rng.integers(0, len(cv) - H - 1, SIMS)
            ch = int(os.environ.get("COND_H", "0"))
            if ch:
                cur6 = cv[-1] / cv[-1 - ch] - 1
                idx = np.arange(ch, len(cv) - H - 1)
                past = cv[idx] / cv[idx - ch] - 1
                cand = idx[np.abs(past - cur6) < 0.005]
                print(f"- 분봉 조건({label}): 최근 {ch}시간 비트코인 {cur6*100:+.2f}% — 비슷했던 과거 시점 {len(cand)}개"
                      + (" → 그 시점들에서만 뽑음" if len(cand) >= 300 else " → 300개 미만이라 전체에서 뽑음"))
                if len(cand) >= 300:
                    st = rng.choice(cand, SIMS)
            pr = cv[st + H] / cv[st] - 1
            pmax = np.array([hv[s + 1:s + H + 1].max() for s in st]) / cv[st] - 1
            pmin = np.array([lv[s + 1:s + H + 1].min() for s in st]) / cv[st] - 1
        else:
            pr = pmax = pmin = np.zeros(SIMS)
        k = rng.integers(0, len(op), SIMS)
        orr, omx, omn, nd = op[k, 0], op[k, 1], op[k, 2], op[k, 3]
        tot = (1 + pr) * (1 + orr) - 1
        mx = np.maximum(pmax, (1 + pr) * (1 + omx) - 1)
        mn = np.minimum(pmin, (1 + pr) * (1 + omn) - 1)
        pmin_g, pmax_g = pmin, pmax
        hun_f = HUN0 + HB * 100 * tot
        prof_f = PROF0 + PB * 100 * nd

        def score(side, N, L, keep=False):
            nn = n0 if keep else N * E
            if keep:
                side, L = side0, float(pos.get("leverage") or 10) if pos else 1
            if side == 0 or nn == 0:
                cost = n0 * FEE
                our = np.full(SIMS, OUR - cost)
                return our, 0.0, 0, cost
            usd = nn * 1e8 / krw
            mm, mxl = tier(usd)
            M = nn / L
            if not keep and (L > mxl or M > 0.98 * E):
                return None
            if keep:
                cost, orders = 0.0, 0
                M = m0 or M
            else:
                same = (side == side0)
                trade = abs(nn - n0) if same else nn + n0
                cost = trade * FEE + max(0.0, M - m0) * CONV
                orders = int(np.ceil(trade))
            dist = M / nn - mm                               # 이만큼 역행하면 강제청산
            adverse = mx if side < 0 else -mn
            liq = adverse >= dist
            pnl = side * nn * 100 * tot / 100
            pnl = np.where(liq, -M, pnl)
            our = OUR - cost + pnl
            lock_max = os.environ.get("LOCK_MAXORD")
            if lock_max is not None and orders + int(np.ceil(nn)) <= int(lock_max):
                gain = side * nn                                   # 비트코인 1(=100%) 당 %p
                buf = float(os.environ.get("LOCK_BUF", "0.6"))
                tgt_lvl = PROF0
                if os.environ.get("LOCK_RANK"):                   # 16-32: k등 자리(우리 빼고 줄 세운 k번째) + buf 에 닿으면 정리
                    tgt_lvl = sorted(others, reverse=True)[int(os.environ["LOCK_RANK"]) - 1]
                a = (tgt_lvl + buf - (OUR - cost)) / nn
                fav = -mn if side < 0 else mx
                pre_fav = (-pmin_g if side < 0 else pmax_g)
                hitl = (pre_fav >= a) & ~liq                         # 개장 전(교수님 멈춤) 경로에서 닿으면 굳힘
                our = np.where(hitl, tgt_lvl + buf - nn * FEE - nn * float(os.environ.get("LOCK_DRIFT", "0")), our)
                orders = orders + int(np.ceil(nn))
                lock_hit.append(hitl.mean())
                _ = (gain, fav)
            if FLOOR is not None:
                stop_at = (OUR - cost - FLOOR) / nn            # 이만큼 역행하면 손절선
                hit = (adverse >= stop_at) & ~(liq & (dist < stop_at))
                our = np.where(hit, FLOOR - nn * 0.002 - nn * FEE, our)
                liq = liq & ~hit
                orders = orders + int(np.ceil(nn))
                self_hit.append(hit.mean())
            return our, liq.mean(), orders, cost

        def rank_stats(our):
            # 20등 안 = 우리 위가 19명 이하 (HUN 은 움직이고, 교수님도 움직이고, 나머지는 그대로)
            above = (others[None, :] > our[:, None]).sum(1)
            # 교수님은 others 안에 있으니 움직인 값으로 바꿔 셈
            above = above - (PROF0 > our) + (prof_f > our) + (hun_f > our)
            k = int(os.environ.get("TOPK", "0"))
            if k:                                              # 16-32: (k등 안 확률, 20등 안 확률)
                return (above <= k - 1).mean(), (above <= 19).mean()
            return (above <= 19).mean(), (our > prof_f).mean()

        combos = [("유지", 0, 0, True)] + [("현금", 0, 0, False)]
        for side in SIDES:
            for N in NS:
                for L in LS:
                    combos.append(("숏" if side < 0 else "롱", N, L, False))
        for name, N, L, keep in combos:
            side = {"숏": -1, "롱": 1, "현금": 0, "유지": side0}[name]
            r = score(side, N, L, keep)
            if r is None:
                continue
            our, pliq, orders, cost = r
            top, beat = rank_stats(our)
            r22 = sorted(others, reverse=True)[20] if len(others) > 20 else -999
            results.append(dict(when=label, name=name, N=N, L=L, top=top, beat=beat, med=np.median(our), worst=np.percentile(our, 1), mean=our.mean(), b22=(our < r22).mean(),
                                liq=pliq, orders=orders, cost=cost, stop=self_hit[-1] if self_hit else (lock_hit[-1] if lock_hit else 0.0)))
            self_hit.clear()
            lock_hit.clear()
    df = pd.DataFrame(results)
    df.to_csv("/tmp/grid_all.csv", index=False)
    for label in cases:
        d = df[df.when == label]
        print(f"\n## {label} 들어가기 (마감까지 {'%d시간 반' % cases[label] if cases[label] else '30분'})")
        base = d[d.name.isin(["유지", "현금"])]
        print("| 안 | 명목(총자산 배) | 배수 | 교수님 이기기 | 20등 안 | 22등 아래 | 평균 | 중앙값 | 1% 최악 | 강제청산 | 손절 | 주문 수 |")
        print("|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|")
        show = pd.concat([base, d[~d.name.isin(["유지", "현금"])].sort_values(["beat", "top"], ascending=False).groupby("name").head(int(os.environ.get("TOPN", "6")))])
        for _, x in show.iterrows():
            flag = " (한도 넘음)" if x.orders > LIMIT else ""
            print(f"| {x['name']} | {x.N if x.N else '-'} | {x.L if x.L else '-'} | {x.beat:.0%} | {x.top:.0%} | {x.b22:.0%} | {x["mean"]:+.1f}% | {x.med:+.1f}% | {x.worst:+.1f}% | {x.liq:.0%} | {x.stop:.0%} | {x.orders}{flag} |")
        # 방향별 가장 좋은 것 (교수님 기준) + 같은 방향 배수별 최고
        for nm in ("숏", "롱"):
            dd = d[d.name == nm]
            if len(dd):
                piv = dd.pivot_table(index="N", columns="L", values="beat")
                print(f"\n{nm} — 교수님 이길 확률 (행 명목 배 · 열 배수, 빈칸 = 티어·증거금상 불가)\n")
                print("| 명목 \\ 배수 | " + " | ".join(str(c) for c in piv.columns) + " |")
                print("|---:|" + "---:|" * len(piv.columns))
                for n, rr in piv.iterrows():
                    print(f"| {n}배 | " + " | ".join("" if np.isnan(v) else f"{v:.0%}" for v in rr.values) + " |")
    ok = df[df.orders <= LIMIT]
    bmax = ok.beat.max()
    cand = ok[ok.beat >= bmax - 0.01]
    if os.environ.get("JUDGE_MEAN"):
        cand = cand[cand.top >= cand.top.max() - 0.01].sort_values("mean", ascending=False)
    else:
        cand = cand[cand.top >= cand.top.max() - 1e-9].sort_values("worst", ascending=False)
    p = cand.iloc[0]
    print(f"\n- 판정 (사전 등록 16-24): **{p.when} · {p['name']} 명목 {p.N}배 · {p.L}배** — 교수님 {p.beat:.0%} · 20등 {p.top:.0%} · 1% 최악 {p.worst:+.1f}% · 강제청산 {p.liq:.0%}")
    allb = df.beat.max()
    if allb > bmax + 0.01:
        q2 = df[df.beat == allb].iloc[0]
        print(f"- 한도 넘는 것 포함 최고: {q2.when} {q2['name']} {q2.N}배 {q2.L}배 교수님 {q2.beat:.0%} (주문 {q2.orders}건)")
    keep = df[(df.name == "유지") & (df.when == "지금")].iloc[0]
    print(f"- 비교: 지금 그대로 교수님 {keep.beat:.0%} · 20등 {keep.top:.0%} · 1% 최악 {keep.worst:+.1f}%")
    print("- 한계: 비트코인 과거 구간을 무작위로 뽑음(지금 추세·뉴스 반영 안 됨), 교수님·HUN 은 선형 근사, 나머지 순위 고정, 펀딩 무시.")

    # 오를 때 vs 내릴 때
    try:
        raw = api.get("/api/curves?hours=48", auth=False)
        curves = raw.get("curves", raw) if isinstance(raw, dict) else raw
        if isinstance(curves, list):
            curves = {s.get("id"): (s.get("points") or s.get("curve") or s.get("data")) for s in curves}
        bt = yf.download("BTC-USD", period="5d", interval="5m", auto_adjust=False, progress=False)["Close"].squeeze().dropna()
        key = os.environ.get("ASYM_NICK", "지우,프로틴,protein,Protein,jiwoo")
        ids = [(us.get("id"), "우리"), ("s43", "HUN")]
        for r in rows:
            nk = str(r.get("nickname") or "")
            if any(k and k in nk for k in key.split(",")):
                ids.append((r.get("id"), f"{nk}({r.get('id')}, {float(r['returnPct']):+.2f}%)"))
        print("\n- 순위표 닉네임:", " · ".join(f"{i}. {r.get('nickname')} {float(r['returnPct']):+.2f}%"
                                         for i, r in enumerate(sorted(rows, key=lambda r: -float(r.get("equityKrw") or 0)), 1)))
        asym(rows, curves, bt, ids)
    except Exception as e:  # noqa: BLE001
        print(f"- 오를 때/내릴 때 비교 실패: {type(e).__name__} {e}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
