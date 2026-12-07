"""A synthetic market for working off-hours.

Each replay generates one session for every stock in the sector map: 60 days of daily
history, a gap at the open, a day drift built from a market, a sector and a stock
factor, and a few pullback-then-impulse episodes so order blocks form the way they do
on real charts. The clock runs DEMO_SPEED times faster than real time and loops.
"""
from __future__ import annotations

import math
import random
import time
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from ..market_time import IST, OPEN, SESSION_MINUTES, at, epoch, previous_trading_day
from ..models import Bar
from ..universe import demo_universe

HOLD_MINUTES = 20     # session minutes the closing board stays up before the replay restarts


def _tick(x: float) -> float:
    return round(round(x / 0.05) * 0.05, 2)


@dataclass
class _Day:
    minutes: list[tuple[float, float, float, float, float]]   # o, h, l, c, v per minute
    bars5: list[Bar]
    cum_pv: list[float]
    cum_v: list[float]
    prev_oi: float = 0.0
    oi_trend: float = 0.0
    oi_phase: float = 0.0
    adr: float = 0.02


def _ushape(t: int) -> float:
    return 0.8 + 1.2 * math.exp(-t / 25) + 0.6 * math.exp(-(SESSION_MINUTES - t) / 40)


def _gen_minutes(rng: random.Random, o0: float, adr: float, drift: float, impulses: bool,
                 base_vol: float) -> list[tuple]:
    n = SESSION_MINUTES
    sigma = adr / 36 * rng.uniform(0.85, 1.2)
    mu = [drift * adr / n] * n
    sig = [sigma * (2.2 if t < 5 else 1.4 if t < 15 else 1.0) for t in range(n)]
    choppy = abs(drift) < 0.35 and rng.random() < 0.5
    if impulses:
        main = 1 if drift >= 0 else -1
        for _ in range(rng.randint(2, 3)):
            t0 = rng.randint(18, 330)
            d = main if rng.random() < 0.55 + 0.3 * min(abs(drift), 1.0) else -main
            pull, burst, k = rng.randint(4, 9), rng.randint(3, 6), rng.uniform(1.2, 1.9)
            for t in range(t0, min(n, t0 + pull)):
                mu[t] -= d * sigma * 0.5
            for t in range(t0 + pull, min(n, t0 + pull + burst)):
                mu[t] += d * sigma * k
    out, p = [], o0
    for t in range(n):
        r = mu[t] + sig[t] * rng.gauss(0, 1)
        if choppy:
            r -= 0.05 * (p / o0 - 1)
        c = p * (1 + r)
        wick = sig[t] * 0.4
        o_, c_ = _tick(p), _tick(c)
        h = max(_tick(max(p, c) * (1 + abs(rng.gauss(0, 1)) * wick)), o_, c_)
        l = min(_tick(min(p, c) * (1 - abs(rng.gauss(0, 1)) * wick)), o_, c_)
        v = base_vol * _ushape(t) * (1 + 2.0 * abs(r) / sigma) * rng.lognormvariate(0, 0.35)
        out.append((o_, h, l, c_, float(int(v))))
        p = c
    return out


