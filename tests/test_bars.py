from app.bars import BarBuilder
from app.models import Bar

T0 = 1_764_733_500  # any 09:15 epoch works; only offsets matter


def test_ticks_build_five_minute_bars():
    b = BarBuilder(T0)
    b.on_tick(T0 + 1, 100, 1000)
    b.on_tick(T0 + 60, 101, 1500)
    b.on_tick(T0 + 200, 99, 1800)
    b.on_tick(T0 + 299, 100.5, 2000)
    assert b.closed == []
    assert (b.partial.o, b.partial.h, b.partial.l, b.partial.c, b.partial.v) == (100, 101, 99, 100.5, 1000)
    b.on_tick(T0 + 301, 102, 2600)
    assert len(b.closed) == 1 and b.closed[0].c == 100.5
    assert b.partial.t == T0 + 300 and b.partial.v == 600


def test_roll_closes_a_quiet_bar_and_late_ticks_are_ignored():
    b = BarBuilder(T0)
    b.on_tick(T0 + 10, 100, 10)
    b.roll(T0 + 305)
    assert len(b.closed) == 1 and b.partial is None
    b.on_tick(T0 + 299, 99, 20)          # late tick for the closed bar
    assert b.partial is None and b.closed[0].l == 100


def test_ticks_before_the_open_are_ignored():
    b = BarBuilder(T0)
    b.on_tick(T0 - 60, 100, 10)
    assert b.partial is None and b.closed == []


def test_seed_merges_history_with_tick_bars():
    b = BarBuilder(T0)
    b.on_tick(T0 + 610, 105, 5000)        # ticks arrived first, in the 09:25 bar
    hist = [Bar(T0, 100, 101, 99, 100.5, 1000), Bar(T0 + 300, 100.5, 102, 100, 101, 1200)]
    partial = Bar(T0 + 600, 101, 104, 100.8, 103, 900)
    b.seed(hist, partial)
    assert [x.t for x in b.closed] == [T0, T0 + 300]
    assert b.partial.t == T0 + 600
    assert b.partial.o == 101 and b.partial.h == 105 and b.partial.c == 105
