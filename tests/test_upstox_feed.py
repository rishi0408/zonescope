"""Upstox feed against a fake client shaped like Upstox's documented responses."""
import threading
from datetime import date, datetime, timedelta

import pytest

from app.config import Settings
from app.feeds import upstox as up
from app.feeds.upstox import UpstoxFeed, build_universe, parse_candles
from app.market_time import IST, OPEN, at
from app.store import Store

TODAY = date(2026, 12, 2)            # Wednesday
LIVE = datetime(2026, 12, 2, 10, 2, 30, tzinfo=IST)
MS = lambda d: int(at(d, OPEN).replace(hour=15, minute=30).timestamp() * 1000)

INSTRUMENTS = [
    {"segment": "NSE_FO", "instrument_type": "FUT", "underlying_type": "EQUITY", "underlying_symbol": "SBIN",
     "underlying_key": "NSE_EQ|INE062A01020", "instrument_key": "NSE_FO|1", "expiry": MS(TODAY)},
    {"segment": "NSE_FO", "instrument_type": "FUT", "underlying_type": "EQUITY", "underlying_symbol": "SBIN",
     "underlying_key": "NSE_EQ|INE062A01020", "instrument_key": "NSE_FO|2", "expiry": MS(date(2026, 12, 29))},
    {"segment": "NSE_FO", "instrument_type": "FUT", "underlying_type": "EQUITY", "underlying_symbol": "SBIN",
     "underlying_key": "NSE_EQ|INE062A01020", "instrument_key": "NSE_FO|3", "expiry": MS(date(2027, 1, 25))},
    {"segment": "NSE_FO", "instrument_type": "FUT", "underlying_type": "EQUITY", "underlying_symbol": "M&M",
     "underlying_key": "NSE_EQ|INE101A01026", "instrument_key": "NSE_FO|4", "expiry": MS(date(2026, 12, 29))},
    {"segment": "NSE_FO", "instrument_type": "FUT", "underlying_type": "INDEX", "underlying_symbol": "NIFTY",
     "underlying_key": "NSE_INDEX|Nifty 50", "instrument_key": "NSE_FO|5", "expiry": MS(date(2026, 12, 29))},
    {"segment": "NSE_FO", "instrument_type": "CE", "underlying_type": "EQUITY", "underlying_symbol": "SBIN",
     "underlying_key": "NSE_EQ|INE062A01020", "instrument_key": "NSE_FO|6", "expiry": MS(date(2026, 12, 29))},
]


def iso(dt):
    return dt.isoformat()


class FakeUpstox:
    def __init__(self, token, now=LIVE):
        self.token = token
        self.now = now
        self.calls = []

    def instruments(self):
        self.calls.append("instruments")
        return INSTRUMENTS

    def quotes(self, keys):
        self.calls.append(("quotes", len(keys)))
        data = {}
        for k in keys:
            if k.startswith("NSE_EQ"):
                data["NSE_EQ:" + k] = {"instrument_token": k, "last_price": 105.0, "net_change": 4.0,
                                       "ohlc": {"open": 101.0}, "average_price": 103.0, "volume": 900000, "oi": 0}
            elif k.startswith("NSE_FO"):
                data["NSE_FO:" + k] = {"instrument_token": k, "last_price": 105.5, "oi": 1_100_000}
            else:
                data["NSE_INDEX:Nifty 50"] = {"instrument_token": k, "last_price": 24500.0, "net_change": 50.0}
        return data

    def intraday(self, key, minutes=5):
        self.calls.append(("intraday", key))
        rows, t, p = [], at(TODAY, OPEN), 101.0
        while t <= self.now:
            rows.append([iso(t), p, p + 0.5, p - 0.2, p + 0.3, 500, 0])
            p += 0.3
            t += timedelta(minutes=5)
        return list(reversed(rows))                   # Upstox returns newest first

    def historical(self, key, unit, interval, to_date, from_date):
        self.calls.append(("historical", key, unit, to_date, from_date))
        if unit == "days":
            rows, d = [], from_date
            while d <= to_date:
                if d.weekday() < 5:
                    oi = 1_000_000 if key.startswith("NSE_FO") else 0
                    rows.append([iso(at(d, OPEN).replace(hour=0, minute=0)), 100, 102, 99, 101, 1e5, oi])
                d += timedelta(days=1)
            return list(reversed(rows))
        return []


