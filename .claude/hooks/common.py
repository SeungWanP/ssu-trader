"""훅과 도구가 함께 쓰는 공용 함수. (훅 스크립트와 같은 폴더라 import 로 바로 불러진다)"""
from __future__ import annotations

import datetime as dt
import json
import os
import urllib.request
from pathlib import Path

ROOT = Path(os.environ.get("CLAUDE_PROJECT_DIR", Path(__file__).resolve().parents[2]))
BASE = os.environ.get("SSU_BASE_URL", "https://ssu-vibecoding-pnl-rank.lazzy.chat")
KST = dt.timezone(dt.timedelta(hours=9))
JOURNAL = ROOT / "journal"
ORDERS_LOG = JOURNAL / "orders.jsonl"     # 도구 호출 원본 (응답 포함)
TRADES_LOG = JOURNAL / "trades.jsonl"     # 매수·매도 장부 (보고서의 원천)
BLOCKED_LOG = JOURNAL / "blocked.jsonl"   # 훅이 막은 시도
READ_PREFIXES = ("get_", "list_", "quote", "read_", "search_", "fetch_")


def now_kst() -> dt.datetime:
    return dt.datetime.now(KST)


def load_risk() -> dict:
    return json.loads((ROOT / "risk.json").read_text())




# ── 서버 요청 속도 제한 (주인 공지 11/10: 봇 요청은 초당 3건까지) ─────────────
# 봇(tools/ssu_api.py)과 훅(.claude/hooks/common.py)이 따로 도는 프로세스라, 같은 파일(state/.ratelimit)에
# 마지막 요청 시각을 남겨 둘이 합쳐서 MIN_GAP 초에 한 번만 보내게 한다 (초당 2.5건, 한도 3건보다 여유).
MIN_GAP = 0.4


def rate_wait(root):
    import time
    p = Path(root) / "state" / ".ratelimit"
    try:
        p.parent.mkdir(exist_ok=True)
        f = open(p, "a+")
    except OSError:
        time.sleep(MIN_GAP)
        return
    try:
        try:
            import fcntl
            fcntl.flock(f, fcntl.LOCK_EX)
            unlock = lambda: fcntl.flock(f, fcntl.LOCK_UN)  # noqa: E731
        except ImportError:                                     # 윈도우
            import msvcrt
            f.seek(0)
            for _ in range(200):
                try:
                    msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
                    break
                except OSError:
                    time.sleep(0.05)
            unlock = lambda: (f.seek(0), msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1))  # noqa: E731
        f.seek(0)
        try:
            last = float(f.read().strip() or 0)
        except ValueError:
            last = 0.0
        gap = time.time() - last
        if gap < MIN_GAP:
            time.sleep(MIN_GAP - gap)
        f.seek(0)
        f.truncate()
        f.write(f"{time.time():.3f}")
        f.flush()
        try:
            unlock()
        except OSError:
            pass
    finally:
        f.close()


# 공개 조회는 잠깐 캐시한다 (요청 수 줄이기). 총자산(/api/leaderboard)은 3초 — 그 사이 잔고는 서버가 주문 때 다시 확인한다.
# 본인 계좌(/api/me, 인증 요청)는 캐시하지 않는다.
CACHE_SEC = {"/api/rules": 60, "/api/quotes": 5, "/api/leaderboard": 3}   # 수업 안내: 시세·잔고 조회는 3~5초 이상 간격


