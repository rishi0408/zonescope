"""Overview readings: Risk Dial, breadth, leaders and the Money Map."""
from types import SimpleNamespace as NS

import pytest

from app import market


def a(sym, sector, chg, turnover=1e8, vwap_side="above", buildup=None, oi_chg=None):
    return NS(symbol=sym, sector=sector, ltp=100 + chg, prev_close=100.0, chg=chg, turnover=turnover,
              vwap_side=vwap_side, buildup=buildup, oi_chg=oi_chg)


def test_dial_is_50_when_everything_is_even():
    d = market.risk_dial(50, 50, 50, 50, 20, 40, 0.0, 1.0, 0.0)
    assert d["score"] == pytest.approx(50) and d["label"] == "Balanced" and d["coverage"] == 1.0


def test_dial_reweights_missing_parts_and_labels():
    up = market.risk_dial(90, 10, 80, 20, 0, 0, None, None, None)      # only breadth and VWAP known
    assert up["coverage"] == pytest.approx(0.45) and up["score"] == pytest.approx((90 * .25 + 80 * .2) / .45, abs=0.1)
    assert up["label"] == "Risk-on"
    assert [p["value"] for p in up["parts"]][2:] == [None, None, None]
    down = market.risk_dial(10, 90, 15, 85, 5, 50, -1.5, 1.0, 12.0)
    assert down["score"] < 30 and down["label"] == "Risk-off"
    assert market.risk_dial(1, 1, 0, 0, 0, 0, None, None, None)["score"] is None   # too few stocks


def test_labels_cover_the_whole_scale():
    assert [market.dial_label(x) for x in (0, 29.9, 30, 45, 55, 70, 100)] == \
        ["Risk-off", "Risk-off", "Defensive", "Balanced", "Leaning risk-on", "Risk-on", "Risk-on"]


def test_build_counts_and_groups():
    rows = [a("A", "Banks", 2.0, 5e9, buildup="Long build-up"), a("B", "Banks", -1.0, 1e9, "below", "Short build-up"),
            a("C", "IT", 0.5, 2e9, buildup="Short covering"), a("D", "IT", 0.0, 0, "below"),
            NS(symbol="E", sector="IT", ltp=None, prev_close=None, chg=0, turnover=0, vwap_side=None, buildup=None, oi_chg=None)]
    out = market.build(rows, 0.4, 1.0, -3.0)
    assert out["count"] == 4
    assert out["breadth"] == {"adv": 2, "dec": 1, "unch": 1, "above_vwap": 2, "below_vwap": 2,
                              "buildups": {"Long build-up": 1, "Short covering": 1, "Short build-up": 1, "Long unwinding": 0}}
    assert [r["sym"] for r in out["leaders"]][:2] == ["A", "C"] and out["laggards"][0]["sym"] == "B"
    assert [r["sym"] for r in out["active"]] == ["A", "C", "B"]           # zero turnover left out
    banks = out["money_map"][0]
    assert banks["sector"] == "Banks" and banks["turnover"] == 6e9
    assert banks["chg"] == pytest.approx((2.0 * 5 - 1.0 * 1) / 6, abs=0.01)   # turnover-weighted
    assert banks["count"] == 2 and banks["adv"] == 1


def test_overview_is_cached_per_board_version():
    from app.config import Settings
    from app.feeds.demo import DemoFeed
    from app.store import Store
    s = Settings(mode="demo", demo_start="12:00")
    st = Store(s)
    st.feed = DemoFeed(s, st)
    st.feed.start()
    first = market.overview(st)
    assert market.overview(st) is first
    st.compute()
    again = market.overview(st)
    assert again is not first and again["count"] == first["count"] > 150
    assert again["risk"]["coverage"] == 1.0
