"""Phase 2 F&O pages: strike OI and the straddle, futures positioning, and their routes."""
import math
import threading
from datetime import date, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from app import options_math as om
from app import positioning
from app.config import Settings
from app.feeds import demo_market
from app.feeds.chains import ChainUnavailable
from app.feeds.strikes import (MAX_UNDERLYINGS, PUBLISH_DELAY, RETRY_AFTER, StrikeService, build_series, coarsen,
                               pick_contracts, same_interval)
from app.market_time import IST, session_open_epoch
from app.models import Bar
from app.server import create_app
from app.store import Store

DAY = date(2026, 12, 2)                      # a Wednesday
EXPIRY = date(2026, 12, 8)
T0 = session_open_epoch(DAY)
VOL = 0.15


def price(strike: float, spot: float, t: int, call: bool) -> float:
    tt = om.years_to_expiry(datetime.fromtimestamp(t + 300, IST), EXPIRY)
    return om.black76(spot * math.exp(om.RATE * tt), strike, tt, VOL, call)


def strikes(lo=24000, hi=25000, step=100):
    return [{"strike": float(k), "ce": {"key": f"CE{k}"}, "pe": {"key": f"PE{k}"}} for k in range(lo, hi + 1, step)]


def option_bars(path: list[tuple[int, float]], k: float, call: bool, oi0: float, doi: float) -> list[tuple]:
    return [(t, round(price(k, s, t, call), 2), 1000.0, oi0 + doi * i) for i, (t, s) in enumerate(path)]


# ------------------------------------------------------------------ building the series

def test_pick_contracts_centres_on_the_strike_nearest_the_price():
    pick = pick_contracts(strikes(), 24480.0)
    assert [k for k, _, _ in pick] == [24100.0 + 100 * i for i in range(9)]       # 24500 ± 4
    assert pick[4] == (24500.0, "CE24500", "PE24500")
    assert [k for k, _, _ in pick_contracts(strikes(), 24010.0)][:2] == [24000.0, 24100.0]   # clipped at the edge
    assert pick_contracts(strikes(), None) == [] and pick_contracts([], 24000.0) == []


def test_straddle_follows_the_price_bar_by_bar_and_recovers_iv():
    path = [(T0 + 300 * i, 24380.0 + 25 * i) for i in range(12)]       # 24380 -> 24655
    contracts = pick_contracts(strikes(), 24500.0)
    series = {}
    for k, _, _ in contracts:
        series[(k, "ce")] = option_bars(path, k, True, 1e6, 5e3)
        series[(k, "pe")] = option_bars(path, k, False, 2e6, -5e3)
    out = build_series(contracts, series, path, EXPIRY)
    assert out["interval"] == 5 and not out["implied_forward"]
    st = out["straddle"]
    assert len(st) == 12
    for (t, s), row in zip(path, st):
        atm = min((k for k, _, _ in contracts), key=lambda k: abs(k - s))
        assert row[0] == t and row[1] == atm                        # the ATM strike moves with the price
        assert row[2] == pytest.approx(price(atm, s, t, True) + price(atm, s, t, False), abs=0.02)
        assert row[3] == pytest.approx(VOL * 100, abs=0.1)          # Black-76 IV recovers the vol used
        assert row[4] == pytest.approx(s, abs=0.01)
    assert {r[1] for r in st} == {24400.0, 24500.0, 24600.0, 24700.0}
    assert out["totals"][0] == [T0, 9e6, 18e6]
    assert out["totals"][-1] == [T0 + 3300, 9 * (1e6 + 11 * 5e3), 9 * (2e6 - 11 * 5e3)]
    assert [s["strike"] for s in out["strikes"]] == [k for k, _, _ in contracts]


def test_series_stop_at_the_last_option_candle():
    """A newer index bar must not be paired with an older option price (that draws a false IV jump)."""
    path = [(T0 + 300 * i, 24500.0) for i in range(6)]
    longer = path + [(T0 + 300 * i, 24800.0) for i in range(6, 9)]
    contracts = pick_contracts(strikes(), 24500.0)
    series = {(k, r): option_bars(path, k, r == "ce", 1e6, 0) for k, _, _ in contracts for r in ("ce", "pe")}
    out = build_series(contracts, series, longer, EXPIRY)
    assert len(out["straddle"]) == len(out["totals"]) == 6
    assert all(r[3] == pytest.approx(15.0, abs=0.1) for r in out["straddle"])


