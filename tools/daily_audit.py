"""
하루 마감 자동 점검 — 사람이 안 봐도 문제가 기록에서 빠지지 않게 (매일 16:30 summary 때 GitHub 이 돌림).

장부·차단 기록·실행 기록만 읽어서(서버 호출 없음) 이상한 것을 찾는다:
  ① 서버 거부  ② 결과 불확실 주문  ③ 훅 차단
  ④ 같은 날 같은 종목을 사고 팖 (배당락 피하기·20일선 매도처럼 규칙이 시킨 것 제외) — 11/11 사고 유형
  ⑤ 거래일인데 장중(14:00~15:20) 주문 실행이 한 번도 없음 — GitHub 예약 누락
  ⑥ 실행 시각 (예약 지연을 보고서에 쓰기 위해)
결과:
  - journal/audit.md : 날마다 한 단락 (문제 없음도 남김 — '매일 점검했다'는 기록)
  - journal/incidents.md '자동 감지' 표 : 문제가 있으면 한 줄씩, 원인·수정 칸은 '확인 필요' → Claude/주인이 채운다
  - 텔레그램 : 문제가 있을 때만
같은 날 다시 돌려도 그날 단락·줄을 바꿔 쓸 뿐 겹치지 않는다.
  python tools/daily_audit.py [YYYY-MM-DD] [--no-send]
"""
from __future__ import annotations

import datetime as dt
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
J = ROOT / "journal"
KST = dt.timezone(dt.timedelta(hours=9))
RULE_ROUNDTRIP = ("배당락 피하기", "배당락 뒤 다시 삼", "20일선 이탈", "목표 종목 아님")   # 규칙이 시킨 매도 (태그 [..급락장..] 은 빼고 본다)
AUTO_HEAD = "## 자동 감지 (daily_audit — 원인·수정 칸은 확인 후 채운다)"


def read_jsonl(p: Path) -> list[dict]:
    if not p.exists():
        return []
    out = []
    for line in p.read_text(encoding="utf-8").splitlines():
        try:
            out.append(json.loads(line))
        except ValueError:
            pass
    return out


def is_trading_day(day: dt.date) -> bool:
    if day.weekday() >= 5:
        return False
    try:
        sys.path.insert(0, str(ROOT / "tools"))
        from dividend_guard import KRX_HOLIDAYS
        return day.isoformat() not in KRX_HOLIDAYS and day not in KRX_HOLIDAYS
    except Exception:  # noqa: BLE001
        return True


def audit(day: str) -> dict:
    trades = [r for r in read_jsonl(J / "trades.jsonl") if r.get("ts", "").startswith(day)]
    blocked = [r for r in read_jsonl(J / "blocked.jsonl") if str(r.get("ts", "")).startswith(day)]
    jtxt = (J / f"{day}.md").read_text(encoding="utf-8") if (J / f"{day}.md").exists() else ""
    runs = re.findall(r"^### (\d{2}:\d{2}) 자동 실행", jtxt, re.M)
    spot = [r for r in trades if r.get("kind") == "spot"]
    ok = [r for r in trades if r.get("status") == "체결"]
    rej = [r for r in trades if r.get("status") == "거부"]
    unc = [r for r in trades if r.get("status") not in ("체결", "거부", None)]
    issues = []
    for r in rej:
        err = r.get("error", "")
        try:
            err = json.loads(err).get("error", err)
        except (ValueError, AttributeError):
            pass
        issues.append(("서버 거부", f"{r['ts'][11:16]} {r.get('side')} {r.get('name', r.get('symbol'))} {r.get('qty')}주 — {err}"))
    for r in unc:
        issues.append(("결과 불확실", f"{r['ts'][11:16]} {r.get('side')} {r.get('name', r.get('symbol'))} {r.get('qty')} — 상태 {r.get('status')}"))
    for b in blocked:
        issues.append(("훅 차단", f"{str(b.get('ts'))[11:16]} {b.get('reason') or b.get('why') or json.dumps(b, ensure_ascii=False)[:120]}"))
    by = {}
    for r in spot:
        if r.get("status") == "체결":
            by.setdefault(r["symbol"], {"buy": [], "sell": []}).setdefault(r["side"], []).append(r)
    for sym, d in by.items():
        if d.get("buy") and d.get("sell"):
            notes = " ".join(re.sub(r"^\[[^\]]*\]", "", x.get("note", "")) for x in d["sell"])
            if not any(k in notes for k in RULE_ROUNDTRIP):
                b = sum(x.get("amount_krw", 0) for x in d["buy"])
                s = sum(x.get("amount_krw", 0) for x in d["sell"])
                nm = d["buy"][0].get("name", sym)
                issues.append(("같은 날 사고 팖", f"{nm}({sym}) 매수 {len(d['buy'])}건 {b/1e8:.2f}억 · 매도 {len(d['sell'])}건 {s/1e8:.2f}억 — 규칙이 시킨 매도가 아님"))
    dday = dt.date.fromisoformat(day)
    in_hours = [t for t in runs if "14:00" <= t <= "15:20"]
    if is_trading_day(dday) and not in_hours:
        issues.append(("주문 실행 누락", f"장중(14:00~15:20) 자동 실행 기록 없음 — 실행 시각 {', '.join(runs) or '없음'}"))
    fee = sum(r.get("fee_krw_est") or 0 for r in ok)
    return {"day": day, "runs": runs, "ok": len(ok), "rej": len(rej), "unc": len(unc), "blocked": len(blocked),
            "turnover": sum(r.get("amount_krw", 0) for r in ok), "fee": fee, "issues": issues}


