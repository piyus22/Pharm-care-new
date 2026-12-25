"""Per-client rate limiting for job submission.

Each analysis costs roughly 850 MB of memory and up to several minutes of
CPU. Without a limit, anyone who finds the URL can spend the host's entire
free allowance, or simply keep the queue full.

In memory and per process on purpose, like the job store: no Redis, no
second service, which is what keeps the deployment a single free container.
The cost is that limits reset on restart and are not shared between
instances. With a handful of instances that loosens the limit by a small
constant factor; it does not remove it.
"""

from __future__ import annotations

import threading
import time
from collections import Counter, defaultdict, deque
from contextlib import contextmanager


class RateLimiter:
    """Sliding-window limiter keyed by client address."""

    def __init__(self, limit: int, window_seconds: int = 3600):
        self.limit = limit
        self.window = window_seconds
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def allow(self, key: str) -> bool:
        """Record an attempt; False if ``key`` is over its limit."""
        if self.limit <= 0:
            return True
        now = time.monotonic()
        with self._lock:
            hits = self._recent(key, now)
            if len(hits) >= self.limit:
                return False
            hits.append(now)
            # Keep the table from growing without bound.
            if len(self._hits) > 10_000:
                for k in list(self._hits):
                    if not self._recent(k, now):
                        del self._hits[k]
            return True

    def _recent(self, key: str, now: float) -> deque[float]:
        hits = self._hits[key]
        while hits and now - hits[0] > self.window:
            hits.popleft()
        return hits

    def blocked(self, key: str) -> bool:
        """Whether ``allow`` would refuse, without counting an attempt."""
        with self._lock:
            return (
                self.limit > 0
                and key in self._hits
                and len(self._recent(key, time.monotonic())) >= self.limit
            )

    def retry_after(self, key: str) -> int:
        """Seconds until ``key`` may try again."""
        with self._lock:
            hits = self._hits.get(key)
            if not hits:
                return 0
            return max(1, int(self.window - (time.monotonic() - hits[0])))


class UploadGate:
    """Caps uploads in progress.

    A request thread is held for as long as its upload takes, so a few clients
    sending a byte at a time could otherwise hold every thread there is.
    """

    def __init__(self, total: int = 4, each: int = 2):
        self.total = total
        self.each = each
        self._now: Counter[str] = Counter()
        self._lock = threading.Lock()

    @contextmanager
    def slot(self, key: str):
        """Yields True with a place held, or False when there is none."""
        with self._lock:
            free = self._now.total() < self.total and self._now[key] < self.each
            if free:
                self._now[key] += 1
        try:
            yield free
        finally:
            if free:
                with self._lock:
                    self._now[key] -= 1
                    if not self._now[key]:
                        del self._now[key]
