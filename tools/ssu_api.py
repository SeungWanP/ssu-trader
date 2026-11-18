"""
대회 서버 REST 클라이언트 (GitHub Actions 처럼 Claude 없이 돌 때 쓴다).

  토큰: 환경변수 SSU_TOKEN (GitHub 저장소 비밀값). 코드·로그에 절대 쓰지 않는다.
  경로 (guide.html): GET /api/me · GET /api/quotes · GET /api/rules · GET /api/leaderboard
                     POST /api/signal {symbol, side, qty, note} · POST /api/convert {from, to, amount, dryRun, note}

시험용
  SSU_FIXTURES=<폴더>  → GET 은 그 폴더의 JSON 을 읽는다 (훅과 같은 규칙: /api/me → api_me.json)
  SSU_SIMULATE=1       → POST 는 서버로 보내지 않고 가짜 체결 응답을 돌려준다
"""
from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from pathlib import Path

BASE = os.environ.get("SSU_BASE_URL", "https://ssu-vibecoding-pnl-rank.lazzy.chat")
_last = [0.0]


class ApiError(Exception):
    def __init__(self, status: int | None, body: str, uncertain: bool = False):
        super().__init__(f"{status}: {body[:300]}")
        self.status, self.body, self.uncertain = status, body, uncertain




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


ROOT_DIR = Path(__file__).resolve().parents[1]


def _throttle():
    rate_wait(ROOT_DIR)                # 훅과 합쳐서 초당 2.5건 (한도 3건)
    _last[0] = time.time()


def _req(method: str, path: str, body: dict | None = None, auth: bool = True):
    fx = os.environ.get("SSU_FIXTURES")
    if fx and method == "GET":
        p = Path(fx) / (path.strip("/").split("?")[0].replace("/", "_") + ".json")
        return json.loads(p.read_text(encoding="utf-8"))
    if method == "POST" and os.environ.get("SSU_SIMULATE"):
        if path == "/api/convert":
            return {"ok": True, "simulated": True, "dryRun": bool(body.get("dryRun")), "from": body["from"],
                    "to": body["to"], "amount": body["amount"], "received": round(float(body["amount"]) / 1350 * 0.9895, 4),
                    "settlesAtKst": "즉시(시험)"}
        return {"ok": True, "simulated": True, "symbol": body.get("symbol"), "side": body.get("side"),
                "qty": body.get("qty"), "fillPrice": None}
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(BASE + path, data=data, method=method,
                                 headers={"accept": "application/json", "content-type": "application/json"})
    if auth:
        tok = os.environ.get("SSU_TOKEN")
        if not tok:
            raise ApiError(None, "SSU_TOKEN 이 없습니다 (GitHub 저장소 Settings → Secrets 에 넣으세요)")
        req.add_header("Authorization", f"Bearer {tok}")
    for attempt in range(3):
        _throttle()
        try:
            with urllib.request.urlopen(req, timeout=15) as r:
                return json.loads(r.read() or b"{}")
        except urllib.error.HTTPError as e:
            txt = e.read().decode("utf-8", "replace")
            if e.code == 429:                                   # 한도 초과 → Retry-After(retryAfterSec) 만큼 쉬고 다시
                wait = e.headers.get("Retry-After")
                try:
                    wait = wait or json.loads(txt).get("retryAfterSec")
                except (ValueError, AttributeError):
                    pass
                time.sleep(float(wait or 2))
                continue
            if e.code >= 500 and method == "POST":              # 502 등: 체결됐을 수도 → 재주문 금지
                raise ApiError(e.code, txt, uncertain=True)
            if e.code >= 500 and attempt < 2:
                time.sleep(2)
                continue
            raise ApiError(e.code, txt)
        except (urllib.error.URLError, TimeoutError) as e:
            if method == "POST":
                raise ApiError(None, f"응답 없음 ({e})", uncertain=True)
            if attempt < 2:
                time.sleep(2)
                continue
            raise ApiError(None, str(e))
    raise ApiError(429, "rate limited")


def get(path: str, auth: bool = True):
    return _req("GET", path, auth=auth)


def post(path: str, body: dict):
    return _req("POST", path, body)
