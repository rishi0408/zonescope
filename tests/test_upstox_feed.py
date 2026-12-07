"""Upstox feed against a fake client shaped like Upstox's documented responses."""
import threading
from datetime import date, datetime, timedelta

import pytest

from app import instruments
from app.config import Settings
from app.feeds import demo_market
from app.feeds.chains import ChainService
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
     "underlying_key": "NSE_EQ|INE062A01020", "instrument_key": "NSE_FO|6", "expiry": MS(date(2026, 12, 29)),
     "lot_size": 750, "weekly": False},
    {"segment": "NSE_FO", "instrument_type": "PE", "underlying_type": "INDEX", "underlying_symbol": "NIFTY",
     "underlying_key": "NSE_INDEX|Nifty 50", "instrument_key": "NSE_FO|7", "expiry": MS(date(2026, 12, 8)),
     "lot_size": 75, "weekly": True},
    {"segment": "NSE_FO", "instrument_type": "CE", "underlying_type": "INDEX", "underlying_symbol": "NIFTY",
     "underlying_key": "NSE_INDEX|Nifty 50", "instrument_key": "NSE_FO|8", "expiry": MS(date(2026, 12, 29)),
     "lot_size": 75, "weekly": False},
]

# Index quotes: last price and change from the previous close.
INDEX_PX = {"Nifty 50": (24500.0, 50.0), "Nifty Bank": (52000.0, -120.0), "Nifty Fin Service": (23500.0, 30.0),
            "NIFTY MID SELECT": (12800.0, 12.0), "India VIX": (14.2, -0.3)}


def _base(key):
    if key.startswith("NSE_INDEX"):
        return INDEX_PX[key.split("|", 1)[1]][0] / 100
    return 1.0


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
                name = k.split("|", 1)[1]
                px, net = INDEX_PX[name]
                data["NSE_INDEX:" + name] = {"instrument_token": k, "last_price": px, "net_change": net,
                                             "ohlc": {"open": px - net, "high": px * 1.002, "low": px * 0.995}}
        return data

    def option_chain(self, key, expiry):
        self.calls.append(("chain", key, expiry))
        return demo_market.chain_rows("NIFTY", 24500.0, 0.13, self.now, date.fromisoformat(expiry), 7, 0, 60, True)

    def intraday(self, key, minutes=5):
        self.calls.append(("intraday", key))
        k = _base(key)
        rows, t, p = [], at(TODAY, OPEN), 101.0
        while t <= self.now:
            rows.append([iso(t), p * k, (p + 0.5) * k, (p - 0.2) * k, (p + 0.3) * k, 500, 0])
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
                    k = _base(key)
                    rows.append([iso(at(d, OPEN).replace(hour=0, minute=0)), 100 * k, 102 * k, 99 * k, 101 * k, 1e5, oi])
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
    instruments.clear()                  # the parsed instrument list is shared per day; start each test clean
    yield
    instruments.clear()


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
    assert ("quotes", 9) in fake.calls                    # 2 stocks + 2 futures + 5 indices in one request
    assert sum(1 for c in fake.calls if c[0] == "quotes") == 1
    bank, vix = store.indices["BANKNIFTY"], store.indices["VIX"]
    assert bank.ltp == 52000.0 and bank.prev_close == 52120.0 and bank.chg() < 0
    assert vix.ltp == 14.2 and len(vix.daily) > 50 and vix.adr_pct() is not None
    assert len(store.index.bars()) == 10 and store.index.day_high >= 24500.0
    assert sbin.volume == 900000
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
    assert first == 4 + 5 and sum(1 for c in fake.calls if isinstance(c, tuple) and c[0] == "historical") == 0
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


def test_index_bars_refresh_separately_from_stock_bars(tmp_path):
    _, store, feed, fake = make(tmp_path)
    feed.boot(fake, threading.Event())
    fake.calls.clear()
    feed.refresh_index_bars(fake, threading.Event())
    fetched = {c[1] for c in fake.calls if c[0] == "intraday"}
    assert fetched == {k for k, (kind, _) in feed.keys.items() if kind == "index"} and len(fetched) == 5


