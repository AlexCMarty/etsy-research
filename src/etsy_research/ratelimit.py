"""A simple token-bucket rate limiter plus a rolling daily cap.

Etsy enforces roughly 10 requests/second and 10,000/day per app. This limiter
blocks (sleeps) just enough to stay under the per-second rate and raises once the
daily cap is hit, so a long enrichment run fails loudly rather than getting 429s.
"""

from __future__ import annotations

import threading
import time


class DailyLimitExceeded(RuntimeError):
    """Raised when the configured per-day request budget is exhausted."""


class RateLimiter:
    def __init__(
        self,
        per_second: float,
        per_day: int,
        *,
        sleep=time.sleep,
        monotonic=time.monotonic,
        wallclock=time.time,
    ) -> None:
        self.per_second = per_second
        self.per_day = per_day
        self._capacity = max(1.0, per_second)
        self._tokens = self._capacity
        self._updated = monotonic()
        self._day = self._today(wallclock())
        self._day_count = 0
        self._lock = threading.Lock()
        self._sleep = sleep
        self._monotonic = monotonic
        self._wallclock = wallclock

    @staticmethod
    def _today(ts: float) -> int:
        return int(ts // 86400)

    def acquire(self) -> None:
        """Block until a request slot is free; raise if the daily cap is reached."""
        with self._lock:
            now_day = self._today(self._wallclock())
            if now_day != self._day:
                self._day = now_day
                self._day_count = 0
            if self._day_count >= self.per_day:
                raise DailyLimitExceeded(
                    f"Reached the configured daily limit of {self.per_day} requests."
                )

            while True:
                now = self._monotonic()
                self._tokens = min(
                    self._capacity, self._tokens + (now - self._updated) * self.per_second
                )
                self._updated = now
                if self._tokens >= 1.0:
                    self._tokens -= 1.0
                    self._day_count += 1
                    return
                self._sleep((1.0 - self._tokens) / self.per_second)
