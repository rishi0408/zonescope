"""Live NSE data from Upstox, free, with a read-only Analytics Token (valid one year).

* Stocks: every underlying with an NSE stock future in Upstox's public instrument
  list, linked to its NSE equity. OI comes from the nearest future that does not
  expire today.
* History, once per session and cached: up to 400 days of daily candles in one call
  (ADR, previous close and previous-day high/low, plus 52-week high/low, returns and
  long averages, kept as a few numbers; only the last 80 bars stay in memory) and the
  nearest future's daily OI.
* Earlier sessions' 5-minute candles (for 15- and 60-minute readings): one call per
  stock after boot, a few each loop pass and never during a bar refresh, cached.
* Live: a Full Market Quote call every few seconds for all stocks and futures (price,
  day open, VWAP, volume, OI, the top 5 bid/ask levels and the day's circuit band). Those samples build the forming 5-minute bar. After
  each 5-minute close the exchange's own 5-minute candles replace the sampled bars:
  every time for the stocks on the board, and a third of the rest each time.
* Indices: NIFTY 50, NIFTY BANK, FIN SERVICE, MID SELECT and INDIA VIX ride the same
  quote calls; their candles are fetched like a stock's.
* Option chains: only when someone opens a view that needs one (see chains.py).
* Budget: each Upstox API allows 2,000 calls per 30 minutes. This uses about 720
  quote calls and about 650 candle calls per 30 minutes while the market is open, plus
  about 220 candle calls once per session for the earlier-session candles, and every
  call goes through the board's RateBudget (budget.py).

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
from datetime import time as dtime
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen

from .. import instruments
from ..indicators import history_stats, regroup_closes
from ..market_time import (CLOSE, IST, OPEN, SESSION_MINUTES, at, is_trading_day, market_status,
                           session_date_for, session_open_epoch)
from ..models import INDICES, Bar
from ..store import MTF_KEEP, bars_vwap, parse_depth, quote_range
from ..universe import sector_of
from .chains import Busy

log = logging.getLogger("zonescope.upstox")

API = "https://api.upstox.com"
INSTRUMENTS_URL = "https://assets.upstox.com/market-quote/instruments/exchange/NSE.json.gz"
INDEX_KEY = "NSE_INDEX|Nifty 50"
CANDLE_GAP = 0.2         # seconds between candle requests: 5/s, well under 50/s and 500/min
QUOTE_BATCH = 250        # keys per quote request (Upstox allows 500; smaller keeps URLs short)
OFF_HOURS_QUOTES = 900   # seconds between quote polls while the market is closed
DAILY_DAYS = 400         # calendar days of daily candles: a year of sessions plus room for holidays
MTF_DAYS = 12            # calendar days of earlier 5-minute candles (about 8 sessions)
MTF_PER_PASS = 4         # stocks handled per loop pass by the slow earlier-candle fetch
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

    def option_chain(self, key: str, expiry: str) -> list:
        data = self._get("/v2/option/chain", {"instrument_key": key, "expiry_date": expiry})
        return data if isinstance(data, list) else []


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
        m = re.fullmatch(r"(?:universe-|instruments-)?(\d{4}-\d{2}-\d{2})(?:\.json)?", p.name)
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
    chain_simulated = False

    def __init__(self, settings, store, client_factory=None, clock=None):
        self.s = settings
        self.store = store
        self._client_factory = client_factory or UpstoxClient
        self._clock = clock or (lambda: datetime.now(IST))
        self.keys: dict[str, tuple[str, str]] = {}      # instrument key -> (kind, symbol)
        self.universe: list[tuple[str, str, str]] = []
        self.instr: instruments.Instruments | None = None
        self.client = None
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._booted = False
        self._last_req = 0.0
        self._rotate = 0
        self._mtf_pending: list[tuple[str, str]] = []    # (symbol, equity key) still to fetch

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
            self.client = client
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
        index_keys = self.instr.index_keys if self.instr else {i: k for i, (_, k, _) in INDICES.items()}
        for iid in INDICES:
            keys[index_keys.get(iid) or INDICES[iid][1]] = ("index", iid)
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
                    self.refresh_index_bars(client, stop)
                    next_bars = self._next_bar_refresh()
                elif not live:
                    next_bars = self._next_bar_refresh()
                if self._mtf_pending and not (live and self.now().timestamp() >= next_bars):
                    self.load_mtf_step(client, stop)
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
        path = self._cache_dir() / f"instruments-{today.isoformat()}.json"
        self.instr = instruments.load(today, client.instruments, path)
        return self.instr.universe

    # -------------------------------------------------------------- option chains (chains.py calls these)

    def options_meta(self):
        return self.instr if self._booted else None

    def fetch_chain(self, symbol: str, key: str, expiry: str) -> list:
        client = self.client
        if client is None:
            raise UpstoxError("not connected yet")
        budget = self.store.budget
        if not budget.try_acquire("chain"):
            raise Busy()
        try:
            return client.option_chain(key, expiry)
        except RateLimited:
            budget.penalize("chain")
            raise

    def fetch_option_bars(self, key: str, sd: date) -> list[tuple[int, float, float, float]]:
        """One option contract's 5-minute (time, close, volume, open interest) in session sd."""
        client = self.client
        if client is None:
            raise UpstoxError("not connected yet")
        if sd == self.now().date():
            rows = self._candle(client.intraday, key, 5)
        else:
            rows = self._candle(client.historical, key, "minutes", 5, sd, sd)
            if not any(d == sd for d, _, _ in parse_candles(rows)):
                # Upstox publishes a finished session's 5-minute candles hours after the close;
                # its 30-minute candles come first, so use those until then.
                rows = self._candle(client.historical, key, "minutes", 30, sd, sd)
        end = session_open_epoch(sd) + SESSION_MINUTES * 60
        return [(b.t, b.c, b.v, float(oi or 0)) for d, b, oi in parse_candles(rows) if d == sd and b.t < end]

    # -------------------------------------------------------------- quotes

    def poll_quotes(self, client) -> None:
        keys = list(self.keys)
        budget = self.store.budget
        for i in range(0, len(keys), QUOTE_BATCH):
            budget.acquire("quote", self._stop)
            try:
                data = client.quotes(keys[i:i + QUOTE_BATCH])
            except RateLimited:
                budget.penalize("quote")
                raise
            self.apply_quotes(data)

    def apply_quotes(self, data: dict) -> None:
        now = self.now()
        status = market_status(now)
        live = status["live"]
        # Before 09:15 the board shows the last session. Until the 09:00 pre-open auction the
        # quotes still hold that session's close (with its change), so they're used; during the
        # auction they hold today's indicative prices, so they're ignored. A quote with no change
        # at all may already have been reset for the new day, so it's skipped too.
        settled = status["state"] != "pre-open"
        before_auction = not settled and now.astimezone(IST).time() < PREOPEN_AUCTION
        store = self.store
        with store.lock:
            for v in data.values():
                ref = self.keys.get(v.get("instrument_token"))
                if ref is None:
                    continue
                kind, sym = ref
                ltp = v.get("last_price")
                net = v.get("net_change")
                accept = settled or (before_auction and bool(net))
                if kind == "index":
                    ix = store.indices.get(sym)
                    if ix is not None and accept and ltp:
                        ohlc = v.get("ohlc") or {}
                        ix.on_price(float(ltp), _f(ohlc.get("high")), _f(ohlc.get("low")))
                        if ohlc.get("open"):
                            ix.day_open = float(ohlc["open"])
                        if net is not None:
                            ix.prev_close = float(ltp) - float(net)
                        if live:
                            ix.builder.on_tick(now.timestamp(), float(ltp), None)
                    continue
                st = store.stocks.get(sym)
                if st is None:
                    continue
                if kind == "fut":
                    if v.get("oi"):
                        st.oi = float(v["oi"])
                        if live:
                            st.record_oi(now.timestamp(), store.session_open)
                    if ltp and accept:
                        st.fut_ltp = float(ltp)
                    continue
                if not ltp or not accept:
                    continue
                st.ltp = float(ltp)
                day_open = (v.get("ohlc") or {}).get("open")
                if day_open:
                    st.day_open = float(day_open)
                rng = quote_range(v.get("ohlc"))
                if rng:
                    st.day_range = rng
                if v.get("average_price"):
                    st.vwap = float(v["average_price"])
                if v.get("total_buy_quantity") and v.get("total_sell_quantity"):
                    st.book_buy = float(v["total_buy_quantity"])
                    st.book_sell = float(v["total_sell_quantity"])
                if v.get("volume"):
                    st.volume = float(v["volume"])
                book = parse_depth(v.get("depth"))
                if book is not None:
                    st.depth = book
                lo, hi = _f(v.get("lower_circuit_limit")), _f(v.get("upper_circuit_limit"))
                if lo and hi:                                 # Upstox sends these as float32 noise
                    st.circuit = (round(lo, 2), round(hi, 2))
                if st.prev_close is None and net is not None:
                    st.prev_close = float(ltp) - float(net)
                if live:
                    st.builder.on_tick(now.timestamp(), float(ltp), v.get("volume"))

    # -------------------------------------------------------------- candles

    def _candle(self, fn, *args) -> list:
        wait = self._last_req + CANDLE_GAP - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        self.store.budget.acquire("candle", self._stop)
        self._last_req = time.monotonic()
        try:
            return fn(*args)
        except RateLimited:
            self.store.budget.penalize("candle")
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
        """(last 80 daily bars, previous futures OI, stats from up to a year of bars), cached per session."""
        path = self._cache_dir() / sd.isoformat() / f"{sym.replace('&', '_')}.json"
        if path.exists():
            try:
                data = json.loads(path.read_text())
                if "stats" in data:          # files from before the yearly stats are fetched again
                    return [Bar(*row) for row in data["daily"]], data.get("prev_oi"), data["stats"]
            except (ValueError, TypeError, KeyError):
                pass
        rows = parse_candles(self._candle(client.historical, eq, "days", 1, sd - timedelta(days=1),
                                          sd - timedelta(days=DAILY_DAYS)))
        full = [b for d, b, _ in rows if d < sd]
        stats = history_stats(full)
        daily = full[-80:]
        frows = parse_candles(self._candle(client.historical, fut, "days", 1, sd, sd - timedelta(days=12)))
        prev_oi = next((float(oi) for d, _, oi in reversed(frows) if d < sd and oi), None)
        if daily:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps({"daily": [[b.t, b.o, b.h, b.l, b.c, b.v] for b in daily],
                                        "prev_oi": prev_oi, "stats": stats}))
        return daily, prev_oi, stats

    # -------------------------------------------------------------- earlier sessions' 5-minute closes

    def _mtf_cached(self, client, sym: str, eq: str, sd: date) -> dict:
        """Closes of 5-, 15- and 60-minute bars from the sessions before sd, oldest first."""
        path = self._cache_dir() / sd.isoformat() / "_mtf" / f"{sym.replace('&', '_')}.json"
        if path.exists():
            try:
                return json.loads(path.read_text())
            except ValueError:
                pass
        rows = parse_candles(self._candle(client.historical, eq, "minutes", 5, sd - timedelta(days=1),
                                          sd - timedelta(days=MTF_DAYS)))
        by_day: dict[date, list[Bar]] = {}
        for d, b, _ in rows:
            if d < sd:
                by_day.setdefault(d, []).append(b)
        mtf = {"c5": [], "c15": [], "c60": []}
        for d in sorted(by_day):
            t0 = session_open_epoch(d)
            bars = [b for b in by_day[d] if t0 <= b.t < t0 + SESSION_MINUTES * 60]
            mtf["c5"] += [b.c for b in bars]
            mtf["c15"] += regroup_closes(bars, t0, 15)
            mtf["c60"] += regroup_closes(bars, t0, 60)
        mtf = {k: v[-MTF_KEEP[k]:] for k, v in mtf.items()}
        if mtf["c5"]:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(mtf))
        return mtf

    def load_mtf_step(self, client, stop: threading.Event) -> None:
        """Fetch a few stocks' earlier-session candles (the slow pass after boot)."""
        sd = self.store.session_date
        for _ in range(MTF_PER_PASS):
            if stop.is_set() or not self._mtf_pending or sd is None:
                return
            sym, eq = self._mtf_pending.pop(0)
            mtf = self._mtf_cached(client, sym, eq, sd)
            with self.store.lock:
                st = self.store.stocks.get(sym)
                if st is not None and mtf.get("c5"):
                    st.mtf = mtf

    def _index_keys(self) -> dict[str, str]:
        return {sym: key for key, (kind, sym) in self.keys.items() if kind == "index"}

    def _load_index_history(self, client, sd: date, stop: threading.Event) -> None:
        """Daily candles (90 kept, a year's stats; cached per session) and today's 5-minute bars, per index."""
        for iid, key in self._index_keys().items():
            if stop.is_set():
                return
            path = self._cache_dir() / sd.isoformat() / f"_index_{iid}.json"
            daily: list[Bar] = []
            stats: dict = {}
            if path.exists():
                try:
                    data = json.loads(path.read_text())
                    if isinstance(data, dict):          # older files (a bare list) are fetched again
                        daily, stats = [Bar(*row) for row in data["daily"]], data["stats"]
                except (ValueError, TypeError, KeyError):
                    daily = []
            if not daily:
                rows = parse_candles(self._candle(client.historical, key, "days", 1, sd - timedelta(days=1),
                                                  sd - timedelta(days=DAILY_DAYS)))
                full = [b for d, b, _ in rows if d < sd]
                daily, stats = full[-90:], history_stats(full)
                if daily:
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_text(json.dumps({"daily": [[b.t, b.o, b.h, b.l, b.c, b.v] for b in daily],
                                                "stats": stats}))
            self.apply_index_history(iid, daily, self._intraday(client, key, sd), stats)

    def refresh_index_bars(self, client, stop: threading.Event) -> None:
        sd = self.store.session_date
        for iid, key in self._index_keys().items():
            if stop.is_set():
                return
            bars = self._intraday(client, key, sd)
            if bars:
                self.apply_index_history(iid, None, bars)

    def apply_index_history(self, iid: str, daily, intraday: list[Bar], stats: dict | None = None) -> None:
        now_ts = self.now().timestamp()
        closed = [b for b in intraday if b.t + 300 <= now_ts]
        partial = intraday[-1] if intraday and intraday[-1].t + 300 > now_ts else None
        with self.store.lock:
            ix = self.store.indices.get(iid)
            if ix is None:
                return
            if daily:
                ix.daily = daily
                if ix.prev_close is None:
                    ix.prev_close = daily[-1].c
            if stats:
                ix.stats = stats
            if closed or partial:
                ix.builder.seed(closed, partial)
            bars = ix.bars()
            if bars:
                if ix.ltp is None:
                    ix.ltp = bars[-1].c
                if ix.day_open is None:
                    ix.day_open = bars[0].o
                ix.day_high = max([b.h for b in bars] + ([ix.day_high] if ix.day_high else []))
                ix.day_low = min([b.l for b in bars] + ([ix.day_low] if ix.day_low else []))

    def _load_history(self, client, sd: date, stop: threading.Event) -> None:
        self._load_index_history(client, sd, stop)
        total = len(self.universe)
        self.store.set_loading(0, total)
        for i, (sym, eq, fut) in enumerate(self.universe):
            if stop.is_set():
                return
            daily, prev_oi, stats = self._history_cached(client, sym, eq, fut, sd)
            self.apply_history(sym, daily, prev_oi, self._intraday(client, eq, sd), stats)
            self.store.set_loading(i + 1, total)
        self._mtf_pending = [(sym, eq) for sym, eq, _ in self.universe]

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

    def apply_history(self, sym, daily, prev_oi, intraday: list[Bar], stats: dict | None = None) -> None:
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
            if stats:
                st.stats = stats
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


PREOPEN_AUCTION = dtime(9, 0)



def _f(v) -> float | None:
    try:
        return float(v) if v else None
    except (TypeError, ValueError):
        return None