def test_without_index_bars_the_forward_comes_from_put_call_parity():
    path = [(T0 + 1800 * i, 24460.0 + 40 * i) for i in range(5)]      # no exact ties between strikes
    contracts = pick_contracts(strikes(), 24500.0)
    series = {(k, r): option_bars(path, k, r == "ce", 1e6, 0) for k, _, _ in contracts for r in ("ce", "pe")}
    out = build_series(contracts, series, [], EXPIRY)
    assert out["interval"] == 30
    assert [r[0] for r in out["implied_forward"]] == [t for t, _ in path]
    for (t, s), (_, f), row in zip(path, out["implied_forward"], out["straddle"]):
        tt = om.years_to_expiry(datetime.fromtimestamp(t + 1800, IST), EXPIRY)
        assert f == pytest.approx(s * math.exp(om.RATE * tt), abs=0.5)
        assert row[1] == min((k for k, _, _ in contracts), key=lambda k: abs(k - s))


def test_mixed_candle_lengths_are_regrouped_to_the_longest():
    five = [(T0 + 300 * i, 100.0 + i, 10.0, 1000.0 + i) for i in range(12)]          # 09:15-10:10
    thirty = [(T0, 50.0, 60.0, 500.0), (T0 + 1800, 55.0, 60.0, 520.0)]
    out = same_interval({("a", "ce"): five, ("a", "pe"): thirty, ("b", "ce"): []}, T0)
    assert out[("a", "pe")] is thirty and out[("b", "ce")] == []
    assert out[("a", "ce")] == [(T0, 105.0, 60.0, 1005.0), (T0 + 1800, 111.0, 60.0, 1011.0)]
    same = {("a", "ce"): five, ("a", "pe"): five}
    assert same_interval(same, T0) is same
    assert coarsen(five[:3], T0, 1800) == [(T0, 102.0, 30.0, 1002.0)]


# ------------------------------------------------------------------ the service

class FakeChains:
    def __init__(self, spot=24500.0):
        self.spot = spot
        self.available = True

    def chain(self, symbol, expiry=None):
        if symbol == "NOPE":
            raise KeyError(symbol)
        if expiry and expiry != EXPIRY.isoformat():
            raise ValueError(expiry)
        if symbol == "DOWN":
            raise ChainUnavailable("Option chains need Upstox data (or the demo).")
        base = {"expiry": EXPIRY.isoformat(), "expiries": [EXPIRY.isoformat()], "simulated": False, "lot": 75}
        if not self.available:
            return {**base, "available": False, "reason": "Upstox sent an empty chain", "summary": None, "strikes": []}
        return {**base, "available": True, "reason": None, "summary": {"spot": self.spot}, "strikes": strikes()}


class FakeFeed:
    def __init__(self, store, now):
        self.store, self._now = store, now
        self.calls = []
        self.fail = False
        self.lock = threading.Lock()

    def now(self):
        return self._now

    def fetch_option_bars(self, key, sd):
        with self.lock:
            self.calls.append(key)
        if self.fail:
            raise RuntimeError("upstox down")
        k = float(key[2:])
        bars = self.store.indices["NIFTY"].bars()
        return [(b.t, round(price(k, b.c, b.t, key.startswith("CE")), 2), 100.0, 1e6) for b in bars]


def service(now=None, n_bars=12):
    store = Store(Settings(mode="demo"))
    store.reset(DAY)
    ix = store.indices["NIFTY"]
    ix.builder.closed = [Bar(T0 + 300 * i, 24500, 24510, 24490, 24500.0 + i, 0) for i in range(n_bars)]
    feed = FakeFeed(store, now or datetime(2026, 12, 2, 10, 17, tzinfo=IST))
    clock = [1000.0]
    svc = StrikeService(store, feed, FakeChains(), clock=lambda: clock[0])
    return svc, feed, clock


def test_service_fetches_nine_strikes_once_per_bar():
    svc, feed, clock = service()
    d = svc.get("NIFTY", wait=True)
    assert d["state"] == "ready" and d["lot"] == 75 and d["expiry"] == "2026-12-08"
    assert len(d["strikes"]) == 9 and len(feed.calls) == 18 and d["step"] == 100.0
    assert len(d["straddle"]) == 12 and d["underlying_from"] == "index"
    assert d["straddle"][-1][3] == pytest.approx(15.0, abs=0.1)
    clock[0] += 30
    svc.get("NIFTY", wait=True)
    assert len(feed.calls) == 18                                     # same bar: served from memory
    feed._now += timedelta(minutes=3) + timedelta(seconds=PUBLISH_DELAY)   # 10:20 bar closed + delay
    svc.get("NIFTY", wait=True)
    assert len(feed.calls) == 36


