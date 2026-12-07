"""Option open interest and prices through the day, for the strikes around at-the-money.

For one underlying and expiry, ZoneScope fetches today's 5-minute candles of the calls and
puts at the 4 strikes either side of at-the-money (the 7th candle field is open interest).
From them it builds each strike's OI through the day, the calls-vs-puts totals, and the
at-the-money straddle with its implied volatility. The at-the-money strike is picked bar
by bar from the underlying's price, so it follows the market as it moves.

Like option chains, this is per board (one person's login never serves another), fetched
only while someone is looking, at most 2 underlyings per board, refreshed once after each
5-minute bar closes, and in a background thread so pages never wait on Upstox.
"""
from __future__ import annotations

import logging
import math
import threading
import time
from collections import OrderedDict
from datetime import date, datetime

from .. import options_math as om
from ..market_time import IST, market_status

log = logging.getLogger("zonescope.strikes")

HALF = 4                 # strikes each side of at-the-money
MAX_UNDERLYINGS = 2
FORGET_AFTER = 600.0
CLOSED_TTL = 900.0
RETRY_AFTER = 60.0
PUBLISH_DELAY = 20       # seconds after a bar closes before its candle is asked for


class _Entry:
    __slots__ = ("contracts", "series", "fetched", "asof", "next_bar", "reason", "busy", "next_try", "used")

    def __init__(self):
        self.contracts: list[tuple[float, str | None, str | None]] = []
        self.series: dict[tuple[float, str], list] = {}
        self.fetched = 0.0
        self.asof: int | None = None
        self.next_bar = 0              # epoch: refresh once this bar has closed (+ delay)
        self.reason: str | None = None
        self.busy = False
        self.next_try = 0.0
        self.used = time.monotonic()


def pick_contracts(strikes: list[dict], spot: float, half: int = HALF) -> list[tuple[float, str | None, str | None]]:
    """(strike, call key, put key) for at-the-money and `half` strikes either side."""
    if not strikes or not spot:
        return []
    i = min(range(len(strikes)), key=lambda j: abs(strikes[j]["strike"] - spot))
    window = strikes[max(0, i - half): i + half + 1]
    return [(s["strike"], s["ce"].get("key"), s["pe"].get("key")) for s in window]


def _ffill(points: list, times: list[int]) -> dict[int, tuple]:
    """Carry each contract's last candle forward to every bar time (illiquid strikes skip bars)."""
    out, j, last = {}, 0, None
    for t in times:
        while j < len(points) and points[j][0] <= t:
            last = points[j]
            j += 1
        if last is not None:
            out[t] = last
    return out


def _step(points: list) -> int | None:
    """A series' bar length in seconds (its smallest gap), or None with under two bars."""
    gaps = [b[0] - a[0] for a, b in zip(points, points[1:]) if b[0] > a[0]]
    return min(gaps) if gaps else None


