"""
여러 전략을 한 번에 돌리고 과최적화 점검(walk-forward)까지 한 뒤 결과를 JSON 으로 저장합니다.
같은 폴더의 report_template.html 에 결과를 끼워 넣어 report_<종목>.html 도 만듭니다.

  python report.py BTCUSDT
  python report.py NVDA
  python report.py 005930
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import data
import strategies as S
from backtest import backtest, walk_forward

HERE = Path(__file__).parent

LINEUP = [
    ("buy_and_hold", {}, "사서 들고 있기 (기준선)"),
    ("ma_cross", {"fast": 20, "slow": 60}, "이동평균 교차 20/60 (롱만)"),
    ("ma_cross", {"fast": 20, "slow": 60, "allow_short": True}, "이동평균 교차 20/60 (롱+숏)"),
    ("rsi_reversion", {"period": 14, "buy_below": 30, "sell_above": 55}, "RSI 역추세 30/55"),
    ("vol_breakout", {"k": 0.5}, "변동성 돌파 k=0.5"),
    ("vol_breakout", {"k": 0.5, "trend_filter": 20}, "변동성 돌파 k=0.5 + 20일선 필터"),
]

GRIDS = {
    "ma_cross": [{"fast": f, "slow": s} for f in (5, 10, 20, 30, 50) for s in (30, 60, 100, 150, 200) if f < s],
    "vol_breakout": [{"k": k, "trend_filter": t} for k in (0.3, 0.4, 0.5, 0.6, 0.7) for t in (0, 10, 20, 50)],
    "rsi_reversion": [{"period": p, "buy_below": b, "sell_above": s}
                      for p in (7, 14, 21) for b in (20, 25, 30, 35) for s in (50, 55, 65)],
}


def build(symbol: str) -> dict:
    df = data.get(symbol)
    out = {"symbol": symbol, "start": str(df.index[0].date()), "end": str(df.index[-1].date()),
           "bars": len(df), "price": [[str(d.date()), round(c, 6)] for d, c in df.close.items()],
           "strategies": [], "walk_forward": {}}
    for name, kw, label in LINEUP:
        r = backtest(df, S.REGISTRY[name](df, **kw), symbol, name)
        eq = r.equity / r.start_cash
        dd = eq / eq.cummax() - 1
        out["strategies"].append({
            "id": f"{name}:{json.dumps(kw, sort_keys=True)}", "name": name, "label": label,
            "params": kw, "metrics": r.metrics(),
            "equity": [round(v, 5) for v in eq], "drawdown": [round(v, 5) for v in dd],
            "trades": [t.__dict__ for t in r.trades][-200:],
        })
    for name, grid in GRIDS.items():
        out["walk_forward"][name] = walk_forward(df, symbol, name, grid)
    return out


def main():
    symbol = sys.argv[1] if len(sys.argv) > 1 else "BTCUSDT"
    res = build(symbol)
    (HERE / f"results_{symbol}.json").write_text(json.dumps(res, ensure_ascii=False))
    tpl = HERE / "report_template.html"
    if tpl.exists():
        html = tpl.read_text().replace("/*__DATA__*/null", json.dumps(res, ensure_ascii=False))
        (HERE / f"report_{symbol}.html").write_text(html)
        print(f"→ report_{symbol}.html 생성")
    for s in res["strategies"]:
        m = s["metrics"]
        print(f"{s['label']:<28} 수익 {m['total_return_pct']:>8}%  MDD {m['max_drawdown_pct']:>7}%  "
              f"샤프 {m['sharpe']:>5}  거래 {m['trades']}")
    for k, wf in res["walk_forward"].items():
        print(f"[WF] {k:<14} best {wf['best_params']}  IS 샤프 {wf['in_sample']['sharpe']} → "
              f"OOS 샤프 {wf['out_of_sample']['sharpe']} (OOS 수익 {wf['out_of_sample']['total_return_pct']}%)")


if __name__ == "__main__":
    main()
