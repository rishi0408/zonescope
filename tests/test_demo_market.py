"""Simulated option chains for the demo."""
from datetime import date, datetime

from app import options_math as om
from app.feeds import demo_market as dm
from app.feeds.chains import check_chain, parse_chain
from app.market_time import IST, is_trading_day


def test_expiries_are_trading_tuesdays_or_moved_back():
    weekly, monthly = dm.demo_expiries(date(2026, 12, 2))
    assert weekly[:4] == [date(2026, 12, 8), date(2026, 12, 15), date(2026, 12, 22), date(2026, 12, 29)]
    assert monthly[0] == date(2026, 12, 29) and all(is_trading_day(d) for d in weekly + monthly)
    # March 2026: last Tuesday is the 31st, a holiday, so the expiry moves to Monday the 30th
    _, mar = dm.demo_expiries(date(2026, 3, 2))
    assert mar[0] == date(2026, 3, 30)


def test_chain_is_repeatable_valid_and_priced_sensibly():
    now = datetime(2026, 12, 2, 11, 0, tzinfo=IST)
    exp = date(2026, 12, 8)
    rows = dm.chain_rows("NIFTY", 24480.0, 0.13, now, exp, 7, 0, 105, True)
    assert rows == dm.chain_rows("NIFTY", 24480.0, 0.13, now, exp, 7, 0, 105, True)
    spot, strikes = parse_chain(rows)
    assert spot == 24480.0 and check_chain(spot, strikes) is None
    assert all(s["strike"] % 50 == 0 for s in strikes)
    s = om.summarize(strikes, spot, now, exp)
    assert abs(s["atm_iv"] - 13) < 2.5
    assert s["put_wall"] < spot < s["call_wall"]
    calls = [x["ce"]["ltp"] for x in strikes]
    assert calls == sorted(calls, reverse=True)                     # calls get cheaper up the strikes


def test_no_spot_no_chain():
    now = datetime(2026, 12, 2, 11, 0, tzinfo=IST)
    assert dm.chain_rows("SBIN", None, 0.3, now, date(2026, 12, 29), 7, 0, 0, False) == []


def test_stock_steps_and_lots():
    assert dm.stock_step(95) == 1 and dm.stock_step(1450) == 20 and dm.stock_step(12000) == 100
    assert dm.stock_lot(1500) % 25 == 0 and dm.stock_lot(1500) * 1500 > 300_000
