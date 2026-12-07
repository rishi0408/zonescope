"""Technical readings in app/indicators.py, checked against hand-worked and textbook values."""
import math

import pytest

from app import indicators as ind
from app.models import Bar

DAY = 86400


def bars_from(closes, spread=1.0, t0=1_700_000_000):
    """Daily bars around each close, `spread` either side, with steady volume."""
    out, prev = [], closes[0]
    for i, c in enumerate(closes):
        o = prev
        out.append(Bar(t0 + i * DAY, o, max(o, c) + spread, min(o, c) - spread, c, 1000.0))
        prev = c
    return out


def test_ema_is_seeded_with_the_simple_average():
    assert ind.ema_series([1, 2, 3, 4, 5], 3) == [2, 3, 4]       # k = 0.5
    assert ind.ema([1, 2], 3) is None
    assert ind.sma([1, 2, 3, 4], 2) == 3.5 and ind.sma([1], 2) is None


def test_rsi_matches_the_textbook_example():
    # Wilder's worked example (as printed with rounded averages: 70.53, then 66.32)
    c = [44.34, 44.09, 44.15, 43.61, 44.33, 44.83, 45.10, 45.42, 45.84, 46.08, 45.89, 46.03, 45.61, 46.28, 46.28, 46.00]
    assert ind.rsi(c[:15]) == pytest.approx(70.53, abs=0.1)
    assert ind.rsi(c) == pytest.approx(66.32, abs=0.1)
    assert ind.rsi(c[:14]) is None                                    # needs 15 closes


def test_rsi_extremes():
    assert ind.rsi(list(range(1, 30))) == 100.0
    assert ind.rsi(list(range(30, 1, -1))) == pytest.approx(0.0)
    assert ind.rsi([10.0] * 20) == 50.0
    assert ind.rsi([10, 11] * 15) == pytest.approx(50, abs=5)


def test_macd_finds_the_crossover_bar():
    down = [100 - i * 0.5 for i in range(60)]
    up = [down[-1] + i * 1.5 for i in range(1, 30)]
    crossed_at = None
    for n in range(len(down), len(down) + len(up) + 1):
        m = ind.macd((down + up)[:n])
        if m["cross"] == "up":
            crossed_at = n
            break
    assert crossed_at is not None
    m = ind.macd((down + up)[:crossed_at])
    assert m["prev_hist"] <= 0 < m["hist"]
    assert ind.macd([100.0] * 40)["cross"] is None
    assert ind.macd(list(range(30))) is None                          # needs 26 + 9 closes


def test_atr_and_true_range_include_gaps():
    flat = [Bar(i, 100, 102, 98, 100, 1) for i in range(30)]
    assert ind.atr(flat, 14) == pytest.approx(4.0)
    gap = [Bar(0, 100, 101, 99, 100, 1), Bar(1, 110, 111, 109, 110, 1)]
    assert ind.true_ranges(gap) == [2, 11]                            # high 111 against yesterday's close 100


def test_realized_vol():
    steady = [100 * 1.01 ** i for i in range(30)]
    assert ind.realized_vol(steady) == pytest.approx(0.0, abs=1e-9)
    zig = [100 * (1.01 if i % 2 else 1.0) for i in range(30)]
    expected = math.log(1.01) * math.sqrt(252) * 100                   # +-log(1.01) every day
    assert ind.realized_vol(zig) == pytest.approx(expected, rel=1e-6)
    assert ind.realized_vol([1, 2, 3]) is None


def test_history_stats_reads_a_year():
    closes = [100 + i for i in range(300)]                            # rising steadily
    daily = bars_from(closes)
    s = ind.history_stats(daily)
    assert s["sessions"] == 300
    assert s["high_52w"] == 399 + 1 and s["high_52w_t"] == daily[-1].t
    assert s["low_52w"] == daily[-252].l                              # the year starts 252 sessions back
    assert s["ref"] == {"1w": closes[-5], "1m": closes[-21], "3m": closes[-63], "6m": closes[-126], "1y": closes[-252]}
    assert s["sma200"] == pytest.approx(sum(closes[-200:]) / 200)
    assert s["sma50_prev"] == pytest.approx(sum(closes[-51:-1]) / 50)
    assert s["avg_vol20"] == 1000.0 and s["hv20"] is not None
    short = ind.history_stats(bars_from([100.0] * 30))
    assert short["ref"]["1m"] == 100.0 and short["ref"]["3m"] is None and short["sma200"] is None
    assert ind.history_stats([]) == {}


