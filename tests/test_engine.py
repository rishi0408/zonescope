from datetime import date

import pytest

from app import engine
from app.config import Settings
from app.feeds.demo import DemoFeed
from app.market_time import session_open_epoch
from app.models import Bar, StockInput
from app.store import Store

T0 = session_open_epoch(date(2026, 12, 2))


def mk(rows, t0=T0):
    """rows of (o, h, l, c[, v]) -> 5-minute bars from 09:15."""
    out = []
    for i, r in enumerate(rows):
        o, h, l, c = r[:4]
        out.append(Bar(t0 + i * 300, o, h, l, c, r[4] if len(r) > 4 else 1000))
    return out


def mirror(bars, axis=200.0):
    return [Bar(b.t, axis - b.o, axis - b.l, axis - b.h, axis - b.c, b.v) for b in bars]


def daily(n=60, o=100.0, rng=0.02):
    return [Bar(T0 - (n - i) * 86400, o, o * (1 + rng), o, o * (1 + rng / 2), 1e5) for i in range(n)]


# A bullish session: opening range 100-101.5, a pullback ending in a red candle at
# 99.6-100.6, then a forceful rally that closes above the opening-range high and leaves
# a fair-value gap.
BULL_ROWS = [
    (100.0, 101.0, 99.8, 100.8),   # 0  09:15  OR
    (100.8, 101.5, 100.4, 101.2),  # 1  09:20  OR
    (101.2, 101.3, 100.5, 100.7),  # 2  09:25  OR
    (100.7, 100.9, 100.0, 100.2),  # 3  pullback
    (100.2, 100.6, 99.6, 99.9),    # 4  last red candle = order block
    (99.9, 101.2, 99.8, 101.1),    # 5  impulse
    (101.1, 102.6, 101.0, 102.5),  # 6  impulse, closes above OR high 101.5; gap vs bar 4 high 100.6
    (102.5, 103.0, 102.2, 102.8),  # 7
]


def test_efficiency_and_adr():
    assert engine.efficiency([1, 2, 3, 4]) == pytest.approx(1.0)
    assert engine.efficiency([1, 2, 1, 2, 1]) == pytest.approx(0.0)
    assert engine.efficiency([10, 11, 10.5, 12]) == pytest.approx(2 / 3)
    adr = engine.avg_daily_range(daily(rng=0.02))
    assert adr == pytest.approx(0.02)
    # one freak day is clipped at 3x the median
    d = daily(rng=0.02)
    d[-1] = Bar(d[-1].t, 100, 150, 100, 140)
    assert engine.avg_daily_range(d) < 0.02 * 1.1


def test_round_tick():
    assert engine.round_tick(100.03) == 100.05
    assert engine.round_tick(100.04, "down") == 100.0
    assert engine.round_tick(100.01, "up") == 100.05


def test_swing_points():
    bars = mk([(1, 2, 0.5, 1), (1, 3, 0.8, 2), (2, 5, 1.5, 4), (4, 4.5, 2, 3), (3, 3.5, 1, 2), (2, 2.5, 0.2, 1), (1, 3, 0.9, 2), (2, 3.2, 1.8, 3)])
    highs, lows = engine.swing_points(bars, k=2)
    assert highs == [(2, 5)]
    assert lows == [(5, 0.2)]


def test_bullish_block_detected_on_opening_range_break():
    bars = mk(BULL_ROWS)
    blocks = engine.detect_blocks(bars, 3, atr=0.8, highs=[], lows=[])
    bull = [b for b in blocks if b.side == "bull"]
    assert len(bull) == 1
    b = bull[0]
    assert (b.ob_index, b.break_index, b.broke) == (4, 6, "opening range")
    assert (b.bottom, b.top) == (99.6, 100.6)
    assert b.status == "intact"


def test_block_breaks_on_close_through_far_side_and_counts_retests():
    rows = BULL_ROWS + [
        (102.8, 102.9, 100.4, 100.9),  # 8  dips into the block top (100.6): first retest
        (100.9, 101.8, 100.8, 101.6),  # 9  back out
        (101.6, 101.7, 99.2, 99.4),    # 10 closes below the block bottom 99.6: broken
    ]
    blocks = engine.detect_blocks(mk(rows), 3, atr=0.8, highs=[], lows=[])
    b = [x for x in blocks if x.side == "bull"][0]
    assert b.retests == 1
    assert b.status == "broken" and b.broken_index == 10


def test_slow_drift_is_not_an_order_block():
    rows = [(100.5, 101, 100.4, 100.9), (100.9, 101.2, 100.6, 101.0), (101.0, 101.4, 100.7, 100.8),
            (100.8, 100.9, 100.3, 100.5),     # red candle at the turn
            (100.5, 101.2, 100.4, 101.1), (101.1, 101.5, 100.85, 101.45)]
    # closes 0.05 above the range high, no gap, far less than one average bar beyond the block
    assert engine.detect_blocks(mk(rows), 3, atr=0.8, highs=[], lows=[]) == []
    # the same break with a forceful close does make a block from that red candle
    forceful = rows[:5] + [(101.1, 102.2, 100.85, 102.1)]
    [b] = engine.detect_blocks(mk(forceful), 3, atr=0.8, highs=[], lows=[])
    assert b.ob_index == 3


