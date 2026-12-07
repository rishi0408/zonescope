"""Kite feed against a fake Kite client and ticker (no network, no credentials)."""
import time
from datetime import date, datetime, timedelta

from app.config import Settings
from app.feeds import kite as kite_mod
from app.feeds.kite import KiteFeed, load_token, save_token
from app.market_time import IST, at, OPEN
from app.store import Store

TODAY = date(2026, 12, 2)                       # a Wednesday, trading day
NOW = datetime(2026, 12, 2, 10, 2, 30, tzinfo=IST)


class FakeKite:
    def __init__(self, api_key):
        self.api_key = api_key
        self.calls = []

    def set_access_token(self, token):
        self.token = token

    def profile(self):
        return {"user_id": "AB1234"}

    def instruments(self, exchange):
        if exchange == "NFO":
            return [
                {"segment": "NFO-FUT", "instrument_type": "FUT", "name": "SBIN", "expiry": TODAY, "instrument_token": 9001},
                {"segment": "NFO-FUT", "instrument_type": "FUT", "name": "SBIN", "expiry": date(2026, 12, 29), "instrument_token": 9002},
                {"segment": "NFO-FUT", "instrument_type": "FUT", "name": "SBIN", "expiry": date(2027, 1, 26), "instrument_token": 9003},
                {"segment": "NFO-FUT", "instrument_type": "FUT", "name": "INFY", "expiry": date(2026, 12, 29), "instrument_token": 9101},
                {"segment": "NFO-FUT", "instrument_type": "FUT", "name": "NIFTY", "expiry": date(2026, 12, 29), "instrument_token": 9201},
                {"segment": "NFO-OPT", "instrument_type": "CE", "name": "SBIN", "expiry": date(2026, 12, 29), "instrument_token": 9301},
                {"segment": "NFO-FUT", "instrument_type": "FUT", "name": "NOEQ", "expiry": date(2026, 12, 29), "instrument_token": 9401},
            ]
        return [
            {"segment": "NSE", "instrument_type": "EQ", "tradingsymbol": "SBIN", "instrument_token": 101},
            {"segment": "NSE", "instrument_type": "EQ", "tradingsymbol": "INFY", "instrument_token": 102},
            {"segment": "INDICES", "instrument_type": "EQ", "tradingsymbol": "NIFTY 50", "instrument_token": 256265},
        ]

    def historical_data(self, token, frm, to, interval, continuous=False, oi=False):
        self.calls.append((token, interval))
        if interval == "day" and token in (101, 102, 256265):
            out, d = [], TODAY - timedelta(days=90)
            while d < TODAY:
                if d.weekday() < 5:
                    out.append({"date": at(d, OPEN).replace(hour=0, minute=0), "open": 100, "high": 102, "low": 99, "close": 101, "volume": 1e5})
                d += timedelta(days=1)
            return out
        if interval == "day" and oi:
            return [
                {"date": at(TODAY - timedelta(days=1), OPEN), "open": 1, "high": 1, "low": 1, "close": 1, "volume": 1, "oi": 1_000_000},
                {"date": at(TODAY, OPEN), "open": 1, "high": 1, "low": 1, "close": 1, "volume": 1, "oi": 1_100_000},
            ]
        if interval == "5minute":
            rows, t = [], at(TODAY, OPEN)
            p = 101.0
            while t <= NOW:
                rows.append({"date": t, "open": p, "high": p + 0.5, "low": p - 0.2, "close": p + 0.3, "volume": 500})
                p += 0.3
                t += timedelta(minutes=5)
            return rows
        return []


class FakeTicker:
    MODE_FULL = "full"
    instances = []

    def __init__(self, api_key, token):
        self.subscribed = []
        FakeTicker.instances.append(self)

    def connect(self, threaded=False):
        self.on_connect(self, None)

    def subscribe(self, toks):
        self.subscribed = list(toks)

    def set_mode(self, mode, toks):
        self.mode = mode

    def close(self):
        pass


def _feed(tmp_path, clock=lambda: NOW):
    s = Settings(mode="kite", kite_api_key="key", kite_access_token="tok", cache_dir=tmp_path)
    store = Store(s)
    feed = KiteFeed(s, store, client_factory=FakeKite, ticker_factory=FakeTicker, clock=clock)
    store.feed = feed
    kite_mod.REQ_PER_SEC = 1000
    return s, store, feed


def _boot(feed):
    feed.start()
    feed._thread.join(timeout=10)


def test_universe_picks_nearest_future_not_expiring_today(tmp_path):
    _, _, feed = _feed(tmp_path)
    universe, index_token = feed._universe(FakeKite("k"), TODAY)
    assert universe == [("INFY", 102, 9101), ("SBIN", 101, 9002)]
    assert index_token == 256265