def test_service_refetches_when_the_price_moves_away():
    svc, feed, clock = service()
    svc.get("NIFTY", wait=True)
    svc.chains.spot = 24560.0                                        # ATM 24600: still inside what we hold
    svc.get("NIFTY", wait=True)
    assert len(feed.calls) == 18
    svc.chains.spot = 24900.0                                        # the middle strikes are new
    d = svc.get("NIFTY", wait=True)
    assert len(feed.calls) == 18 + 12                                # 24500-25000: the list ends at 25000
    assert [s["strike"] for s in d["strikes"]] == [24500.0 + 100 * i for i in range(6)]


def test_service_keeps_at_most_two_underlyings():
    svc, feed, clock = service()
    for sym in ("NIFTY", "BANKNIFTY", "FINNIFTY"):
        svc.get(sym, wait=True)
    assert len(svc._cache) == MAX_UNDERLYINGS == 2
    assert [k[0] for k in svc._cache] == ["BANKNIFTY", "FINNIFTY"]


def test_service_failures_explain_and_back_off():
    svc, feed, clock = service()
    feed.fail = True
    d = svc.get("NIFTY", wait=True)
    assert d["state"] == "unavailable" and "could not be fetched" in d["reason"]
    n = len(feed.calls)
    clock[0] += RETRY_AFTER - 1
    svc.get("NIFTY", wait=True)
    assert len(feed.calls) == n                                      # waits before trying again
    feed.fail = False
    clock[0] += 2
    assert svc.get("NIFTY", wait=True)["state"] == "ready"


def test_service_passes_chain_problems_through():
    svc, feed, clock = service()
    with pytest.raises(KeyError):
        svc.get("NOPE")
    with pytest.raises(ValueError):
        svc.get("NIFTY", "2026-12-09")
    with pytest.raises(ChainUnavailable):
        svc.get("DOWN")
    svc.chains.available = False
    d = svc.get("NIFTY", wait=True)
    assert d["state"] == "unavailable" and d["reason"] == "Upstox sent an empty chain" and not feed.calls


def test_closed_market_uses_the_slow_refresh():
    svc, feed, clock = service(now=datetime(2026, 12, 2, 20, 0, tzinfo=IST), n_bars=75)
    svc.get("NIFTY", wait=True)
    clock[0] += 600
    svc.get("NIFTY", wait=True)
    assert len(feed.calls) == 18
    clock[0] += 400                                                  # past the 15-minute closed TTL
    svc.get("NIFTY", wait=True)
    assert len(feed.calls) == 36


# ------------------------------------------------------------------ futures positioning

def test_record_oi_keeps_one_value_per_five_minute_bar():
    store = Store(Settings(mode="demo"))
    store.reset(DAY)
    st = store.new_stock("ABC", "Banks")
    st.record_oi(T0 + 10, T0)
    assert st.oi_bars == []                                          # no OI yet
    for ts, oi in ((T0 - 60, 1.0), (T0 + 10, 100.0), (T0 + 200, 110.0), (T0 + 310, 120.0), (T0 + 100, 90.0)):
        st.oi = oi
        st.record_oi(ts, T0)
    assert st.oi_bars == [(T0, 110.0), (T0 + 300, 120.0)]            # before the open and late ticks ignored


def demo_store():
    from app.feeds.demo import DemoFeed
    s = Settings(mode="demo", demo_start="12:00")
    st = Store(s)
    st.feed = DemoFeed(s, st)
    st.feed.start()
    st.compute()
    return st


