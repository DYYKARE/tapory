"""Small in-memory sliding-window rate limiter.

Per process: fine for the single-worker deployment in docker-compose. With several
workers or replicas each keeps its own counters; swap this for Redis then.
"""


import threading
import time
from collections import defaultdict, deque

from fastapi import HTTPException, status

from .config import settings

_MAX_WINDOW = 3600
_SWEEP_AT = 10_000


class RateLimiter:

    def __init__(self) -> None:
        self._hits = dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def _prune(self, key: str, window: float, now: float) -> deque[float]:
        q = self._hits[key]
        while q and q[0] <= now - window:
            q.popleft()
        return q

    def count(self, key: str, window: float) -> int:
        with self._lock:
            return len(self._prune(key, window, time.monotonic()))

    def record(self, key: str) -> None:
        with self._lock:
            self._hits[key].append(time.monotonic())

    def hit(self, key: str, limit: int, window: float) -> int | None:
        """Count one request. Returns None if allowed, else seconds until it would be."""
        with self._lock:
            now = time.monotonic()
            if len(self._hits) > _SWEEP_AT:
                for k in [k for k, q in self._hits.items() if not q or q[-1] <= now - _MAX_WINDOW]:
                    del self._hits[k]
            q = self._prune(key, window, now)
            if len(q) >= limit:
                return max(1, int(q[0] + window - now) + 1)
            q.append(now)
            return None

    def reset(self, key: str) -> None:
        with self._lock:
            self._hits.pop(key, None)

    def clear(self) -> None:
        with self._lock:
            self._hits.clear()


limiter = RateLimiter()

def too_many(retry_after: int) -> HTTPException:
    return HTTPException(
        status.HTTP_429_TOO_MANY_REQUESTS,
        "Too many requests, slow down.",
        headers={"Retry-After": str(retry_after)},
    )

def enforce(key: str, limit: int, window: float) -> None:
    if not settings.rate_limit_enabled:
        return
    retry = limiter.hit(key, limit, window)
    if retry is not None:
        raise too_many(retry)
