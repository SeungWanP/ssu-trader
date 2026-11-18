"""
코스피 모멘텀 로테이션 백테스트 — CLAUDE.md 스탠스를 그대로 시험한다.

  python tools/backtest_rotation.py                 # 최근 3년
  python tools/backtest_rotation.py --top 8 --weight 0.7

규칙
  · 매주 첫 거래일: 전 거래일 종가 기준 점수로 상위 N 선정 → 그날 종가에 체결 (미래 정보 없음)
  · 주중: 보유 종목 종가가 20일선 아래면 다음 날 종가에 매도, 빈자리는 현금
  · 기존 보유가 상위 2N·20일선 위면 유지 / 차이가 작은 조정은 생략
  · 손실 단계(각 구간 시작 대비): 5% → 비중 절반, 8% → 전량 현금
  · 비용: 체결마다 0.20% (수수료 0.15 + 슬리피지 0.05)
핵심 출력: 겹치는 한 달(21거래일) 구간들의 수익 분포 — 성적 구간 한 번을 수백 번 반복해 본 셈
"""
from __future__ import annotations

import argparse
import json

import numpy as np
import pandas as pd

from momentum import ROOT, kospi_universe, load_closes, scores

COST = 0.002


def simulate(closes: pd.DataFrame, sc: pd.DataFrame, start: int, end: int, top: int,
             weight: float, defensive: float = 5, halt: float = 8) -> pd.Series:
    dates = closes.index
    cash, pos = 1.0, {}  # pos: 종목 → 보유 수량(자산 1 기준)
    eq = []
    pending_sell: set[str] = set()
    week = None
    for i in range(start, end):
        d, prev = dates[i], dates[i - 1]
        px = closes.loc[d]
        value = cash + sum(q * px[s] for s, q in pos.items() if not np.isnan(px[s]))
        loss = (1 - value) * 100
        w = 0 if loss >= halt else weight / 2 if loss >= defensive else weight

        # 주중 20일선 이탈 매도 (전날 판단 → 오늘 체결)
        for s in list(pending_sell):
            if s in pos and not np.isnan(px[s]):
                cash += pos.pop(s) * px[s] * (1 - COST)
        pending_sell.clear()
        if w == 0 and pos:
            for s in list(pos):
                cash += pos.pop(s) * px[s] * (1 - COST)

        new_week = d.isocalendar()[1] != week
        if new_week and w > 0:
            week = d.isocalendar()[1]
            row = sc.loc[prev].unstack(0)
            row = row[row["score"].notna() & row["ok"].astype(bool)].sort_values("score", ascending=False)
            ranked = list(row.index)
            keep = [s for s in pos if s in ranked[: 2 * top]]
            targets = keep + [s for s in ranked if s not in keep][: max(0, top - len(keep))]
            value = cash + sum(q * px[s] for s, q in pos.items())
            per = value * w / max(len(targets), 1)
            for s in list(pos):
                if s not in targets:
                    cash += pos.pop(s) * px[s] * (1 - COST)
            for s in targets:
                cur = pos.get(s, 0) * px[s]
                delta = per - cur
                if abs(delta) < 0.01 * value or np.isnan(px[s]):
                    continue
                if delta > 0:
                    buy = min(delta, cash / (1 + COST))
                    pos[s] = pos.get(s, 0) + buy / px[s]
                    cash -= buy * (1 + COST)
                else:
                    q = -delta / px[s]
                    pos[s] -= q
                    cash += q * px[s] * (1 - COST)
        elif new_week:
            week = d.isocalendar()[1]

        # 오늘 종가로 20일선 이탈 점검 → 내일 매도
        ma20 = sc.loc[d]["ma20"]
        for s in pos:
            if px[s] < ma20.get(s, np.inf):
                pending_sell.add(s)
        eq.append(cash + sum(q * px[s] for s, q in pos.items() if not np.isnan(px[s])))
    return pd.Series(eq, index=dates[start:end])


def stats(r: pd.Series) -> dict:
    return {"평균%": round(r.mean() * 100, 2), "중앙값%": round(r.median() * 100, 2),
            "플러스 비율%": round((r > 0).mean() * 100, 1), "최악%": round(r.min() * 100, 2),
            "최고%": round(r.max() * 100, 2), "하위5%": round(r.quantile(0.05) * 100, 2)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--top", type=int, default=10)
    ap.add_argument("--weight", type=float, default=0.65)
    ap.add_argument("--window", type=int, default=21, help="성적 구간 길이(거래일). 한 달 ≈ 21")
    ap.add_argument("--step", type=int, default=5, help="구간 시작을 며칠씩 옮길지")
    ap.add_argument("--years", type=int, default=3)
    a = ap.parse_args()

    uni = kospi_universe()
    closes = load_closes(list(uni), years=a.years).ffill()
    sc = scores(closes)
    first = 130  # 126일 수익률 워밍업
    n = len(closes)
    print(f"{len(closes.columns)}종목 · {closes.index[first].date()} ~ {closes.index[-1].date()} · "
          f"{a.window}거래일 구간을 {a.step}일 간격으로 반복")

    strat, bench_ew, bench_cash65 = [], [], []
    for s in range(first, n - a.window, a.step):
        eq = simulate(closes, sc, s, s + a.window, a.top, a.weight)
        strat.append(eq.iloc[-1] - 1)
        seg = closes.iloc[s - 1: s + a.window]
        ew = (seg.iloc[-1] / seg.iloc[0] - 1).mean() - 2 * COST     # 전 종목 동일비중 보유
        bench_ew.append(ew)
        bench_cash65.append(ew * a.weight)                          # 같은 비중만 보유
    res = {
        "전략 (모멘텀 로테이션)": stats(pd.Series(strat)),
        "전 종목 동일비중 보유 (100%)": stats(pd.Series(bench_ew)),
        f"전 종목 동일비중 {int(a.weight*100)}% + 현금": stats(pd.Series(bench_cash65)),
    }
    print(f"\n{a.window}거래일 구간 {len(strat)}개의 수익 분포 (비용 반영)")
    print(pd.DataFrame(res).T.to_string())
    win = np.mean(np.array(strat) > np.array(bench_cash65)) * 100
    print(f"\n같은 비중 단순 보유를 이긴 구간: {win:.0f}%")
    out = ROOT / "state" / "rotation_backtest.json"
    out.write_text(json.dumps({"params": vars(a), "results": res, "beat_same_weight_pct": round(win, 1)},
                              ensure_ascii=False, indent=2))
    print(f"→ {out.relative_to(ROOT)} 저장")


if __name__ == "__main__":
    main()
