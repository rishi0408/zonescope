"""Keeps one board inside Upstox's rate limits.

Upstox limits each API per user: 50 requests a second, 500 a minute and 2,000 per
30 minutes. ZoneScope tracks its calls per API family ("quote", "candle", "chain") in
sliding windows and uses at most 80% of each limit, leaving room for the person's own
apps. After a 429 (rate limited) that family pauses for a minute.
"""
from __future__ import annotations

import threading
import time
from collections import deque

LIMITS = ((1.0, 50), (60.0, 500), (1800.0, 2000))
SHARE = 0.8


class RateBudget:
    def __init__(self, clock=time.monotonic, share: float = SHARE):
        self._clock = clock
        self._lock = threading.Lock()
        self._windows = [(span, max(1, int(n * share))) for span, n in LIMITS]
        self._calls: dict[str, deque] = {}
        self._paused: dict[str, float] = {}

    def _wait_needed(self, family: str, now: float) -> float:
        """Seconds until one more call fits (0 = now)."""
        until = self._paused.get(family, 0.0)
        if now < until:
            return until - now
        calls = self._calls.setdefault(family, deque())
        longest = self._windows[-1][0]
        while calls and calls[0] <= now - longest:
            calls.popleft()
        wait = 0.0
        for span, cap in self._windows:
            inside = [t for t in calls if t > now - span] if span < longest else calls
            if len(inside) >= cap:
                wait = max(wait, inside[len(inside) - cap] + span - now)
        return wait

    def try_acquire(self, family: str) -> bool:
        """Take a slot if one is free right now; never waits."""
        with self._lock:
            now = self._clock()
            if self._wait_needed(family, now) > 0:
                return False
            self._calls[family].append(now)
            return True

    def acquire(self, family: str, stop: threading.Event | None = None, max_wait: float = 120.0) -> bool:
        """Wait for a slot (background loading). False if stopped or it took too long."""
        deadline = self._clock() + max_wait
        while True:
            with self._lock:
                now = self._clock()
                wait = self._wait_needed(family, now)
                if wait <= 0:
                    self._calls[family].append(now)
                    return True
            if now + wait > deadline:
                return False
            if stop is not None:
                if stop.wait(min(wait, 5.0)):
                    return False
            else:
                time.sleep(min(wait, 5.0))

    def penalize(self, family: str, seconds: float = 60.0) -> None:
        """Upstox said 429: leave this family alone for a while."""
        with self._lock:
            self._paused[family] = self._clock() + seconds

    def paused(self, family: str) -> bool:
        with self._lock:
            return self._clock() < self._paused.get(family, 0.0)

    def used(self, family: str, span: float = 60.0) -> int:
        with self._lock:
            now = self._clock()
            return sum(1 for t in self._calls.get(family, ()) if t > now - span)