def test_option_chain_is_cached_and_checked(tmp_path):
    _, store, feed, fake = make(tmp_path)
    feed.boot(fake, threading.Event())
    feed.client = fake
    clock = [1000.0]
    svc = ChainService(store, feed, clock=lambda: clock[0])
    assert svc.underlyings() == ["NIFTY", "SBIN"]
    assert svc.expiries("NIFTY") == ["2026-12-08", "2026-12-29"]
    fake.calls.clear()
    d = svc.chain("NIFTY")
    assert d["available"] and not d["simulated"] and d["expiry"] == "2026-12-08" and d["lot"] == 75
    s = d["summary"]
    assert 24000 < s["max_pain"] < 25000 and s["pcr"] > 0 and s["range_today"][0] < 24500 < s["range_today"][1]
    clock[0] += 5
    svc.chain("NIFTY")
    assert sum(1 for c in fake.calls if c[0] == "chain") == 1        # inside the 20 s cache
    clock[0] += 25
    svc.chain("NIFTY")
    assert sum(1 for c in fake.calls if c[0] == "chain") == 2
    with pytest.raises(ValueError):
        svc.chain("NIFTY", "2026-12-09")
    with pytest.raises(KeyError):
        svc.chain("TCS")


def test_bad_chain_keeps_the_last_good_one(tmp_path):
    _, store, feed, fake = make(tmp_path)
    feed.boot(fake, threading.Event())
    feed.client = fake
    clock = [1000.0]
    svc = ChainService(store, feed, clock=lambda: clock[0])
    good = svc.chain("NIFTY")["summary"]
    def empty(key, expiry):                              # Upstox sends an empty chain
        fake.calls.append(("chain", key, expiry))
        return []
    fake.option_chain = empty
    clock[0] += 30
    d = svc.chain("NIFTY")
    assert d["available"] and d["stale"] and d["summary"] == good and d["reason"]
    calls = sum(1 for c in fake.calls if c[0] == "chain")
    clock[0] += 10                                       # inside the 30 s back-off: no new request
    svc.chain("NIFTY")
    assert sum(1 for c in fake.calls if c[0] == "chain") == calls == 2
    clock[0] += 25                                       # back-off over: try again
    svc.chain("NIFTY")
    assert sum(1 for c in fake.calls if c[0] == "chain") == 3


def test_rate_limited_chain_pauses_the_family(tmp_path):
    _, store, feed, fake = make(tmp_path)
    feed.boot(fake, threading.Event())
    feed.client = fake

    def limited(key, expiry):
        raise up.RateLimited("429")
    fake.option_chain = limited
    svc = ChainService(store, feed)
    d = svc.chain("NIFTY")
    assert not d["available"] and "rate limit" in d["reason"]
    assert store.budget.paused("chain")


def test_overnight_quotes_show_the_last_session_until_the_auction(tmp_path):
    night = datetime(2026, 12, 2, 2, 0, tzinfo=IST)       # Upstox may have no candles yet for the 1st
    _, store, feed, fake = make(tmp_path, now=night)
    feed.boot(fake, threading.Event())
    assert store.session_date == date(2026, 12, 1)
    assert store.stocks["SBIN"].ltp == 105.0 and store.index.ltp == 24500.0 and store.index.chg() > 0
    reset = {"x": {"instrument_token": "NSE_INDEX|Nifty Bank", "last_price": 51000.0, "net_change": 0.0}}
    feed.apply_quotes(reset)                               # a quote already reset for the new day
    assert store.indices["BANKNIFTY"].ltp == 52000.0


