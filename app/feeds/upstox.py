"""Live NSE data from Upstox, free, with a read-only Analytics Token (valid one year).

* Stocks: every underlying with an NSE stock future in Upstox's public instrument
  list, linked to its NSE equity. OI comes from the nearest future that does not
  expire today.
* History, once per session and cached: daily candles (ADR, previous close and
  previous-day high/low) and the nearest future's daily OI.
* Live: a Full Market Quote call every few seconds for all stocks and futures (price,
  day open, VWAP, volume, OI). Those samples build the forming 5-minute bar. After
  each 5-minute close the exchange's own 5-minute candles replace the sampled bars:
  every time for the stocks on the board, and a third of the rest each time.
* Budget: each Upstox API allows 2,000 calls per 30 minutes. This uses about 720
  quote calls and about 600 candle calls per 30 minutes while the market is open.

It only ever sends GET requests. The Analytics Token cannot place or change orders.
"""
from __future__ import annotations

import gzip
import json
import logging
import math
import re
import shutil
import threading
import time
from datetime import date, datetime, timedelta
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen

from ..market_time import (CLOSE, IST, OPEN, SESSION_MINUTES, at, is_trading_day, market_status,
                           session_date_for, session_open_epoch)
from ..models import Bar
from ..store import bars_vwap
from ..universe import sector_of

log = logging.getLogger("zonescope.upstox")

API = "https://api.upstox.com"
INSTRUMENTS_URL = "https://assets.upstox.com/market-quote/instruments/exchange/NSE.json.gz"
INDEX_KEY = "NSE_INDEX|Nifty 50"
CANDLE_GAP = 0.2         # seconds between candle requests: 5/s, well under 50/s and 500/min
QUOTE_BATCH = 250        # keys per quote request (Upstox allows 500; smaller keeps URLs short)
OFF_HOURS_QUOTES = 900   # seconds between quote polls while the market is closed
UA = "ZoneScope/1.0"


class UpstoxError(Exception):
    pass


class AuthError(UpstoxError):
    pass


class RateLimited(UpstoxError):
    pass


class UpstoxClient:
    """Minimal read-only REST client (GET requests only)."""

    def __init__(self, token: str, timeout: float = 20):
        self.token = token
        self.timeout = timeout

    def _get(self, path: str, params: dict | None = None):
        url = API + path + ("?" + urlencode(params, safe=",") if params else "")
        req = Request(url, headers={"Accept": "application/json", "User-Agent": UA,
                                    "Authorization": f"Bearer {self.token}"})
        try:
            with urlopen(req, timeout=self.timeout) as r:
                body = json.load(r)
        except HTTPError as e:
            detail = e.read()[:300].decode("utf-8", "replace")
            if e.code == 401:
                raise AuthError(detail) from None
            if e.code == 429:
                raise RateLimited(detail) from None
            raise UpstoxError(f"HTTP {e.code}: {detail}") from None
        except URLError as e:
            raise UpstoxError(f"network error: {e.reason}") from None
        if body.get("status") != "success":
            raise UpstoxError(str(body.get("errors") or body)[:300])
        return body.get("data")

    def instruments(self) -> list[dict]:
        req = Request(INSTRUMENTS_URL, headers={"User-Agent": UA})   # public file: no token sent
        try:
            with urlopen(req, timeout=90) as r:
                return json.loads(gzip.decompress(r.read()))
        except (HTTPError, URLError) as e:
            raise UpstoxError(f"instrument list download failed: {e}") from None

    def quotes(self, keys: list[str]) -> dict:
        return self._get("/v2/market-quote/quotes", {"instrument_key": ",".join(keys)}) or {}

    def intraday(self, key: str, minutes: int = 5) -> list:
        data = self._get(f"/v3/historical-candle/intraday/{quote(key, safe='')}/minutes/{minutes}")
        return (data or {}).get("candles", [])

    def historical(self, key: str, unit: str, interval: int, to_date: date, from_date: date) -> list:
        data = self._get(f"/v3/historical-candle/{quote(key, safe='')}/{unit}/{interval}/"
                         f"{to_date.isoformat()}/{from_date.isoformat()}")
        return (data or {}).get("candles", [])


# ------------------------------------------------------------------ parsing