def make(tmp_path, now=LIVE, token="t" * 60, client=None):
    s = Settings(mode="upstox", upstox_access_token=token, cache_dir=tmp_path)
    store = Store(s)
    fake = client or FakeUpstox(token, now)
    feed = UpstoxFeed(s, store, client_factory=lambda tok: fake, clock=lambda: now)
    store.feed = feed
    return s, store, feed, fake


@pytest.fixture(autouse=True)
def no_throttle(monkeypatch):
    monkeypatch.setattr(up, "CANDLE_GAP", 0)


def test_universe_uses_nearest_stock_future_not_expiring_today():
    assert build_universe(INSTRUMENTS, TODAY) == [
        ("M&M", "NSE_EQ|INE101A01026", "NSE_FO|4"),
        ("SBIN", "NSE_EQ|INE062A01020", "NSE_FO|2"),
    ]


def test_parse_candles_sorts_oldest_first_with_ist_dates():
    rows = [["2026-12-02T09:20:00+05:30", 2, 3, 1, 2.5, 10, 7], ["2026-12-02T09:15:00+05:30", 1, 2, 0.5, 1.5, 20, 0]]
    out = parse_candles(rows)
    assert [b.o for _, b, _ in out] == [1, 2]
    assert out[0][0] == TODAY and out[1][2] == 7


def test_boot_loads_history_quotes_and_board(tmp_path):
    _, store, feed, fake = make(tmp_path)
    assert feed.boot(fake, threading.Event())
    assert store.meta.notes == []
    assert (store.meta.loading_done, store.meta.loading_total) == (2, 2)
    sbin = store.stocks["SBIN"]
    assert sbin.prev_close == 101 and sbin.prev_high == 102 and len(sbin.daily) > 50
    assert sbin.prev_oi == 1_000_000 and sbin.oi == 1_100_000
    assert sbin.ltp == 105.0 and sbin.vwap == 103.0 and sbin.day_open == 101.0
    assert len(sbin.builder.closed) == 9 and sbin.builder.partial is not None   # 09:15..09:55 closed, 10:00 forming
    assert store.index.ltp == 24500.0 and store.index.prev_close == 24450.0
    assert ("quotes", 5) in fake.calls                    # 2 stocks + 2 futures + NIFTY in one request
    snap = store.compute()
    assert snap["counts"]["total"] == 2
    assert snap["status"]["label"].endswith("· Upstox")
    d = store.detail("SBIN")
    assert d["row"]["buildup"] == "Long build-up"         # price up, OI up


def test_daily_history_is_cached_per_session(tmp_path):
    _, store, feed, fake = make(tmp_path)
    feed.boot(fake, threading.Event())
    first = sum(1 for c in fake.calls if c[0] == "historical")
    fake.calls.clear()
    _, store2, feed2, fake2 = make(tmp_path, client=fake)
    feed2.boot(fake, threading.Event())
    assert first == 4 and sum(1 for c in fake.calls if isinstance(c, tuple) and c[0] == "historical") == 0
    assert "instruments" not in fake.calls                # universe cached for the day too


def test_live_quotes_build_the_forming_bar(tmp_path):
    _, store, feed, fake = make(tmp_path)
    feed.boot(fake, threading.Event())
    feed.apply_quotes({"x": {"instrument_token": "NSE_EQ|INE062A01020", "last_price": 108.0, "net_change": 7.0,
                             "ohlc": {"open": 101.0}, "average_price": 104.0, "volume": 950000}})
    sbin = store.stocks["SBIN"]
    assert sbin.ltp == 108.0 and sbin.builder.partial.c == 108.0 and sbin.builder.partial.h >= 108.0


