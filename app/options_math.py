"""Option maths: prices, greeks, implied volatility and option-chain readings.

Black-76 (options on a forward) is used throughout: index and stock options in India are
priced off the future, and the forward can be read from the chain itself by put-call
parity at the at-the-money strike. Rates are a flat 6.5% a year. Time runs to the 15:30
close on expiry day and never drops below one hour, so expiry-day numbers stay sane.
"""
from __future__ import annotations

import math
from datetime import date, datetime

from .market_time import expiry_close

RATE = 0.065
YEAR_SECONDS = 365.0 * 24 * 3600
MIN_T = 3600 / YEAR_SECONDS
SQRT2 = math.sqrt(2.0)


def ncdf(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / SQRT2))


def npdf(x: float) -> float:
    return math.exp(-0.5 * x * x) / math.sqrt(2 * math.pi)


def years_to_expiry(now: datetime, expiry: date) -> float:
    return max(MIN_T, (expiry_close(expiry) - now).total_seconds() / YEAR_SECONDS)


def _d1d2(f: float, k: float, t: float, vol: float) -> tuple[float, float]:
    sd = vol * math.sqrt(t)
    d1 = (math.log(f / k) + 0.5 * sd * sd) / sd
    return d1, d1 - sd


def black76(f: float, k: float, t: float, vol: float, call: bool, r: float = RATE) -> float:
    disc = math.exp(-r * t)
    if vol <= 0 or t <= 0:
        return disc * max(0.0, (f - k) if call else (k - f))
    d1, d2 = _d1d2(f, k, t, vol)
    if call:
        return disc * (f * ncdf(d1) - k * ncdf(d2))
    return disc * (k * ncdf(-d2) - f * ncdf(-d1))


def black_scholes(s: float, k: float, t: float, vol: float, call: bool, r: float = RATE) -> float:
    """Spot-based price: the same as Black-76 on the forward s·e^(rt)."""
    return black76(s * math.exp(r * t), k, t, vol, call, r)


def greeks(f: float, k: float, t: float, vol: float, call: bool, r: float = RATE) -> dict:
    """Delta (vs the forward), gamma, vega per 1 vol point, theta per calendar day."""
    disc = math.exp(-r * t)
    if vol <= 0 or t <= 0:
        itm = (f > k) if call else (f < k)
        return {"delta": (1.0 if call else -1.0) * disc * itm, "gamma": 0.0, "vega": 0.0, "theta": 0.0}
    d1, d2 = _d1d2(f, k, t, vol)
    sq = math.sqrt(t)
    delta = disc * ncdf(d1) if call else -disc * ncdf(-d1)
    gamma = disc * npdf(d1) / (f * vol * sq)
    vega = disc * f * npdf(d1) * sq / 100
    price = black76(f, k, t, vol, call, r)
    theta = (-disc * f * npdf(d1) * vol / (2 * sq) + r * price) / 365
    return {"delta": delta, "gamma": gamma, "vega": vega, "theta": theta}


def implied_vol(price: float, f: float, k: float, t: float, call: bool, r: float = RATE) -> float | None:
    """Volatility that reproduces the price (bisection, 1%–500%). None if no volatility can."""
    if price is None or price <= 0 or f <= 0 or k <= 0 or t <= 0:
        return None
    lo, hi = 0.01, 5.0
    if price < black76(f, k, t, lo, call, r) - 1e-9 or price > black76(f, k, t, hi, call, r) + 1e-9:
        return None
    for _ in range(80):
        mid = 0.5 * (lo + hi)
        if black76(f, k, t, mid, call, r) > price:
            hi = mid
        else:
            lo = mid
        if hi - lo < 1e-6:
            break
    return 0.5 * (lo + hi)


# ------------------------------------------------------------------ chain readings