def build_universe(rows: list[dict], today: date) -> list[tuple[str, str, str]]:
    """(symbol, equity key, nearest future key) for every stock with NSE futures."""
    best: dict[str, tuple[date, str, str]] = {}
    for r in rows:
        if r.get("segment") != "NSE_FO" or r.get("instrument_type") != "FUT":
            continue
        if r.get("underlying_type") != "EQUITY":
            continue
        sym, eq_key, exp = r.get("underlying_symbol"), r.get("underlying_key"), r.get("expiry")
        if not sym or not eq_key or not exp:
            continue
        exp_d = datetime.fromtimestamp(exp / 1000, IST).date()
        if exp_d <= today:                        # skip a contract expiring today
            continue
        if sym not in best or exp_d < best[sym][0]:
            best[sym] = (exp_d, eq_key, r["instrument_key"])
    return sorted((s, e, f) for s, (_, e, f) in best.items())


def parse_candles(rows) -> list[tuple[date, Bar, float | None]]:
    """Upstox candles [ts, o, h, l, c, v, oi], newest first -> oldest first."""
    out = []
    for c in rows or []:
        dt = datetime.fromisoformat(c[0])
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=IST)
        oi = c[6] if len(c) > 6 else None
        out.append((dt.astimezone(IST).date(),
                    Bar(int(dt.timestamp()), float(c[1]), float(c[2]), float(c[3]), float(c[4]), float(c[5] or 0)),
                    oi))
    out.sort(key=lambda x: x[1].t)
    return out


def prune_cache(folder, today: date, keep_days: int = 7) -> None:
    """Delete cached days older than keep_days (dated files and folders only)."""
    if not folder.is_dir():
        return
    cutoff = today - timedelta(days=keep_days)
    for p in folder.iterdir():
        m = re.fullmatch(r"(?:universe-)?(\d{4}-\d{2}-\d{2})(?:\.json)?", p.name)
        if not m:
            continue
        try:
            if date.fromisoformat(m.group(1)) >= cutoff:
                continue
            shutil.rmtree(p) if p.is_dir() else p.unlink()
        except (ValueError, OSError):
            pass


# ------------------------------------------------------------------ feed