def test_option_candles_fall_back_to_30_minutes_for_a_closed_session(tmp_path):
    """Upstox publishes a finished session's 5-minute option candles hours later; 30-minute ones come first."""
    sat = datetime(2026, 12, 5, 11, 0, tzinfo=IST)
    fri = date(2026, 12, 4)
    _, store, feed, fake = make(tmp_path, now=sat)
    feed.client = fake

    def historical(key, unit, interval, to_date, from_date):
        fake.calls.append(("historical", key, unit, interval))
        if interval != 30:
            return []
        start = at(fri, OPEN)
        rows = [[iso(start + timedelta(minutes=30 * i)), 10, 11, 9, 10.5 + i, 100, 5000 + i] for i in range(13)]
        return list(reversed(rows))
    fake.historical = historical
    bars = feed.fetch_option_bars("NSE_FO|1", fri)
    assert [c[3] for c in fake.calls if c[0] == "historical"] == [5, 30]
    assert len(bars) == 13
    t, close, vol, oi = bars[0]
    assert (t, close, vol, oi) == (int(at(fri, OPEN).timestamp()), 10.5, 100, 5000.0)
    assert bars[-1][0] - bars[0][0] == 12 * 1800


# ---------------------------------------------------------------- Stocks pages: yearly stats, earlier candles, book

class MinuteUpstox(FakeUpstox):
    """Also answers 5-minute history: 75 candles a weekday, closing at 100 + day number + bar/100."""

    def historical(self, key, unit, interval, to_date, from_date):
        if unit != "minutes":
            return super().historical(key, unit, interval, to_date, from_date)
        self.calls.append(("historical", key, unit, to_date, from_date))
        rows, d = [], from_date
        while d <= to_date:
            if d.weekday() < 5:
                for i in range(77):                          # 77: two post-close candles that must be dropped
                    t = at(d, OPEN) + timedelta(minutes=5 * i)
                    c = 100 + d.day + i / 100
                    rows.append([iso(t), c, c, c, c, 10, 0])
            d += timedelta(days=1)
        return list(reversed(rows))


def test_daily_history_reads_a_year_but_keeps_80_bars(tmp_path):
    _, store, feed, fake = make(tmp_path)
    feed.boot(fake, threading.Event())
    days = [c for c in fake.calls if c[0] == "historical" and c[2] == "days" and c[1].startswith("NSE_EQ")]
    assert days and all((c[3] - c[4]).days == 399 for c in days)        # one call reaches 400 days back
    sbin = store.stocks["SBIN"]
    assert len(sbin.daily) == 80
    assert sbin.stats["sessions"] > 250 and sbin.stats["high_52w"] == 102 and sbin.stats["ref"]["1y"] == 101
    assert store.indices["NIFTY"].stats["sessions"] > 250 and len(store.indices["NIFTY"].daily) == 90


def test_cached_history_without_stats_is_fetched_again(tmp_path):
    import json
    _, store, feed, fake = make(tmp_path)
    folder = tmp_path / "upstox" / TODAY.isoformat()
    folder.mkdir(parents=True)
    (folder / "SBIN.json").write_text(json.dumps({"daily": [[1, 1, 1, 1, 1, 1]], "prev_oi": 5}))   # an older file
    (folder / "_index_NIFTY.json").write_text(json.dumps([[1, 1, 1, 1, 1, 1]]))
    feed.boot(fake, threading.Event())
    assert len(store.stocks["SBIN"].daily) == 80 and store.stocks["SBIN"].stats
    assert json.loads((folder / "SBIN.json").read_text())["stats"]["sessions"] > 250
    assert isinstance(json.loads((folder / "_index_NIFTY.json").read_text()), dict)


