"""Option maths against identities that must hold whatever the inputs."""
import math
from datetime import date, datetime

import pytest

from app import options_math as om
from app.market_time import IST


def chain(oi):
    """oi: {strike: (call_oi, put_oi)} with flat prices."""
    return [{"strike": k, "ce": {"ltp": 1.0, "oi": c, "iv": None}, "pe": {"ltp": 1.0, "oi": p, "iv": None}}
            for k, (c, p) in sorted(oi.items())]


@pytest.mark.parametrize("k", [22000, 24500, 27000])
def test_put_call_parity(k):
    f, t, vol = 24500.0, 30 / 365, 0.14
    c, p = om.black76(f, k, t, vol, True), om.black76(f, k, t, vol, False)
    assert c - p == pytest.approx(math.exp(-om.RATE * t) * (f - k), abs=1e-6)


def test_black_scholes_is_black76_on_the_forward():
    s, t = 1500.0, 0.1
    assert om.black_scholes(s, 1500, t, 0.3, True) == pytest.approx(om.black76(s * math.exp(om.RATE * t), 1500, t, 0.3, True))


@pytest.mark.parametrize("call", [True, False])
@pytest.mark.parametrize("k", [23000, 24500, 26000])
def test_implied_vol_recovers_the_input(call, k):
    f, t = 24500.0, 12 / 365
    price = om.black76(f, k, t, 0.17, call)
    assert om.implied_vol(price, f, k, t, call) == pytest.approx(0.17, abs=1e-4)


def test_implied_vol_rejects_impossible_prices():
    assert om.implied_vol(0, 100, 100, 0.1, True) is None
    assert om.implied_vol(0.0001, 100, 150, 0.1, False) is None      # below intrinsic
    assert om.implied_vol(500, 100, 100, 0.1, True) is None          # above the forward


def test_greeks_behave():
    f, t = 24500.0, 7 / 365
    c, p = om.greeks(f, 24500, t, 0.13, True), om.greeks(f, 24500, t, 0.13, False)
    assert 0.45 < c["delta"] < 0.55 and -0.55 < p["delta"] < -0.45
    assert c["delta"] - p["delta"] == pytest.approx(math.exp(-om.RATE * t))
    assert c["gamma"] == pytest.approx(p["gamma"]) and c["vega"] > 0 and c["theta"] < 0
    deep = om.greeks(f, 20000, t, 0.13, True)
    assert deep["delta"] > 0.99 and deep["gamma"] < c["gamma"]


def test_time_runs_to_the_close_with_a_one_hour_floor():
    exp = date(2026, 12, 8)
    morning = datetime(2026, 12, 8, 9, 30, tzinfo=IST)
    assert om.years_to_expiry(morning, exp) * 365 * 24 == pytest.approx(6.0)
    late = datetime(2026, 12, 8, 15, 29, tzinfo=IST)
    assert om.years_to_expiry(late, exp) == om.MIN_T
    assert om.years_to_expiry(datetime(2026, 12, 8, 16, 0, tzinfo=IST), exp) == om.MIN_T


def test_pcr_max_pain_and_walls():
    s = chain({100: (10, 500), 110: (50, 300), 120: (400, 60), 130: (900, 5)})
    assert om.pcr(s) == pytest.approx(865 / 1360, abs=1e-3)
    assert om.walls(s) == (130, 100)
    # Buyers' total payout at each settle: 110 -> 10*10 + 500*0... computed by brute force.
    def pay(x):
        return sum(max(0, x - k) * c + max(0, k - x) * p for k, (c, p) in
                   {100: (10, 500), 110: (50, 300), 120: (400, 60), 130: (900, 5)}.items())
    assert om.max_pain(s) == min((100, 110, 120, 130), key=pay)
    assert om.pcr([]) is None and om.max_pain([]) is None and om.walls([]) == (None, None)


def test_summary_reads_forward_and_range_from_the_chain():
    now = datetime(2026, 12, 2, 11, 0, tzinfo=IST)
    exp = date(2026, 12, 8)
    t = om.years_to_expiry(now, exp)
    f, vol = 24510.0, 0.15
    strikes = []
    for k in range(24000, 25050, 50):
        strikes.append({"strike": float(k),
                        "ce": {"ltp": round(om.black76(f, k, t, vol, True), 2), "oi": 1000, "iv": None},
                        "pe": {"ltp": round(om.black76(f, k, t, vol, False), 2), "oi": 1000, "iv": None}})
    spot = f * math.exp(-om.RATE * t)
    s = om.summarize(strikes, spot, now, exp)
    assert s["atm"] == 24500 and s["forward"] == pytest.approx(f, abs=1)
    assert s["atm_iv"] == pytest.approx(15.0, abs=0.1)
    lo, hi = s["range_expiry"]
    assert hi - lo == pytest.approx(2 * f * vol * math.sqrt(t), rel=0.01)
    lo_d, hi_d = s["range_today"]
    assert hi_d - lo_d < hi - lo and lo_d < spot < hi_d
