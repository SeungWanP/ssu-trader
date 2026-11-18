"""
적응형 전략 백테스트 — config/strategy.json 을 실제 데이터로 검증하고 report/strategy_backtest.md 를 쓴다.
설정을 바꾸기 전후에 반드시 실행한다.

  python tools/backtest_strategy.py
  python tools/backtest_strategy.py --config config/strategy.json --no-update

브라우저에서 같은 엔진으로 낸 기준값(2026-10-27, 데이터 2000-01-04~2026-10-27):
  최종(균형형 시작 + 자동 단계 조정): 연평균 11.9%, 최대 낙폭 30.3%,
  한 달 구간 평균 +1.0%, 최악 −13.1%, 2026년 6/22 이후 구간 평균 −0.6%, 최악 −3.2%
"""
from __future__ import annotations

import argparse
import datetime as dt
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import market_data as md  # noqa: E402
from strategy_engine import Engine, load_config, window_stats  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", type=Path, default=ROOT / "config" / "strategy.json")
    ap.add_argument("--no-update", action="store_true")
    a = ap.parse_args()
    if not a.no_update:
        md.update()
    cfg = load_config(a.config)
    cal, codes, PX, IDX = md.load()
    print(f"{len(codes)}종목 · {md.day_to_date(cal[0])} ~ {md.day_to_date(cal[-1])} · 엔진 실행 중 (1~2분)…")
    eng = Engine(cal, PX, IDX, cfg)
    R = eng.run()
    s0, T = R["s0"], eng.T
    idx_eq = [IDX[s0 + k] / IDX[s0 - 1] for k in range(R["len"])]
    series = {"코스피": idx_eq, **{n: R["C"][i] for i, n in enumerate(cfg["levels"])},
              f"최종({cfg['levels'][cfg['meta']['base']]} 시작 + 자동 조정)": R["eq"]}
    REG = eng.REG
    d = lambda s: md.day_to_date(cal[s])  # noqa: E731
    groups = {"전체": lambda s: True, "상승장": lambda s: REG[s - 1] == "BULL", "하락장": lambda s: REG[s - 1] == "BEAR",
              "급락장": lambda s: REG[s - 1] == "CRASH", "2026 급락(6/22~)": lambda s: d(s) >= "2026-06-22",
              "2020 전": lambda s: d(s) < "2020-01-01", "2020 후": lambda s: d(s) >= "2020-01-01"}
    yrs = R["len"] / 252

    def mdd(eq):
        pk = m = 0.0
        for v in eq:
            pk = max(pk, v)
            m = max(m, 1 - v / pk)
        return m
    f = lambda x: f"{x*100:+.1f}%"  # noqa: E731
    lines = [f"# 적응형 전략 백테스트", "",
             f"- 실행: {dt.datetime.now():%Y-%m-%d %H:%M} · 데이터 {d(0)} ~ {d(T-1)} · {len(codes)}종목 · 배당 미포함 종가 · 비용 편도 {cfg['cost']*100:.2f}%",
             f"- 판단: 전일 종가 → 당일 종가 체결 · 한 달 = 21거래일 구간을 5일 간격으로 겹쳐서 측정", "",
             "## 장기 성과", "", "| 전략 | 연평균 | 최대 낙폭 |", "|---|---:|---:|"]
    for n, eq in series.items():
        lines.append(f"| {n} | {f(eq[-1] ** (1 / yrs) - 1)} | {mdd(eq)*100:.1f}% |")
    lines += ["", "## 한 달 구간 성과", ""]
    for g, fn in groups.items():
        lines += [f"### {g}", "", "| 전략 | 구간 수 | 평균 | 중앙값 | 수익 낸 비율 | 하위 5% | 최악 | 평균 MDD |", "|---|---:|---:|---:|---:|---:|---:|---:|"]
        for n, eq in series.items():
            st = window_stats(eq, s0, T, fn)
            if st:
                lines.append(f"| {n} | {st['n']} | {f(st['mean'])} | {f(st['median'])} | {st['pos']*100:.0f}% | {f(st['p5'])} | {f(st['worst'])} | {st['avgMDD']*100:.1f}% |")
        lines.append("")
    # 2026 월별
    lines += ["## 2026년 월별", "", "| 월 | 코스피 | 최종 | 단계(월말) |", "|---|---:|---:|---|"]
    months: dict[str, list[int]] = {}
    for k in range(R["len"]):
        ds = d(s0 + k)
        if ds >= "2026-01-01":
            months.setdefault(ds[:7], []).append(k)
    for mo, ks in months.items():
        a0, b0 = ks[0] - 1, ks[-1]
        lines.append(f"| {mo} | {f(idx_eq[b0]/idx_eq[a0]-1)} | {f(R['eq'][b0]/R['eq'][a0]-1)} | {cfg['levels'][R['lv'][b0]]} |")
    lines += ["", "## 주의", "",
              "- **생존 편향**: 지금 서버에서 거래되는 종목(=지금까지 살아남아 대형주가 된 종목)으로 과거를 시험했다. 특히 모멘텀·역추세 수익은 실제보다 부풀려졌을 수 있다.",
              "- 파라미터는 전체 기간을 보고 골랐다. 2020년 전/후로 나눠도 성과가 유지되는지가 과적합 점검이다.",
              "- 자동 단계 조정의 성과는 단계별 가상 곡선을 오가는 방식으로 계산했다(전환 비용은 근사).",
              "- 지금 진행 중인 2026년 급락장에서는 어떤 단계도 손실이었다. 최종 전략은 손실을 줄였을 뿐 이익을 내지 못했다."]
    out = ROOT / "report" / "strategy_backtest.md"
    out.parent.mkdir(exist_ok=True)
    out.write_text("\n".join(lines), encoding="utf-8")
    print("\n".join(lines[:14]))
    print(f"\n→ {out.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
