"""Simulated option chains and expiries for the demo market.

Everything here is invented, and every payload built from it is marked simulated. Prices
come from Black-76 on a volatility smile (puts a little dearer than calls) around an
at-the-money volatility taken from the demo India VIX (indices) or the stock's own
daily range. Open interest bunches two to four strikes out of the money on each side,
with extra at round-number strikes, and builds a little through the session.
"""
from __future__ import annotations

import calendar
import math
import random
import zlib
from datetime import date, timedelta

from .. import options_math as om
from ..instruments import Instruments, OptionUnderlying
from ..market_time import SESSION_MINUTES, is_trading_day

INDEX_STEP = {"NIFTY": 50, "BANKNIFTY": 100, "FINNIFTY": 50, "MIDCPNIFTY": 25}
INDEX_LOT = {"NIFTY": 75, "BANKNIFTY": 35, "FINNIFTY": 65, "MIDCPNIFTY": 140}
INDEX_IV_SCALE = {"NIFTY": 1.0, "BANKNIFTY": 1.15, "FINNIFTY": 1.05, "MIDCPNIFTY": 1.25}


def _back_to_trading_day(d: date) -> date:
    while not is_trading_day(d):
        d -= timedelta(days=1)
    return d


def _last_tuesday(year: int, month: int) -> date:
    last = date(year, month, calendar.monthrange(year, month)[1])
    return last - timedelta(days=(last.weekday() - 1) % 7)


def demo_expiries(today: date) -> tuple[list[date], list[date]]:
    """(weekly-and-monthly for NIFTY, monthly only for the rest), by a simple rule."""
    monthly, y, m = [], today.year, today.month
    while len(monthly) < 3:
        d = _back_to_trading_day(_last_tuesday(y, m))
        if d >= today:
            monthly.append(d)
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    weekly, d = [], today
    while len(weekly) < 4:
        if d.weekday() == 1:
            e = _back_to_trading_day(d)
            if e >= today:
                weekly.append(e)
        d += timedelta(days=1)
    return sorted(set(weekly) | set(monthly[:2])), monthly


def stock_step(price: float) -> float:
    for limit, step in ((100, 1), (250, 2.5), (500, 5), (1000, 10), (2500, 20), (5000, 50)):
        if price < limit:
            return step
    return 100


def stock_lot(price: float) -> int:
    return max(25, int(round(600_000 / max(price, 1) / 25)) * 25)


def build_meta(today: date, stocks: dict[str, float]) -> Instruments:
    """Option underlyings for the demo: the four indices and every demo stock."""
    nifty_exps, monthly = demo_expiries(today)
    mon = [d.isoformat() for d in monthly]
    options = {"NIFTY": OptionUnderlying("DEMO|NIFTY", INDEX_LOT["NIFTY"], [d.isoformat() for d in nifty_exps], mon)}
    for iid in ("BANKNIFTY", "FINNIFTY", "MIDCPNIFTY"):
        options[iid] = OptionUnderlying(f"DEMO|{iid}", INDEX_LOT[iid], mon, mon)
    for sym, price in stocks.items():
        options[sym] = OptionUnderlying(f"DEMO|{sym}", stock_lot(price), mon, mon)
    return Instruments(today.isoformat(), [], {}, options)


def smile_vol(atm_vol: float, k: float, f: float, t: float) -> float:
    """The demo's volatility smile: a little dearer away from the money, puts dearer than calls."""
    sd = atm_vol * math.sqrt(t)
    m = max(-4.0, min(4.0, math.log(k / f) / sd)) if sd > 0 else 0.0
    return atm_vol * (1 + 0.035 * m * m - 0.06 * m)