def test_refresh_bars_covers_board_and_rotates_the_rest(tmp_path):
    _, store, feed, fake = make(tmp_path)
    feed.boot(fake, threading.Event())
    store.compute()
    fake.calls.clear()
    feed.refresh_bars(fake, threading.Event())
    fetched = [c[1] for c in fake.calls if c[0] == "intraday"]
    assert set(fetched) == {"NSE_EQ|INE062A01020", "NSE_EQ|INE101A01026"}   # both are on the board


def test_previous_session_uses_historical_minutes(tmp_path):
    sat = datetime(2026, 12, 5, 11, 0, tzinfo=IST)        # Saturday: show Friday
    _, store, feed, fake = make(tmp_path, now=sat)
    feed.boot(fake, threading.Event())
    assert store.session_date == date(2026, 12, 4)
    assert any(c[0] == "historical" and c[2] == "minutes" for c in fake.calls if isinstance(c, tuple))
    assert not any(c[0] == "intraday" for c in fake.calls if isinstance(c, tuple))
    assert feed.status()["state"] == "weekend"


def test_pre_open_quotes_do_not_overwrite_yesterday(tmp_path):
    pre = datetime(2026, 12, 2, 9, 5, tzinfo=IST)
    _, store, feed, fake = make(tmp_path, now=pre)
    feed.boot(fake, threading.Event())
    assert store.session_date == date(2026, 12, 1)
    assert store.stocks["SBIN"].ltp != 105.0              # quote price ignored before 09:15


def test_missing_token_explains_setup(tmp_path):
    _, store, feed, _ = make(tmp_path, token="")
    feed.start()
    assert "UPSTOX_ACCESS_TOKEN" in store.meta.notes[0].text


def test_rejected_token_shows_a_note(tmp_path):
    class Rejecting(FakeUpstox):
        def quotes(self, keys):
            raise up.AuthError("Invalid token")

    _, store, feed, _ = make(tmp_path, client=Rejecting("x"))
    feed.start()
    feed._thread.join(timeout=10)
    assert "rejected the access token" in store.meta.notes[0].text


def test_client_builds_documented_urls(monkeypatch):
    seen = []

    class Resp:
        def __init__(self, body):
            self.body = body

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self, *a):
            return self.body

    def fake_urlopen(req, timeout=0):
        seen.append((req.full_url, req.get_header("Authorization")))
        return Resp(b'{"status":"success","data":{"candles":[]}}')

    monkeypatch.setattr(up, "urlopen", fake_urlopen)
    c = up.UpstoxClient("abc")
    c.intraday("NSE_EQ|INE062A01020", 5)
    c.historical("NSE_EQ|INE062A01020", "days", 1, date(2026, 12, 1), date(2026, 8, 3))
    c.quotes(["NSE_EQ|INE062A01020", "NSE_INDEX|Nifty 50"])
    assert seen[0] == ("https://api.upstox.com/v3/historical-candle/intraday/NSE_EQ%7CINE062A01020/minutes/5", "Bearer abc")
    assert seen[1][0] == "https://api.upstox.com/v3/historical-candle/NSE_EQ%7CINE062A01020/days/1/2026-12-01/2026-08-03"
    assert seen[2][0] == "https://api.upstox.com/v2/market-quote/quotes?instrument_key=NSE_EQ%7CINE062A01020,NSE_INDEX%7CNifty+50"


def test_post_close_candles_are_dropped(tmp_path):
    after = datetime(2026, 12, 2, 16, 0, tzinfo=IST)
    _, store, feed, fake = make(tmp_path, now=after)
    rows = fake.intraday("x")                                  # 09:15 .. 15:55 from the fake
    assert any(r[0].startswith("2026-12-02T15:35") for r in rows)
    fake.intraday = lambda key, minutes=5: rows
    bars = feed._intraday(fake, "NSE_EQ|INE062A01020", TODAY)
    assert len(bars) == 75
    assert datetime.fromtimestamp(bars[-1].t, IST).strftime("%H:%M") == "15:25"
