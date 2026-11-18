"""
최종 보고서 생성 — journal 의 기록만으로 만든다.

  python tools/make_report.py            # report/ 폴더에 생성
  python tools/make_report.py --title "SSU 바이브코딩 모의투자 최종 보고서"

입력
  journal/trades.jsonl        매수·매도·환전 장부 (훅이 자동 기록)
  journal/equity_history.csv  총자산·순위 스냅샷 (tools/snapshot.py)
  journal/blocked.jsonl       훅이 막은 시도
  report/전략노트.md, report/회고.md   제출용 글 (/final-report 스킬이 Claude 에게 쓰게 함, 없으면 빈칸)
출력
  report/final_report.html    한 파일짜리 보고서 (브라우저에서 열고 인쇄 → PDF 저장 가능)
  report/trades.csv           전체 거래 내역 (엑셀용)
  report/summary.json         핵심 수치
  report/key_trades.json      최대 손실·최대 이익 거래의 앞뒤 기록 (회고 재료)
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import html
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / ".claude" / "hooks"))
from common import BLOCKED_LOG, JOURNAL, ROOT, TRADES_LOG, fetch, load_risk, read_jsonl  # noqa: E402

OUT = ROOT / "report"
SIDE_KO = {"buy": "매수", "sell": "매도", "long": "롱", "short": "숏"}
MARKET_KO = {"kospi": "코스피", "nasdaq": "나스닥", "crypto": "코인", "futures": "선물"}
e = html.escape


# ── 데이터 ─────────────────────────────────────────────────────────
def load_equity() -> list[dict]:
    p = JOURNAL / "equity_history.csv"
    if not p.exists():
        return []
    rows = list(csv.DictReader(p.open(encoding="utf-8")))
    for r in rows:
        r["t"] = dt.datetime.fromisoformat(r["ts"])
        for k, v in list(r.items()):
            if k not in ("ts", "t"):
                try:
                    r[k] = float(v)
                except (TypeError, ValueError):
                    pass
    return rows


CLOSED: list[dict] = []   # fifo_pnl 이 채운다: 매도 한 건 = 청산 거래 한 건


def fifo_pnl(trades: list[dict], last_px_krw: dict[str, float]) -> list[dict]:
    """종목별 실현·평가 손익 (원화, 수수료 차감). 매수 원가는 체결 당시 환율로 고정."""
    book: dict[str, list] = defaultdict(list)   # 종목 → [[수량, 주당원가(원)], ...]
    agg: dict[str, dict] = {}
    for t in trades:
        if t.get("kind") != "spot" or t.get("status") != "체결" or not t.get("amount_krw"):
            continue
        s = t["symbol"]
        a = agg.setdefault(s, {"symbol": s, "name": t.get("name", s), "market": t.get("market", ""),
                               "buys": 0, "sells": 0, "bought_krw": 0.0, "realized_krw": 0.0,
                               "fees_krw": 0.0, "first": t["ts"], "last": t["ts"], "wins": 0, "closes": 0})
        a["last"] = t["ts"]
        fee = float(t.get("fee_krw_est") or 0)
        a["fees_krw"] += fee
        unit = t["amount_krw"] / t["qty"]
        if t["side"] == "buy":
            a["buys"] += 1
            a["bought_krw"] += t["amount_krw"]
            book[s].append([t["qty"], unit + fee / t["qty"], t])
        else:
            a["sells"] += 1
            q, pnl, cost_basis, entries = t["qty"], -fee, 0.0, []
            while q > 1e-12 and book[s]:
                lot = book[s][0]
                take = min(q, lot[0])
                pnl += take * (unit - lot[1])
                cost_basis += take * lot[1]
                entries.append({"ts": lot[2]["ts"], "qty": take, "price": lot[2].get("price"),
                                "note": lot[2].get("note", ""), "equity_before_krw": lot[2].get("equity_before_krw")})
                lot[0] -= take
                q -= take
                if lot[0] <= 1e-12:
                    book[s].pop(0)
            if entries:
                d0 = dt.datetime.fromisoformat(entries[0]["ts"])
                CLOSED.append({"symbol": s, "name": t.get("name", s), "market": t.get("market", ""),
                               "qty": t["qty"], "entries": entries, "exit_ts": t["ts"], "exit_price": t.get("price"),
                               "exit_note": t.get("note", ""), "exit_equity_before_krw": t.get("equity_before_krw"),
                               "ccy": t.get("ccy", ""), "pnl_krw": round(pnl), "cost_basis_krw": round(cost_basis),
                               "pnl_pct": round(pnl / cost_basis * 100, 2) if cost_basis else None,
                               "hold_days": round((dt.datetime.fromisoformat(t["ts"]) - d0).total_seconds() / 86400, 1)})
            a["realized_krw"] += pnl
            a["closes"] += 1
            a["wins"] += pnl > 0
    for s, a in agg.items():
        held = sum(l[0] for l in book[s])
        cost = sum(l[0] * l[1] for l in book[s])
        a["held_qty"] = held
        px = last_px_krw.get(s)
        a["unrealized_krw"] = (held * px - cost) if (held and px) else 0.0
        a["total_krw"] = a["realized_krw"] + a["unrealized_krw"]
    return sorted(agg.values(), key=lambda a: a["total_krw"], reverse=True)


def dossier(c: dict, eq: list[dict], blocked: list[dict]) -> dict:
    """회고용 자료 묶음: 청산 거래 하나의 앞뒤 기록을 모은다."""
    if not c:
        return {}
    t0 = c["entries"][0]["ts"][:10]
    t1 = c["exit_ts"][:10]
    window = [r for r in eq if t0 <= r["ts"][:10] <= t1]
    days = sorted({t0, t1} | {r["ts"][:10] for r in window})
    return {**c,
            "equity_during": [{"ts": r["ts"], "equity_krw": r["equity_krw"], "rank": r["rank"],
                               "return_pct": r["return_pct"]} for r in window][:: max(1, len(window) // 12)],
            "blocked_during": [b for b in blocked if t0 <= b["ts"][:10] <= t1],
            "journal_files": [f"journal/{d}.md" for d in days if (JOURNAL / f"{d}.md").exists()],
            "trade_tables": [f"journal/trades/{d}.md" for d in days if (JOURNAL / "trades" / f"{d}.md").exists()]}


def last_prices_krw(trades: list[dict]) -> dict[str, float]:
    """현재 시세(서버) → 원화. 실패하면 마지막 거래가로 대신한다."""
    out = {}
    for t in trades:
        if t.get("kind") == "spot" and t.get("amount_krw") and t.get("qty"):
            out[t["symbol"]] = t["amount_krw"] / t["qty"]
    try:
        rules = fetch("/api/rules")
        fx = {"KRW": 1.0, "USD": rules["fxNow"]["usdkrw"]["rate"], "USDT": rules["fxNow"]["krwPerUsdt"]}
        ccy = {"kospi": "KRW", "nasdaq": "USD", "crypto": "USDT"}
        for q in fetch("/api/quotes"):
            if q["symbol"] in out:
                out[q["symbol"]] = float(q["price"]) * fx[ccy[q["market"]]]
    except Exception:  # noqa: BLE001
        pass
    return out


def weekly(eq: list[dict], trades: list[dict]) -> list[dict]:
    if not eq:
        return []
    weeks: dict[str, dict] = {}
    for r in eq:
        y, w, _ = r["t"].isocalendar()
        k = f"{y}-W{w:02d}"
        d = weeks.setdefault(k, {"week": k, "from": r["t"], "start": r["equity_krw"], "rank_start": r["rank"]})
        d["to"], d["end"], d["rank_end"] = r["t"], r["equity_krw"], r["rank"]
    keys = sorted(weeks)
    prev_end = None
    for k in keys:
        d = weeks[k]
        base = prev_end if prev_end is not None else d["start"]
        d["ret_pct"] = (d["end"] / base - 1) * 100
        prev_end = d["end"]
        d["trades"] = sum(1 for t in trades if t.get("status") == "체결" and t.get("kind") == "spot"
                          and d["from"].date().isoformat() <= t["ts"][:10] <= d["to"].date().isoformat())
        d["cost_krw"] = sum(float(t.get("fee_krw_est") or 0) for t in trades if t.get("status") == "체결"
                            and d["from"].date().isoformat() <= t["ts"][:10] <= d["to"].date().isoformat())
    return [weeks[k] for k in keys]


def stages(eq: list[dict], risk: dict) -> list[tuple[str, str]]:
    out, cur = [], None
    for r in eq:
        loss = (1 - r["equity_krw"] / risk["start_equity_krw"]) * 100
        s = "정지" if loss >= risk["halt_loss_pct"] else "방어" if loss >= risk["defensive_loss_pct"] else "정상"
        if s != cur:
            out.append((r["ts"][:16].replace("T", " "), s))
            cur = s
    return out


# ── 차트 (정적 SVG — 인쇄·PDF 에도 그대로 나온다) ─────────────────
def line_chart(series: list[tuple[str, list[tuple[dt.datetime, float]], str, float]], unit: str,
               height: int = 240, invert: bool = False, zero: float | None = None) -> str:
    W, H, PL, PR, PT, PB = 760, height, 56, 96, 12, 26
    pts = [p for _, s, _, _ in series for p in s]
    if len(pts) < 2:
        return '<p class="muted">스냅샷이 2개 이상 쌓이면 그래프가 그려집니다.</p>'
    t0, t1 = min(p[0] for p in pts), max(p[0] for p in pts)
    lo, hi = min(p[1] for p in pts), max(p[1] for p in pts)
    if zero is not None:
        lo, hi = min(lo, zero), max(hi, zero)
    pad = (hi - lo) * 0.08 or 1
    lo, hi = lo - pad, hi + pad
    span = (t1 - t0).total_seconds() or 1
    x = lambda t: PL + (t - t0).total_seconds() / span * (W - PL - PR)  # noqa: E731
    y = (lambda v: PT + (v - lo) / (hi - lo) * (H - PT - PB)) if invert else \
        (lambda v: PT + (hi - v) / (hi - lo) * (H - PT - PB))
    step = nice_step((hi - lo) / 4)
    g = []
    v = (lo // step + 1) * step
    while v < hi:
        g.append(f'<line x1="{PL}" x2="{W-PR}" y1="{y(v):.1f}" y2="{y(v):.1f}" class="grid"/>'
                 f'<text x="{PL-8}" y="{y(v)+4:.1f}" text-anchor="end">{fmt_axis(v, unit)}</text>')
        v += step
    if zero is not None:
        g.append(f'<line x1="{PL}" x2="{W-PR}" y1="{y(zero):.1f}" y2="{y(zero):.1f}" class="zero"/>')
    days = (t1.date() - t0.date()).days
    every = 7 if days > 20 else 2 if days > 6 else 1
    d = t0.date()
    while d <= t1.date():
        t = dt.datetime.combine(d, dt.time(), t0.tzinfo)
        if t >= t0 and (d - t0.date()).days % every == 0:
            g.append(f'<text x="{x(t):.1f}" y="{H-6}" text-anchor="middle">{d.month}/{d.day}</text>')
        d += dt.timedelta(days=1)
    labels = []
    for name, s, color, width in series:
        if len(s) < 2:
            continue
        path = "M" + "L".join(f"{x(t):.1f},{y(v):.1f}" for t, v in s)
        g.append(f'<path d="{path}" fill="none" stroke="{color}" stroke-width="{width}" stroke-linejoin="round"/>')
        tl, vl = s[-1]
        g.append(f'<circle cx="{x(tl):.1f}" cy="{y(vl):.1f}" r="3.5" fill="{color}" stroke="var(--surface)" stroke-width="2"/>')
        labels.append([y(vl), name, fmt_axis(vl, unit), color])
    labels.sort()
    for i in range(1, len(labels)):  # 끝 라벨 겹침 방지
        labels[i][0] = max(labels[i][0], labels[i - 1][0] + 14)
    for ly, name, val, color in labels:
        g.append(f'<text x="{W-PR+8}" y="{ly+4:.1f}" class="lab"><tspan fill="{color}">●</tspan> {e(name)} {val}</text>')
    return f'<svg viewBox="0 0 {W} {H}" role="img">{"".join(g)}</svg>'


def nice_step(raw: float) -> float:
    import math
    mag = 10 ** math.floor(math.log10(raw)) if raw > 0 else 1
    return next(m * mag for m in (1, 2, 2.5, 5, 10) if m * mag >= raw)


def fmt_axis(v: float, unit: str) -> str:
    if unit == "%":
        return f"{v:+.1f}%"
    if unit == "위":
        return f"{v:.0f}위"
    return f"{v/1e8:.3f}억" if abs(v) >= 1e7 else f"{v:,.0f}"


# ── 서식 ───────────────────────────────────────────────────────────
def won(v) -> str:
    return "–" if v is None else f"{v:,.0f}원"


def signed(v, unit="원") -> str:
    if v is None:
        return "–"
    cls = "pos" if v > 0 else "neg" if v < 0 else ""
    txt = f"{v:+,.0f}{unit}" if unit == "원" else f"{v:+.2f}{unit}"
    return f'<span class="{cls}">{txt}</span>'


def md_to_html(md: str) -> str:
    """제목·문단·글머리·표·굵게·코드만 지원하는 작은 변환기 (외부 라이브러리 없이)."""
    out, para, lst, rows = [], [], False, []

    def inline(x):
        x = e(x)
        x = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", x)
        return re.sub(r"`(.+?)`", r"<code>\1</code>", x)

    def flush():
        nonlocal para, lst, rows
        if para:
            out.append(f"<p>{inline(' '.join(para))}</p>")
            para = []
        if lst:
            out.append("</ul>")
            lst = False
        if rows:
            cells = [[c.strip() for c in r.strip().strip("|").split("|")] for r in rows]
            body = [r for r in cells[1:] if not all(re.fullmatch(r":?-{2,}:?", c) for c in r)]
            h = "".join(f'<th class="l">{inline(c)}</th>' for c in cells[0])
            bd = "".join("<tr>" + "".join(f'<td class="t">{inline(c)}</td>' for c in r) + "</tr>" for r in body)
            out.append(f'<div class="tbl"><table><thead><tr>{h}</tr></thead><tbody>{bd}</tbody></table></div>')
            rows = []

    for line in md.splitlines():
        x = line.rstrip()
        if x.lstrip().startswith("|"):
            if not rows:
                flush()
            rows.append(x)
            continue
        if rows:
            flush()
        if x.startswith("#"):
            flush()
            lvl = min(len(x) - len(x.lstrip("#")) + 1, 4)
            out.append(f"<h{lvl}>{inline(x.lstrip('#').strip())}</h{lvl}>")
        elif re.match(r"^\s*([-*]|\d+\.) ", x):
            if para:
                out.append(f"<p>{inline(' '.join(para))}</p>")
                para = []
            if not lst:
                out.append("<ul>")
                lst = True
            out.append(f"<li>{inline(re.sub(r'^\s*([-*]|\d+\.) ', '', x))}</li>")
        elif not x.strip():
            flush()
        else:
            if lst:
                out.append("</ul>")
                lst = False
            para.append(x.strip())
    flush()
    return "\n".join(out)


CSS = """
:root{--bg:#f6f7f9;--surface:#fff;--line:#e2e5ea;--grid:#eceef2;--ink:#15181d;--ink2:#4a515e;--ink3:#7a818e;
--s1:#2a78d6;--s2:#eb6834;--s3:#9aa1ad;--pos:#0f7b45;--neg:#c22f2f;--warn-bg:#fdf1d8;--warn:#8a5a00;
--f:"IBM Plex Sans KR",system-ui,-apple-system,"Apple SD Gothic Neo","Malgun Gothic",sans-serif;
--m:"IBM Plex Mono",ui-monospace,Menlo,Consolas,monospace}
@media (prefers-color-scheme:dark){:root:not([data-theme="light"]){--bg:#121417;--surface:#1a1d21;--line:#2b3037;--grid:#23272d;
--ink:#eef0f3;--ink2:#b4bac4;--ink3:#858c98;--s1:#3987e5;--s2:#d95926;--s3:#6f7682;--pos:#5cc98d;--neg:#ef7b7b;--warn-bg:#2f2615;--warn:#e8b65a;color-scheme:dark}}
:root[data-theme="dark"]{--bg:#121417;--surface:#1a1d21;--line:#2b3037;--grid:#23272d;--ink:#eef0f3;--ink2:#b4bac4;--ink3:#858c98;
--s1:#3987e5;--s2:#d95926;--s3:#6f7682;--pos:#5cc98d;--neg:#ef7b7b;--warn-bg:#2f2615;--warn:#e8b65a;color-scheme:dark}
body{background:var(--bg);color:var(--ink);font-family:var(--f);font-size:15px;line-height:1.65;margin:0}
.wrap{max-width:1000px;margin:0 auto;padding-block:36px 72px;padding-left:max(16px,env(safe-area-inset-left,0px));padding-right:max(16px,env(safe-area-inset-right,0px));display:grid;gap:22px}
h1{font-size:1.85rem;line-height:1.25;margin:0;text-wrap:balance}
h2{font-size:1.15rem;margin:0 0 10px;text-wrap:balance}
h3,h4{font-size:1rem;margin:18px 0 6px}
.eyebrow{font-size:.75rem;letter-spacing:.08em;text-transform:uppercase;color:var(--ink3);font-weight:600}
.muted{color:var(--ink3);font-size:.875rem}
section{background:var(--surface);border:1px solid var(--line);border-radius:10px;padding:22px;min-width:0;break-inside:avoid}
.kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:14px 22px}
.kpi .l{font-size:.75rem;color:var(--ink3)}.kpi .v{font-family:var(--m);font-size:1.4rem;font-variant-numeric:tabular-nums}
.kpi .c{font-size:.75rem;color:var(--ink3)}
.pos{color:var(--pos)}.neg{color:var(--neg)}
svg{display:block;width:100%;height:auto}svg text{fill:var(--ink3);font-family:var(--m);font-size:11px}
svg .lab{font-size:11px;fill:var(--ink2)}svg .grid{stroke:var(--grid)}svg .zero{stroke:var(--ink3);stroke-dasharray:3 3}
.tbl{overflow-x:auto}table{border-collapse:collapse;width:100%;font-size:.8125rem}
th,td{padding:7px 9px;border-bottom:1px solid var(--grid);text-align:right;vertical-align:top}
th{color:var(--ink3);font-weight:500;font-size:.75rem;white-space:nowrap}
td{font-family:var(--m);font-variant-numeric:tabular-nums;white-space:nowrap}
td.t,th.t{text-align:left;font-family:var(--f);white-space:normal;min-width:180px}
td.l,th.l{text-align:left}
.pill{display:inline-block;font-size:.72rem;font-weight:600;padding:1px 8px;border-radius:999px;border:1px solid var(--line);font-family:var(--f)}
.callout{background:var(--warn-bg);color:var(--ink);border-radius:8px;padding:10px 14px;font-size:.875rem}
.narr p,.narr li{max-width:72ch}.narr code{font-family:var(--m);font-size:.85em}
.legend{display:flex;gap:16px;flex-wrap:wrap;font-size:.8125rem;color:var(--ink2);margin-bottom:6px}
.sw{display:inline-block;width:14px;height:2px;vertical-align:middle;margin-right:6px}
@media print{body{background:#fff}section{border-color:#ccc}.wrap{padding:0}}
"""


def build(title: str) -> dict:
    risk = load_risk()
    trades = read_jsonl(TRADES_LOG)
    blocked = read_jsonl(BLOCKED_LOG)
    eq = load_equity()
    done = [t for t in trades if t.get("status") == "체결"]
    spot = [t for t in done if t.get("kind") == "spot"]
    conv = [t for t in done if t.get("kind") == "convert"]
    CLOSED.clear()
    pnl = fifo_pnl(trades, last_prices_krw(trades))
    closed = sorted(CLOSED, key=lambda c: c["pnl_krw"])
    worst = closed[0] if closed and closed[0]["pnl_krw"] < 0 else None
    best = closed[-1] if closed and closed[-1]["pnl_krw"] > 0 else None
    weeks = weekly(eq, trades)

    first, last = (eq[0], eq[-1]) if eq else ({}, {})
    gstart = risk.get("grading_start") or ""
    if not gstart:                       # risk.json 에 없으면 CLAUDE.md 의 '성적 구간 … 시작일: YYYY-MM-DD'
        m = re.search(r"성적 구간.*?시작일:\s*\**\s*(\d{4}-\d{2}-\d{2})", (ROOT / "CLAUDE.md").read_text(encoding="utf-8"))
        gstart = m.group(1) if m else ""
    geq = [r for r in eq if gstart and r["ts"][:10] >= gstart]
    grading = None
    if len(geq) >= 2:
        base = geq[0]["equity_krw"]
        peak, mdd = base, 0.0
        for r in geq:
            peak = max(peak, r["equity_krw"])
            mdd = max(mdd, (1 - r["equity_krw"] / peak) * 100)
        grading = {"start": gstart, "start_equity_krw": round(base), "end_equity_krw": round(geq[-1]["equity_krw"]),
                   "return_pct": round((geq[-1]["equity_krw"] / base - 1) * 100, 3), "mdd_pct": round(mdd, 3),
                   "trades": sum(1 for t in spot if t["ts"][:10] >= gstart),
                   "rank_start": geq[0]["rank"], "rank_end": geq[-1]["rank"]}
    start_krw = risk["start_equity_krw"]
    final = last.get("equity_krw")
    closes = sum(a["closes"] for a in pnl)
    wins = sum(a["wins"] for a in pnl)
    fee_sum = sum(float(t.get("fee_krw_est") or 0) for t in spot)
    fx_sum = sum(float(t.get("fee_krw_est") or 0) for t in conv)
    summary = {
        "nickname": risk.get("nickname"), "start_krw": start_krw, "final_krw": final,
        "return_pct": round((final / start_krw - 1) * 100, 3) if final else None,
        "final_rank": last.get("rank"), "participants": last.get("participants"),
        "best_rank": min((r["rank"] for r in eq), default=None),
        "mdd_pct": max((r["mdd_pct"] for r in eq), default=None),
        "period": [first.get("ts", "")[:10], last.get("ts", "")[:10]],
        "trades": len(spot), "buys": sum(t["side"] == "buy" for t in spot),
        "sells": sum(t["side"] == "sell" for t in spot), "conversions": len(conv),
        "rejected": sum(1 for t in trades if t.get("status") == "거부"), "blocked": len(blocked),
        "fees_krw_est": round(fee_sum), "fx_cost_krw_est": round(fx_sum),
        "server_fees_krw": last.get("trade_fee_krw"), "server_fx_cost_krw": last.get("fx_cost_krw"),
        "realized_krw": round(sum(a["realized_krw"] for a in pnl)),
        "unrealized_krw": round(sum(a["unrealized_krw"] for a in pnl)),
        "win_rate_pct": round(wins / closes * 100, 1) if closes else None,
        "turnover_krw": round(sum(t.get("amount_krw") or 0 for t in spot)),
        "grading_period": grading,
        "closed_trades": len(closed),
        "biggest_loss": {k: worst[k] for k in ("symbol", "name", "pnl_krw", "pnl_pct", "exit_ts")} if worst else None,
        "biggest_win": {k: best[k] for k in ("symbol", "name", "pnl_krw", "pnl_pct", "exit_ts")} if best else None,
        "reject_rate_pct": round(sum(1 for t in trades if t.get("status") == "거부") /
                                 max(1, sum(1 for t in trades if t.get("kind") in ("spot", "futures", "convert"))) * 100, 1),
    }

    # ── 차트 ──
    tz = eq[0]["t"].tzinfo if eq else None
    my = [(r["t"], r["return_pct"]) for r in eq]
    chart_ret = line_chart([("1위", [(r["t"], r["leader_return_pct"]) for r in eq], "var(--s2)", 1.5),
                            ("중앙값", [(r["t"], r["median_return_pct"]) for r in eq], "var(--s3)", 1.5),
                            ("나", my, "var(--s1)", 2.4)], "%", zero=0.0)
    chart_rank = line_chart([("순위", [(r["t"], r["rank"]) for r in eq], "var(--s1)", 2)], "위",
                            height=150, invert=True)

    # ── 표 ──
    def trade_row(t):
        if t.get("kind") == "convert":
            return (f'<tr><td class="l">{e(t["ts"][5:16].replace("T"," "))}</td><td class="l">환전</td>'
                    f'<td class="l">{e(t["from"])}→{e(t["to"])}</td><td></td><td>{t["amount"]:,.2f} {e(t["from"])}</td>'
                    f'<td>{won(t.get("amount_krw"))}</td><td>{won(t.get("fee_krw_est"))}</td>'
                    f'<td class="t">{e(t.get("note",""))}</td><td class="l">{e(t["status"])}</td></tr>')
        px = t.get("price")
        pxs = "–" if px is None else (f"{px:,.0f}" if t.get("ccy") == "KRW" else f"{px:,.2f}")
        est = "" if t.get("price_source") == "fill" else " *"
        return (f'<tr><td class="l">{e(t["ts"][5:16].replace("T"," "))}</td>'
                f'<td class="l">{SIDE_KO.get(t.get("side"), "")}</td>'
                f'<td class="l">{e(t.get("name",""))} <span class="muted">{e(t.get("symbol",""))}</span></td>'
                f'<td>{t.get("qty",0):g}</td><td>{pxs} {e(t.get("ccy",""))}{est}</td><td>{won(t.get("amount_krw"))}</td>'
                f'<td>{won(t.get("fee_krw_est"))}</td><td class="t">{e(t.get("note",""))}</td>'
                f'<td class="l">{e(t["status"])}{(" — " + e(t.get("error",""))) if t.get("error") else ""}</td></tr>')

    trades_html = "".join(trade_row(t) for t in trades if t.get("kind") in ("spot", "convert", "futures"))
    pnl_html = "".join(
        f'<tr><td class="l">{e(a["name"])} <span class="muted">{e(a["symbol"])}</span></td>'
        f'<td class="l">{MARKET_KO.get(a["market"], a["market"])}</td><td>{a["buys"]} / {a["sells"]}</td>'
        f'<td>{won(a["bought_krw"])}</td><td>{signed(a["realized_krw"])}</td><td>{signed(a["unrealized_krw"])}</td>'
        f'<td>{signed(a["total_krw"])}</td><td>{a["held_qty"]:g}</td>'
        f'<td class="l">{a["first"][5:10]} ~ {a["last"][5:10]}</td></tr>' for a in pnl)
    week_html = "".join(
        f'<tr><td class="l">{w["from"].month}/{w["from"].day} ~ {w["to"].month}/{w["to"].day}</td>'
        f'<td>{won(w["end"])}</td><td>{signed(w["ret_pct"], "%")}</td>'
        f'<td>{w["rank_start"]:.0f} → {w["rank_end"]:.0f}</td><td>{w["trades"]}</td><td>{won(w["cost_krw"])}</td></tr>'
        for w in weeks)
    blocked_html = "".join(
        f'<tr><td class="l">{e(b["ts"][5:16].replace("T"," "))}</td>'
        f'<td class="l">{e(str(b.get("input",{}).get("symbol") or (str(b.get("input",{}).get("from","")) + "→" + str(b.get("input",{}).get("to","")))))}</td>'
        f'<td class="t">{e(b["reason"])}</td></tr>' for b in blocked)
    stage_html = " → ".join(f'<span class="pill">{e(s)}</span> <span class="muted">{e(t)}</span>'
                            for t, s in stages(eq, risk)) or '<span class="muted">기록 없음</span>'

    def closed_row(c):
        tag = ' <span class="pill">최대 손실</span>' if c is worst else ' <span class="pill">최대 이익</span>' if c is best else ""
        return (f'<tr><td class="l">{e(c["name"])} <span class="muted">{e(c["symbol"])}</span>{tag}</td>'
                f'<td class="l">{e(c["entries"][0]["ts"][5:16].replace("T"," "))}</td>'
                f'<td class="l">{e(c["exit_ts"][5:16].replace("T"," "))}</td><td>{c["hold_days"]:g}일</td>'
                f'<td>{signed(c["pnl_krw"])}</td><td>{signed(c["pnl_pct"], "%") if c["pnl_pct"] is not None else "–"}</td>'
                f'<td class="t">{e(c["entries"][0]["note"])}</td><td class="t">{e(c["exit_note"])}</td></tr>')
    show = closed[:5] + [c for c in closed[-5:] if c not in closed[:5]] if len(closed) > 10 else closed
    closed_html = "".join(closed_row(c) for c in sorted(show, key=lambda c: c["pnl_krw"]))

    def doc(name, fallback):
        p = OUT / name
        if p.exists():
            return md_to_html(p.read_text(encoding="utf-8"))
        return f'<p class="muted">{fallback}</p>'
    legacy = OUT / "narrative.md"
    strategy_html = doc("전략노트.md", "전략 노트가 아직 없습니다. <code>/final-report</code> 가 작성합니다.")
    retro_html = doc("회고.md", "회고가 아직 없습니다. <code>/final-report</code> 가 작성합니다.") \
        if (OUT / "회고.md").exists() or not legacy.exists() else md_to_html(legacy.read_text(encoding="utf-8"))

    s = summary
    ret_cls = "pos" if (s["return_pct"] or 0) > 0 else "neg" if (s["return_pct"] or 0) < 0 else ""
    kpis = [
        ("최종 총자산", won(final), f"시작 {won(start_krw)}"),
        ("수익률", f'<span class="{ret_cls}">{s["return_pct"]:+.2f}%</span>' if s["return_pct"] is not None else "–", "원화 환산, 비용 반영"),
        ("최종 순위", f'{s["final_rank"]:.0f} / {s["participants"]:.0f}' if s["final_rank"] else "–",
         f'최고 {s["best_rank"]:.0f}위' if s["best_rank"] else ""),
        ("최대 낙폭", f'{s["mdd_pct"]:.2f}%' if s["mdd_pct"] is not None else "–", "서버 집계"),
        ("거래", f'{s["trades"]}건', f'매수 {s["buys"]} · 매도 {s["sells"]} · 환전 {s["conversions"]}'),
        ("비용", won((s["server_fees_krw"] or s["fees_krw_est"]) + (s["server_fx_cost_krw"] or s["fx_cost_krw_est"])),
         f'수수료 {won(s["server_fees_krw"] or s["fees_krw_est"])} · 환전 {won(s["server_fx_cost_krw"] or s["fx_cost_krw_est"])}'),
        ("청산 승률", f'{s["win_rate_pct"]}%' if s["win_rate_pct"] is not None else "–", f"매도 {closes}건 기준"),
        ("훅이 막은 주문", f'{s["blocked"]}건', f'서버 거부 {s["rejected"]}건 · 거부율 {s["reject_rate_pct"]}%'),
    ]
    if grading:
        g = grading
        kpis.insert(2, ("성적 구간 수익률", f'<span class="{"pos" if g["return_pct"] > 0 else "neg" if g["return_pct"] < 0 else ""}">{g["return_pct"]:+.2f}%</span>',
                        f'{g["start"]}부터 · MDD {g["mdd_pct"]:.2f}% · {g["rank_start"]:.0f}→{g["rank_end"]:.0f}위'))
    kpi_html = "".join(f'<div class="kpi"><div class="l">{l}</div><div class="v">{v}</div><div class="c">{c}</div></div>'
                       for l, v, c in kpis)
    est_note = ('<p class="muted">* 표시 가격은 주문 응답·공개 체결 피드에서 실제 체결가를 찾지 못해 '
                '주문 직전 시세로 기록한 추정값입니다.</p>') if any(
        t.get("price_source") == "quote" for t in spot) else ""

    page = f"""<title>{e(title)}</title>
<meta name="claude:viewport-fit-sides" content="cover">
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=IBM+Plex+Sans+KR:wght@400;500;600;700&family=IBM+Plex+Mono:wght@400;500&display=swap">
<style>{CSS}</style>
<div class="wrap">
<header style="display:grid;gap:6px">
  <div class="eyebrow">SSU 모의 트레이딩 · Claude Code 운용</div>
  <h1>{e(title)}</h1>
  <div class="muted">참가자 {e(str(s["nickname"] or ""))} · 기간 {e(s["period"][0])} ~ {e(s["period"][1])} · 생성 {dt.datetime.now().strftime("%Y-%m-%d %H:%M")}</div>
</header>
<section><h2>성과 요약</h2><div class="kpis">{kpi_html}</div></section>
<section><h2>수익률 추이</h2>
  <p class="muted" style="margin-top:-4px">스냅샷 {len(eq)}개 · 같은 시점의 1위·참가자 중앙값과 비교</p>{chart_ret}
  <h3>순위</h3>{chart_rank}
  <p class="muted">손실 단계 변화: {stage_html}</p></section>
<section class="narr"><h2>전략 노트</h2>{strategy_html}</section>
<section class="narr"><h2>회고</h2>{retro_html}</section>
<section><h2>청산 거래</h2><p class="muted" style="margin-top:-4px">매도 한 건 = 청산 한 건. 선입선출로 매수 기록과 연결, 수수료 차감. 손실 큰 순{" (상·하위 5건)" if len(closed) > 10 else ""}.</p>
<div class="tbl"><table><thead><tr><th class="l">종목</th><th class="l">진입</th><th class="l">청산</th><th>보유</th><th>손익</th><th>수익률</th><th class="t">매수 이유</th><th class="t">매도 이유</th></tr></thead><tbody>{closed_html or '<tr><td class="l muted" colspan="8">청산한 거래 없음</td></tr>'}</tbody></table></div></section>
<section><h2>주간 요약</h2><div class="tbl"><table><thead><tr><th class="l">기간</th><th>주말 총자산</th><th>주간 수익</th><th>순위</th><th>거래</th><th>비용(추정)</th></tr></thead><tbody>{week_html or '<tr><td class="l muted">기록 없음</td></tr>'}</tbody></table></div></section>
<section><h2>종목별 손익</h2><p class="muted" style="margin-top:-4px">선입선출 기준, 수수료 차감, 원화 환산. 평가손익은 보고서 생성 시점 시세.</p>
<div class="tbl"><table><thead><tr><th class="l">종목</th><th class="l">시장</th><th>매수/매도</th><th>총 매수액</th><th>실현손익</th><th>평가손익</th><th>합계</th><th>보유</th><th class="l">기간</th></tr></thead><tbody>{pnl_html or '<tr><td class="l muted">거래 없음</td></tr>'}</tbody></table></div></section>
<section><h2>전체 거래 내역</h2><p class="muted" style="margin-top:-4px">모든 주문은 이유(note)가 있어야 체결되도록 훅이 강제했습니다.</p>
<div class="tbl"><table><thead><tr><th class="l">시각</th><th class="l">구분</th><th class="l">종목</th><th>수량</th><th>체결가</th><th>금액</th><th>비용</th><th class="t">이유</th><th class="l">상태</th></tr></thead><tbody>{trades_html or '<tr><td class="l muted">거래 없음</td></tr>'}</tbody></table></div>{est_note}</section>
<section><h2>리스크 관리 기록</h2><p class="muted" style="margin-top:-4px">risk_guard 훅이 주문 직전에 막은 시도. 한도: 1회 {won(risk["max_order_krw"])}·총자산 {risk["max_order_pct_of_equity"]}%, 손실 {risk["defensive_loss_pct"]}% 방어 / {risk["halt_loss_pct"]}% 정지, 선물 {"허용" if risk.get("allow_futures") else "금지"}.</p>
<div class="tbl"><table><thead><tr><th class="l">시각</th><th class="l">대상</th><th class="t">차단 이유</th></tr></thead><tbody>{blocked_html or '<tr><td class="l muted" colspan="3">막힌 주문 없음</td></tr>'}</tbody></table></div></section>
</div>"""

    OUT.mkdir(exist_ok=True)
    (OUT / "final_report.html").write_text(page, encoding="utf-8")
    (OUT / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    (OUT / "key_trades.json").write_text(json.dumps({
        "biggest_loss": dossier(worst, eq, blocked) if worst else None,
        "biggest_win": dossier(best, eq, blocked) if best else None,
        "all_closed": closed}, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    cols = ["ts", "kind", "side", "symbol", "name", "market", "qty", "price", "ccy", "price_source", "amount_krw",
            "fee_krw_est", "from", "to", "amount", "note", "status", "error", "equity_before_krw"]
    with (OUT / "trades.csv").open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        w.writerows(trades)
    return summary


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--title", default="모의투자 최종 보고서")
    a = ap.parse_args()
    s = build(a.title)
    print(json.dumps(s, ensure_ascii=False, indent=2))
    print(f"→ report/final_report.html · report/trades.csv · report/summary.json")


if __name__ == "__main__":
    main()