class UpstoxFeed:
    mode = "upstox"

    def __init__(self, settings, store, client_factory=None, clock=None):
        self.s = settings
        self.store = store
        self._client_factory = client_factory or UpstoxClient
        self._clock = clock or (lambda: datetime.now(IST))
        self.keys: dict[str, tuple[str, str]] = {}      # instrument key -> (kind, symbol)
        self.universe: list[tuple[str, str, str]] = []
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._booted = False
        self._last_req = 0.0
        self._rotate = 0

    # -------------------------------------------------------------- feed protocol

    def now(self) -> datetime:
        return self._clock()

    def status(self) -> dict:
        st = market_status(self.now())
        if self.store.session_date:
            st["session_date"] = self.store.session_date.isoformat()
        st["label"] += " · Upstox"
        return st

    def pump(self) -> None:
        now = self.now()
        today = now.date()
        with self.store.lock:
            for st in self.store.stocks.values():
                st.builder.roll(now.timestamp())
            sd = self.store.session_date
        if (self._booted and sd and sd < today and is_trading_day(today)
                and at(today, OPEN) <= now < at(today, CLOSE)):
            log.info("Session open: rolling %s into history", sd)
            self.store.roll_session(today)

    def start(self) -> None:
        if not self.s.upstox_access_token:
            self.store.set_note("Upstox mode needs UPSTOX_ACCESS_TOKEN in .env. "
                                "Save it with: .venv/bin/python tools/set_upstox_token.py")
            return
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, args=(self._stop,), daemon=True, name="upstox")
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    # -------------------------------------------------------------- run

    def _run(self, stop: threading.Event) -> None:
        try:
            client = self._client_factory(self.s.upstox_access_token)
            if self.boot(client, stop):
                self._loop(client, stop)
        except AuthError:
            if self.s.public:
                self.store.set_note("Your Upstox login has ended. Log in again for live data.", login=True)
            else:
                self.store.set_note("Upstox rejected the access token. Generate a new Analytics Token, "
                                    "then click Connect Upstox and paste it.")
        except Exception as exc:  # noqa: BLE001
            log.exception("Upstox feed stopped")
            self.store.set_note(f"Upstox error: {exc}")

    def boot(self, client, stop: threading.Event) -> bool:
        self.store.set_note("Connecting to Upstox…")
        now = self.now()
        sd = session_date_for(now)
        prune_cache(self._cache_dir(), now.date())
        universe = self._load_universe(client, now.date())
        if not universe:
            self.store.set_note("Upstox's instrument list had no stock futures.")
            return False
        self.store.reset(sd)
        keys: dict[str, tuple[str, str]] = {}
        for sym, eq, fut in universe:
            self.store.new_stock(sym, sector_of(sym), token=eq, fut_token=fut)
            keys[eq] = ("eq", sym)
            keys[fut] = ("fut", sym)
        keys[INDEX_KEY] = ("index", "NIFTY 50")
        self.keys, self.universe = keys, universe
        self.poll_quotes(client)                   # also checks the token (401 -> AuthError)
        self.store.set_note(None)
        self._booted = True
        self._load_history(client, sd, stop)
        return True

    def _loop(self, client, stop: threading.Event) -> None:
        next_quote = 0.0
        next_bars = self._next_bar_refresh()
        while not stop.is_set():
            ts = self.now().timestamp()
            live = market_status(self.now())["live"]
            try:
                if ts >= next_quote:
                    self.poll_quotes(client)
                    next_quote = ts + (self.s.upstox_quote_seconds if live else OFF_HOURS_QUOTES)
                if live and ts >= next_bars:
                    self.refresh_bars(client, stop)
                    next_bars = self._next_bar_refresh()
                elif not live:
                    next_bars = self._next_bar_refresh()
            except RateLimited:
                self.store.set_note("Upstox rate limit reached. Pausing for a minute.")
                stop.wait(60)
                self.store.set_note(None)
            except AuthError:
                raise
            except UpstoxError as exc:
                log.warning("Upstox request failed: %s", exc)
                stop.wait(10)
            stop.wait(0.5)

    def _next_bar_refresh(self) -> float:
        """20 seconds after the next 5-minute candle closes."""
        t0 = self.store.session_open
        ts = self.now().timestamp()
        k = max(0, math.floor((ts - t0) / 300)) + 1
        return t0 + k * 300 + 20

    # -------------------------------------------------------------- universe

    def _cache_dir(self):
        return self.s.cache_dir / "upstox"

    def _load_universe(self, client, today: date):
        path = self._cache_dir() / f"universe-{today.isoformat()}.json"
        if path.exists():
            try:
                return [tuple(x) for x in json.loads(path.read_text())]
            except (ValueError, TypeError):
                pass
        universe = build_universe(client.instruments(), today)
        if universe:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(universe))
        return universe

    # -------------------------------------------------------------- quotes

    def poll_quotes(self, client) -> None:
        keys = list(self.keys)
        for i in range(0, len(keys), QUOTE_BATCH):
            self.apply_quotes(client.quotes(keys[i:i + QUOTE_BATCH]))

    def apply_quotes(self, data: dict) -> None:
        now = self.now()
        status = market_status(now)
        live = status["live"]
        accept = status["state"] != "pre-open"   # before 09:15 the board shows yesterday
        store = self.store
        with store.lock:
            for v in data.values():
                ref = self.keys.get(v.get("instrument_token"))
                if ref is None:
                    continue
                kind, sym = ref
                ltp = v.get("last_price")
                net = v.get("net_change")
                if kind == "index":
                    if accept and ltp:
                        store.index.ltp = float(ltp)
                        if net is not None:
                            store.index.prev_close = float(ltp) - float(net)
                    continue
                st = store.stocks.get(sym)
                if st is None:
                    continue
                if kind == "fut":
                    if v.get("oi"):
                        st.oi = float(v["oi"])
                    continue
                if not ltp or not accept:
                    continue
                st.ltp = float(ltp)
                day_open = (v.get("ohlc") or {}).get("open")
                if day_open:
                    st.day_open = float(day_open)
                if v.get("average_price"):
                    st.vwap = float(v["average_price"])
                if v.get("total_buy_quantity") and v.get("total_sell_quantity"):
                    st.book_buy = float(v["total_buy_quantity"])
                    st.book_sell = float(v["total_sell_quantity"])
                if st.prev_close is None and net is not None:
                    st.prev_close = float(ltp) - float(net)
                if live:
                    st.builder.on_tick(now.timestamp(), float(ltp), v.get("volume"))

    # -------------------------------------------------------------- candles

    def _candle(self, fn, *args) -> list:
        wait = self._last_req + CANDLE_GAP - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        self._last_req = time.monotonic()
        try:
            return fn(*args)
        except RateLimited:
            self.store.set_note("Upstox rate limit reached. Pausing for a minute.")
            time.sleep(60)
            self.store.set_note(None)
            return fn(*args)
        except AuthError:
            raise
        except UpstoxError as exc:
            log.warning("candle request failed: %s", exc)
            return []

    def _intraday(self, client, eq_key: str, sd: date) -> list[Bar]:
        if sd == self.now().date():
            rows = self._candle(client.intraday, eq_key, 5)
        else:
            rows = self._candle(client.historical, eq_key, "minutes", 5, sd, sd)
        # Upstox adds post-close candles (15:30, 15:35: closing-price session); keep 09:15-15:25 only.
        end = session_open_epoch(sd) + SESSION_MINUTES * 60
        return [b for d, b, _ in parse_candles(rows) if d == sd and b.t < end]

    def _history_cached(self, client, sym: str, eq: str, fut: str, sd: date):
        path = self._cache_dir() / sd.isoformat() / f"{sym.replace('&', '_')}.json"
        if path.exists():
            try:
                data = json.loads(path.read_text())
                return [Bar(*row) for row in data["daily"]], data.get("prev_oi")
            except (ValueError, TypeError, KeyError):
                pass
        rows = parse_candles(self._candle(client.historical, eq, "days", 1, sd - timedelta(days=1), sd - timedelta(days=120)))
        daily = [b for d, b, _ in rows if d < sd]
        frows = parse_candles(self._candle(client.historical, fut, "days", 1, sd, sd - timedelta(days=12)))
        prev_oi = next((float(oi) for d, _, oi in reversed(frows) if d < sd and oi), None)
        if daily:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps({"daily": [[b.t, b.o, b.h, b.l, b.c, b.v] for b in daily], "prev_oi": prev_oi}))
        return daily, prev_oi

    def _load_history(self, client, sd: date, stop: threading.Event) -> None:
        total = len(self.universe)
        self.store.set_loading(0, total)
        for i, (sym, eq, fut) in enumerate(self.universe):
            if stop.is_set():
                return
            daily, prev_oi = self._history_cached(client, sym, eq, fut, sd)
            self.apply_history(sym, daily, prev_oi, self._intraday(client, eq, sd))
            self.store.set_loading(i + 1, total)

    def refresh_bars(self, client, stop: threading.Event) -> None:
        """Replace sampled bars with the exchange's 5-minute candles."""
        snap = self.store.snapshot or {}
        board = [r["symbol"] for r in snap.get("bullish", []) + snap.get("bearish", [])]
        on_board = set(board)
        others = [s for s, _, _ in self.universe if s not in on_board]
        n = math.ceil(len(others) / 3) if others else 0
        start = self._rotate % max(1, len(others))
        chunk = (others + others)[start:start + n]
        self._rotate += n
        eq_of = {s: e for s, e, _ in self.universe}
        sd = self.store.session_date
        for sym in board + chunk:
            if stop.is_set():
                return
            if sym in eq_of:
                bars = self._intraday(client, eq_of[sym], sd)
                if bars:
                    self.apply_history(sym, None, None, bars)

    def apply_history(self, sym, daily, prev_oi, intraday: list[Bar]) -> None:
        now_ts = self.now().timestamp()
        closed = [b for b in intraday if b.t + 300 <= now_ts]
        partial = intraday[-1] if intraday and intraday[-1].t + 300 > now_ts else None
        with self.store.lock:
            st = self.store.stocks.get(sym)
            if st is None:
                return
            if daily:
                st.daily = daily[-80:]
                st.prev_close, st.prev_high, st.prev_low = daily[-1].c, daily[-1].h, daily[-1].l
            if prev_oi:
                st.prev_oi = prev_oi
            if closed or partial:
                st.builder.seed(closed, partial)
            bars = st.builder.closed + ([st.builder.partial] if st.builder.partial else [])
            if bars:
                if st.ltp is None:
                    st.ltp = bars[-1].c
                if st.day_open is None:
                    st.day_open = bars[0].o
                if st.vwap is None:
                    st.vwap = bars_vwap(bars)