def pcr(strikes: list[dict]) -> float | None:
    """Put-call ratio of open interest across the chain."""
    ce = sum(s["ce"]["oi"] or 0 for s in strikes)
    pe = sum(s["pe"]["oi"] or 0 for s in strikes)
    return round(pe / ce, 3) if ce else None


def max_pain(strikes: list[dict]) -> float | None:
    """The expiry price at which option buyers, in total, would collect the least."""
    if not strikes:
        return None
    best, best_pay = None, None
    for s in strikes:
        x = s["strike"]
        pay = sum((max(0.0, x - o["strike"]) * (o["ce"]["oi"] or 0) + max(0.0, o["strike"] - x) * (o["pe"]["oi"] or 0))
                  for o in strikes)
        if best_pay is None or pay < best_pay:
            best, best_pay = x, pay
    return best


def walls(strikes: list[dict]) -> tuple[float | None, float | None]:
    """(call wall, put wall): the strikes with the most call and the most put open interest."""
    if not strikes:
        return None, None
    cw = max(strikes, key=lambda s: s["ce"]["oi"] or 0)
    pw = max(strikes, key=lambda s: s["pe"]["oi"] or 0)
    return (cw["strike"] if cw["ce"]["oi"] else None), (pw["strike"] if pw["pe"]["oi"] else None)


def atm_strike(strikes: list[dict], spot: float) -> dict | None:
    return min(strikes, key=lambda s: abs(s["strike"] - spot)) if strikes and spot else None


def forward_from_parity(atm: dict, t: float, r: float = RATE) -> float | None:
    """F = K + (C − P)·e^(rt), from the at-the-money call and put."""
    c, p = atm["ce"]["ltp"], atm["pe"]["ltp"]
    if not c or not p:
        return None
    return atm["strike"] + (c - p) * math.exp(r * t)


def atm_iv(atm: dict, f: float, t: float) -> float | None:
    """At-the-money volatility (a fraction): the chain's own IVs, else solved from prices."""
    ivs = [x for x in (atm["ce"].get("iv"), atm["pe"].get("iv")) if x and x > 0]
    if ivs:
        return sum(ivs) / len(ivs) / 100
    solved = [implied_vol(atm["ce"]["ltp"], f, atm["strike"], t, True),
              implied_vol(atm["pe"]["ltp"], f, atm["strike"], t, False)]
    solved = [x for x in solved if x]
    return sum(solved) / len(solved) if solved else None


def implied_range(f: float, iv: float, t: float) -> tuple[float, float]:
    """One standard deviation either side of the forward over time t."""
    move = f * iv * math.sqrt(t)
    return f - move, f + move


def summarize(strikes: list[dict], spot: float, now: datetime, expiry: date) -> dict:
    """Every chain-wide reading ZoneScope shows."""
    t = years_to_expiry(now, expiry)
    atm = atm_strike(strikes, spot)
    out = {"spot": round(spot, 2) if spot else None, "pcr": pcr(strikes), "max_pain": max_pain(strikes),
           "t_days": round(t * 365, 2), "atm": None, "forward": None, "atm_iv": None,
           "range_today": None, "range_expiry": None, "straddle": None}
    out["call_wall"], out["put_wall"] = walls(strikes)
    if atm is None:
        return out
    out["atm"] = atm["strike"]
    f = forward_from_parity(atm, t) or spot
    iv = atm_iv(atm, f, t)
    out["forward"] = round(f, 2)
    if atm["ce"]["ltp"] and atm["pe"]["ltp"]:
        out["straddle"] = round(atm["ce"]["ltp"] + atm["pe"]["ltp"], 2)
    if iv:
        out["atm_iv"] = round(iv * 100, 2)
        day = min(t, 1 / 365)
        lo, hi = implied_range(spot or f, iv, day)
        out["range_today"] = [round(lo, 2), round(hi, 2)]
        lo, hi = implied_range(f, iv, t)
        out["range_expiry"] = [round(lo, 2), round(hi, 2)]
    return out
