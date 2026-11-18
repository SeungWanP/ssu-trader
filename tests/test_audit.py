"""하루 점검(daily_audit) 시험 — 11/11 같은 '사고 바로 팔기'를 잡는지, 규칙 매도는 안 잡는지, 다시 돌려도 겹치지 않는지.  python tests/test_audit.py"""
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import daily_audit as da  # noqa: E402

ok = bad = 0


def check(name, cond):
    global ok, bad
    print(("✓ " if cond else "✗ ") + name)
    ok, bad = ok + bool(cond), bad + (not cond)


def t(ts, sym, side, note, status="체결", amt=83_000_000):
    return {"ts": f"2026-11-12T{ts}:00+09:00", "kind": "spot", "symbol": sym, "name": sym, "side": side, "qty": 100,
            "status": status, "note": note, "amount_krw": amt, "fee_krw_est": 1000}


with tempfile.TemporaryDirectory() as d:
    da.J = Path(d)
    rows = [t("14:05", "A", "buy", "[안정형·급락장·x] 신규 역추세 몫"), t("15:04", "A", "sell", "[안정형·급락장·x] 비중 초과 역추세 몫"),
            t("14:05", "B", "buy", "[안정형·급락장·x] 신규"), t("14:30", "B", "sell", "[안정형·급락장·x] 배당락 피하기: 기준일 …"),
            t("15:05", "C", "sell", "x", status="거부") | {"error": json.dumps({"ok": False, "error": "공매도 불가"})}]
    (da.J / "trades.jsonl").write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows), encoding="utf-8")
    (da.J / "2026-11-12.md").write_text("### 14:05 자동 실행 (GitHub Actions)\n### 15:04 자동 실행 (GitHub Actions)\n", encoding="utf-8")
    a = da.audit("2026-11-12")
    kinds = [k for k, _ in a["issues"]]
    check("규칙 아닌 같은 날 사고팔기 잡음 (A)", any(k == "같은 날 사고 팖" and "A(" in v for k, v in a["issues"]))
    check("배당락 피하기 매도는 안 잡음 (B)", not any("B(" in v for _, v in a["issues"]))
    check("서버 거부 잡음", "서버 거부" in kinds)
    check("장중 실행 있으면 '실행 누락' 아님", "주문 실행 누락" not in kinds)
    first = da.write(a)
    da.write(a)
    check("처음엔 모두 '확인 필요'로 알림", len(first) == len(a["issues"]))
    inc0 = (da.J / "incidents.md").read_text(encoding="utf-8")
    (da.J / "incidents.md").write_text(inc0.replace("| 확인 필요 | 확인 필요 |", "| 원인 찾음 | 고침 |"), encoding="utf-8")
    check("원인을 채운 문제는 다시 알리지 않음", da.write(a) == [])
    inc = (da.J / "incidents.md").read_text(encoding="utf-8")
    check("다시 돌려도 자동 감지 줄이 겹치지 않음", inc.count("| 2026-11-12 |") == len(a["issues"]))
    check("원인 채운 뒤에도 줄이 겹치지 않음", (da.J / "incidents.md").read_text(encoding="utf-8").count("| 2026-11-12 |") == len(a["issues"]))
    check("하루 점검 기록은 그날 한 단락", (da.J / "audit.md").read_text(encoding="utf-8").count("### 2026-11-12") == 1)
    (da.J / "2026-11-12.md").write_text("### 16:12 자동 실행 (GitHub Actions)\n", encoding="utf-8")
    check("거래일 장중 실행이 없으면 '실행 누락'", "주문 실행 누락" in [k for k, _ in da.audit("2026-11-12")["issues"]])
    check("주말엔 실행 누락 아님", "주문 실행 누락" not in [k for k, _ in da.audit("2026-11-14")["issues"]])
print(f"{ok} 통과 · {bad} 실패")
sys.exit(1 if bad else 0)
