"""In-memory market state shared by a feed (writer) and the server (reader)."""
from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass, field
from datetime import date, datetime

from . import engine
from .indicators import regroup_closes
from .bars import BarBuilder
from .config import Settings
from .market_time import IST, at, OPEN, session_open_epoch
from .models import INDICES, Bar, IndexState, Meta, Note, StockInput

log = logging.getLogger("zonescope.store")

MTF_KEEP = {"c5": 100, "c15": 150, "c60": 60}     # earlier-session closes kept per timeframe


@dataclass
class StockState:
    symbol: str
    sector: str
    builder: BarBuilder
    token: int | None = None
    fut_token: int | None = None
    daily: list[Bar] = field(default_factory=list)
    ltp: float | None = None
    day_open: float | None = None
    prev_close: float | None = None
    prev_high: float | None = None
    prev_low: float | None = None
    vwap: float | None = None
    oi: float | None = None
    prev_oi: float | None = None
    book_buy: float | None = None
    book_sell: float | None = None
    volume: float | None = None          # shares traded so far today
    fut_ltp: float | None = None         # nearest future's last price
    oi_bars: list = field(default_factory=list)   # [(5-minute bar start, futures OI at its end)]
    stats: dict = field(default_factory=dict)     # from up to a year of daily bars (indicators.history_stats)
    mtf: dict = field(default_factory=dict)       # earlier sessions' closes: {"c5": [...], "c15": [...], "c60": [...]}
    depth: tuple | None = None                    # top 5 of the order book: ([(price, qty, orders)] bids, asks)
    circuit: tuple | None = None                  # (lower, upper) price band for the day
    day_range: tuple | None = None                # (low, high) so far today, as the exchange reports it

    def record_oi(self, ts: float, session_open: int) -> None:
        """Keep the latest futures OI seen in each 5-minute bar of the session."""
        if self.oi is None or not session_open or ts < session_open:
            return
        bucket = session_open + int((ts - session_open) // 300) * 300
        if self.oi_bars and self.oi_bars[-1][0] == bucket:
            self.oi_bars[-1] = (bucket, self.oi)
        elif not self.oi_bars or self.oi_bars[-1][0] < bucket:
            self.oi_bars.append((bucket, self.oi))

    def to_input(self) -> StockInput:
        p = self.builder.partial
        return StockInput(
            symbol=self.symbol, sector=self.sector, daily=list(self.daily),
            bars=list(self.builder.closed), partial=p.copy() if p else None,
            ltp=self.ltp, day_open=self.day_open, prev_close=self.prev_close,
            prev_high=self.prev_high, prev_low=self.prev_low, vwap=self.vwap,
            oi=self.oi, prev_oi=self.prev_oi, book_buy=self.book_buy, book_sell=self.book_sell,
            volume=self.volume,
        )


def roll_stats(stats: dict, day: Bar) -> dict:
    """Fold a finished session into yearly stats kept in memory (the full year is only re-read at
    the next boot): the 52-week extremes take the new day in; reference closes stay as loaded."""
    if not stats or not stats.get("high_52w"):
        return stats
    out = dict(stats, sessions=stats.get("sessions", 0) + 1)
    if day.h > out["high_52w"]:
        out["high_52w"], out["high_52w_t"] = day.h, day.t
    if day.l < out["low_52w"]:
        out["low_52w"], out["low_52w_t"] = day.l, day.t
    return out


def parse_depth(depth) -> tuple | None:
    """A broker's top-5 book ({"buy": [...], "sell": [...]}, levels with price, quantity, orders;
    Upstox and Kite use the same shape) -> ([(price, qty, orders)] bids best first, asks best first).

    Empty levels (price or quantity 0, as after the close) are dropped; None if both sides are empty.
    """
    if not isinstance(depth, dict):
        return None
    sides = []
    for side in ("buy", "sell"):
        levels = []
        for lv in depth.get(side) or []:
            try:
                p, q = float(lv.get("price") or 0), float(lv.get("quantity") or 0)
            except (TypeError, ValueError, AttributeError):
                continue
            if p > 0 and q > 0:
                levels.append((p, q, int(lv.get("orders") or 0)))
        sides.append(levels)
    return (sides[0], sides[1]) if sides[0] or sides[1] else None


def quote_range(ohlc) -> tuple | None:
    """The exchange's (low, high) for the day from a quote's ohlc, or None if missing or nonsense."""
    if not isinstance(ohlc, dict):
        return None
    try:
        lo, hi = float(ohlc.get("low") or 0), float(ohlc.get("high") or 0)
    except (TypeError, ValueError):
        return None
    return (lo, hi) if 0 < lo <= hi else None


def bars_vwap(bars: list[Bar]) -> float | None:
    vol = sum(b.v for b in bars)
    if vol <= 0:
        return None
    return sum((b.h + b.l + b.c) / 3 * b.v for b in bars) / vol


class Store:
    def __init__(self, settings: Settings):
        self.s = settings
        self.lock = threading.RLock()
        self.stocks: dict[str, StockState] = {}
        self.indices: dict[str, IndexState] = {}
        self.meta = Meta()
        self.session_date: date | None = None
        self.session_open: int = 0
        self.feed = None                       # set by the server
        self.analyses: dict[str, engine.Analysis] = {}
        self.snapshot: dict | None = None
        self.version = 0
        self._prev_ranks: dict = {}
        self._last_ranks: dict = {}
        self._rank_minute: int | None = None
        self._board_cfg = engine.BoardSettings(settings.board_size, settings.picks, settings.sector_cap)
        from .feeds.budget import RateBudget
        self.budget = RateBudget()             # this board's share of Upstox's per-user rate limits
        self.market_cache: tuple[int, dict] | None = None
        self.positioning_cache: tuple[int, dict] | None = None
        self.stocks_cache: tuple[int, dict] | None = None      # stocks.table, per refresh
        self.stocks_static: dict[str, tuple] = {}             # stocks._static, per stock's daily history
        self._fresh_indices()

    @property
    def index(self) -> IndexState:
        """NIFTY 50: the header's reference index."""
        return self.indices["NIFTY"]

    def _fresh_indices(self) -> None:
        self.indices = {iid: IndexState(name=name, id=iid, builder=BarBuilder(self.session_open))
                        for iid, (name, _, _) in INDICES.items()}

    # ------------------------------------------------------------ writers (feeds)

    def reset(self, session_date: date) -> None:
        with self.lock:
            self.stocks.clear()
            self.session_date = session_date
            self.session_open = session_open_epoch(session_date)
            self._fresh_indices()
            self.analyses = {}
            self.market_cache = self.positioning_cache = self.stocks_cache = None
            self.stocks_static = {}
            self._prev_ranks, self._last_ranks, self._rank_minute = {}, {}, None

    def new_stock(self, symbol: str, sector: str, **kw) -> StockState:
        st = StockState(symbol, sector, BarBuilder(self.session_open), **kw)
        with self.lock:
            self.stocks[symbol] = st
        return st

    def set_note(self, text: str | None, login: bool = False) -> None:
        with self.lock:
            self.meta.notes = [Note(text, login)] if text else []

    def set_loading(self, done: int, total: int) -> None:
        with self.lock:
            self.meta.loading_done, self.meta.loading_total = done, total

    def roll_session(self, new_date: date) -> None:
        """Turn the session on screen into history and start a fresh one (used at 09:15)."""
        with self.lock:
            old_open = self.session_open
            self.session_date = new_date
            self.session_open = session_open_epoch(new_date)
            for st in self.stocks.values():
                bars = st.builder.closed + ([st.builder.partial] if st.builder.partial else [])
                if bars:
                    day = Bar(old_open, bars[0].o, max(b.h for b in bars), min(b.l for b in bars),
                              st.ltp or bars[-1].c, sum(b.v for b in bars))
                    st.daily = (st.daily + [day])[-80:]
                    st.prev_close, st.prev_high, st.prev_low = day.c, day.h, day.l
                    st.stats = roll_stats(st.stats, day)
                if st.oi:
                    st.prev_oi = st.oi
                st.builder = BarBuilder(self.session_open)
                st.ltp = st.day_open = st.vwap = st.volume = None
                st.book_buy = st.book_sell = None
                st.oi_bars = []
                st.depth = st.day_range = None
                if bars and st.mtf:                        # today's bars become the earlier-session closes
                    st.mtf = {
                        "c5": (st.mtf.get("c5", []) + [b.c for b in bars])[-MTF_KEEP["c5"]:],
                        "c15": (st.mtf.get("c15", []) + regroup_closes(bars, old_open, 15))[-MTF_KEEP["c15"]:],
                        "c60": (st.mtf.get("c60", []) + regroup_closes(bars, old_open, 60))[-MTF_KEEP["c60"]:],
                    }
            for ix in self.indices.values():
                bars = ix.bars()
                if bars and ix.ltp:
                    day = Bar(old_open, bars[0].o, max(b.h for b in bars), min(b.l for b in bars), ix.ltp, 0)
                    ix.daily = (ix.daily + [day])[-80:]
                    ix.stats = roll_stats(ix.stats, day)
                if ix.ltp:
                    ix.prev_close = ix.ltp
                ix.day_open = ix.day_high = ix.day_low = None
                ix.builder = BarBuilder(self.session_open)
            self._prev_ranks, self._last_ranks, self._rank_minute = {}, {}, None

    # ------------------------------------------------------------ readers (server)

    def compute(self) -> dict:
        feed = self.feed
        if feed is not None:
            feed.pump()
        now: datetime = feed.now() if feed is not None else datetime.now(IST)
        with self.lock:
            inputs = [st.to_input() for st in self.stocks.values()]
            session_open = self.session_open
            session_date = self.session_date
            index = self.index.as_dict()
            indices = [ix.summary() for ix in self.indices.values() if ix.ltp]
            meta = {
                "loading": {"done": self.meta.loading_done, "total": self.meta.loading_total},
                "notes": [{"text": n.text, "login": n.login} for n in self.meta.notes],
            }

        analyses = [engine.analyze(i, session_open, self.s.event_risk_adr, self.s.adr_lookback) for i in inputs]
        minute = int(now.timestamp() // 60)
        if minute != self._rank_minute:
            self._prev_ranks = self._last_ranks
            self._rank_minute = minute
        board = engine.build_board(analyses, self._prev_ranks, self._board_cfg)
        self._last_ranks = board.pop("ranks")

        status = feed.status() if feed is not None else {}
        snapshot = {
            "site": self.s.site,
            "mode": self.s.mode,
            "status": status,
            "asof": int(now.timestamp()),
            "asof_label": now.astimezone(IST).strftime("%H:%M:%S"),
            "session_date": session_date.isoformat() if session_date else None,
            "warming_up": session_open > 0 and now.timestamp() < session_open + 300 and status.get("live", False),
            "index": index,
            "indices": indices,
            "settings": {"board_size": self.s.board_size, "picks": self.s.picks, "sector_cap": self.s.sector_cap},
            **meta,
            **board,
        }
        with self.lock:
            self.analyses = {a.symbol: a for a in analyses}
            self.snapshot = snapshot
            self.version += 1
        return snapshot

    def detail(self, symbol: str) -> dict | None:
        with self.lock:
            a = self.analyses.get(symbol)
            session_open = self.session_open
        if a is None:
            return None
        return engine.detail(a, session_open)

    def funnel(self, sort: str = "score", sector: str | None = None) -> dict:
        if not self.analyses:
            self.compute()
        with self.lock:
            analyses = list(self.analyses.values())
            session_open = self.session_open
            asof = self.snapshot["asof"] if self.snapshot else None
        out = engine.funnel(analyses, sort, sector, self.s.board_size)
        out["t0"] = session_open
        out["asof"] = asof
        return out

    def symbols(self) -> list[str]:
        with self.lock:
            return sorted(self.stocks)

    def index_series(self) -> dict[str, dict]:
        """Each index's summary plus today's 5-minute bars and its usual daily range."""
        with self.lock:
            out = {}
            for iid, ix in self.indices.items():
                d = ix.summary()
                d["bars"] = [[b.t, round(b.c, 2)] for b in ix.bars()]
                d["adr_pct"] = round(ix.adr_pct(), 3) if ix.adr_pct() else None
                out[iid] = d
            return out