def test_positioning_rows_sectors_and_cache():
    st = demo_store()
    ov = positioning.overview(st)
    assert positioning.overview(st) is ov
    assert ov["count"] == ov["with_oi"] > 200
    assert sum(ov["counts"].values()) == sum(1 for r in ov["rows"] if r["buildup"])
    r = ov["rows"][0]
    s = st.stocks[r["sym"]]
    assert r["oi_chg"] == pytest.approx((s.oi / s.prev_oi - 1) * 100, abs=0.01)
    assert r["basis"] == pytest.approx((s.fut_ltp / s.ltp - 1) * 100, abs=0.001) and r["basis"] > 0
    assert r["oi_add_value"] == round((s.oi - s.prev_oi) * s.fut_ltp)
    assert [abs(x["oi_chg"]) for x in ov["rows"][:20]] == sorted((abs(x["oi_chg"]) for x in ov["rows"][:20]), reverse=True)
    for sec in ov["sectors"]:
        rows = [x for x in ov["rows"] if x["sector"] == sec["sector"]]
        bull = sum(1 for x in rows if x["buildup"] in ("Long build-up", "Short covering"))
        bear = sum(1 for x in rows if x["buildup"] in ("Short build-up", "Long unwinding"))
        assert sec["count"] == len(rows) and sec["tilt"] == round((bull - bear) / max(1, bull + bear) * 100)
    assert [x["tilt"] for x in ov["sectors"]] == sorted((x["tilt"] for x in ov["sectors"]), reverse=True)
    for kind, top in ov["top"].items():
        assert len(top) <= 8 and all(x["buildup"] == kind for x in top)
    st.compute()
    assert positioning.overview(st) is not ov


def test_demo_futures_oi_history_matches_the_live_figure():
    st = demo_store()
    s = st.stocks["RELIANCE"]
    assert len(s.oi_bars) == len(s.builder.closed) + (1 if s.builder.partial else 0)
    assert s.oi_bars[-1][1] == s.oi and s.oi_bars[0][0] == st.session_open
    ser = positioning.stock_series(st, "RELIANCE")
    assert ser["oi"][-1] == [s.oi_bars[-1][0], s.oi] and len(ser["price"]) == len(ser["oi"])
    assert positioning.stock_series(st, "NOPE") is None


def test_demo_option_paths_are_repeatable_and_end_at_the_chain_oi():
    path = [(T0 + 300 * i, 24500.0 + 10 * i) for i in range(30)]
    a = demo_market.option_path("DEMO|NIFTY|2026-12-08|24500|CE", 24500.0, True, EXPIRY, path, 0.14, 2e6, 1.5e6, 7, 0)
    b = demo_market.option_path("DEMO|NIFTY|2026-12-08|24500|CE", 24500.0, True, EXPIRY, path, 0.14, 2e6, 1.5e6, 7, 0)
    assert a == b and len(a) == 30
    assert a[-1][3] == 2e6 and all(x[1] >= 0.05 and x[3] >= 0 for x in a)
    put = demo_market.option_path("DEMO|NIFTY|2026-12-08|24500|PE", 24500.0, False, EXPIRY, path, 0.14, 2e6, 1.5e6, 7, 0)
    assert put[-1][1] < put[0][1] and a[-1][1] > a[0][1]             # price rose: calls up, puts down


# ------------------------------------------------------------------ routes

def test_fno_routes_check_inputs_and_serve_the_demo():
    with TestClient(create_app(Settings(mode="demo", demo_start="12:00", demo_speed=1))) as c:
        u = c.get("/api/options/underlyings").json()
        assert u["available"] and u["simulated"] and u["indices"][:2] == ["NIFTY", "BANKNIFTY"]
        assert "RELIANCE" in u["stocks"] and not set(u["indices"]) & set(u["stocks"])
        assert c.get("/api/options/strike-oi?symbol=NOPE").status_code == 404
        assert c.get("/api/options/strike-oi?symbol=NIFTY&expiry=2020-01-01").status_code == 400
        assert c.get("/api/options/strike-oi?symbol=NIFTY&expiry=8-12-26").status_code == 400
        assert c.get("/api/options/strike-oi?symbol=nifty;x").status_code == 400
        d = None
        for _ in range(50):
            d = c.get("/api/options/strike-oi?symbol=NIFTY").json()
            if d["state"] == "ready":
                break
            threading.Event().wait(0.1)
        assert d["state"] == "ready" and d["simulated"] and len(d["strikes"]) == 9 and "live" in d
        assert d["straddle"] and d["totals"] and d["underlying"]
        assert "live" in c.get("/api/options/chain?symbol=NIFTY").json()

        p = c.get("/api/futures/positioning").json()
        assert p["simulated"] and p["count"] > 200 and "stock" not in p
        banks = c.get("/api/futures/positioning?sector=Banks&symbol=HDFCBANK").json()
        assert banks["rows"] and all(r["sector"] == "Banks" for r in banks["rows"])
        assert banks["stock"]["sym"] == "HDFCBANK" and banks["stock"]["oi"]
        assert len(c.get("/api/futures/positioning").json()["rows"]) == p["count"]    # the filter didn't stick
        assert c.get("/api/futures/positioning?symbol=NOPE").status_code == 404
