"""Security helpers: rate limiting and one-time tokens."""

from __future__ import annotations

import secrets
import time


class RateLimiter:
    """Simple sliding-window limiter keyed by client address."""

    def __init__(self, max_requests: int = 60, window_seconds: float = 60.0):
        self.max_requests = max_requests
        self.window = window_seconds
        self._hits: dict[str, list[float]] = {}

    def allow(self, key: str) -> bool:
        now = time.time()
        hits = [t for t in self._hits.get(key, []) if now - t < self.window]
        if len(hits) >= self.max_requests:
            self._hits[key] = hits
            return False
        hits.append(now)
        self._hits[key] = hits
        return True


def new_token() -> str:
    return secrets.token_urlsafe(24)
