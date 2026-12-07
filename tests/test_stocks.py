"""Strength, screens, the stock sheet and the order book (app/stocks.py), on a hand-built board and the demo."""
from datetime import date

import pytest

from app import stocks
from app.config import Settings
from app.feeds.demo import DemoFeed
from app.feeds import demo_market
from app.indicators import history_stats
from app.models import Bar
from app.store import Store, roll_stats

SD = date(2026, 12, 2)
DAY = 86400


def daily(closes, t_end):
    """Daily bars ending the session before t_end, oldest first."""
    n = len(closes)
    return [Bar(t_end - (n - i) * DAY, c, c * 1.01, c * 0.99, c, 1000.0) for i, c in enumerate(closes)]


def board():
    """Two stocks and NIFTY with known histories: UP rose 10% in a month, FLAT went nowhere, NIFTY rose 5%."""
    store = Store(Settings(mode="demo"))
    store.reset(SD)
    t0 = store.session_open
    up = daily([90.0] * 210 + [100.0] * 30 + [108.0] * 20, t0)
    flat = daily([50.0] * 250, t0)
    store.new_stock("UP", "Banks", daily=up[-80:], stats=history_stats(up), prev_close=108.0,
                    depth=([(109.9, 500, 4), (109.8, 300, 2)], [(110.1, 100, 1), (110.2, 200, 3)]),
                    circuit=(97.2, 118.8), book_buy=6000.0, book_sell=4000.0)
    store.new_stock("FLAT", "IT", daily=flat[-80:], stats=history_stats(flat), prev_close=50.0)
    nifty_daily = daily([20000.0] * 230 + [21000.0] * 20, t0)
    with store.lock:
        n = store.indices["NIFTY"]
        n.daily, n.stats, n.prev_close, n.ltp = nifty_daily[-90:], history_stats(nifty_daily), 21000.0, 21000.0
        for st, px in ((store.stocks["UP"], 110.0), (store.stocks["FLAT"], 50.0)):
            st.ltp, st.day_open, st.vwap = px, px, px * 0.995
            st.builder.closed = [Bar(t0 + i * 300, px, px, px, px, 100.0) for i in range(12)]
    store.compute()
    return store


def test_strength_compares_each_period_with_nifty():
    store = board()
    s = stocks.strength(store)
    up = next(r for r in s["rows"] if r["sym"] == "UP")
    # a month ago UP closed at 100 and NIFTY at 20,000 (21 sessions back): now 110 and 21,000
    assert up["ret"]["1m"] == 10.0 and s["nifty"]["1m"] == 5.0
    assert up["ex"]["1m"] == pytest.approx((1.10 / 1.05 - 1) * 100, abs=0.01)
    assert up["ret"]["1y"] == pytest.approx((110 / 90 - 1) * 100, abs=0.01)
    assert up["quad"] == "Strong" and up["score"] == 99
    flat = next(r for r in s["rows"] if r["sym"] == "FLAT")
    assert flat["ex"]["1m"] < 0 and flat["quad"] == "Weak" and flat["score"] == 1
    assert [r["sym"] for r in s["rows"]] == ["UP", "FLAT"]
    assert {x["sector"] for x in s["sectors"]} == {"Banks", "IT"}
    assert s["quads"]["Strong"] == 1 and s["quads"]["Weak"] == 1


def test_table_is_cached_per_refresh():
    store = board()
    a = stocks.table(store)
    assert stocks.table(store) is a
    store.compute()
    assert stocks.table(store) is not a
    assert set(store.stocks_static) == {"UP", "FLAT"}


def test_screens_pick_their_columns_and_order():
    store = board()
    for name in stocks.SCREENS:
        out = stocks.screen(store, name)
        assert out["name"] == name and all({"sym", "ltp", "chg"} <= set(r) for r in out["rows"])
    with pytest.raises(KeyError):
        stocks.screen(store, "nope")
    rsi = stocks.screen(store, "rsi")["rows"]
    assert set(rsi[0]["rsi"]) == {"5m", "15m", "60m", "1d"}
    assert rsi[0]["rsi"]["1d"] is not None and rsi[0]["rsi"]["5m"] is None      # 12 bars today is too few for 5-minute RSI
    quiet = {r["sym"]: r["quiet"] for r in stocks.screen(store, "quiet")["rows"]}
    # a flat line has the narrowest band and box it has ever had, but its range isn't shrinking (ATR ratio 1)
    assert (quiet["FLAT"]["band"], quiet["FLAT"]["range"], quiet["FLAT"]["atr"]) == (100, 100, 50)
    assert quiet["FLAT"]["score"] == 83 and quiet["FLAT"]["nr7"]
    trend = stocks.screen(store, "trend")["rows"]
    assert next(r for r in trend if r["sym"] == "UP")["stack"] == "up"


def test_basis_uses_the_future_and_days_to_expiry():
    store = board()
    with store.lock:
        store.stocks["UP"].fut_ltp = 110.55
    store.compute()
    meta = demo_market.build_meta(SD, {"UP": 110.0, "FLAT": 50.0})
    rows = stocks.screen(store, "basis", meta)["rows"]
    assert [r["sym"] for r in rows] == ["UP"]                                    # FLAT has no future price
    r = rows[0]
    assert r["basis"] == pytest.approx(0.5) and r["expiry"] == "2026-12-29" and r["days"] == 27
    assert r["basis_ann"] == pytest.approx(0.5 * 365 / 27, abs=0.01)
    assert r["fair"] == pytest.approx(0.48, abs=0.01) and r["carry_gap"] == pytest.approx(0.02, abs=0.01)