def test_quotes_bring_the_top_five_book_and_price_band(tmp_path):
    _, store, feed, fake = make(tmp_path)
    feed.boot(fake, threading.Event())
    depth = {"buy": [{"quantity": 120, "price": 104.95, "orders": 3}, {"quantity": 80, "price": 104.9, "orders": 1}],
             "sell": [{"quantity": 60, "price": 105.05, "orders": 2}, {"quantity": 0, "price": 0, "orders": 0}]}
    feed.apply_quotes({"x": {"instrument_token": "NSE_EQ|INE062A01020", "last_price": 105.0, "net_change": 4.0,
                             "depth": depth, "lower_circuit_limit": 90.9000015258789, "upper_circuit_limit": 111.1,
                             "ohlc": {"open": 101.0, "high": 106.2, "low": 100.4, "close": 105.0}}})
    sbin = store.stocks["SBIN"]
    assert sbin.day_range == (100.4, 106.2)
    assert sbin.depth == ([(104.95, 120, 3), (104.9, 80, 1)], [(105.05, 60, 2)])   # the empty level is dropped
    assert sbin.circuit == (90.9, 111.1)
    empty = {"buy": [{"quantity": 0, "price": 0, "orders": 0}], "sell": []}
    feed.apply_quotes({"x": {"instrument_token": "NSE_EQ|INE062A01020", "last_price": 105.0, "net_change": 4.0,
                             "depth": empty}})
    assert sbin.depth[0][0][0] == 104.95                                  # an empty book keeps the last one seen


def test_earlier_session_candles_load_a_few_at_a_time_and_are_cached(tmp_path):
    fake = MinuteUpstox("t" * 60)
    _, store, feed, _ = make(tmp_path, client=fake)
    feed.boot(fake, threading.Event())
    assert [s for s, _ in feed._mtf_pending] == ["M&M", "SBIN"]
    assert not any(c[2] == "minutes" for c in fake.calls if c[0] == "historical")   # nothing at boot
    up.MTF_PER_PASS, keep = 1, up.MTF_PER_PASS
    try:
        feed.load_mtf_step(fake, threading.Event())
        assert store.stocks["M&M"].mtf and not store.stocks["SBIN"].mtf
        feed.load_mtf_step(fake, threading.Event())
    finally:
        up.MTF_PER_PASS = keep
    sbin = store.stocks["SBIN"]
    minutes = [c for c in fake.calls if c[0] == "historical" and c[2] == "minutes"]
    assert len(minutes) == 2 and minutes[0][3] == TODAY - timedelta(days=1) and minutes[0][4] == TODAY - timedelta(days=12)
    # the last earlier session is Tue 1 Dec: 75 candles (09:15-15:25), closes 101.00 .. 101.74
    assert sbin.mtf["c5"][-1] == pytest.approx(101.74) and len(sbin.mtf["c5"]) == 100
    assert sbin.mtf["c15"][-25:] == pytest.approx([101 + i / 100 for i in range(2, 75, 3)])
    assert sbin.mtf["c60"][-7:] == pytest.approx([101.11, 101.23, 101.35, 101.47, 101.59, 101.71, 101.74])
    assert len(sbin.mtf["c60"]) == 7 * 7 + 7 or len(sbin.mtf["c60"]) <= 60
    # a second board (or a restart) reads the cache instead of asking Upstox again
    fake2 = MinuteUpstox("t" * 60)
    _, store2, feed2, _ = make(tmp_path, client=fake2)
    feed2.boot(fake2, threading.Event())
    feed2.load_mtf_step(fake2, threading.Event())
    assert store2.stocks["SBIN"].mtf == sbin.mtf
    assert not any(c[0] == "historical" and c[2] == "minutes" for c in fake2.calls)


def test_earlier_candles_wait_while_a_bar_refresh_is_due(tmp_path):
    fake = MinuteUpstox("t" * 60)
    _, store, feed, _ = make(tmp_path, client=fake)
    feed.boot(fake, threading.Event())
    stop = threading.Event()
    seen = []
    feed.refresh_bars = lambda c, s: seen.append("bars")
    feed.refresh_index_bars = lambda c, s: None
    feed.load_mtf_step = lambda c, s: (seen.append("mtf"), stop.set())
    due = iter([0.0])                                                    # a refresh is due right now,
    feed._next_bar_refresh = lambda: next(due, 1e12)                     # then not again for ages
    feed._loop(fake, stop)
    assert seen[:2] == ["bars", "mtf"]                                   # the bar refresh goes first
