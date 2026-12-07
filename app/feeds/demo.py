"""A synthetic market for working off-hours.

Each replay generates one session for every stock in the sector map: 60 days of daily
history, a gap at the open, a day drift built from a market, a sector and a stock
factor, and a few pullback-then-impulse episodes so order blocks form the way they do
on real charts. The clock runs DEMO_SPEED times faster than real time and loops.

The Stocks pages also get a year of older daily bars (for 52-week and 1-year figures),
earlier sessions' 5-minute closes (for 15- and 60-minute readings), a top-5 order book
and a circuit band. These come from separate random streams, so adding them changed
nothing in the market above for a given seed.
"""
from __future__ import annotations

import math
import random
import time
import zlib
from dataclasses import dataclass
from functools import lru_cache
from datetime import date, datetime, timedelta

from ..indicators import history_stats
from ..market_time import IST, OPEN, SESSION_MINUTES, at, epoch, previous_trading_day
from ..models import Bar
from ..store import MTF_KEEP
from .. import options_math as om
from ..universe import demo_universe
from . import demo_market

HOLD_MINUTES = 20     # session minutes the closing board stays up before the replay restarts
OLDER_DAYS = 200      # extra daily bars before the 60 recent ones, for yearly figures
MTF_SESSIONS = 8      # earlier sessions of 5-minute closes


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


@lru_cache(maxsize=8)
def _days_before(first: date, n: int) -> tuple[int, ...]:
    """Session-open epochs of the n trading days before `first`, oldest first."""
    days, d = [], first
    for _ in range(n):
        d = previous_trading_day(d)
        days.append(epoch(at(d, OPEN)))
    return tuple(reversed(days))


def _t(x: float) -> float:
    return round(x * 20) / 20          # the 0.05 tick, cheaper than _tick for bulk history


def _older_daily(rng: random.Random, recent: list[Bar], adr: float, n: int = OLDER_DAYS,
                 trend_sd: float = 0.0012) -> list[Bar]:
    """n daily bars before recent[0], with a yearly drift, ending where recent[0] opens.

    trend_sd is the drift per session: 0.0012 is about ±30% a year at one sigma.
    """
    times = _days_before(datetime.fromtimestamp(recent[0].t, IST).date(), n)
    g, u, ex = rng.gauss, rng.random, math.exp
    drift = ex(rng.gauss(0, trend_sd))
    rows, p = [], 1.0
    for _ in times:
        o = p * (1 + g(0, 0.25 * adr))
        span = adr * ex(g(0, 0.3))
        lo = o * (1 - span * (0.15 + 0.7 * u()))
        hi = max(lo * (1 + span), o)
        lo = min(lo, o)
        c = lo + (hi - lo) * u()
        rows.append((o, hi, lo, c))
        p = c * drift
    f = recent[0].o / p
    return [Bar(t, _t(o * f), _t(h * f), _t(l * f), _t(c * f), 0.0) for t, (o, h, l, c) in zip(times, rows)]


