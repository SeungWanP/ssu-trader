"""
대회 서버 API 클라이언트.

서버 안내문(/api/rules 의 botGuide)을 코드로 옮긴 것:
  ① 토큰은 환경변수 SSU_TOKEN 으로만 받음. 로그에 절대 찍지 않음.
  ② 환전 전에 견적(dryRun) 확인.
  ③ 초당 2건으로 자체 제한, 429 이면 Retry-After 만큼 쉬고 재시도.
  ④ 502·타임아웃이면 주문을 바로 다시 보내지 않고 /api/me 로 체결 여부부터 확인 (이중 주문 방지).
  ⑤ 모르는 필드는 서버가 거부 → 허용 필드만 보냄.
  ⑥ 닉네임이 없으면 주문이 거부됨 → set_nickname 먼저.
"""
from __future__ import annotations

import logging
import os
import threading
import time
from typing import Any

import requests

import config

log = logging.getLogger("ssu")

ORDER_FIELDS = {
    "spot": {"symbol", "side", "qty", "note"},
    "futures": {"symbol", "side", "qty", "marginMode", "leverage", "note"},
    "convert": {"from", "to", "amount", "dryRun", "note"},
    "futuresTransfer": {"asset", "direction", "amount", "note"},
}


def find_records(obj, must=("symbol",)) -> list[dict]:
    """응답 JSON 어디에 있든 symbol 을 가진 dict 목록을 찾아냅니다 (응답 형식이 바뀌어도 동작)."""
    found = []
    if isinstance(obj, list):
        if obj and all(isinstance(x, dict) and all(k in x for k in must) for x in obj):
            return obj
        for x in obj:
            found += find_records(x, must)
    elif isinstance(obj, dict):
        for v in obj.values():
            found += find_records(v, must)
    return found


class OrderUncertain(Exception):
    """주문을 보냈는데 응답을 못 받음 — 체결됐을 수도 있음. 재주문 전에 반드시 확인."""


class RateLimiter:
    def __init__(self, per_sec: float):
        self.min_gap = 1.0 / per_sec
        self.last = 0.0
        self.lock = threading.Lock()

    def wait(self):
        with self.lock:
            gap = time.monotonic() - self.last
            if gap < self.min_gap:
                time.sleep(self.min_gap - gap)
            self.last = time.monotonic()


class Client:
    def __init__(self, token: str | None = None, base_url: str = config.BASE_URL,
                 dry_run: bool = True):
        self.base = base_url.rstrip("/")
        self.token = token or os.environ.get(config.TOKEN_ENV)
        self.dry_run = dry_run
        self.s = requests.Session()
        self.rl = RateLimiter(config.MAX_REQ_PER_SEC)

    # ── 저수준 ──
    def _headers(self, auth: bool) -> dict:
        h = {"accept": "application/json"}
        if auth:
            if not self.token:
                raise RuntimeError(f"토큰이 없습니다. 환경변수 {config.TOKEN_ENV} 를 설정하세요.")
            h[config.AUTH_HEADER] = f"{config.AUTH_PREFIX}{self.token}"
        return h

    def _req(self, method: str, path: str, auth: bool = False, retries: int = 3, **kw) -> Any:
        url = self.base + path
        for attempt in range(retries + 1):
            self.rl.wait()
            r = self.s.request(method, url, headers=self._headers(auth), timeout=10, **kw)
            if r.status_code == 429:
                wait = float(r.headers.get("Retry-After", 1))
                log.warning("429 rate limit → %.1fs 대기", wait)
                time.sleep(wait)
                continue
            if r.status_code >= 500 and method == "GET" and attempt < retries:
                time.sleep(1 + attempt)
                continue
            if not r.ok:
                try:
                    msg = r.json().get("error", r.text)
                except ValueError:
                    msg = r.text
                raise requests.HTTPError(f"{r.status_code} {method} {path}: {msg}", response=r)
            return r.json() if r.content else None
        raise requests.HTTPError(f"재시도 초과: {method} {path}")

    def get(self, key: str, auth: bool = False, **params):
        return self._req("GET", config.ENDPOINTS[key], auth=auth, params=params or None)

    # ── 공개 데이터 ──
    def rules(self):        return self.get("rules")
    def quotes(self):       return self.get("quotes")
    def leaderboard(self):  return self.get("leaderboard")
    def recent_fills(self, limit=40): return self.get("recent_fills", limit=limit)
    def curves(self, hours=24):       return self.get("curves", hours=hours)
    def symbol_stats(self): return self.get("symbol_stats")

    def quote_map(self) -> dict[str, dict]:
        return {q["symbol"]: q for q in self.quotes()}

    # ── 내 계좌 (토큰 필요) ──
    def me(self):       return self.get("me", auth=True)
    def futures(self):  return self.get("futures", auth=True)

    def set_nickname(self, nickname: str):
        return self._req("POST", config.ENDPOINTS["nickname"], auth=True, json={"nickname": nickname})

    def convert_quote(self, frm: str, to: str, amount: float):
        return self._req("POST", config.ENDPOINTS["convert"], auth=True,
                         json={"from": frm, "to": to, "amount": amount, "dryRun": True})

    # ── 주문 ──
    def _post_order(self, key: str, kind: str, body: dict):
        extra = set(body) - ORDER_FIELDS[kind]
        if extra:
            raise ValueError(f"허용되지 않는 필드: {extra}")
        if self.dry_run:
            log.info("[DRY-RUN] %s %s", key, body)
            return {"dryRun": True, **body}
        try:
            self.rl.wait()
            r = self.s.post(self.base + config.ENDPOINTS[key], json=body,
                            headers=self._headers(True), timeout=10)
        except (requests.Timeout, requests.ConnectionError) as e:
            raise OrderUncertain(f"응답 없음: {body} — /api/me 로 체결 여부 확인 후 판단") from e
        if r.status_code == 429:
            time.sleep(float(r.headers.get("Retry-After", 1)))
            return self._post_order(key, kind, body)   # 429 는 서버가 처리 안 한 것이 확실
        if r.status_code in (502, 503, 504):
            raise OrderUncertain(f"{r.status_code}: {body} — /api/me 로 체결 여부 확인 후 판단")
        if not r.ok:
            raise requests.HTTPError(f"{r.status_code} 주문 거부: {r.text}", response=r)
        return r.json()

    def order(self, symbol: str, side: str, qty: float, note: str = ""):
        assert side in ("buy", "sell")
        body = {"symbol": symbol, "side": side, "qty": qty}
        if note:
            body["note"] = note[:100]
        return self._post_order("order", "spot", body)

    def futures_order(self, symbol: str, side: str, qty: float, leverage: int = 1,
                      margin_mode: str = "isolated", note: str = ""):
        body = {"symbol": symbol, "side": side, "qty": qty, "leverage": leverage,
                "marginMode": margin_mode}
        if note:
            body["note"] = note[:100]
        return self._post_order("futures_order", "futures", body)


if __name__ == "__main__":
    # 연결 확인: python api_client.py
    c = Client()
    q = c.quotes()
    print(f"시세 {len(q)}종목 OK — 예: {q[0]['symbol']} {q[0]['price']}")
    if c.token:
        me = c.me()
        print("내 계좌 키:", list(me) if isinstance(me, dict) else type(me))
    else:
        print(f"토큰 없음 — {config.TOKEN_ENV} 설정 시 내 계좌 조회 가능")
