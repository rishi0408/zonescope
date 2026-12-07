"""Option chains, fetched only when someone is looking, cached per board.

Each board (one per logged-in person, plus the shared demo) has its own ChainService, so
chains fetched with one person's login are never shown to anyone else. A chain is reused
for 20 seconds while the market is open and 15 minutes when it is closed. A chain that
comes back empty or broken never replaces the last good one: that one is shown, marked
stale with the reason, and the next try waits 30, 60, then 120 seconds.
"""
from __future__ import annotations

import logging
import threading
import time
from collections import OrderedDict
from datetime import date

from .. import options_math as om
from ..market_time import CLOSE, at, market_status

log = logging.getLogger("zonescope.chains")

LIVE_TTL = 20.0
CLOSED_TTL = 900.0
MAX_CHAINS = 6
FORGET_AFTER = 600.0
BACKOFF = (30.0, 60.0, 120.0)
MIN_STRIKES_WITH_OI = 10


class ChainUnavailable(Exception):
    """This data source has no option chains (Kite), or not yet (still starting)."""


class Busy(Exception):
    """The rate budget says not now; serve what's cached."""


def parse_chain(rows: list[dict]) -> tuple[float, list[dict]]:
    """Upstox put/call chain rows -> (spot, strikes sorted low to high)."""
    spot = 0.0
    strikes = []
    for r in rows or []:
        try:
            k = float(r["strike_price"])
        except (KeyError, TypeError, ValueError):
            continue
        spot = spot or float(r.get("underlying_spot_price") or 0)
        side = {}
        for name, src in (("ce", r.get("call_options") or {}), ("pe", r.get("put_options") or {})):
            md, gk = src.get("market_data") or {}, src.get("option_greeks") or {}
            side[name] = {
                "key": src.get("instrument_key"), "ltp": _num(md.get("ltp")), "oi": _num(md.get("oi")), "prev_oi": _num(md.get("prev_oi")),
                "volume": _num(md.get("volume")), "bid": _num(md.get("bid_price")), "ask": _num(md.get("ask_price")),
                "iv": _num(gk.get("iv")), "delta": _num(gk.get("delta")), "theta": _num(gk.get("theta")),
                "gamma": _num(gk.get("gamma")), "vega": _num(gk.get("vega")),
            }
        strikes.append({"strike": k, **side})
    strikes.sort(key=lambda s: s["strike"])
    return spot, strikes


def _num(v):
    try:
        return float(v) if v is not None else None
    except (TypeError, ValueError):
        return None


def check_chain(spot: float, strikes: list[dict]) -> str | None:
    """None if the chain looks usable, else why not."""
    if not strikes:
        return "Upstox returned an empty option chain"
    if not spot or spot <= 0:
        return "the option chain had no underlying price"
    with_oi = sum(1 for s in strikes if (s["ce"]["oi"] or 0) > 0 or (s["pe"]["oi"] or 0) > 0)
    if with_oi < min(MIN_STRIKES_WITH_OI, len(strikes)):
        return "the option chain had almost no open interest"
    return None


class _Entry:
    __slots__ = ("spot", "strikes", "summary", "fetched", "asof", "reason", "fails", "next_try", "used", "lock")

    def __init__(self):
        self.spot = 0.0
        self.strikes: list[dict] = []
        self.summary: dict | None = None
        self.fetched = 0.0              # monotonic time of the last good fetch (0 = never)
        self.asof: int | None = None    # wall-clock time of the last good fetch
        self.reason: str | None = None  # why the last try failed
        self.fails = 0
        self.next_try = 0.0
        self.used = time.monotonic()
        self.lock = threading.Lock()