def fetch(path: str, auth: bool = False):
    fx = os.environ.get("SSU_FIXTURES")   # 테스트용: 이 폴더의 JSON 을 읽는다
    if fx:
        name = path.strip("/").split("?")[0].replace("/", "_") + ".json"
        p = Path(fx) / name
        if not p.exists():
            raise FileNotFoundError(p)
        return json.loads(p.read_text())
    ttl = CACHE_SEC.get(path) if not auth else None
    cp = ROOT / "state" / (".cache" + path.replace("/", "_") + ".json")
    if ttl:
        try:
            import time
            if time.time() - cp.stat().st_mtime < ttl:
                return json.loads(cp.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass
    rate_wait(ROOT)
    req = urllib.request.Request(BASE + path, headers={"accept": "application/json"})
    if auth:
        tok = os.environ.get("SSU_TOKEN")
        if not tok:
            raise RuntimeError("no token")
        req.add_header("Authorization", f"Bearer {tok}")
    with urllib.request.urlopen(req, timeout=8) as r:
        out = json.loads(r.read())
    if ttl:
        try:
            cp.parent.mkdir(exist_ok=True)
            cp.write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
        except OSError:
            pass
    return out


def find_records(obj):
    if isinstance(obj, list):
        if obj and all(isinstance(x, dict) and "symbol" in x for x in obj):
            return obj
        return [y for x in obj for y in find_records(x)]
    if isinstance(obj, dict):
        return [y for v in obj.values() for y in find_records(v)]
    return []


# /api/me 에는 보유(positions) 말고도 최근 체결(fills)·거부(rejects)처럼 symbol·qty 가 있는 목록이 같이 온다.
# 11/11 사고: find_records 로 전부 더해 보유를 '보유+최근 체결'로 두 배 셈 → 산 직후 다음 실행이 '비중 초과'로 전부 팜.
NOT_HOLDINGS = {"fills", "rejects", "trades", "conversions", "history", "events", "inTransit", "orders", "liquidations"}


def find_positions(obj):
    """보유 기록만. 맨 위에 positions 목록이 있으면 그것만, 없으면 체결·거부 같은 목록을 빼고 찾는다."""
    if isinstance(obj, dict):
        if isinstance(obj.get("positions"), list):
            return [x for x in obj["positions"] if isinstance(x, dict) and "symbol" in x]
        return [y for k, v in obj.items() if k not in NOT_HOLDINGS for y in find_positions(v)]
    if isinstance(obj, list):
        if obj and all(isinstance(x, dict) and "symbol" in x for x in obj):
            return obj
        return [y for x in obj for y in find_positions(x)]
    return []


def read_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            out.append(json.loads(line))
        except ValueError:
            continue
    return out


def append_jsonl(path: Path, rec: dict):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")


def classify(tool: str, inp: dict) -> str:
    """도구 이름이 아니라 입력 필드로 판별 → 서버 도구 이름이 무엇이든 동작."""
    short = tool.split("__")[-1]
    if inp.get("dryRun") is True:
        return "read"
    if {"from", "to", "amount"} <= inp.keys():
        return "convert"
    if {"asset", "direction", "amount"} <= inp.keys():
        return "futures_transfer"
    if {"symbol", "side", "qty"} <= inp.keys():
        sym = str(inp["symbol"])
        if "leverage" in inp or "marginMode" in inp or sym.endswith(".P") or sym.endswith("_PERP"):
            return "futures"
        return "spot"
    if short.startswith(READ_PREFIXES) or "nickname" in short:
        return "read"
    return "unknown"


def market_of(sym: str) -> str:
    if sym.isdigit() and len(sym) == 6:
        return "kospi"
    if sym.endswith("USDT"):
        return "crypto"
    if sym.endswith(".P") or sym.endswith("_PERP"):
        return "futures"
    return "nasdaq"


CCY = {"kospi": "KRW", "nasdaq": "USD", "crypto": "USDT", "futures": "USDT"}
FEE_BPS = {"kospi": 15 + 5, "nasdaq": 5 + 3, "crypto": 10 + 2, "futures": 5 + 2}


def fx_rates(rules: dict) -> dict:
    return {"KRW": 1.0, "USD": rules["fxNow"]["usdkrw"]["rate"], "USDT": rules["fxNow"]["krwPerUsdt"]}


def parse_response(resp):
    """MCP 응답(텍스트 블록 목록·문자열·dict)을 가능한 한 dict 로 푼다."""
    if isinstance(resp, dict) and "content" in resp:
        resp = resp["content"]
    if isinstance(resp, list):
        texts = [b.get("text", "") for b in resp if isinstance(b, dict)]
        resp = "\n".join(texts) if texts else resp
    if isinstance(resp, str):
        try:
            return json.loads(resp)
        except ValueError:
            return {"_text": resp}
    return resp if isinstance(resp, dict) else {"_raw": resp}


def dig(obj, *keys):
    """중첩된 응답 어디에 있든 첫 번째로 찾은 키 값을 돌려준다."""
    if isinstance(obj, dict):
        for k in keys:
            if k in obj and obj[k] is not None and not isinstance(obj[k], (dict, list)):
                return obj[k]
        for v in obj.values():
            r = dig(v, *keys)
            if r is not None:
                return r
    elif isinstance(obj, list):
        for v in obj:
            r = dig(v, *keys)
            if r is not None:
                return r
    return None