def coarsen(points: list, session_open: int, seconds: int) -> list:
    """5-minute (t, close, volume, oi) bars regrouped into longer bars: last close and OI, summed volume."""
    out: dict[int, tuple] = {}
    for t, c, v, oi in points:
        b = session_open + int((t - session_open) // seconds) * seconds
        prev = out.get(b)
        out[b] = (b, c, (prev[2] if prev else 0) + v, oi)
    return [out[k] for k in sorted(out)]


def same_interval(series: dict, session_open: int) -> dict:
    """If some contracts only have longer candles (Upstox's 30-minute fallback), regroup the rest to match."""
    steps = [st for st in (_step(v) for v in series.values() if v) if st]
    if not steps or not session_open or max(steps) == min(steps):
        return series
    longest = max(steps)
    return {k: (coarsen(v, session_open, longest) if v and (_step(v) or longest) < longest else v) for k, v in series.items()}


def build_series(contracts, series: dict, underlying: list, expiry: date) -> dict:
    """Per-strike OI, calls-vs-puts totals and the moving at-the-money straddle with its IV.

    Bars are the option candles' own times. The underlying price for a bar is the last
    underlying bar that closes by the option bar's close, so a newer index price is never
    paired with an older option price.
    """
    times = sorted({p[0] for pts in series.values() for p in pts})
    filled = {k: _ffill(v, times) for k, v in series.items()}
    interval = min((st for st in (_step(v) for v in series.values() if v) if st), default=300)
    under_pts = sorted(underlying)
    u_i = 0
    strikes_out = []
    for k, _, _ in contracts:
        strikes_out.append({"strike": k,
                            "ce": [[t, c, v, oi] for t, c, v, oi in series.get((k, "ce"), [])],
                            "pe": [[t, c, v, oi] for t, c, v, oi in series.get((k, "pe"), [])]})
    totals, straddle, implied = [], [], []
    spot = None
    for t in times:
        ce = sum(f[t][3] for (k, r), f in filled.items() if r == "ce" and t in f)
        pe = sum(f[t][3] for (k, r), f in filled.items() if r == "pe" and t in f)
        if ce or pe:
            totals.append([t, ce, pe])
        while u_i < len(under_pts) and under_pts[u_i][0] + 300 <= t + interval:
            spot = under_pts[u_i][1]
            u_i += 1
        priced = [k for k, _, _ in contracts if t in filled.get((k, "ce"), {}) and t in filled.get((k, "pe"), {})]
        if not priced:
            continue
        tt = om.years_to_expiry(datetime.fromtimestamp(t + interval, IST), expiry)
        if under_pts and spot:
            f = spot * math.exp(om.RATE * tt)
        else:
            # No underlying bar (Upstox publishes index candles late): read the forward off the
            # options themselves by put-call parity, F = K + (C - P)·e^(rT), median over strikes.
            fwd = sorted(k + (filled[(k, "ce")][t][1] - filled[(k, "pe")][t][1]) * math.exp(om.RATE * tt) for k in priced)
            f = fwd[len(fwd) // 2]
            implied.append([t, round(f, 2)])
        k = min(priced, key=lambda x: abs(x - f * math.exp(-om.RATE * tt)))
        c, p = filled[(k, "ce")][t][1], filled[(k, "pe")][t][1]
        ivs = [x for x in (om.implied_vol(c, f, k, tt, True), om.implied_vol(p, f, k, tt, False)) if x]
        straddle.append([t, k, round(c + p, 2), round(sum(ivs) / len(ivs) * 100, 2) if ivs else None,
                         round(f * math.exp(-om.RATE * tt), 2)])
    return {"strikes": strikes_out, "totals": totals, "straddle": straddle, "implied_forward": implied,
            "interval": int(interval // 60)}


class StrikeService:
    def __init__(self, store, feed, chains, clock=time.monotonic):
        self.store = store
        self.feed = feed
        self.chains = chains
        self._clock = clock
        self._lock = threading.Lock()
        self._cache: OrderedDict[tuple[str, str], _Entry] = OrderedDict()

    def get(self, symbol: str, expiry: str | None = None, wait: bool = False) -> dict:
        """Raises KeyError (no such underlying), ValueError (bad expiry) or ChainUnavailable."""
        d = self.chains.chain(symbol, expiry)
        base = {"symbol": symbol, "expiry": d["expiry"], "expiries": d["expiries"], "simulated": d["simulated"],
                "t0": self.store.session_open, "lot": d["lot"]}
        if not d["available"]:
            return {**base, "state": "unavailable", "reason": d["reason"] or "No option chain yet."}
        spot = (d["summary"] or {}).get("spot")
        pick = pick_contracts(d["strikes"], spot)
        key = (symbol, d["expiry"])
        e = self._entry(key)
        start = False
        with self._lock:
            if self._stale(e, pick):
                e.busy = start = True
        if start:
            if wait:
                self._refresh(e, pick, symbol, d["expiry"])
            else:
                threading.Thread(target=self._refresh, args=(e, pick, symbol, d["expiry"]),
                                 daemon=True, name=f"strikes-{symbol}").start()
        return self._payload(e, base, spot, symbol)

    # ------------------------------------------------------------------ cache

    def _entry(self, key) -> _Entry:
        now = self._clock()
        with self._lock:
            for k in [k for k, e in self._cache.items() if now - e.used > FORGET_AFTER and k != key and not e.busy]:
                del self._cache[k]
            e = self._cache.get(key)
            if e is None:
                e = self._cache[key] = _Entry()
            self._cache.move_to_end(key)
            while len(self._cache) > MAX_UNDERLYINGS:
                old_key = next(iter(self._cache))
                if old_key == key:
                    break
                del self._cache[old_key]
            e.used = now
            return e

    def _stale(self, e: _Entry, pick) -> bool:
        if e.busy or not pick:
            return False
        now = self._clock()
        if now < e.next_try:
            return False
        if not e.series:
            return True
        have = {k for k, _, _ in e.contracts}
        middle = {k for k, _, _ in pick[max(0, len(pick) // 2 - 2): len(pick) // 2 + 3]}
        if not middle <= have:
            return True                              # the market moved away from the strikes we hold
        if market_status(self.feed.now())["live"]:
            return self.feed.now().timestamp() >= e.next_bar + PUBLISH_DELAY
        return now - e.fetched > CLOSED_TTL

    def _refresh(self, e: _Entry, pick, symbol: str, expiry: str) -> None:
        try:
            sd = self.store.session_date
            series, why = {}, None
            for k, ce_key, pe_key in pick:
                for right, key in (("ce", ce_key), ("pe", pe_key)):
                    if not key:
                        continue
                    try:
                        series[(k, right)] = self.feed.fetch_option_bars(key, sd)
                    except Exception as exc:  # noqa: BLE001 — one contract failing keeps the rest
                        name = exc.__class__.__name__
                        why = "Upstox no longer accepts this login" if name == "AuthError" else \
                            f"some option candles could not be fetched ({name})"
                        log.warning("%s %s: %s", symbol, key, exc)
                        if name == "AuthError":
                            break
            series = same_interval(series, self.store.session_open)
            got = sum(1 for v in series.values() if v)
            now_dt = self.feed.now()
            with self._lock:
                if not got:
                    e.reason = why or "Upstox hasn't published 5-minute candles for these options yet."
                    e.next_try = self._clock() + RETRY_AFTER
                    return
                e.series, e.contracts = series, pick
                e.fetched, e.asof = self._clock(), int(now_dt.timestamp())
                so = self.store.session_open
                ts = now_dt.timestamp()
                e.next_bar = so + (int((ts - so) // 300) + 1) * 300 if so and ts >= so else int(ts)
                e.reason = why
        finally:
            with self._lock:
                e.busy = False

    # ------------------------------------------------------------------ output

    def _underlying(self, symbol: str) -> list:
        with self.store.lock:
            ix = self.store.indices.get(symbol)
            if ix is not None:
                bars = ix.bars()
            else:
                st = self.store.stocks.get(symbol)
                bars = (list(st.builder.closed) + ([st.builder.partial] if st.builder.partial else [])) if st else []
            return [(b.t, b.c) for b in bars]

    def _payload(self, e: _Entry, base: dict, spot, symbol: str) -> dict:
        with self._lock:
            series, contracts = dict(e.series), list(e.contracts)
            busy, reason, asof, fetched = e.busy, e.reason, e.asof, e.fetched
        out = {**base, "spot": spot, "asof": asof, "reason": reason, "underlying": [],
               "age": round(self._clock() - fetched, 1) if fetched else None}
        if not series:
            out["state"] = "loading" if busy or not reason else "unavailable"
            return out
        under = self._underlying(symbol)
        out.update(build_series(contracts, series, under, date.fromisoformat(base["expiry"])))
        implied = out.pop("implied_forward")
        out["underlying"] = [[t, round(c, 2)] for t, c in under] or implied
        out["underlying_from"] = "index" if under else ("parity" if implied else None)
        out["state"] = "ready"
        out["refreshing"] = busy
        steps = sorted(k for k, _, _ in contracts)
        out["step"] = min((b - a for a, b in zip(steps, steps[1:])), default=None)
        return out
