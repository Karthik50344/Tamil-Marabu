"""Fixed-window rate limiter. Uses Redis when configured/reachable, otherwise in-process memory."""
import logging
import time
from collections import defaultdict

from fastapi import Request

from app.core.config import get_settings
from app.core.exceptions import RateLimitedError

log = logging.getLogger("app.rate_limit")


class MemoryBackend:
    def __init__(self) -> None:
        self._hits: dict[str, tuple[int, int]] = defaultdict(lambda: (0, 0))

    async def hit(self, key: str, window: int) -> int:
        bucket = int(time.time() // window)
        b, n = self._hits[key]
        n = n + 1 if b == bucket else 1
        self._hits[key] = (bucket, n)
        if len(self._hits) > 50_000:  # crude bound on memory
            self._hits = defaultdict(lambda: (0, 0), {k: v for k, v in self._hits.items() if v[0] == bucket})
        return n

    def reset(self) -> None:
        self._hits.clear()


class RedisBackend:
    def __init__(self, url: str) -> None:
        import redis.asyncio as redis
        self._r = redis.from_url(url, socket_connect_timeout=1, socket_timeout=1)

    async def hit(self, key: str, window: int) -> int:
        k = f"rl:{key}:{int(time.time() // window)}"
        pipe = self._r.pipeline()
        pipe.incr(k)
        pipe.expire(k, window + 1)
        n, _ = await pipe.execute()
        return int(n)


_memory = MemoryBackend()
_redis: RedisBackend | None = None


def reset_rate_limits() -> None:
    _memory.reset()


def client_ip(request: Request) -> str:
    if get_settings().trust_proxy_headers:
        fwd = request.headers.get("x-forwarded-for")
        if fwd:
            return fwd.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


async def check_rate_limit(scope: str, ident: str, limit: int, window: int = 60) -> None:
    global _redis
    s = get_settings()
    if not s.rate_limit_enabled:
        return
    key = f"{scope}:{ident}"
    n: int
    if s.redis_url:
        try:
            _redis = _redis or RedisBackend(s.redis_url)
            n = await _redis.hit(key, window)
        except Exception as exc:  # Redis is optional: degrade to memory.
            log.warning("redis_rate_limit_unavailable", extra={"error": type(exc).__name__})
            n = await _memory.hit(key, window)
    else:
        n = await _memory.hit(key, window)
    if n > limit:
        raise RateLimitedError("Too many requests, please try again later")


def rate_limited(scope: str, per_minute: int | None = None):
    """Dependency factory limiting by client IP."""
    async def dep(request: Request) -> None:
        limit = per_minute or get_settings().rate_limit_auth_per_minute
        await check_rate_limit(scope, client_ip(request), limit)
    return dep
