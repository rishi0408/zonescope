"""The per-board Upstox rate budget."""
import threading

from app.feeds.budget import RateBudget


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def test_per_second_cap_is_80_percent_and_resets():
    clk = Clock()
    b = RateBudget(clock=clk)
    assert sum(b.try_acquire("chain") for _ in range(60)) == 40
    clk.t += 1.01
    assert b.try_acquire("chain")


def test_families_are_separate():
    b = RateBudget(clock=Clock())
    for _ in range(40):
        b.try_acquire("chain")
    assert not b.try_acquire("chain") and b.try_acquire("quote")


def test_minute_and_half_hour_caps():
    clk = Clock()
    b = RateBudget(clock=clk)
    taken = 0
    for _ in range(200):                       # 200 seconds, as fast as allowed
        while b.try_acquire("candle"):
            taken += 1
        clk.t += 1
    assert b.used("candle", 60) <= 400
    assert taken <= 1600
    clk.t += 1800
    assert b.try_acquire("candle")


def test_429_pauses_the_family_for_a_minute():
    clk = Clock()
    b = RateBudget(clock=clk)
    b.penalize("quote")
    assert b.paused("quote") and not b.try_acquire("quote")
    clk.t += 61
    assert not b.paused("quote") and b.try_acquire("quote")


def test_acquire_gives_up_when_stopped():
    b = RateBudget(clock=Clock())
    b.penalize("candle", 3600)
    stop = threading.Event()
    stop.set()
    assert b.acquire("candle", stop) is False