class ChainService:
    def __init__(self, store, feed, clock=time.monotonic):
        self.store = store
        self.feed = feed
        self._clock = clock
        self._lock = threading.Lock()
        self._cache: OrderedDict[tuple[str, str], _Entry] = OrderedDict()

    # -------------------------------------------------------------- what's available

    def meta(self):
        fn = getattr(self.feed, "options_meta", None)
        m = fn() if fn else None
        if m is None:
            if fn is None:
                raise ChainUnavailable("Option chains need Upstox data (or the demo).")
            raise ChainUnavailable("Still loading the instrument list. Try again in a moment.")
        return m

    @property
    def simulated(self) -> bool:
        return bool(getattr(self.feed, "chain_simulated", False))

    def underlyings(self) -> list[str]:
        return sorted(self.meta().options)

    def expiries(self, symbol: str) -> list[str]:
        m = self.meta()
        if symbol not in m.options:
            raise KeyError(symbol)
        now = self.feed.now()
        return m.expiries(symbol, now.date(), now >= at(now.date(), CLOSE))

    # -------------------------------------------------------------- the chain

    def chain(self, symbol: str, expiry: str | None = None, with_strikes: bool = True) -> dict:
        m = self.meta()
        u = m.options.get(symbol)
        if u is None:
            raise KeyError(symbol)
        exps = self.expiries(symbol)
        if not exps:
            raise ChainUnavailable(f"No {symbol} option expiries are trading.")
        expiry = expiry or exps[0]
        if expiry not in exps:
            raise ValueError(expiry)
        entry = self._entry((symbol, expiry))
        self._refresh(entry, symbol, u.key, expiry)
        now_m = self._clock()
        out = {
            "symbol": symbol, "expiry": expiry, "expiries": exps, "lot": u.lot,
            "monthly": expiry in u.monthly, "simulated": self.simulated,
            "asof": entry.asof, "age": round(now_m - entry.fetched, 1) if entry.fetched else None,
            "stale": bool(entry.reason) and entry.fetched > 0, "reason": entry.reason,
            "available": entry.fetched > 0, "summary": entry.summary,
        }
        if with_strikes:
            out["strikes"] = entry.strikes
        return out

    def _entry(self, key: tuple[str, str]) -> _Entry:
        now = self._clock()
        with self._lock:
            for k in [k for k, e in self._cache.items() if now - e.used > FORGET_AFTER and k != key]:
                del self._cache[k]
            e = self._cache.get(key)
            if e is None:
                e = self._cache[key] = _Entry()
            self._cache.move_to_end(key)
            while len(self._cache) > MAX_CHAINS:
                self._cache.popitem(last=False)
            e.used = now
            return e

    def _ttl(self) -> float:
        return LIVE_TTL if market_status(self.feed.now())["live"] else CLOSED_TTL

    def _refresh(self, e: _Entry, symbol: str, key: str, expiry: str) -> None:
        now = self._clock()
        if e.fetched and now - e.fetched < self._ttl():
            return
        if now < e.next_try:
            return
        if not e.lock.acquire(timeout=10):
            return                                  # someone else is fetching it right now
        try:
            if e.fetched and self._clock() - e.fetched < self._ttl():
                return
            try:
                rows = self.feed.fetch_chain(symbol, key, expiry)
                spot, strikes = parse_chain(rows)
                why = check_chain(spot, strikes)
            except Busy:
                e.reason = "ZoneScope is pacing its Upstox requests; showing the last chain"
                e.next_try = self._clock() + 5
                return
            except Exception as exc:  # noqa: BLE001 — any fetch problem keeps the last good chain
                if exc.__class__.__name__ == "AuthError":
                    why = "Upstox no longer accepts this login"
                elif exc.__class__.__name__ == "RateLimited":
                    why = "Upstox's rate limit was reached; pausing option chains for a minute"
                else:
                    why = f"the option chain request failed ({exc.__class__.__name__})"
                log.warning("%s %s chain: %s", symbol, expiry, exc)
            if why:
                e.reason = why
                e.next_try = self._clock() + BACKOFF[min(e.fails, len(BACKOFF) - 1)]
                e.fails += 1
                return
            now_dt = self.feed.now()
            e.spot, e.strikes = spot, strikes
            e.summary = om.summarize(strikes, spot, now_dt, date.fromisoformat(expiry))
            e.fetched, e.asof = self._clock(), int(now_dt.timestamp())
            e.reason, e.fails, e.next_try = None, 0, 0.0
        finally:
            e.lock.release()

    def summary(self, symbol: str) -> dict | None:
        """The nearest expiry's readings for one underlying, or None if there is no chain."""
        try:
            d = self.chain(symbol, with_strikes=False)
        except (ChainUnavailable, KeyError, ValueError):
            return None
        if not d["available"]:
            return None
        return {"symbol": symbol, "expiry": d["expiry"], "stale": d["stale"], **(d["summary"] or {})}
