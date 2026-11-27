"""Sliding-window limiter for failed sign-ins.

In-process memory: it resets when the API restarts and is not shared between
several worker processes (documented limitation; one worker is the supported setup).
"""
from __future__ import annotations

import threading
import time
from collections import deque


class FailureLimiter:
    def __init__(self, max_failures: int, window_sec: float, max_keys: int = 10_000):
        self.max_failures = max_failures
        self.window = window_sec
        self.max_keys = max_keys
        self._fails: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def _prune(self, key: str, now: float) -> deque[float]:
        q = self._fails.get(key, deque())
        while q and q[0] <= now - self.window:
            q.popleft()
        return q

    def retry_after(self, key: str, now: float | None = None) -> int:
        """Seconds until another attempt is allowed (0 = allowed now)."""
        now = time.time() if now is None else now
        with self._lock:
            q = self._prune(key, now)
            if len(q) < self.max_failures:
                return 0
            return max(1, int(q[0] + self.window - now) + 1)

    def fail(self, key: str, now: float | None = None) -> None:
        now = time.time() if now is None else now
        with self._lock:
            if key not in self._fails and len(self._fails) >= self.max_keys:
                # bounded memory: drop the key whose newest failure is oldest
                oldest = min(self._fails, key=lambda k: self._fails[k][-1] if self._fails[k] else 0)
                del self._fails[oldest]
            q = self._prune(key, now)
            q.append(now)
            self._fails[key] = q

    def reset(self, key: str) -> None:
        with self._lock:
            self._fails.pop(key, None)

    def clear(self) -> None:
        with self._lock:
            self._fails.clear()
