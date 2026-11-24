"""선물 주문 견적만 (dryRun, 실제 주문 없음, 2026-11-24): 이미 2배 롱이 있을 때 3배로 더 사면 서버가 어떻게 처리하는지 확인.
  python tools/futures_dryrun.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ssu_api as api  # noqa: E402


def main() -> int:
    for lev in (3, 2):
        body = {"symbol": "BTCUSDT.P", "side": "buy", "qty": 0.01, "leverage": lev, "marginMode": "isolated", "dryRun": True,
                "note": "dryRun 견적: 같은 방향 추가 시 레버리지 처리 확인 (주문 아님)"}
        try:
            r = api.post("/api/futures/order", body)
        except Exception as e:  # noqa: BLE001
            r = {"error": str(e)[:400]}
        print(f"## leverage {lev}\n" + json.dumps(r, ensure_ascii=False, indent=1)[:2500])
    return 0


if __name__ == "__main__":
    sys.exit(main())
