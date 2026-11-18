"""
서버 규칙과 접속 설정.

시장 규칙은 2026-10-20에 https://ssu-vibecoding-pnl-rank.lazzy.chat/api/rules 에서
가져온 값입니다. 대회 중에 바뀔 수 있으니 `python -m tools.sync_rules`로 다시 받아 확인하세요.
"""
import os

BASE_URL = os.environ.get("SSU_BASE_URL", "https://ssu-vibecoding-pnl-rank.lazzy.chat")

# 토큰은 절대 코드/깃/채팅에 쓰지 말 것 — 환경변수나 .env 로만 넣습니다.
TOKEN_ENV = "SSU_TOKEN"

# 토큰을 어떤 헤더로 보내는지는 서버 문서(/api/docs, 토큰 필요)에서 확인하세요.
# 기본값은 가장 흔한 Bearer 방식입니다.
AUTH_HEADER = os.environ.get("SSU_AUTH_HEADER", "Authorization")
AUTH_PREFIX = os.environ.get("SSU_AUTH_PREFIX", "Bearer ")

# ── 개인 엔드포인트 ───────────────────────────────────────────────
# /api/me, /api/futures, /api/nickname, /api/convert/quote 는 서버 안내문에 나온 경로입니다.
# 주문 경로는 사용 안내(guide.html)의 MCP 도구 ↔ HTTP 대응표에서 확인했습니다.
ENDPOINTS = {
    "me": "/api/me",                      # 내 포트폴리오 (확인됨)
    "futures": "/api/futures",            # 내 선물 현황 (확인됨)
    "nickname": "/api/nickname",          # POST {nickname} (확인됨)
    "convert_quote": "/api/convert/quote",  # 환전 견적 (확인됨)
    "order": os.environ.get("SSU_ORDER_PATH", "/api/signal"),              # 사용 안내 확인
    "futures_order": os.environ.get("SSU_FUTURES_ORDER_PATH", "/api/futures/order"),  # 사용 안내 확인
    "convert": os.environ.get("SSU_CONVERT_PATH", "/api/convert"),         # 사용 안내 확인
    "futures_transfer": "/api/futures/transfer",
    "fx": "/api/fx",
    "health": "/api/health",
    # 공개 (토큰 불필요)
    "rules": "/api/rules",
    "quotes": "/api/quotes",
    "leaderboard": "/api/leaderboard",
    "recent_fills": "/api/recent-fills",
    "symbol_stats": "/api/symbol-stats",
    "curves": "/api/curves",
}

# 서버 안내: 토큰당 초당 3건 초과 시 429 + Retry-After. 여유 있게 초당 2건으로 제한.
MAX_REQ_PER_SEC = 2.0
POLL_SECONDS = 5  # 조회 간격 권장 3~5초

START_KRW = 100_000_000

# ── 시장 규칙 (bps = 0.01%) ──────────────────────────────────────
MARKETS = {
    "crypto": {"currency": "USDT", "fee_bps": 10, "slip_bps": 2, "allow_short": True,
               "lot_step": 0, "hours": "24/7", "periods_per_year": 365},
    "nasdaq": {"currency": "USD", "fee_bps": 5, "slip_bps": 3, "allow_short": True,
               "lot_step": 1, "hours": "09:30-16:00 America/New_York", "periods_per_year": 252},
    "kospi":  {"currency": "KRW", "fee_bps": 15, "slip_bps": 5, "allow_short": False,
               "lot_step": 1, "hours": "09:00-15:30 Asia/Seoul", "periods_per_year": 252},
}

FUTURES = {"taker_bps": 5, "slip_bps": 2, "funding_hours": 8}

# 환전 편도 수수료 (bps). KRW↔USD 는 다음 영업일 09:00 KST 도착.
FX_SPREAD_BPS = {("KRW", "USD"): 90, ("USD", "USDT"): 15, ("KRW", "USDT"): 105}

# 시세가 이 시간(ms)보다 오래되면 서버가 체결을 거부합니다.
QUOTE_STALE_MS = 120_000


def market_of(symbol: str) -> str:
    """종목코드로 시장 추정: 6자리 숫자=코스피, USDT로 끝나면 코인, 그 외 나스닥."""
    if symbol.isdigit() and len(symbol) == 6:
        return "kospi"
    if symbol.endswith("USDT"):
        return "crypto"
    return "nasdaq"
