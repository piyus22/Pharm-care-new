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
from collections import defaultdict, deque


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
            hits = self._hits[key]
            while hits and now - hits[0] > self.window:
                hits.popleft()
            if len(hits) >= self.limit:
                return False
            hits.append(now)
            # Keep the table from growing without bound.
            if len(self._hits) > 10_000:
                for stale in [k for k, v in self._hits.items() if not v]:
                    del self._hits[stale]
            return True

    def retry_after(self, key: str) -> int:
        """Seconds until ``key`` may try again."""
        with self._lock:
            hits = self._hits.get(key)
            if not hits:
                return 0
            return max(1, int(self.window - (time.monotonic() - hits[0])))
