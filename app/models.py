"""Plain data types shared by the feeds, the store and the engine."""
from __future__ import annotations

from dataclasses import dataclass, field, replace


@dataclass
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


@dataclass
class IndexState:
    name: str = "NIFTY 50"
    ltp: float | None = None
    prev_close: float | None = None

    def as_dict(self) -> dict:
        chg = None
        if self.ltp and self.prev_close:
            chg = round((self.ltp / self.prev_close - 1) * 100, 2)
        return {"name": self.name, "ltp": round(self.ltp, 2) if self.ltp else None, "chg": chg}


@dataclass
class Note:
    text: str
    login: bool = False              # show a "Log in to Kite" button


@dataclass
class Meta:
    loading_done: int = 0
    loading_total: int = 0
    notes: list[Note] = field(default_factory=list)