def test_returns_from_reference_closes():
    stats = {"ref": {"1w": 100.0, "1m": 80.0, "3m": None, "6m": 125.0, "1y": None}}
    assert ind.returns(110.0, stats) == {"1w": 10.0, "1m": 37.5, "3m": None, "6m": -12.0, "1y": None}
    assert ind.returns(None, stats)["1w"] is None


def test_ma_cross_finds_recent_crossovers_only():
    assert ind.ma_cross([100.0] * 250 + [110.0] * 5) == {"kind": "golden", "ago": 4}
    assert ind.ma_cross([100.0] * 250 + [90.0] * 3) == {"kind": "death", "ago": 2}
    assert ind.ma_cross([100.0] * 250 + [110.0] * 30) is None         # more than 20 sessions ago
    assert ind.ma_cross([100.0] * 150) is None


def test_regroup_closes_into_longer_bars():
    t0 = 1_000_000
    five = [Bar(t0 + i * 300, 0, 0, 0, float(i), 1) for i in range(75)]   # a full session
    assert ind.regroup_closes(five, t0, 15) == [float(i) for i in range(2, 75, 3)]
    sixty = ind.regroup_closes(five, t0, 60)
    assert len(sixty) == 7 and sixty[:6] == [11.0, 23.0, 35.0, 47.0, 59.0, 71.0] and sixty[-1] == 74.0
    assert ind.regroup_closes(five[:4], t0, 15) == [2.0, 3.0]          # the second 15-minute bar is still forming


def test_breakout_states():
    daily = bars_from([100.0] * 30, spread=2)                         # 20-day range 98..102
    stats = {"high_52w": 120.0, "low_52w": 90.0}
    assert ind.breakout(daily, 103, 103.5, 99, stats)["state"] == "20-day high"
    assert ind.breakout(daily, 97, 101, 96.5, stats)["state"] == "20-day low"
    inside = ind.breakout(daily, 100, 101, 99, stats)
    assert inside["state"] is None and inside["hi20"] == 102 and inside["lo20"] == 98
    assert inside["from_52w_high"] == pytest.approx(-16.67, abs=0.01) and inside["new_52w"] is None
    assert ind.breakout(daily, 119, 121, 99, stats)["new_52w"] == "high"   # the day's high counts
    assert ind.breakout(daily, 91, 99, 89, stats)["new_52w"] == "low"


def test_quiet_scores_a_tightening_range_high():
    import random
    rng = random.Random(7)
    wide = [100 + rng.gauss(0, 3) for _ in range(70)]
    tight = [100 + rng.gauss(0, 0.2) for _ in range(12)]
    calm = ind.quiet(bars_from(wide, 2.0) + bars_from(tight, 0.1, t0=1_700_000_000 + 70 * DAY))
    assert calm["score"] >= 85 and calm["atr_ratio"] < 0.6
    assert calm["box_lo"] < calm["box_hi"] and calm["box_pct"] < 2
    busy = ind.quiet(bars_from(tight * 6, 0.1) + bars_from(wide[:12], 2.0, t0=1_700_000_000 + 72 * DAY))
    assert busy["score"] <= 15
    assert ind.quiet(bars_from(wide)) is None                         # needs 80 sessions


def test_pstdev_matches_statistics():
    import statistics
    v = [1.5, 2.25, 3.0, 7.75, -1.0]
    assert ind.pstdev(v) == pytest.approx(statistics.pstdev(v))
    assert ind.pstdev([]) == 0.0
