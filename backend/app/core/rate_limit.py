import asyncio
from collections import defaultdict, deque
import time
from typing import Deque, Dict, Optional, Tuple

from fastapi import HTTPException, Request, status

from app.core.config import settings


class SlidingWindowRateLimiter:
    """Sliding-window rate limiter supporting Redis with deterministic in-memory fallback."""

    def __init__(self) -> None:
        self._buckets: Dict[str, Deque[float]] = defaultdict(deque)
        self._lock = asyncio.Lock()
        self._redis_client = None
        self._redis_failed_at: Optional[float] = None

    async def _get_redis(self):
        # Avoid hammering unreachable Redis on every request; retry every 30s
        if self._redis_failed_at and (time.monotonic() - self._redis_failed_at) < 30.0:
            return None
        if self._redis_client is None:
            try:
                import redis.asyncio as aioredis
                self._redis_client = aioredis.from_url(settings.REDIS_URL, decode_responses=True, socket_connect_timeout=0.5)
                await self._redis_client.ping()
            except Exception:
                self._redis_client = None
                self._redis_failed_at = time.monotonic()
                return None
        return self._redis_client

    async def check(self, key: str, max_attempts: int, window_seconds: int) -> Tuple[bool, int]:
        """Return (allowed, retry_after_seconds)."""
        redis_cli = await self._get_redis()
        if redis_cli is not None:
            try:
                pipe = redis_cli.pipeline()
                redis_key = f"rl:{key}"
                pipe.incr(redis_key)
                pipe.ttl(redis_key)
                count, ttl = await pipe.execute()
                if count == 1 or ttl < 0:
                    await redis_cli.expire(redis_key, window_seconds)
                    ttl = window_seconds
                if count > max_attempts:
                    return False, max(1, int(ttl))
                return True, 0
            except Exception:
                self._redis_client = None
                self._redis_failed_at = time.monotonic()

        now = time.monotonic()
        cutoff = now - window_seconds
        async with self._lock:
            q = self._buckets[key]
            while q and q[0] < cutoff:
                q.popleft()
            if len(q) >= max_attempts:
                retry_after = max(1, int(window_seconds - (now - q[0])))
                return False, retry_after
            q.append(now)
            return True, 0

    async def reset(self) -> None:
        async with self._lock:
            self._buckets.clear()


rate_limiter = SlidingWindowRateLimiter()


def get_client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    if request.client:
        return request.client.host
    return "unknown"


async def enforce_auth_rate_limit(request: Request, action: str, identifier: str = "") -> None:
    ip = get_client_ip(request)
    key = f"auth:{action}:{ip}:{identifier.lower()}" if identifier else f"auth:{action}:{ip}"
    allowed, retry_after = await rate_limiter.check(
        key=key,
        max_attempts=settings.RATE_LIMIT_AUTH_MAX_ATTEMPTS,
        window_seconds=settings.RATE_LIMIT_AUTH_WINDOW_SECONDS,
    )
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Too many {action} attempts. Please retry in {retry_after} seconds.",
            headers={"Retry-After": str(retry_after)},
        )
