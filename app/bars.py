"""Builds 5-minute bars from live ticks and merges them with downloaded history."""
from __future__ import annotations

from .models import Bar


class BarBuilder:
    def __init__(self, session_open: int, seconds: int = 300):
        self.t0 = session_open
        self.sec = seconds
        self.closed: list[Bar] = []
        self.partial: Bar | None = None
        self.last_cum: float | None = None   # cumulative day volume at the last tick

    def bucket(self, ts: float) -> int:
        return self.t0 + ((int(ts) - self.t0) // self.sec) * self.sec

    def on_tick(self, ts: float, price: float, cum_volume: float | None = None) -> None:
        if ts < self.t0 or not price:
            return
        vol = 0.0
        if cum_volume is not None:
            if self.last_cum is not None:
                vol = max(0.0, cum_volume - self.last_cum)
            self.last_cum = cum_volume
        b = self.bucket(ts)
        if self.partial is not None and b > self.partial.t:
            self._close_partial()
        if self.partial is None:
            if self.closed and b <= self.closed[-1].t:
                return  # late tick for a bar that has already closed
            self.partial = Bar(b, price, price, price, price, vol)
            return
        p = self.partial
        p.h = max(p.h, price)
        p.l = min(p.l, price)
        p.c = price
        p.v += vol

    def roll(self, now_ts: float) -> None:
        """Close the forming bar once its five minutes are over, even with no new tick."""
        if self.partial is not None and now_ts >= self.partial.t + self.sec:
            self._close_partial()

    def _close_partial(self) -> None:
        self.closed.append(self.partial)
        self.partial = None

    def seed(self, hist_closed: list[Bar], hist_partial: Bar | None) -> None:
        """Merge downloaded history with anything already built from ticks."""
        last_t = hist_closed[-1].t if hist_closed else -1
        merged = list(hist_closed) + [b for b in self.closed if b.t > last_t]
        partial = self.partial
        if hist_partial is not None and (not merged or hist_partial.t > merged[-1].t):
            if partial is not None and partial.t == hist_partial.t:
                partial = Bar(
                    hist_partial.t, hist_partial.o,
                    max(hist_partial.h, partial.h), min(hist_partial.l, partial.l),
                    partial.c, max(hist_partial.v, partial.v),
                )
            elif partial is None or partial.t < hist_partial.t:
                partial = hist_partial
        if partial is not None and merged and partial.t <= merged[-1].t:
            partial = None
        self.closed = merged
        self.partial = partial