def _aggregate(minutes: list[tuple], session_open: int) -> list[Bar]:
    bars = []
    for b in range(0, len(minutes), 5):
        chunk = minutes[b:b + 5]
        bars.append(Bar(session_open + (b // 5) * 300, chunk[0][0], max(m[1] for m in chunk),
                        min(m[2] for m in chunk), chunk[-1][3], sum(m[4] for m in chunk)))
    return bars


def _gen_daily(rng: random.Random, price: float, adr: float, session_date: date, n: int = 60) -> list[Bar]:
    days, d = [], session_date
    for _ in range(n):
        d = previous_trading_day(d)
        days.append(d)
    days.reverse()
    out, p = [], price
    for d in days:
        o = p * (1 + rng.gauss(0, 0.25 * adr))
        span = adr * math.exp(rng.gauss(0, 0.3))
        lo = o * (1 - span * rng.uniform(0.15, 0.85))
        hi = lo * (1 + span)
        hi, lo = max(hi, o), min(lo, o)
        c = rng.uniform(lo, hi)
        out.append(Bar(epoch(at(d, OPEN)), _tick(o), _tick(hi), _tick(lo), _tick(c), rng.uniform(1e5, 5e6)))
        p = c
    return out


class DemoFeed:
    mode = "demo"

    def __init__(self, settings, store):
        self.s = settings
        self.store = store
        self.speed = max(0.1, settings.demo_speed)
        try:
            hh, mm = (int(x) for x in settings.demo_start.split(":"))
            self.offset = max(0, min(SESSION_MINUTES - 1, hh * 60 + mm - (9 * 60 + 15)))
        except ValueError:
            self.offset = 45
        self.t_real0 = time.monotonic()
        self.session_date = datetime.now(IST).date()
        self.loop: int | None = None
        self.days: dict[str, _Day] = {}
        self.index_day: _Day | None = None
        self.session_min = 0.0
        self._now = at(self.session_date, OPEN)

    # -------------------------------------------------------------- feed protocol

    def start(self) -> None:
        self.pump()

    def stop(self) -> None:
        pass

    def now(self) -> datetime:
        return self._now

    def status(self) -> dict:
        live = self.session_min < SESSION_MINUTES
        return {
            "state": "demo",
            "label": f"Demo replay ×{self.speed:g}" + ("" if live else " · session closed"),
            "live": live,
            "session_date": self.session_date.isoformat(),
        }

    def pump(self) -> None:
        elapsed = self.offset + (time.monotonic() - self.t_real0) / 60 * self.speed
        cycle = SESSION_MINUTES + HOLD_MINUTES
        loop = int(elapsed // cycle)
        if loop != self.loop:
            self._generate(loop)
        self.session_min = min(elapsed % cycle, float(SESSION_MINUTES))
        self._now = at(self.session_date, OPEN) + timedelta(minutes=self.session_min)
        self._reveal(self.session_min)

    # -------------------------------------------------------------- generation

    def _generate(self, loop: int) -> None:
        self.loop = loop
        rng = random.Random(self.s.demo_seed * 1000 + loop)
        store = self.store
        store.reset(self.session_date)
        session_open = store.session_open
        market = rng.gauss(0, 0.35)
        universe = demo_universe()
        sector_f = {sec: rng.gauss(0, 0.35) for sec in {s for _, s in universe}}
        self.days = {}
        for sym, sec in universe:
            price = round(math.exp(rng.uniform(math.log(90), math.log(5500))), 1)
            adr = rng.uniform(0.012, 0.034)
            daily = _gen_daily(rng, price, adr, self.session_date)
            prev = daily[-1]
            drift = 0.7 * market + 0.6 * sector_f[sec] + rng.gauss(0, 0.45)
            if rng.random() < 0.10:
                drift += math.copysign(rng.uniform(0.4, 0.9), drift or 1.0)
            event = rng.random() < 0.02
            gap = rng.gauss(0, 0.22) * adr - (3.2 * adr if event else 0.0)
            o0 = prev.c * (1 + gap)
            # ₹80–1,500 crore traded a day, spread over 375 minutes (the volume shape averages ~3x)
            base_vol = rng.uniform(80e7, 1500e7) / prev.c / SESSION_MINUTES / 3.0
            minutes = _gen_minutes(rng, o0, adr, drift, True, base_vol)
            cum_pv, cum_v = [0.0], [0.0]
            for m in minutes:
                cum_pv.append(cum_pv[-1] + (m[1] + m[2] + m[3]) / 3 * m[4])
                cum_v.append(cum_v[-1] + m[4])
            prev_oi = float(int(rng.uniform(1e6, 6e7)))
            build = rng.random() < 0.62
            oi_trend = rng.uniform(0.01, 0.10) if build else -rng.uniform(0.01, 0.08)
            self.days[sym] = _Day(minutes, _aggregate(minutes, session_open), cum_pv, cum_v,
                                  prev_oi, oi_trend, rng.uniform(0, 6.28), adr)
            store.new_stock(sym, sec, daily=daily, prev_close=prev.c, prev_high=prev.h,
                            prev_low=prev.l, prev_oi=prev_oi)
        # NIFTY 50 reference
        idx_prev = round(rng.uniform(23000, 27000), 2)
        idx_min = _gen_minutes(rng, idx_prev * (1 + rng.gauss(0, 0.002)), 0.009, market, False, 1.0)
        self.index_day = _Day(idx_min, [], [], [])
        with store.lock:
            store.index.prev_close = idx_prev

    # -------------------------------------------------------------- reveal up to "now"

    @staticmethod
    def _within_minute(m: tuple, f: float) -> tuple[float, float, float]:
        """Price, high and low seen so far inside a minute that is `f` (0..1) done."""
        o, h, l, c, _ = m
        pts = [o, l, h, c] if c >= o else [o, h, l, c]
        seg = min(2, int(f * 3))
        frac = f * 3 - seg
        price = pts[seg] + (pts[seg + 1] - pts[seg]) * frac
        seen = pts[:seg + 1] + [price]
        return _tick(price), max(seen), min(seen)

    def _reveal(self, m: float) -> None:
        n_full = min(int(m), SESSION_MINUTES)
        f = m - n_full if n_full < SESSION_MINUTES else 0.0
        store = self.store
        with store.lock:
            for sym, day in self.days.items():
                st = store.stocks.get(sym)
                if st is None:
                    continue
                mins = day.minutes
                closed_n = n_full // 5
                partial = None
                if n_full < SESSION_MINUTES:
                    b0 = closed_n * 5
                    price, hi, lo = self._within_minute(mins[n_full], f)
                    done = mins[b0:n_full]
                    o = done[0][0] if done else mins[n_full][0]
                    h = max([x[1] for x in done] + [hi])
                    l = min([x[2] for x in done] + [lo])
                    v = sum(x[4] for x in done) + mins[n_full][4] * f
                    partial = Bar(store.session_open + closed_n * 300, o, h, l, price, v)
                    ltp = price
                else:
                    ltp = mins[-1][3]
                st.builder.closed = day.bars5[:closed_n]
                st.builder.partial = partial
                st.ltp = ltp
                st.day_open = mins[0][0]
                vol = day.cum_v[n_full]
                st.vwap = day.cum_pv[n_full] / vol if vol > 0 else ltp
                st.oi = float(int(day.prev_oi * (1 + day.oi_trend * m / SESSION_MINUTES
                                                 + 0.004 * math.sin(m / 17 + day.oi_phase))))
                move = (ltp / st.day_open - 1) / max(day.adr, 1e-6)
                ratio = 0.5 + 0.12 * math.tanh(move) + 0.06 * math.sin(m / 7 + day.oi_phase)
                st.book_buy = float(int(1e5 * ratio))
                st.book_sell = float(int(1e5 * (1 - ratio)))
            if self.index_day:
                im = self.index_day.minutes
                store.index.ltp = im[n_full][3] if n_full < SESSION_MINUTES else im[-1][3]
