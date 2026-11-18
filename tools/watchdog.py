"""
장중 감시 — 토큰 없이 공개 데이터만 본다. 작업 스케줄러가 장중 30분마다 실행.

  python tools/watchdog.py

하는 일
  · 코스피 장중 등락(Yahoo, 약간 지연)과 서버 상태(/api/health)를 확인
  · 코스피가 −2.5% 이하로 빠지면 경보를 남긴다. 실제 대응(3거래일 주식 비중 0)은
    백테스트와 같게 '종가 기준'으로 autopilot 이 확정하고 다음 거래일 /tick 이 실행한다.
    (장중에 바로 파는 규칙은 백테스트하지 않았으므로 자동으로 하지 않는다)
  · 서버가 응답하지 않으면 state/server_down 파일을 만들어 /tick 이 주문하지 않게 한다.
"""
from __future__ import annotations

import datetime as dt
import json
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BASE = "https://ssu-vibecoding-pnl-rank.lazzy.chat"
KST = dt.timezone(dt.timedelta(hours=9))
ALERT = ROOT / "state" / "alert.json"
DOWN = ROOT / "state" / "server_down"


def kospi_intraday():
    import yfinance as yf
    fi = yf.Ticker("^KS11").fast_info
    last, prev = float(fi["last_price"]), float(fi["previous_close"])
    return last, prev, last / prev - 1


def server_ok() -> bool:
    try:
        with urllib.request.urlopen(BASE + "/api/health", timeout=8) as r:
            return r.status == 200
    except Exception:  # noqa: BLE001
        return False


def main():
    cfg = json.loads((ROOT / "config" / "strategy.json").read_text(encoding="utf-8"))
    X = cfg["shock"]["shockX"]
    now = dt.datetime.now(KST)
    ROOT.joinpath("state").mkdir(exist_ok=True)
    ok = server_ok()
    if not ok:
        DOWN.write_text(now.isoformat(timespec="seconds"))
    elif DOWN.exists():
        DOWN.unlink()
    try:
        last, prev, r = kospi_intraday()
    except Exception as e:  # noqa: BLE001
        print(f"{now:%H:%M} 코스피 시세 실패: {e} · 서버 {'정상' if ok else '응답 없음'}")
        return
    level = "급락" if r <= -X else ("주의" if r <= -X * 0.6 else ("급등" if r >= X else "정상"))
    msg = f"{now:%H:%M} 코스피 {last:,.2f} ({r*100:+.2f}%) · {level} · 서버 {'정상' if ok else '응답 없음'}"
    print(msg)
    prev_alert = json.loads(ALERT.read_text(encoding="utf-8")) if ALERT.exists() else {}
    rec = {"ts": now.isoformat(timespec="seconds"), "kospi": last, "ret": round(r, 4), "level": level, "server_ok": ok}
    ALERT.write_text(json.dumps(rec, ensure_ascii=False), encoding="utf-8")
    if level != prev_alert.get("level") or not ok:
        jp = ROOT / "journal" / f"{now:%Y-%m-%d}.md"
        jp.parent.mkdir(exist_ok=True)
        note = {"급락": f"→ 종가도 −{X*100:.1f}% 이하면 autopilot 이 다음 거래일부터 {cfg['shock']['shockH']}거래일 주식 비중 0 으로 전환",
                "주의": "→ 지켜보는 중", "급등": "→ 규칙상 대응 없음", "정상": ""}[level]
        with jp.open("a", encoding="utf-8") as f:
            f.write(f"- watchdog {msg} {note}\n")
        if level != "정상" or not ok or prev_alert.get("level") not in (None, "정상"):
            try:
                sys.path.insert(0, str(ROOT / "tools"))
                import telegram_bot
                icon = {"급락": "🚨", "주의": "⚠️", "급등": "📈", "정상": "✅"}[level]
                telegram_bot.send(f"{icon} 장중 감시: {msg}\n{note}".strip())
            except Exception:  # noqa: BLE001
                pass


if __name__ == "__main__":
    main()
