"""Live NSE data from Zerodha Kite Connect (read-only: never places or changes orders).

* Stocks: every underlying that has an NFO stock future, matched to its NSE equity.
* Open interest: the nearest stock future that does not expire today.
* History: up to 400 days of daily candles (ADR, previous close, 52-week range, returns;
  only the last 80 bars stay in memory) and today's 5-minute candles, loaded at
  ~2.5 requests/s to stay under Kite's 3/s limit, with daily candles cached per session.
  Earlier sessions' intraday candles aren't fetched here, so 15- and 60-minute readings
  start from today's bars.
* Live: KiteTicker in FULL mode (price, volume, VWAP, OHLC, OI, top-5 depth); ticks build
  the 5-minute bars. At 09:15 the previous session rolls into history without new downloads.
"""
from __future__ import annotations

import json
import logging
import threading
import time
from datetime import date, datetime, timedelta

from ..market_time import (CLOSE, IST, OPEN, at, is_trading_day, market_status,
                           session_date_for)
from ..indicators import history_stats
from ..models import INDICES, Bar
from ..store import bars_vwap, parse_depth, quote_range
from ..universe import INDEX_FUT_NAMES, sector_of

log = logging.getLogger("zonescope.kite")

REQ_PER_SEC = 2.5


# ------------------------------------------------------------------ access token

def _token_path(cache_dir):
    return cache_dir / "kite_token.json"


def save_token(cache_dir, access_token: str) -> None:
    cache_dir.mkdir(parents=True, exist_ok=True)
    path = _token_path(cache_dir)
    path.write_text(json.dumps({"access_token": access_token, "saved_at": datetime.now(IST).isoformat()}))
    path.chmod(0o600)


def clear_token(cache_dir) -> None:
    try:
        _token_path(cache_dir).unlink()
    except FileNotFoundError:
        pass


def load_token(cache_dir, now: datetime | None = None) -> str | None:
    """Kite access tokens expire around 06:00 IST every morning."""
    try:
        data = json.loads(_token_path(cache_dir).read_text())
        saved = datetime.fromisoformat(data["saved_at"])
    except (FileNotFoundError, KeyError, ValueError):
        return None
    now = now or datetime.now(IST)
    cutoff = at(now.date(), datetime.strptime("06:00", "%H:%M").time())
    if now < cutoff:
        cutoff -= timedelta(days=1)
    return data.get("access_token") if saved >= cutoff else None


# ------------------------------------------------------------------ helpers

def _to_bar(row: dict) -> Bar:
    dt = row["date"]
    if isinstance(dt, str):
        dt = datetime.fromisoformat(dt)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=IST)
    return Bar(int(dt.timestamp()), float(row["open"]), float(row["high"]), float(row["low"]),
               float(row["close"]), float(row.get("volume") or 0))


def _row_date(row: dict) -> date:
    dt = row["date"]
    if isinstance(dt, str):
        dt = datetime.fromisoformat(dt)
    if dt.tzinfo is not None:
        dt = dt.astimezone(IST)
    return dt.date()


def _is_token_error(exc: Exception) -> bool:
    return type(exc).__name__ == "TokenException"


