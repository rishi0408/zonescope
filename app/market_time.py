"""NSE session clock: IST, trading days, holidays and market status."""
from __future__ import annotations

from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")

OPEN = time(9, 15)
CLOSE = time(15, 30)
NOISE_END = time(9, 20)       # strength reading restarts after the opening rush
OR_END = time(9, 30)          # first 15 minutes = opening range
BAR_SECONDS = 300
SESSION_MINUTES = 375

# NSE equity trading holidays, 2026 (weekday closures only).
HOLIDAYS: dict[date, str] = {
    date(2026, 1, 26): "Republic Day",
    date(2026, 3, 3): "Holi",
    date(2026, 3, 26): "Shri Ram Navami",
    date(2026, 3, 31): "Shri Mahavir Jayanti",
    date(2026, 4, 3): "Good Friday",
    date(2026, 4, 14): "Dr. Baba Saheb Ambedkar Jayanti",
    date(2026, 5, 1): "Maharashtra Day",
    date(2026, 5, 28): "Bakri Id",
    date(2026, 6, 26): "Muharram",
    date(2026, 9, 14): "Ganesh Chaturthi",
    date(2026, 10, 2): "Mahatma Gandhi Jayanti",
    date(2026, 10, 20): "Dussehra",
    date(2026, 11, 10): "Diwali-Balipratipada",
    date(2026, 11, 24): "Prakash Gurpurb Sri Guru Nanak Dev",
    date(2026, 12, 25): "Christmas",
}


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
