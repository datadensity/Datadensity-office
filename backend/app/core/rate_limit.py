"""Request rate limits for expensive or abusable routes (plan §11, security; D-034, D-038).

A sliding one-minute window per (rule, key). Two stores:

- `MemoryRateLimiter`: in process. Exact for one API instance; with several,
  each counts on its own.
- `RedisRateLimiter`: shared by every instance (`REDIS_URL`). One atomic Lua
  script per hit. If Redis is unreachable the request is let through and a
  warning is logged: a limiter outage must not lock everyone out of sign-in.

Use as a route dependency:

    @router.post("", dependencies=[RateLimit("copilot", per_minute=20, by="user")])
"""

import hashlib
import logging
import time
import uuid
from collections import defaultdict, deque
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol

from fastapi import Depends, Request, status

from app.core.errors import AppError

logger = logging.getLogger(__name__)

WINDOW_SECONDS = 60.0


class RateLimited(AppError):
    status_code = status.HTTP_429_TOO_MANY_REQUESTS
    code = "rate_limited"

    def __init__(self, retry_after: int) -> None:
        super().__init__(
            f"Too many requests. Try again in {retry_after} seconds.",
            details={"retry_after": retry_after},
        )
        self.headers = {"Retry-After": str(retry_after)}


class RateLimiter(Protocol):
    """Raises RateLimited when `key` has used up `per_minute` hits."""

    async def hit(self, key: str, per_minute: int) -> None: ...

    async def aclose(self) -> None: ...


@dataclass
class MemoryRateLimiter:
    """Shared by every rule in one process; keys are 'rule:who'."""

    enabled: bool = True
    clock: Callable[[], float] = time.monotonic
    _hits: dict[str, deque[float]] = field(default_factory=lambda: defaultdict(deque))

    async def hit(self, key: str, per_minute: int) -> None:
        if not self.enabled:
            return
        now = self.clock()
        hits = self._hits[key]
        while hits and hits[0] <= now - WINDOW_SECONDS:
            hits.popleft()
        if len(hits) >= per_minute:
            raise RateLimited(_retry_after(hits[0], now))
        hits.append(now)
        if len(self._hits) > 50_000:  # forget idle keys
            cutoff = now - WINDOW_SECONDS
            for stale in [k for k, v in self._hits.items() if not v or v[-1] <= cutoff]:
                del self._hits[stale]

    async def aclose(self) -> None:
        return None


# KEYS[1] = window key. ARGV = now (ms), window (ms), limit, member.
# Returns 0 when allowed, else the oldest hit's time (ms) for Retry-After.
_SLIDING_WINDOW = """
redis.call('ZREMRANGEBYSCORE', KEYS[1], '-inf', ARGV[1] - ARGV[2])
if redis.call('ZCARD', KEYS[1]) >= tonumber(ARGV[3]) then
  local oldest = redis.call('ZRANGE', KEYS[1], 0, 0, 'WITHSCORES')
  return tonumber(oldest[2])
end
redis.call('ZADD', KEYS[1], ARGV[1], ARGV[4])
redis.call('PEXPIRE', KEYS[1], ARGV[2])
return 0
"""


class RedisRateLimiter:
    """Sliding window in a Redis sorted set per key, shared by all instances."""

    def __init__(
        self,
        client: Any,  # redis.asyncio.Redis (or a fake with the same API)
        *,
        enabled: bool = True,
        prefix: str = "ledgerpilot:rate:",
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._redis = client
        self._script = client.register_script(_SLIDING_WINDOW)
        self.enabled = enabled
        self._prefix = prefix
        self._clock = clock

    async def hit(self, key: str, per_minute: int) -> None:
        if not self.enabled:
            return
        now_ms = int(self._clock() * 1000)
        window_ms = int(WINDOW_SECONDS * 1000)
        try:
            oldest = await self._script(
                keys=[self._prefix + key],
                args=[now_ms, window_ms, per_minute, f"{now_ms}-{uuid.uuid4().hex[:8]}"],
            )
        except Exception as exc:  # noqa: BLE001 — fail open; see module docstring
            logger.warning("rate limiter unavailable; request allowed", extra={"error": str(exc)})
            return
        if oldest:
            raise RateLimited(_retry_after(int(oldest) / 1000, now_ms / 1000))

    async def ping(self) -> None:
        await self._redis.ping()

    async def aclose(self) -> None:
        await self._redis.aclose()


def build_rate_limiter(redis_url: str | None, *, enabled: bool) -> RateLimiter:
    if not redis_url:
        return MemoryRateLimiter(enabled=enabled)
    from redis.asyncio import Redis

    client = Redis.from_url(redis_url, socket_timeout=1.0, socket_connect_timeout=1.0)
    return RedisRateLimiter(client, enabled=enabled)


def _retry_after(oldest: float, now: float) -> int:
    return max(1, int(oldest + WINDOW_SECONDS - now) + 1)


def client_ip(request: Request) -> str:
    """The client address as the server sees it. Behind a proxy, run uvicorn
    with --proxy-headers and FORWARDED_ALLOW_IPS so this is the real client."""
    return request.client.host if request.client else "unknown"


def RateLimit(rule: str, *, per_minute: int, by: Literal["user", "ip"]):  # noqa: N802 — reads as a declaration
    async def check(request: Request) -> None:
        limiter: RateLimiter = request.app.state.rate_limiter
        who = client_ip(request) if by == "ip" else _session_key(request)
        await limiter.hit(f"{rule}:{who}", per_minute)

    return Depends(check)


def _session_key(request: Request) -> str:
    """Per signed-in session. The key may be stored in Redis, so it is a short
    hash of the cookie, never the cookie or part of it."""
    settings = request.app.state.settings
    token = request.cookies.get(settings.session_cookie_name)
    if not token:
        return f"ip:{client_ip(request)}"
    return "s:" + hashlib.sha256(token.encode()).hexdigest()[:20]
