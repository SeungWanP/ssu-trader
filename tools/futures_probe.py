"""
선물 이체·주문에 쓰는 값 확인 (읽기만) — 서버 MCP 의 도구 설명(tools/list)을 읽는다. 주문·이체·환전은 하지 않는다.

서버 문서(guide.html·get_rules)에 선물 증거금 이체의 direction 값과 선물 주문 side 값이 없어서,
막바지 선물(11/23~) 전에 MCP 도구의 입력 형식(inputSchema: 허용 값·설명)을 직접 읽어 state/futures_schema.json 에 남긴다.
GitHub Actions 에서: workflow_dispatch mode=futures-probe (토큰은 비밀값 SSU_TOKEN, 출력에 안 남김)
"""
from __future__ import annotations

import json
import os
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BASE = os.environ.get("SSU_BASE_URL", "https://ssu-vibecoding-pnl-rank.lazzy.chat")
WANT = ("futures", "convert", "order", "transfer")


def rpc(method: str, params: dict, rid: int, sid: str | None) -> tuple[dict, str | None]:
    tok = os.environ.get("SSU_TOKEN", "")
    h = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream",
         "Authorization": f"Bearer {tok}"}
    if sid:
        h["Mcp-Session-Id"] = sid
    body = {"jsonrpc": "2.0", "method": method, "params": params}
    if rid:
        body["id"] = rid
    req = urllib.request.Request(BASE + "/mcp", data=json.dumps(body).encode(), headers=h, method="POST")
    with urllib.request.urlopen(req, timeout=30) as r:
        sid = r.headers.get("Mcp-Session-Id") or sid
        raw = r.read().decode("utf-8", "replace")
    if not raw.strip():
        return {}, sid
    if raw.lstrip().startswith("{"):
        return json.loads(raw), sid
    for line in raw.splitlines():                      # SSE: data: {...}
        if line.startswith("data:"):
            try:
                return json.loads(line[5:].strip()), sid
            except ValueError:
                continue
    return {"raw": raw[:500]}, sid


def main() -> int:
    if not os.environ.get("SSU_TOKEN"):
        sys.exit("SSU_TOKEN 없음")
    init, sid = rpc("initialize", {"protocolVersion": "2025-03-26", "capabilities": {},
                                   "clientInfo": {"name": "futures-probe", "version": "1"}}, 1, None)
    try:
        rpc("notifications/initialized", {}, 0, sid)
    except Exception:  # noqa: BLE001
        pass
    res, _ = rpc("tools/list", {}, 2, sid)
    tools = (res.get("result") or {}).get("tools") or []
    keep = [{"name": t.get("name"), "description": t.get("description"), "inputSchema": t.get("inputSchema")}
            for t in tools if any(w in str(t.get("name", "")).lower() for w in WANT)]
    out = {"server": (init.get("result") or {}).get("serverInfo"), "tools": keep, "all_tool_names": [t.get("name") for t in tools]}
    if not tools:
        out["error"] = res
    (ROOT / "state").mkdir(exist_ok=True)
    (ROOT / "state" / "futures_schema.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"도구 {len(tools)}개 중 선물·환전·주문 관련 {len(keep)}개 → state/futures_schema.json")
    for t in keep:
        props = (t.get("inputSchema") or {}).get("properties") or {}
        for k in ("direction", "side", "asset", "marginMode"):
            if k in props:
                print(f"  {t['name']}.{k}: {json.dumps(props[k], ensure_ascii=False)[:300]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
