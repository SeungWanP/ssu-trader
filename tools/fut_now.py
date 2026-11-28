"""지금 선물 포지션·청산가 (읽기만). python tools/fut_now.py"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ssu_api as api  # noqa: E402

f = api.get("/api/futures")
for p in (f.get("positions") or []):
    print("- 포지션", json.dumps({k: p.get(k) for k in ("symbol", "side", "qty", "entry", "mark", "leverage", "marginMode", "isolatedMargin",
                                                    "unrealized", "maintMargin", "liquidationPrice")}, ensure_ascii=False))
print("- 지갑", json.dumps(f.get("wallets") or f.get("wallet"), ensure_ascii=False)[:200])
