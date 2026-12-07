"""Plain data types shared by the feeds, the store and the engine."""
from __future__ import annotations

from dataclasses import dataclass, field, replace


@dataclass(slots=True)
class Bar:
    t: int          # bar start, epoch seconds
    o: float
    h: float
    l: float
    c: float
    v: float = 0.0

    def as_list(self) -> list:
        return [self.t, round(self.o, 2), round(self.h, 2), round(self.l, 2), round(self.c, 2), int(self.v)]

    def copy(self) -> "Bar":
        return replace(self)


@dataclass
class StockInput:
    """Everything the engine needs for one stock at one moment (a copy, safe to read)."""
    symbol: str
    sector: str
    daily: list[Bar]                 # completed sessions before this one, oldest first
    bars: list[Bar]                  # closed 5-minute bars of this session
    partial: Bar | None              # the 5-minute bar still forming
    ltp: float | None
    day_open: float | None
    prev_close: float | None
    prev_high: float | None = None
    prev_low: float | None = None
    vwap: float | None = None
    oi: float | None = None          # nearest future's open interest now
    prev_oi: float | None = None     # ... at the previous session's close
    book_buy: float | None = None    # total quantity bid in the order book
    book_sell: float | None = None   # total quantity offered
    volume: float | None = None      # shares traded so far today


# The indices ZoneScope follows: id -> (name on screen, Upstox key, Kite trading symbol).
# Upstox keys are checked against the day's instrument list when the feed starts.
INDICES: dict[str, tuple[str, str, str]] = {
    "NIFTY": ("NIFTY 50", "NSE_INDEX|Nifty 50", "NIFTY 50"),
    "BANKNIFTY": ("NIFTY BANK", "NSE_INDEX|Nifty Bank", "NIFTY BANK"),
    "FINNIFTY": ("NIFTY FIN SERVICE", "NSE_INDEX|Nifty Fin Service", "NIFTY FIN SERVICE"),
    "MIDCPNIFTY": ("NIFTY MID SELECT", "NSE_INDEX|NIFTY MID SELECT", "NIFTY MID SELECT"),
    "VIX": ("INDIA VIX", "NSE_INDEX|India VIX", "INDIA VIX"),
}


@dataclass
class IndexState:
    name: str = "NIFTY 50"
    ltp: float | None = None
    prev_close: float | None = None
    id: str = "NIFTY"
    day_open: float | None = None
    day_high: float | None = None
    day_low: float | None = None
    builder: object = None           # BarBuilder for today's 5-minute bars (set by the store)
    daily: list[Bar] = field(default_factory=list)
    stats: dict = field(default_factory=dict)        # from up to a year of daily bars

    def chg(self) -> float | None:
        if self.ltp and self.prev_close:
            return round((self.ltp / self.prev_close - 1) * 100, 2)
        return None

    def as_dict(self) -> dict:
        return {"name": self.name, "ltp": round(self.ltp, 2) if self.ltp else None, "chg": self.chg()}

    def summary(self) -> dict:
        r = lambda v: round(v, 2) if v else None
        return {"id": self.id, "name": self.name, "ltp": r(self.ltp), "chg": self.chg(),
                "prev_close": r(self.prev_close), "open": r(self.day_open),
                "high": r(self.day_high), "low": r(self.day_low)}

    def bars(self) -> list[Bar]:
        b = self.builder
        if b is None:
            return []
        return list(b.closed) + ([b.partial] if b.partial else [])

    def adr_pct(self, lookback: int = 20) -> float | None:
        """Average daily range, % of close, over recent sessions."""
        days = [d for d in self.daily[-lookback:] if d.c]
        if len(days) < 5:
            return None
        return sum((d.h - d.l) / d.c for d in days) / len(days) * 100

    def on_price(self, ltp: float, high: float | None = None, low: float | None = None) -> None:
        self.ltp = ltp
        hi, lo = high or ltp, low or ltp
        self.day_high = hi if self.day_high is None else max(self.day_high, hi)
        self.day_low = lo if self.day_low is None else min(self.day_low, lo)


@dataclass
class Note:
    text: str
    login: bool = False              # show a "Log in to Kite" button


@dataclass
class Meta:
    loading_done: int = 0
    loading_total: int = 0
    notes: list[Note] = field(default_factory=list)