def test_sheet_has_quote_range_signals_and_series():
    store = board()
    d = stocks.sheet(store, "UP")
    assert d["ready"] and d["quote"]["ltp"] == 110.0 and d["quote"]["circuit"] == [97.2, 118.8]
    assert d["range52"]["high"] == pytest.approx(110.0) and d["range52"]["new"] == "high"
    assert d["returns"]["ex"]["1m"] == pytest.approx(4.76, abs=0.01)
    names = [s["name"] for s in d["signals"]]
    assert names[:3] == ["VWAP", "20-day EMA", "50 vs 200-day"] and "Order book" in names
    assert sum(d["tally"].values()) == len(d["signals"])
    assert next(s for s in d["signals"] if s["name"] == "Order book")["lean"] == "bull"   # 60% of pending orders are buys
    assert len(d["daily"]["price"]) == 81 and d["daily"]["price"][-1] == [store.session_open, 110.0]
    assert len(d["daily"]["ema20"]) == 81 - 19 and len(d["daily"]["sma50"]) == 81 - 49
    assert d["rs"][0][1] == 100.0 and d["rs"][-1][0] == store.session_open
    assert len(d["intraday"]["price"]) == 12
    assert stocks.sheet(store, "NOPE") is None


def test_depth_totals_spread_and_band():
    store = board()
    d = stocks.depth(store, "UP")
    assert d["bid_qty"] == 800 and d["ask_qty"] == 300
    assert d["imbalance"] == pytest.approx(72.7, abs=0.1)
    assert d["spread"] == pytest.approx(0.2) and d["mid"] == pytest.approx(110.0)
    assert d["book"]["share"] == 60.0
    assert d["to_upper"] == pytest.approx(8.0) and d["to_lower"] == pytest.approx(-11.64, abs=0.01)
    empty = stocks.depth(store, "FLAT")
    assert empty["bids"] == [] and empty["imbalance"] is None and empty["spread"] is None
    assert stocks.depth(store, "NOPE") is None


def test_roll_stats_folds_in_the_finished_session():
    s = {"high_52w": 100.0, "high_52w_t": 1, "low_52w": 50.0, "low_52w_t": 2, "sessions": 252}
    out = roll_stats(s, Bar(9, 95, 120, 90, 110, 1))
    assert out["high_52w"] == 120 and out["high_52w_t"] == 9 and out["low_52w"] == 50 and out["sessions"] == 253
    assert s["high_52w"] == 100.0                                                 # the original isn't changed
    assert roll_stats({}, Bar(9, 1, 2, 0.5, 1, 1)) == {}


# ---------------------------------------------------------------- the demo


def demo():
    s = Settings(mode="demo", demo_start="12:00", demo_speed=1)
    store = Store(s)
    feed = DemoFeed(s, store)
    store.feed = feed
    feed.pump()
    return store, feed


def test_demo_has_a_year_of_figures_earlier_closes_and_a_book():
    store, _ = demo()
    st = store.stocks["RELIANCE"]
    assert len(st.daily) == 80 and st.stats["sessions"] == 260 and all(st.stats["ref"].values())
    assert {k: len(v) for k, v in st.mtf.items()} == {"c5": 100, "c15": 150, "c60": 56}
    assert st.mtf["c5"][-1] == st.prev_close                                     # yesterday's last 5-minute close
    bids, asks = st.depth
    assert len(bids) == len(asks) == 5 and bids[0][0] < asks[0][0]
    assert [p for p, _, _ in bids] == sorted((p for p, _, _ in bids), reverse=True)
    assert [p for p, _, _ in asks] == sorted(p for p, _, _ in asks)
    assert bids[0][0] <= st.ltp <= asks[0][0]
    lo, hi = st.circuit
    assert lo < st.prev_close < hi
    assert store.indices["NIFTY"].stats["ref"]["1y"]


def test_demo_extras_are_repeatable():
    a, _ = demo()
    b, _ = demo()
    for sym in ("RELIANCE", "TCS", "SBIN"):
        x, y = a.stocks[sym], b.stocks[sym]
        assert x.stats == y.stats and x.mtf == y.mtf and x.depth == y.depth and x.circuit == y.circuit


def test_demo_pages_fill_in():
    store, feed = demo()
    meta = feed.options_meta()
    s = stocks.strength(store, meta)
    assert len(s["rows"]) == len(store.stocks) and all(1 <= r["score"] <= 99 for r in s["rows"])
    assert sum(s["quads"].values()) == len(s["rows"])
    basis = stocks.screen(store, "basis", meta)["rows"]
    assert len(basis) == len(store.stocks) and all(r["days"] for r in basis)
    assert any(r["basis"] < 0 for r in basis) and any(r["basis"] > 0 for r in basis)
    assert stocks.screen(store, "quiet")["rows"]
    rsi = stocks.screen(store, "rsi")["rows"]
    assert all(r["rsi"]["15m"] is not None and r["rsi"]["60m"] is not None for r in rsi)
    sheet = stocks.sheet(store, "RELIANCE", meta)
    assert len(sheet["signals"]) == 9 and sheet["has_mtf"] and sheet["range52"]["sessions"] == 260


def test_the_exchange_day_range_counts_before_the_candles_arrive():
    store = board()
    with store.lock:
        st = store.stocks["FLAT"]
        st.builder.closed = []                       # the session's candles aren't published yet
        st.day_range = (48.5, 51.5)                  # but the quote carries the day's low and high
    store.compute()
    q = stocks.sheet(store, "FLAT")["quote"]
    assert (q["high"], q["low"]) == (51.5, 48.5)
    d = stocks.depth(store, "FLAT")
    assert (d["day_high"], d["day_low"]) == (51.5, 48.5)