def option_path(key: str, strike: float, call: bool, expiry: date, underlying: list[tuple[int, float]],
                atm_vol: float, oi_now: float, prev_oi: float, seed: int, loop: int) -> list[tuple]:
    """5-minute (time, close, volume, OI) for one demo contract, priced off the underlying's bars.
    OI moves from yesterday's figure to the chain's current figure along a noisy path."""
    from datetime import datetime
    from ..market_time import IST
    rng = random.Random(zlib.crc32(f"{seed}|{loop}|{key}".encode()))
    n = len(underlying)
    out = []
    for i, (t, spot) in enumerate(underlying):
        tt = om.years_to_expiry(datetime.fromtimestamp(t + 300, IST), expiry)
        f = spot * math.exp(om.RATE * tt)
        price = _tick(om.black76(f, strike, tt, smile_vol(atm_vol, strike, f, tt), call))
        p = (i + 1) / n
        wiggle = rng.gauss(0, 0.06) * abs(oi_now - prev_oi) if i < n - 1 else 0.0
        oi = max(0.0, float(int(prev_oi + (oi_now - prev_oi) * p ** 0.8 + wiggle)))
        vol = float(int(max(oi_now, 1) * rng.uniform(0.004, 0.03) * (1.8 if i < 6 else 1.0)))
        out.append((t, price, vol, oi))
    return out


def _tick(x: float) -> float:
    return max(0.05, round(round(x / 0.05) * 0.05, 2))


def chain_rows(symbol: str, spot: float, atm_vol: float, now, expiry: date, seed: int, loop: int,
               session_min: float, is_index: bool) -> list[dict]:
    """One expiry's chain in the shape Upstox's put/call option chain returns."""
    if not spot or spot <= 0:
        return []
    t = om.years_to_expiry(now, expiry)
    f = spot * math.exp(om.RATE * t)
    step = INDEX_STEP.get(symbol) or stock_step(spot)
    n_side = 20 if is_index else 12
    centre = round(f / step) * step
    rng = random.Random(zlib.crc32(f"{seed}|{loop}|{symbol}|{expiry.isoformat()}".encode()))
    base = (rng.uniform(4e6, 9e6) if is_index else rng.uniform(1.5e5, 1.2e6)) * (0.5 + 0.5 * math.exp(-t * 365 / 30))
    c_peak, p_peak = rng.uniform(2, 4), rng.uniform(2, 4)
    c_width, p_width = rng.uniform(2.5, 4.5), rng.uniform(2.5, 4.5)
    build = 0.88 + 0.12 * min(1.0, session_min / SESSION_MINUTES)
    round_every = step * (10 if is_index and step < 100 else 5)
    rows = []
    for i in range(-n_side, n_side + 1):
        k = centre + i * step
        if k <= 0:
            continue
        x = (k - f) / step                                       # strikes away from the forward
        vol = smile_vol(atm_vol, k, f, t)
        wob = 1 + 0.08 * math.sin(i * 1.7 + loop)
        bonus = 1.6 if abs(k % round_every) < 1e-6 else 1.0
        ce_oi = base * (0.08 + math.exp(-((x - c_peak) / c_width) ** 2)) / (1 + math.exp(-(x + 1.5))) * wob * bonus
        pe_oi = base * (0.08 + math.exp(-((x + p_peak) / p_width) ** 2)) / (1 + math.exp(x - 1.5)) * wob * bonus
        row = {"expiry": expiry.isoformat(), "strike_price": float(k), "underlying_key": f"DEMO|{symbol}",
               "underlying_spot_price": round(spot, 2)}
        for name, call, oi in (("call_options", True, ce_oi), ("put_options", False, pe_oi)):
            price = _tick(om.black76(f, k, t, vol, call))
            g = om.greeks(f, k, t, vol, call)
            oi_now = float(int(oi * build))
            prev = float(int(oi * (1 - rng.uniform(-0.12, 0.22))))
            spread = max(0.05, round(price * 0.004 / 0.05) * 0.05)
            row[name] = {
                "instrument_key": f"DEMO|{symbol}|{expiry.isoformat()}|{k:g}|{'CE' if call else 'PE'}",
                "market_data": {"ltp": price, "volume": float(int(oi_now * rng.uniform(0.4, 2.5))),
                                "oi": oi_now, "close_price": price, "bid_price": max(0.05, round(price - spread, 2)),
                                "bid_qty": 0, "ask_price": round(price + spread, 2), "ask_qty": 0, "prev_oi": prev},
                "option_greeks": {"vega": round(g["vega"], 4), "theta": round(g["theta"], 4),
                                  "gamma": round(g["gamma"], 6), "delta": round(g["delta"], 4),
                                  "iv": round(vol * 100, 2), "pop": None},
            }
        rows.append(row)
    return rows
