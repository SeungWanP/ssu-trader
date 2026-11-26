"""순위 알림 시험 (tools/rank_alert.py)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import rank_alert as ra  # noqa: E402

ok = bad = 0


def check(name, cond):
    global ok, bad
    ok, bad = (ok + 1, bad) if cond else (ok, bad + 1)
    print(("  ✓ " if cond else "  ✗ ") + name)


def rows(us, prof):
    r = [{"id": f"x{i}", "nickname": f"n{i}", "returnPct": 5 - i, "equityKrw": (105 - i) * 1e8} for i in range(17)]
    r += [{"id": "s32", "nickname": "우리", "returnPct": us, "equityKrw": (100 + us) * 1e8},
          {"id": "testcrew", "nickname": "김장군", "returnPct": prof, "equityKrw": (100 + prof) * 1e8},
          {"id": "a", "nickname": "a", "returnPct": -4.9, "equityKrw": 95.1e8},
          {"id": "b", "nickname": "b", "returnPct": -11.2, "equityKrw": 88.8e8},
          {"id": "c", "nickname": "c", "returnPct": -20, "equityKrw": 80e8}]
    return r


c = ra.status(rows(-4.94, -5.34), "우리", -5.0)
check("지금: 기준 위·교수님 앞·20등 안", not c["below"] and not c["behind"] and not c["out20"] and c["gap"] == 0.4)
check("처음 실행은 아무 변화 없으면 알림 없음", ra.changes({}, c) == [])
c2 = ra.status(rows(-5.10, -5.34), "우리", -5.0)
m = ra.changes(c, c2)
check("−5% 아래로 → 알림 1개", len(m) == 1 and "아래로 떨어짐" in m[0])
check("같은 상태면 다시 안 보냄", ra.changes(c2, ra.status(rows(-5.2, -5.34), "우리", -5.0)) == [])
c3 = ra.status(rows(-5.50, -5.34), "우리", -5.0)
m = ra.changes(c2, c3)
check("교수님 아래로 → 알림", any("교수님보다 아래" in x for x in m))
c4 = ra.status(rows(-11.5, -5.34), "우리", -5.0)
check("20등 밖 → 알림", any("20등 밖" in x for x in ra.changes(c3, c4)) and c4["rank"] == 21)
check("회복 알림", any("위로 회복" in x for x in ra.changes(c2, c)))
check("메시지에 교수님·21등 숫자", "교수님" in ra.text(c3, m, __import__("datetime").datetime(2026, 11, 26, 16, 0)) and "21등" in ra.text(c3, m, __import__("datetime").datetime(2026, 11, 26, 16, 0)))
print(f"{ok} 통과 · {bad} 실패")
sys.exit(1 if bad else 0)