def test_no_opposite_candle_at_the_turn_means_no_block():
    rows = [(100, 101, 99.8, 100.5), (100.5, 101.2, 100.3, 101), (101, 101.4, 100.6, 101.3),
            (101.3, 101.5, 101.0, 101.45), (101.45, 102.8, 101.4, 102.7)]   # all green
    assert engine.detect_blocks(mk(rows), 3, atr=0.8, highs=[], lows=[]) == []


def test_bearish_is_the_mirror_of_bullish():
    bars = mirror(mk(BULL_ROWS))
    blocks = engine.detect_blocks(bars, 3, atr=0.8, highs=[], lows=[])
    bear = [b for b in blocks if b.side == "bear"]
    assert len(bear) == 1 and (bear[0].ob_index, bear[0].break_index) == (4, 6)
    assert (bear[0].bottom, bear[0].top) == (pytest.approx(99.4), pytest.approx(100.4))


def _stock(bars, ltp, sym="AAA", sector="Banks", prev_close=100.0, **kw):
    return StockInput(symbol=sym, sector=sector, daily=daily(), bars=bars, partial=None, ltp=ltp,
                      day_open=bars[0].o, prev_close=prev_close, vwap=101.0, **kw)


def test_setup_levels_are_ordered_and_rr_matches():
    bars = mk(BULL_ROWS)
    a = engine.analyze(_stock(bars, ltp=102.8, prev_high=104.0), T0)
    assert a.side == "bull" and a.current is not None
    s = a.setup
    assert s["stop"] < s["block_bottom"] <= s["z"] <= s["block_top"] < s["t1"] <= s["t2"]
    assert s["rr"] == pytest.approx((s["t2"] - s["z"]) / (s["z"] - s["stop"]), abs=0.01)
    assert s["state"] == "above zone"
    # the previous-day high is liquidity ahead
    assert 104.0 in (s["t1"], s["t2"])


def test_bearish_setup_levels_are_mirrored():
    bars = mirror(mk(BULL_ROWS))
    a = engine.analyze(_stock(bars, ltp=97.2, prev_close=100.0, prev_low=96.0), T0)
    assert a.side == "bear"
    s = a.setup
    assert s["t2"] <= s["t1"] < s["block_bottom"] <= s["z"] <= s["block_top"] < s["stop"]
    assert s["rr"] > 0


def test_event_risk_gets_no_levels():
    bars = mirror(mk(BULL_ROWS))
    # previous close far above: a fall of more than 2.5 ADR (ADR is 2%)
    a = engine.analyze(_stock(bars, ltp=97.2, prev_close=104.0), T0)
    assert a.event_risk and a.setup is None


def test_picks_respect_sector_cap_and_skip_event_risk():
    bars = mk(BULL_ROWS)
    stocks = [
        _stock(bars, 102.9, "B1", "Banks"),
        _stock(bars, 102.8, "B2", "Banks"),
        _stock(bars, 102.7, "B3", "Banks"),
        _stock(bars, 102.6, "IT1", "IT"),
        _stock(mirror(bars), 97.0, "X1", "IT", prev_close=104.0),   # event risk, bearish
    ]
    analyses = [engine.analyze(s, T0) for s in stocks]
    board = engine.build_board(analyses, {}, engine.BoardSettings(board_size=20, picks=3, sector_cap=2))
    assert board["picks"]["bullish"] == ["B1", "B2", "IT1"]
    rules = {r["symbol"]: r["rule"] for r in board["bullish"] + board["bearish"]}
    assert rules["B3"] == "NOT PICKED · sector cap"
    assert rules["X1"] == "NOT PICKED · event risk"
    assert board["picks"]["bearish"] == []
    assert board["counts"] == {"bullish": 4, "bearish": 1, "total": 5}


def test_rank_change_against_previous_minute():
    bars = mk(BULL_ROWS)
    analyses = [engine.analyze(_stock(bars, p, s), T0) for s, p in (("A", 102.9), ("B", 102.5))]
    board = engine.build_board(analyses, {"A": ("bull", 2), "B": ("bull", 1)}, engine.BoardSettings())
    by = {r["symbol"]: r for r in board["bullish"]}
    assert by["A"]["rank_change"] == 1 and by["B"]["rank_change"] == -1
    assert not by["A"]["entered"]


def test_no_look_ahead_on_a_demo_session():
    """Blocks found on the first n bars are exactly the blocks a full-day scan formed by bar n."""
    s = Settings(mode="demo", demo_start="15:29", demo_speed=0.01)
    st = Store(s)
    f = DemoFeed(s, st)
    st.feed = f
    f.start()
    checked = 0
    for sym in list(st.stocks)[:40]:
        bars = st.stocks[sym].builder.closed
        atr = 0.5
        hi, lo = engine.swing_points(bars)
        full = engine.detect_blocks(bars, 3, atr, hi, lo)
        for n in (20, 40, 60):
            part = bars[:n]
            phi, plo = engine.swing_points(part)
            early = engine.detect_blocks(part, 3, atr, phi, plo)
            assert [(b.side, b.ob_index, b.break_index) for b in early] == \
                   [(b.side, b.ob_index, b.break_index) for b in full if b.break_index < n]
            checked += 1
    assert checked == 120
