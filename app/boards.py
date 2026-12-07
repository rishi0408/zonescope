"""A board: one market store, the feed that fills it, and the pages watching it.

On your own computer there is one board. On the public website the demo board is shared
by visitors who haven't logged in, and each logged-in person gets a board of their own,
filled with their own Upstox login, so nobody sees data fetched with someone else's account.
"""
from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass, field
from datetime import datetime

from .config import Settings
from .feeds.chains import ChainService
from .feeds.strikes import StrikeService
from .store import Store

log = logging.getLogger("zonescope.boards")


class Board:
    def __init__(self, settings: Settings, feed_factory, feed=None, keep_warm: bool = False):
        self.settings = settings
        self.store = Store(settings)
        self.feed = feed or feed_factory(settings, self.store)
        self.store.feed = self.feed
        self.chains = ChainService(self.store, self.feed)   # option chains, fetched only when viewed
        self.strikes = StrikeService(self.store, self.feed, self.chains)   # strike OI through the day
        self._factory = feed_factory
        self.subscribers: set[asyncio.Queue] = set()
        self.keep_warm = keep_warm          # compute even when nobody is watching (your own computer)
        self.running = False
        self.next_at = 0.0
        self.computed_at = 0.0
        self.last_seen = time.monotonic()

    def start(self) -> None:
        self.running = True
        self.feed.start()

    def stop(self) -> None:
        self.running = False
        try:
            self.feed.stop()
        except Exception:  # noqa: BLE001
            log.exception("stopping a feed failed")

    def switch(self, settings: Settings) -> None:
        """Swap the data source (or the login behind it) while pages stay connected."""
        self.stop()
        store = self.store
        store.s = settings
        store.set_note(None)
        store.set_loading(0, 0)
        store.snapshot = None              # the next read computes a board from the new source
        self.settings = settings
        self.feed = self._factory(settings, store)
        store.feed = self.feed
        self.chains = ChainService(store, self.feed)
        self.strikes = StrikeService(store, self.feed, self.chains)
        self.start()

    def touch(self) -> None:
        self.last_seen = time.monotonic()

    def interval(self) -> float:
        return self.settings.refresh_interval()

    def due(self, now: float) -> bool:
        return self.running and bool(self.subscribers or self.keep_warm) and now >= self.next_at

    def compute(self) -> dict:
        snap = self.store.compute()
        self.computed_at = time.monotonic()
        return snap

    def snapshot(self) -> dict:
        if self.store.snapshot is None or time.monotonic() - self.computed_at > self.interval():
            return self.compute()
        return self.store.snapshot

    def publish(self, payload: str) -> None:
        for q in list(self.subscribers):
            if q.full():
                q.get_nowait()
            q.put_nowait(payload)


@dataclass
class Account:
    """A person logged in with Upstox on the public website."""
    key: str                      # hash of their Upstox user id (the id itself isn't kept)
    token: str                    # their access token: memory only
    name: str
    expires: datetime
    sids: list[str] = field(default_factory=list)
    board: Board | None = None
