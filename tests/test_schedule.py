"""GitHub 예약 지연 대비 시험 — 장중 가격을 종가로 쓰지 않기, 예비 판단은 필요할 때만, 실행 묶음 나누기.  python tests/test_schedule.py"""
import datetime as dt
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import autopilot  # noqa: E402
import market_data as md  # noqa: E402

K = dt.timezone(dt.timedelta(hours=9))
ok = bad = 0


def check(name, cond):
    global ok, bad
    print(("✓ " if cond else "✗ ") + name)
    ok, bad = ok + bool(cond), bad + (not cond)


check("14:00 에는 어제까지만 완성 봉", md.complete_until(dt.datetime(2026, 11, 11, 14, 0, tzinfo=K)) == dt.date(2026, 11, 10))
check("16:10 에는 오늘 봉까지", md.complete_until(dt.datetime(2026, 11, 11, 16, 10, tzinfo=K)) == dt.date(2026, 11, 11))
check("월요일 오전엔 금요일까지(주말은 봉이 없음)", md.complete_until(dt.datetime(2026, 11, 16, 9, 0, tzinfo=K)) == dt.date(2026, 11, 15))

sp = ROOT / "state" / "strategy_state.json"
orig = sp.read_text(encoding="utf-8")
try:
    st = json.loads(orig)
    st["generated"] = "2026-11-11T16:12:00+09:00"
    sp.write_text(json.dumps(st), encoding="utf-8")
    check("16:10 판단이 있으면 예비 판단 안 함", not autopilot.needs_run(dt.datetime(2026, 11, 11, 16, 47, tzinfo=K)))
    st["generated"] = "2026-11-10T16:12:00+09:00"
    sp.write_text(json.dumps(st), encoding="utf-8")
    check("오늘 판단이 빠졌으면 예비 판단", autopilot.needs_run(dt.datetime(2026, 11, 11, 16, 47, tzinfo=K)))
    st["generated"] = "2026-11-11T14:05:00+09:00"
    sp.write_text(json.dumps(st), encoding="utf-8")
    check("장중에 만든 판단은 '오늘 판단'이 아님", autopilot.needs_run(dt.datetime(2026, 11, 11, 18, 23, tzinfo=K)))
finally:
    sp.write_text(orig, encoding="utf-8")

wf = (ROOT / ".github" / "workflows" / "bot.yml").read_text(encoding="utf-8")
import re  # noqa: E402
crons = re.findall(r'cron: "([^"]+)"', wf)
case = wf[wf.index("case \"${{ github.event.schedule }}\""):wf.index("esac")]


def group(c):        # bot.yml concurrency 식을 그대로 흉내
    if "5 * * 1-5" in c or c == "4 6 * * 1-5" or c == "22 0 * * *":
        return "trade"
    if "7 * * 1-5" in c or c == "23 9 * * 1-5":
        return "plan"
    return "misc"


def mode(c):
    for line in case.splitlines():
        if f'"{c}"' in line:
            return line.split("M=")[1].split()[0].rstrip(";")
    return "poll"


for c in crons:
    m = mode(c)
    want = {"tick": "trade", "endgame": "trade", "autopilot": "plan", "autopilot-backup": "plan", "summary": "plan"}.get(m, "misc")
    check(f"{c!r:22} → {m:16} 묶음 {group(c)}", group(c) == want)
check("주문 예약 3번 (14:45~15:04, 11/16 주인 결정)", sum(mode(c) == "tick" for c in crons) == 3)
check("막바지 선물 예비 실행 매일 (주말 포함)", any(mode(c) == "endgame" and c.endswith("* * *") for c in crons))
print(f"{ok} 통과 · {bad} 실패")
sys.exit(1 if bad else 0)