def replace_section(text: str, head: str, body: str) -> str:
    pat = re.compile(rf"^{re.escape(head)}\n.*?(?=^### |\Z)", re.M | re.S)
    block = f"{head}\n{body}\n"
    return pat.sub(block, text) if pat.search(text) else text.rstrip("\n") + ("\n\n" if text.strip() else "") + block


def write(a: dict) -> list:
    """기록하고, 아직 원인을 채우지 않은(확인 필요) 문제만 돌려준다 — 이미 확인한 건 다시 알리지 않으려고."""
    ap = J / "audit.md"
    t = ap.read_text(encoding="utf-8") if ap.exists() else "# 하루 마감 자동 점검 (tools/daily_audit.py)\n\n매일 16:30 이후 장부·차단·실행 기록을 점검한 결과. 문제 없음도 남긴다.\n"
    lines = [f"- 실행 시각: {', '.join(a['runs']) or '없음'}",
             f"- 주문: 체결 {a['ok']} · 거부 {a['rej']} · 불확실 {a['unc']} · 훅 차단 {a['blocked']} · 거래대금 {a['turnover']/1e8:.2f}억 · 수수료 추정 {a['fee']:,.0f}원"]
    lines += [f"- ⚠️ {k}: {v}" for k, v in a["issues"]] or ["- 문제 없음"]
    ap.write_text(replace_section(t, f"### {a['day']}", "\n".join(lines)), encoding="utf-8")
    if not a["issues"]:
        return []
    ip = J / "incidents.md"
    t = ip.read_text(encoding="utf-8") if ip.exists() else "# 사고·버그 기록 (회고용)\n"
    if AUTO_HEAD not in t:
        t = t.rstrip("\n") + f"\n\n{AUTO_HEAD}\n\n| 날짜 | 구분 | 내용 | 원인 | 고친 것 |\n|---|---|---|---|---|\n"
    head, _, tail = t.partition(AUTO_HEAD)
    rows = [x for x in tail.splitlines() if not x.startswith(f"| {a['day']} |") or "확인 필요" not in x]   # 그날 자동 줄만 새로
    done = "\n".join(x for x in rows if "확인 필요" not in x)                                   # 이미 원인을 채운 줄은 다시 안 씀
    new = [f"| {a['day']} | {k} | {v.replace('|', '/')} | 확인 필요 | 확인 필요 |" for k, v in a["issues"] if v.replace('|', '/') not in done]
    ip.write_text(head + AUTO_HEAD + "\n".join(rows + new) + "\n", encoding="utf-8")
    return [(k, v) for k, v in a["issues"] if v.replace('|', '/') not in done]


def main() -> int:
    args = [x for x in sys.argv[1:] if not x.startswith("--")]
    day = args[0] if args else dt.datetime.now(KST).date().isoformat()
    a = audit(day)
    open_ = write(a)
    print(f"{day} 점검: 문제 {len(a['issues'])}건")
    for k, v in a["issues"]:
        print(f"  ⚠️ {k}: {v}")
    if open_ and "--no-send" not in sys.argv:
        try:
            sys.path.insert(0, str(ROOT / "tools"))
            import telegram_bot as tg
            tg.send(f"🔎 하루 점검 {day}: 확인할 것 {len(open_)}건\n" + "\n".join(f"⚠️ {k}: {v}" for k, v in open_[:12])
                    + "\n→ journal/incidents.md '자동 감지'에 기록됨. 원인·수정은 Claude 에게 확인을 맡기세요.")
        except Exception as e:  # noqa: BLE001
            print(f"텔레그램 실패: {e}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
