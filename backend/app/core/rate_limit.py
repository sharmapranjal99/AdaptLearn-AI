"""Small in-memory sliding-window rate limiter used as a FastAPI dependency.

Suitable for a single-process deployment (local / college project). For multi-process
deployments swap the storage for Redis.
"""
from __future__ import annotations

import threading
import time
from collections import defaultdict, deque

from fastapi import Request

from app.core.config import get_settings
from app.core.errors import RateLimitedError


class SlidingWindowLimiter:
    def __init__(self) -> None:
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def check(self, key: str, limit: int, window: float) -> None:
        now = time.monotonic()
        with self._lock:
            q = self._hits[key]
            while q and now - q[0] > window:
                q.popleft()
            if len(q) >= limit:
                retry = int(window - (now - q[0])) + 1
                raise RateLimitedError(
                    f"Too many requests. Try again in {retry} seconds.", details={"retry_after": retry}
                )
            q.append(now)

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


limiter = SlidingWindowLimiter()


def _parse(spec: str) -> tuple[int, float]:
    count, seconds = spec.split("/")
    return int(count), float(seconds)


def _client_key(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def rate_limit(bucket: str):
    """Dependency factory: rate_limit('auth') or rate_limit('ai')."""

    def _dep(request: Request) -> None:
        s = get_settings()
        spec = s.rate_limit_auth if bucket == "auth" else s.rate_limit_ai
        limit, window = _parse(spec)
        auth = request.headers.get("authorization", "")
        key = f"{bucket}:{_client_key(request)}:{auth[-16:]}"
        limiter.check(key, limit, window)

    return _dep
