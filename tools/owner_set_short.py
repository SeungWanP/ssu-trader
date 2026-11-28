"""주인이 직접 실행하는 설정 변경 (11/28 주인 결정: 막바지 선물 숏 120%·25배 + 교수님 추월 정리).
Claude 는 config/strategy.json·risk.json 을 고치지 않는다 — 이 스크립트는 주인이 자기 PC 에서 실행한다.
  python tools/owner_set_short.py      (Windows 면 py tools/owner_set_short.py)
"""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    rp, cp = ROOT / "risk.json", ROOT / "config" / "strategy.json"
    r = json.loads(rp.read_text(encoding="utf-8"))
    c = json.loads(cp.read_text(encoding="utf-8"))
    e = c["sleeves"]["endgame"]
    print("바꾸기 전:", "배수 한도", r["max_futures_leverage"], "|", {k: e.get(k) for k in ("weight", "leverage", "force_side", "lockin")})
    r["max_futures_leverage"] = 25
    e["weight"] = 0.048
    e["leverage"] = 25
    e["force_side"] = "short"
    e["lockin"] = {"rival_id": "testcrew", "buffer_pct": 0.3}
    rp.write_text(json.dumps(r, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    cp.write_text(json.dumps(c, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("바꾼 뒤:  ", "배수 한도", r["max_futures_leverage"], "|", {k: e.get(k) for k in ("weight", "leverage", "force_side", "lockin")})
    print("\n이제 아래 세 줄을 실행하세요:")
    print("  git add risk.json config/strategy.json")
    print('  git commit -m "11/28 주인 결정: 막바지 선물 숏 120%·25배"')
    print("  git push")


if __name__ == "__main__":
    main()