class KiteFeed:
    mode = "kite"

    def __init__(self, settings, store, client_factory=None, ticker_factory=None, clock=None):
        self.s = settings
        self.store = store
        self._client_factory = client_factory
        self._ticker_factory = ticker_factory
        self._clock = clock or (lambda: datetime.now(IST))
        self.tokens: dict[int, tuple[str, str]] = {}     # token -> (kind, symbol)
        self.ticker = None
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._last_req = 0.0
        self._booted = False

    # -------------------------------------------------------------- feed protocol

    def now(self) -> datetime:
        return self._clock()

    def status(self) -> dict:
        st = market_status(self.now())
        if self.store.session_date:
            st["session_date"] = self.store.session_date.isoformat()
        return st

    def pump(self) -> None:
        now = self.now()
        ts = now.timestamp()
        today = now.date()
        with self.store.lock:
            for st in self.store.stocks.values():
                st.builder.roll(ts)
            sd = self.store.session_date
        # 09:15 on a trading day: yesterday's board becomes history, today starts fresh.
        if (self._booted and sd and sd < today and is_trading_day(today)
                and at(today, OPEN) <= now < at(today, CLOSE)):
            log.info("Session open: rolling %s into history", sd)
            self.store.roll_session(today)

    def start(self) -> None:
        if not self.s.kite_api_key:
            self.store.set_note("Kite mode needs KITE_API_KEY and KITE_API_SECRET in .env (then restart).")
            return
        token = self.s.kite_access_token or load_token(self.s.cache_dir)
        if not token:
            self.store.set_note("Log in to Kite to load market data.", login=True)
            return
        self._launch(token)

    def restart(self, access_token: str) -> None:
        self.stop()
        self._launch(access_token)

    def stop(self) -> None:
        self._stop.set()
        kt, self.ticker = self.ticker, None
        if kt is not None:
            try:
                from twisted.internet import reactor
                if reactor.running:
                    reactor.callFromThread(kt.close)
                else:
                    kt.close()
            except Exception:  # noqa: BLE001
                pass

    # -------------------------------------------------------------- boot

    def _launch(self, token: str) -> None:
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._boot, args=(token, self._stop), daemon=True, name="kite-boot")
        self._thread.start()

    def _client(self):
        if self._client_factory:
            return self._client_factory(self.s.kite_api_key)
        from kiteconnect import KiteConnect
        return KiteConnect(api_key=self.s.kite_api_key)

    def _boot(self, token: str, stop: threading.Event) -> None:
        try:
            self.store.set_note("Connecting to Kite…")
            kite = self._client()
            kite.set_access_token(token)
            kite.profile()                       # fails fast on an expired token
            now = self.now()
            sd = session_date_for(now)
            universe, index_token = self._universe(kite, now.date())
            if not universe:
                self.store.set_note("Kite returned no F&O stocks. Check the API subscription.")
                return
            self.store.reset(sd)
            tokens: dict[int, tuple[str, str]] = {}
            for sym, eq_tok, fut_tok in universe:
                self.store.new_stock(sym, sector_of(sym), token=eq_tok, fut_token=fut_tok)
                tokens[eq_tok] = ("eq", sym)
                tokens[fut_tok] = ("fut", sym)
            if index_token:
                tokens[index_token] = ("index", "NIFTY")
            for iid, tok in getattr(self, "_index_tokens", {}).items():
                tokens.setdefault(tok, ("index", iid))
            self.tokens = tokens
            self.store.set_note(None)
            self._booted = True
            self._start_ticker(token)
            self._load_history(kite, sd, universe, index_token, stop)
        except Exception as exc:  # noqa: BLE001
            if _is_token_error(exc):
                clear_token(self.s.cache_dir)
                self.store.set_note("Kite session expired. Log in again.", login=True)
            else:
                log.exception("Kite boot failed")
                self.store.set_note(f"Kite error: {exc}")

    def _universe(self, kite, today: date):
        best: dict[str, tuple[date, int]] = {}
        for r in kite.instruments("NFO"):
            if r.get("segment") != "NFO-FUT" or r.get("instrument_type") != "FUT":
                continue
            name = r.get("name")
            if not name or name in INDEX_FUT_NAMES:
                continue
            exp = r.get("expiry")
            if isinstance(exp, str):
                exp = date.fromisoformat(exp)
            if isinstance(exp, datetime):
                exp = exp.date()
            if exp is None or exp <= today:        # skip a contract expiring today
                continue
            if name not in best or exp < best[name][0]:
                best[name] = (exp, int(r["instrument_token"]))
        eq: dict[str, int] = {}
        index_token = None
        by_name = {kite_sym: iid for iid, (_, _, kite_sym) in INDICES.items()}
        self._index_tokens = {}
        for r in kite.instruments("NSE"):
            if r.get("segment") == "NSE" and r.get("instrument_type") == "EQ":
                eq[r["tradingsymbol"]] = int(r["instrument_token"])
            elif r.get("tradingsymbol") in by_name:
                self._index_tokens[by_name[r["tradingsymbol"]]] = int(r["instrument_token"])
                if r["tradingsymbol"] == "NIFTY 50":
                    index_token = int(r["instrument_token"])
        universe = sorted((n, eq[n], tok) for n, (_, tok) in best.items() if n in eq)
        return universe, index_token

    # -------------------------------------------------------------- history

    def _throttle(self) -> None:
        wait = self._last_req + 1.0 / REQ_PER_SEC - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        self._last_req = time.monotonic()

    def _hist(self, kite, token, frm, to, interval, oi=False) -> list[dict]:
        for attempt in range(3):
            self._throttle()
            try:
                return kite.historical_data(token, frm, to, interval, oi=oi) or []
            except Exception as exc:  # noqa: BLE001
                if _is_token_error(exc):
                    raise
                log.warning("historical_data %s %s failed (%s), retrying", token, interval, exc)
                time.sleep(1 + attempt)
        return []

    def _daily(self, kite, sym: str, token: int, sd: date) -> tuple[list[Bar], dict]:
        """(last 80 daily bars, stats from up to a year of them), cached per session."""
        path = self.s.cache_dir / "daily" / sd.isoformat() / f"{sym.replace('&', '_')}.json"
        if path.exists():
            try:
                data = json.loads(path.read_text())
                if isinstance(data, dict):          # older files (a bare list) are fetched again
                    return [Bar(*row) for row in data["daily"]], data["stats"]
            except (ValueError, TypeError, KeyError):
                pass
        rows = self._hist(kite, token, at(sd - timedelta(days=400), OPEN), at(sd - timedelta(days=1), CLOSE), "day")
        full = [_to_bar(r) for r in rows if _row_date(r) < sd]
        bars, stats = full[-80:], history_stats(full)
        if bars:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps({"daily": [[b.t, b.o, b.h, b.l, b.c, b.v] for b in bars], "stats": stats}))
        return bars, stats

    def _load_history(self, kite, sd: date, universe, index_token, stop: threading.Event) -> None:
        total = len(universe)
        self.store.set_loading(0, total)
        session_end = at(sd, CLOSE)
        if index_token:
            rows = self._hist(kite, index_token, at(sd - timedelta(days=10), OPEN), session_end, "day")
            before = [r for r in rows if _row_date(r) < sd]
            same = [r for r in rows if _row_date(r) == sd]
            with self.store.lock:
                if before:
                    self.store.index.prev_close = float(before[-1]["close"])
                if same and self.store.index.ltp is None:
                    self.store.index.ltp = float(same[-1]["close"])
        for i, (sym, eq_tok, fut_tok) in enumerate(universe):
            if stop.is_set():
                return
            daily, stats = self._daily(kite, sym, eq_tok, sd)
            now = self.now()
            intraday: list[Bar] = []
            if now >= at(sd, OPEN):
                rows = self._hist(kite, eq_tok, at(sd, OPEN), min(now, session_end), "5minute")
                intraday = [_to_bar(r) for r in rows if _row_date(r) == sd]
            fut_rows = self._hist(kite, fut_tok, at(sd - timedelta(days=12), OPEN), session_end, "day", oi=True)
            prev_oi = last_oi = None
            for r in fut_rows:
                if _row_date(r) < sd and r.get("oi"):
                    prev_oi = float(r["oi"])
                elif _row_date(r) == sd and r.get("oi"):
                    last_oi = float(r["oi"])
            self._apply_history(sym, daily, intraday, prev_oi, last_oi, now.timestamp(), stats)
            self.store.set_loading(i + 1, total)

    def _apply_history(self, sym, daily, intraday, prev_oi, last_oi, now_ts, stats=None) -> None:
        closed = [b for b in intraday if b.t + 300 <= now_ts]
        partial = intraday[-1] if intraday and intraday[-1].t + 300 > now_ts else None
        with self.store.lock:
            st = self.store.stocks.get(sym)
            if st is None:
                return
            st.daily = daily[-80:]
            if stats:
                st.stats = stats
            if daily:
                st.prev_close, st.prev_high, st.prev_low = daily[-1].c, daily[-1].h, daily[-1].l
            st.builder.seed(closed, partial)
            bars = st.builder.closed + ([st.builder.partial] if st.builder.partial else [])
            if bars:
                if st.ltp is None:
                    st.ltp = bars[-1].c
                if st.day_open is None:
                    st.day_open = bars[0].o
                if st.vwap is None:
                    st.vwap = bars_vwap(bars)
            st.prev_oi = prev_oi
            if st.oi is None:
                st.oi = last_oi

    # -------------------------------------------------------------- live ticks

    def _start_ticker(self, token: str) -> None:
        if self._ticker_factory:
            kt = self._ticker_factory(self.s.kite_api_key, token)
        else:
            from kiteconnect import KiteTicker
            kt = KiteTicker(self.s.kite_api_key, token)
        subs = list(self.tokens)

        def on_connect(ws, _resp):
            ws.subscribe(subs)
            ws.set_mode(ws.MODE_FULL, subs)

        def on_ticks(_ws, ticks):
            try:
                self.apply_ticks(ticks)
            except Exception:  # noqa: BLE001
                log.exception("tick handling failed")

        def on_error(_ws, code, reason):
            log.warning("ticker error %s %s", code, reason)

        kt.on_connect = on_connect
        kt.on_ticks = on_ticks
        kt.on_error = on_error
        self.ticker = kt
        if self._ticker_factory:
            kt.connect(threaded=True)
            return
        from twisted.internet import reactor
        if reactor.running:
            reactor.callFromThread(kt.connect)
        else:
            kt.connect(threaded=True)

    def apply_ticks(self, ticks: list[dict]) -> None:
        now = self.now()
        status = market_status(now)
        live = status["live"]
        # Before 09:15 on a trading day the board shows yesterday; ignore pre-open prices.
        accept_prices = status["state"] != "pre-open"
        with self.store.lock:
            for tk in ticks:
                ref = self.tokens.get(tk.get("instrument_token"))
                if ref is None:
                    continue
                kind, sym = ref
                if kind == "index":
                    ix = self.store.indices.get(sym)
                    if ix is not None and accept_prices and tk.get("last_price"):
                        ohlc = tk.get("ohlc") or {}
                        ix.on_price(float(tk["last_price"]), ohlc.get("high"), ohlc.get("low"))
                        if ohlc.get("open"):
                            ix.day_open = float(ohlc["open"])
                        if ohlc.get("close") and ix.prev_close is None:
                            ix.prev_close = float(ohlc["close"])
                        if live:
                            ix.builder.on_tick(now.timestamp(), float(tk["last_price"]), None)
                    continue
                st = self.store.stocks.get(sym)
                if st is None:
                    continue
                if kind == "fut":
                    if tk.get("oi"):
                        st.oi = float(tk["oi"])
                        if live:
                            st.record_oi(now.timestamp(), self.store.session_open)
                    if tk.get("last_price") and accept_prices:
                        st.fut_ltp = float(tk["last_price"])
                    continue
                price = tk.get("last_price")
                if not price or not accept_prices:
                    continue
                st.ltp = float(price)
                ohlc = tk.get("ohlc") or {}
                if ohlc.get("open"):
                    st.day_open = float(ohlc["open"])
                rng = quote_range(ohlc)
                if rng:
                    st.day_range = rng
                if tk.get("average_traded_price"):
                    st.vwap = float(tk["average_traded_price"])
                if tk.get("total_buy_quantity") and tk.get("total_sell_quantity"):
                    st.book_buy = float(tk["total_buy_quantity"])
                    st.book_sell = float(tk["total_sell_quantity"])
                if tk.get("volume_traded"):
                    st.volume = float(tk["volume_traded"])
                book = parse_depth(tk.get("depth"))
                if book is not None:
                    st.depth = book
                if live:
                    ts = tk.get("exchange_timestamp") or tk.get("last_trade_time")
                    ts = ts.timestamp() if isinstance(ts, datetime) else now.timestamp()
                    st.builder.on_tick(ts, float(price), tk.get("volume_traded"))