def test_boot_loads_history_and_ticker_builds_bars(tmp_path):
    _, store, feed = _feed(tmp_path)
    _boot(feed)
    assert store.meta.notes == []
    assert (store.meta.loading_done, store.meta.loading_total) == (2, 2)
    sbin = store.stocks["SBIN"]
    assert sbin.prev_close == 101 and sbin.prev_oi == 1_000_000 and sbin.oi == 1_100_000
    # 09:15 ... 09:55 are closed at 10:02:30; 10:00 is forming
    assert len(sbin.builder.closed) == 9 and sbin.builder.partial.t == int(at(TODAY, OPEN).timestamp()) + 9 * 300
    tk = FakeTicker.instances[-1]
    assert set(tk.subscribed) == {101, 102, 9002, 9101, 256265}

    feed.apply_ticks([
        {"instrument_token": 101, "last_price": 105.0, "volume_traded": 999_999, "average_traded_price": 103.2,
         "ohlc": {"open": 101.0}, "exchange_timestamp": NOW},
        {"instrument_token": 9002, "oi": 1_200_000},
        {"instrument_token": 256265, "last_price": 24500.0},
    ])
    assert sbin.ltp == 105.0 and sbin.vwap == 103.2 and sbin.oi == 1_200_000
    assert sbin.builder.partial.c == 105.0
    assert store.index.ltp == 24500.0

    snap = store.compute()
    assert snap["counts"]["total"] == 2
    assert {r["symbol"] for r in snap["bullish"]} == {"SBIN", "INFY"}
    assert store.detail("SBIN")["bars"]


def test_expired_token_asks_for_login(tmp_path):
    class Expired(FakeKite):
        def profile(self):
            raise type("TokenException", (Exception,), {})("Incorrect api_key or access_token")

    s = Settings(mode="kite", kite_api_key="key", kite_access_token="tok", cache_dir=tmp_path)
    store = Store(s)
    feed = KiteFeed(s, store, client_factory=Expired, ticker_factory=FakeTicker, clock=lambda: NOW)
    _boot(feed)
    assert store.meta.notes[0].login is True


def test_no_api_key_explains_setup(tmp_path):
    s = Settings(mode="kite", cache_dir=tmp_path)
    store = Store(s)
    KiteFeed(s, store).start()
    assert "KITE_API_KEY" in store.meta.notes[0].text


def test_saved_token_expires_at_six_am(tmp_path):
    save_token(tmp_path, "abc")
    assert load_token(tmp_path) == "abc"
    tomorrow_7am = datetime.now(IST).replace(hour=7, minute=0) + timedelta(days=1)
    assert load_token(tmp_path, now=tomorrow_7am) is None


def test_session_rolls_into_history_at_the_open(tmp_path):
    clock = {"now": datetime(2026, 12, 2, 16, 0, tzinfo=IST)}       # after the close
    _, store, feed = _feed(tmp_path, clock=lambda: clock["now"])
    _boot(feed)
    assert store.session_date == TODAY
    sbin = store.stocks["SBIN"]
    last_close = sbin.ltp
    clock["now"] = datetime(2026, 12, 3, 9, 15, 5, tzinfo=IST)       # next morning, market open
    feed.pump()
    assert store.session_date == date(2026, 12, 3)
    assert sbin.prev_close == last_close and sbin.builder.closed == [] and sbin.ltp is None
    assert sbin.daily[-1].t == int(at(TODAY, OPEN).timestamp())


def test_daily_history_brings_yearly_stats_and_ticks_bring_the_book(tmp_path):
    _, store, feed = _feed(tmp_path)
    _boot(feed)
    sbin = store.stocks["SBIN"]
    assert sbin.stats["high_52w"] == 102 and sbin.stats["low_52w"] == 99
    assert sbin.stats["sessions"] == len(sbin.daily) > 20
    cached = (tmp_path / "daily" / TODAY.isoformat() / "SBIN.json").read_text()
    assert '"stats"' in cached                                          # saved with the bars

    feed.apply_ticks([{
        "instrument_token": 101, "last_price": 105.0, "exchange_timestamp": NOW,
        "depth": {"buy": [{"price": 104.95, "quantity": 300, "orders": 4}, {"price": 0, "quantity": 0, "orders": 0}],
                  "sell": [{"price": 105.05, "quantity": 120, "orders": 2}]},
    }])
    assert sbin.depth == ([(104.95, 300.0, 4)], [(105.05, 120.0, 2)])
    feed.apply_ticks([{"instrument_token": 101, "last_price": 105.1, "exchange_timestamp": NOW,
                       "depth": {"buy": [], "sell": []}}])
    assert sbin.depth == ([(104.95, 300.0, 4)], [(105.05, 120.0, 2)])   # an empty book keeps the last one
