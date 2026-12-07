"""NSE session clock: IST, trading days, holidays and market status."""
from __future__ import annotations

import json
from datetime import date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")

OPEN = time(9, 15)
CLOSE = time(15, 30)
NOISE_END = time(9, 20)       # strength reading restarts after the opening rush
OR_END = time(9, 30)          # first 15 minutes = opening range
BAR_SECONDS = 300
SESSION_MINUTES = 375


def _load_holidays() -> dict[date, str]:
    """NSE trading holidays (weekday closures), from app/data/holidays.json."""
    raw = json.loads((Path(__file__).parent / "data" / "holidays.json").read_text())
    out: dict[date, str] = {}
    for year, days in raw.items():
        if year.startswith("_"):
            continue
        for d, name in days.items():
            out[date.fromisoformat(d)] = name
    return out


HOLIDAYS: dict[date, str] = _load_holidays()
HOLIDAY_YEARS: set[int] = {d.year for d in HOLIDAYS}


def now_ist() -> datetime:
    return datetime.now(IST)


def at(d: date, t: time) -> datetime:
    return datetime.combine(d, t, tzinfo=IST)


def epoch(dt: datetime) -> int:
    return int(dt.timestamp())


def session_open_epoch(d: date) -> int:
    return epoch(at(d, OPEN))


def is_trading_day(d: date) -> bool:
    return d.weekday() < 5 and d not in HOLIDAYS


def previous_trading_day(d: date) -> date:
    d -= timedelta(days=1)
    while not is_trading_day(d):
        d -= timedelta(days=1)
    return d


def next_trading_day(d: date) -> date:
    d += timedelta(days=1)
    while not is_trading_day(d):
        d += timedelta(days=1)
    return d


def expiry_close(d: date) -> datetime:
    """F&O contracts expire at the 15:30 close of their expiry day."""
    return at(d, CLOSE)


def session_date_for(now: datetime) -> date:
    """The session the board should show: today once it has opened, else the last one."""
    d = now.astimezone(IST).date()
    if is_trading_day(d) and now >= at(d, OPEN):
        return d
    return previous_trading_day(d)


def market_status(now: datetime) -> dict:
    now = now.astimezone(IST)
    d = now.date()
    if d in HOLIDAYS:
        state, label = "holiday", f"Market holiday · {HOLIDAYS[d]}"
    elif d.weekday() >= 5:
        state, label = "weekend", "Weekend · market closed"
    elif now < at(d, OPEN):
        state, label = "pre-open", "Opens 09:15 IST"
    elif now < at(d, CLOSE):
        state, label = "open", "Live"
    else:
        state, label = "closed", "Market closed"
    sd = session_date_for(now)
    return {
        "state": state,
        "label": label,
        "live": state == "open",
        "session_date": sd.isoformat(),
    }