def _session_closes(rng: random.Random, bar: Bar, n: int = SESSION_MINUTES // 5) -> list[float]:
    """n 5-minute closes through one daily bar: a random walk pinned from its open to its close."""
    sigma = (bar.h - bar.l) / (2.5 * math.sqrt(n)) or bar.c * 1e-4
    g = rng.gauss
    walk, w = [], 0.0
    for _ in range(n):
        w += g(0, sigma)
        walk.append(w)
    step = (walk[-1] - (bar.c - bar.o)) / n
    o, h, l = bar.o, bar.h, bar.l
    out = [_t(min(h, max(l, o + x - step * (i + 1)))) for i, x in enumerate(walk)]
    out[-1] = bar.c
    return out


def _mtf_closes(rng: random.Random, daily: list[Bar]) -> dict:
    c5, c15, c60 = [], [], []
    for bar in daily[-MTF_SESSIONS:]:
        closes = _session_closes(rng, bar)
        c5 += closes
        c15 += closes[2::3]
        c60 += closes[11::12] + ([closes[-1]] if len(closes) % 12 else [])
    return {"c5": c5[-MTF_KEEP["c5"]:], "c15": c15[-MTF_KEEP["c15"]:], "c60": c60[-MTF_KEEP["c60"]:]}


def _demo_depth(sym: str, minute: int, ltp: float, ratio: float, base_qty: float) -> tuple:
    """A plausible top-5 book around ltp, the same for a given stock and minute."""
    r = random.Random(zlib.crc32(f"{sym}:{minute}".encode()))
    tick = 0.05 if ltp < 1000 else 0.10 if ltp < 5000 else 0.50
    gap = r.choice((1, 1, 1, 2, 2, 3))                  # spread in ticks
    best_bid = round(math.floor(ltp / tick + 1e-9) * tick, 2)
    best_ask = round(best_bid + gap * tick, 2)
    bids, asks = [], []
    pb, pa = best_bid, best_ask
    for i in range(5):
        qb = int(base_qty * 2 * ratio * r.lognormvariate(0, 0.6) * (1 + 0.25 * i)) + 1
        qa = int(base_qty * 2 * (1 - ratio) * r.lognormvariate(0, 0.6) * (1 + 0.25 * i)) + 1
        bids.append((round(pb, 2), qb, max(1, qb // r.randint(40, 400))))
        asks.append((round(pa, 2), qa, max(1, qa // r.randint(40, 400))))
        pb -= tick * r.choice((1, 1, 2))
        pa += tick * r.choice((1, 1, 2))
    return bids, asks


def _vix_minutes(rng: random.Random, v0: float, nifty: list[tuple]) -> list[tuple]:
    """India VIX for the demo: moves against NIFTY's minute returns and drifts back to its mean."""
    out, v, prev = [], v0 * (1 + rng.gauss(0, 0.02)), nifty[0][0]
    for o, _, _, c, _ in nifty:
        r = c / prev - 1 if prev else 0.0
        prev = c
        start = v
        v = v * math.exp(-7.0 * r + rng.gauss(0, 0.0015)) + 0.01 * (v0 - v)
        v = max(9.0, min(32.0, v))
        hi, lo = max(start, v) * (1 + abs(rng.gauss(0, 0.0008))), min(start, v) * (1 - abs(rng.gauss(0, 0.0008)))
        out.append((round(start, 2), round(hi, 2), round(lo, 2), round(v, 2), 0.0))
    return out


class DemoFeed:
    mode = "demo"
    chain_simulated = True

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
        self.index_days: dict[str, _Day] = {}
        self._meta = None
        self._carry = 0.0
        self._depth_min: int | None = None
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
        sector_f = {sec: rng.gauss(0, 0.35) for sec in sorted({s for _, s in universe})}   # sorted: same market every run
        r3 = random.Random(self.s.demo_seed * 1000 + loop + 700_000)   # Stocks-page extras, own stream
        self.days = {}
        self._depth_min = None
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
            full = _older_daily(r3, daily, adr) + daily
            stats = history_stats(full)
            # the generated daily volumes are placeholders; size the average to today's turnover
            stats["avg_vol20"] = base_vol * SESSION_MINUTES * 3.0 * r3.uniform(0.75, 1.3)
            store.new_stock(sym, sec, daily=full[-80:], prev_close=prev.c, prev_high=prev.h,
                            prev_low=prev.l, prev_oi=prev_oi, stats=stats, mtf=_mtf_closes(r3, daily),
                            circuit=(_tick(prev.c * 0.9), _tick(prev.c * 1.1)))
        # NIFTY 50 reference
        idx_prev = round(rng.uniform(23000, 27000), 2)
        idx_min = _gen_minutes(rng, idx_prev * (1 + rng.gauss(0, 0.002)), 0.009, market, False, 1.0)
        self.index_day = _Day(idx_min, _aggregate(idx_min, session_open), [], [])
        # The other indices and India VIX, from their own random stream so the stocks above
        # stay exactly as they were for a given seed.
        r2 = random.Random(self.s.demo_seed * 1000 + loop + 500_000)
        prev = {"NIFTY": idx_prev, "BANKNIFTY": round(r2.uniform(48000, 57000), 2),
                "FINNIFTY": round(r2.uniform(22000, 27000), 2), "MIDCPNIFTY": round(r2.uniform(11000, 13800), 2),
                "VIX": round(r2.uniform(11, 20), 2)}
        drift = {"BANKNIFTY": 0.7 * market + 0.6 * sector_f.get("Banks", 0.0),
                 "FINNIFTY": 0.7 * market + 0.6 * sector_f.get("Financials", 0.0),
                 "MIDCPNIFTY": 0.9 * market + r2.gauss(0, 0.3)}
        days = {"NIFTY": self.index_day}
        for iid, d in drift.items():
            mins = _gen_minutes(r2, prev[iid] * (1 + r2.gauss(0, 0.002)), 0.011, d, False, 1.0)
            days[iid] = _Day(mins, _aggregate(mins, session_open), [], [])
        vix = _vix_minutes(r2, prev["VIX"], idx_min)
        days["VIX"] = _Day(vix, _aggregate(vix, session_open), [], [])
        self.index_days = days
        self._meta = None
        # Stock futures trade at a premium for the days left to the monthly expiry.
        self._carry = (demo_market.demo_expiries(self.session_date)[1][0] - self.session_date).days / 365
        with store.lock:
            for iid, day in days.items():
                ix = store.indices[iid]
                ix.prev_close = prev[iid]
                ix.daily = _gen_daily(r2, prev[iid], 0.055 if iid == "VIX" else 0.011, self.session_date)
                last = ix.daily[-1]
                last.c, last.h, last.l = prev[iid], max(last.h, prev[iid]), min(last.l, prev[iid])
                adr = 0.055 if iid == "VIX" else 0.011
                ix.stats = history_stats(_older_daily(r3, ix.daily, adr, trend_sd=0.0005) + ix.daily)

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
                oi_at = lambda mm, d=day: float(int(d.prev_oi * (1 + d.oi_trend * mm / SESSION_MINUTES
                                                                 + 0.004 * math.sin(mm / 17 + d.oi_phase))))
                st.oi = oi_at(m)
                n_bars = closed_n + (1 if n_full < SESSION_MINUTES else 0)
                if len(st.oi_bars) == n_bars and n_bars:
                    st.oi_bars[-1] = (st.oi_bars[-1][0], st.oi)
                else:
                    st.oi_bars = [(store.session_open + i * 300, oi_at(min((i + 1) * 5, m))) for i in range(n_bars)]
                crc = zlib.crc32(sym.encode())
                tilt = ((crc % 200) - 100) / 1e5
                if crc % 7 == 0:                       # about one in seven trades below carry, as before a dividend
                    tilt -= 0.004 + (crc % 60) / 1e4
                st.fut_ltp = round(round(ltp * math.exp(om.RATE * self._carry) * (1 + tilt) / 0.05) * 0.05, 2)
                move = (ltp / st.day_open - 1) / max(day.adr, 1e-6)
                ratio = 0.5 + 0.12 * math.tanh(move) + 0.06 * math.sin(m / 7 + day.oi_phase)
                st.book_buy = float(int(1e5 * ratio))
                st.book_sell = float(int(1e5 * (1 - ratio)))
                st.volume = day.cum_v[n_full] + (mins[n_full][4] * f if n_full < SESSION_MINUTES else 0.0)
                book = st.depth
                if (n_full != self._depth_min or book is None    # a new simulated book each minute,
                        or not book[0][0][0] <= ltp <= book[1][0][0]):   # or when the price leaves the spread
                    st.depth = _demo_depth(sym, n_full, ltp, ratio, mins[min(n_full, SESSION_MINUTES - 1)][4])
            self._depth_min = n_full
            closed_n = n_full // 5
            for iid, day in self.index_days.items():
                ix = store.indices.get(iid)
                if ix is None:
                    continue
                im = day.minutes
                if n_full < SESSION_MINUTES:
                    price, hi, lo = self._within_minute(im[n_full], f)
                    done = im[closed_n * 5:n_full]
                    partial = Bar(store.session_open + closed_n * 300, done[0][0] if done else im[n_full][0],
                                  max([x[1] for x in done] + [hi]), min([x[2] for x in done] + [lo]), price, 0.0)
                else:
                    price, partial = im[-1][3], None
                seen = im[:n_full] or im[:1]
                ix.ltp = price
                ix.day_open = im[0][0]
                ix.day_high = max([x[1] for x in seen] + [price])
                ix.day_low = min([x[2] for x in seen] + [price])
                ix.builder.closed = day.bars5[:closed_n]
                ix.builder.partial = partial

    # -------------------------------------------------------------- option chains (chains.py calls these)

    def options_meta(self):
        if self._meta is None:
            with self.store.lock:
                prices = {s: st.prev_close for s, st in self.store.stocks.items() if st.prev_close}
            self._meta = demo_market.build_meta(self.session_date, prices)
        return self._meta

    def _chain_inputs(self, symbol: str):
        """(spot now, at-the-money volatility, is it an index, its 5-minute (time, close) so far)."""
        store = self.store
        with store.lock:
            if symbol in store.indices:
                ix = store.indices[symbol]
                vix = store.indices["VIX"].ltp or 14.0
                return (ix.ltp, vix / 100 * demo_market.INDEX_IV_SCALE.get(symbol, 1.0), True,
                        [(b.t, b.c) for b in ix.bars()])
            st = store.stocks.get(symbol)
            adr = self.days[symbol].adr if symbol in self.days else 0.02
            bars = (list(st.builder.closed) + ([st.builder.partial] if st.builder.partial else [])) if st else []
            return (st.ltp if st else None, max(0.15, min(0.9, adr * math.sqrt(252) / 1.6)), False,
                    [(b.t, b.c) for b in bars])

    def fetch_chain(self, symbol: str, key: str, expiry: str) -> list:
        from datetime import date as _date
        spot, vol, is_index, _ = self._chain_inputs(symbol)
        return demo_market.chain_rows(symbol, spot, vol, self.now(), _date.fromisoformat(expiry),
                                      self.s.demo_seed, self.loop or 0, self.session_min, is_index)

    def fetch_option_bars(self, key: str, sd) -> list:
        """Simulated 5-minute candles for one demo contract (key DEMO|SYMBOL|EXPIRY|STRIKE|CE/PE)."""
        from datetime import date as _date
        try:
            _, symbol, exp, strike, right = key.split("|")
            expiry, k = _date.fromisoformat(exp), float(strike)
        except ValueError:
            return []
        spot, vol, is_index, under = self._chain_inputs(symbol)
        rows = demo_market.chain_rows(symbol, spot, vol, self.now(), expiry, self.s.demo_seed,
                                      self.loop or 0, self.session_min, is_index)
        side = "call_options" if right == "CE" else "put_options"
        row = next((r for r in rows if abs(r["strike_price"] - k) < 1e-6), None)
        md = row[side]["market_data"] if row else {"oi": 0.0, "prev_oi": 0.0}
        return demo_market.option_path(key, k, right == "CE", expiry, under, vol, md["oi"], md["prev_oi"],
                                       self.s.demo_seed, self.loop or 0)
