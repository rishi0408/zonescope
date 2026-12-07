"""Technical readings used by the Strength, Screens and Stock pages (pure functions).

Everything works on plain lists of closes or Bars, oldest first, and returns None when
there isn't enough history for an honest reading.
"""
from __future__ import annotations

import math

from .models import Bar

TRADING_DAYS = 252
RETURN_DAYS = {"1w": 5, "1m": 21, "3m": 63, "6m": 126, "1y": 252}   # sessions back


# ------------------------------------------------------------------ averages

def pstdev(values: list[float]) -> float:
    """Population standard deviation (plain floats; statistics.pstdev is exact but slow)."""
    n = len(values)
    if n == 0:
        return 0.0
    m = sum(values) / n
    return math.sqrt(max(0.0, sum((v - m) ** 2 for v in values) / n))


def ema_series(values: list[float], n: int) -> list[float]:
    """Exponential moving average, seeded with the simple average of the first n values."""
    if n <= 0 or len(values) < n:
        return []
    k = 2 / (n + 1)
    out = [sum(values[:n]) / n]
    for v in values[n:]:
        out.append(out[-1] + k * (v - out[-1]))
    return out


def ema(values: list[float], n: int) -> float | None:
    s = ema_series(values, n)
    return s[-1] if s else None


def sma(values: list[float], n: int) -> float | None:
    return sum(values[-n:]) / n if n > 0 and len(values) >= n else None


# ------------------------------------------------------------------ oscillators

def rsi(closes: list[float], n: int = 14) -> float | None:
    """Wilder's RSI on the last close. Needs n + 1 closes; more history settles it."""
    if len(closes) < n + 1:
        return None
    gains = losses = 0.0
    for a, b in zip(closes[:n], closes[1:n + 1]):
        d = b - a
        gains += max(d, 0.0)
        losses += max(-d, 0.0)
    avg_g, avg_l = gains / n, losses / n
    for a, b in zip(closes[n:], closes[n + 1:]):
        d = b - a
        avg_g = (avg_g * (n - 1) + max(d, 0.0)) / n
        avg_l = (avg_l * (n - 1) + max(-d, 0.0)) / n
    if avg_l == 0:
        return 100.0 if avg_g > 0 else 50.0
    return 100 - 100 / (1 + avg_g / avg_l)


def macd(closes: list[float], fast: int = 12, slow: int = 26, signal: int = 9) -> dict | None:
    """MACD line, signal line, histogram now and one bar earlier (for crossovers)."""
    if len(closes) < slow + signal:
        return None
    ef, es = ema_series(closes, fast), ema_series(closes, slow)
    line = [f - s for f, s in zip(ef[slow - fast:], es)]
    sig = ema_series(line, signal)
    if len(sig) < 2:
        return None
    hist, prev = line[-1] - sig[-1], line[-2] - sig[-2]
    cross = "up" if prev <= 0 < hist else "down" if prev >= 0 > hist else None
    return {"macd": line[-1], "signal": sig[-1], "hist": hist, "prev_hist": prev, "cross": cross}


def true_ranges(bars: list[Bar]) -> list[float]:
    out = []
    for i, b in enumerate(bars):
        if i == 0:
            out.append(b.h - b.l)
        else:
            pc = bars[i - 1].c
            out.append(max(b.h - b.l, abs(b.h - pc), abs(b.l - pc)))
    return out


def atr(bars: list[Bar], n: int = 14) -> float | None:
    """Wilder's average true range."""
    tr = true_ranges(bars)
    if len(tr) < n + 1:
        return None
    a = sum(tr[1:n + 1]) / n
    for x in tr[n + 1:]:
        a = (a * (n - 1) + x) / n
    return a


def realized_vol(closes: list[float], n: int = 20) -> float | None:
    """Annualised standard deviation of daily log returns over the last n sessions, in %."""
    if len(closes) < n + 1:
        return None
    rets = [math.log(b / a) for a, b in zip(closes[-n - 1:-1], closes[-n:]) if a > 0 and b > 0]
    if len(rets) < n:
        return None
    return pstdev(rets) * math.sqrt(TRADING_DAYS) * 100


# ------------------------------------------------------------------ longer history

def history_stats(daily: list[Bar]) -> dict:
    """What the pages need from up to a year of daily bars, so RAM only keeps the last 80.

    Bars are completed sessions before today, oldest first.
    """
    if not daily:
        return {}
    year = daily[-TRADING_DAYS:]
    closes = [b.c for b in daily]
    hi = max(year, key=lambda b: b.h)
    lo = min(year, key=lambda b: b.l)
    vols = [b.v for b in daily[-20:] if b.v]
    out = {
        "sessions": len(daily),
        "high_52w": hi.h, "high_52w_t": hi.t, "low_52w": lo.l, "low_52w_t": lo.t,
        "ref": {k: (daily[-n].c if len(daily) >= n else None) for k, n in RETURN_DAYS.items()},
        "sma50": sma(closes, 50), "sma200": sma(closes, 200),
        "sma50_prev": sma(closes[:-1], 50), "sma200_prev": sma(closes[:-1], 200),
        "avg_vol20": sum(vols) / len(vols) if vols else None,
        "hv20": realized_vol(closes, 20),
        "ma_cross": ma_cross(closes),
    }
    return out


def ma_cross(closes: list[float], fast: int = 50, slow: int = 200, within: int = 20) -> dict | None:
    """The latest 50/200-day average crossover in the last `within` sessions, if any.

    {"kind": "golden" (50 rose above 200) | "death", "ago": sessions since}.
    """
    if len(closes) < slow + 1:
        return None
    n = len(closes)
    prefix = [0.0]
    for c in closes:
        prefix.append(prefix[-1] + c)

    def avg(end: int, k: int) -> float:            # average of closes[end-k:end]
        return (prefix[end] - prefix[end - k]) / k

    for ago in range(0, min(within, n - slow)):
        end = n - ago
        now = avg(end, fast) - avg(end, slow)
        before = avg(end - 1, fast) - avg(end - 1, slow)
        if before <= 0 < now:
            return {"kind": "golden", "ago": ago}
        if before >= 0 > now:
            return {"kind": "death", "ago": ago}
    return None


def returns(price: float | None, stats: dict | None) -> dict:
    """% change from each reference close (5, 21, 63, 126, 252 sessions back) to now."""
    ref = (stats or {}).get("ref") or {}
    return {k: (round((price / ref[k] - 1) * 100, 2) if price and ref.get(k) else None) for k in RETURN_DAYS}


# ------------------------------------------------------------------ intraday timeframes

def regroup_closes(bars: list[Bar], session_open: int, minutes: int) -> list[float]:
    """Closes of longer bars built from 5-minute bars of one session (the last one may be forming)."""
    out: dict[int, float] = {}
    span = minutes * 60
    for b in bars:
        out[(b.t - session_open) // span] = b.c
    return [out[k] for k in sorted(out)]


# ------------------------------------------------------------------ ranges and breakouts

def breakout(daily: list[Bar], ltp: float | None, day_high: float | None, day_low: float | None,
             stats: dict | None) -> dict:
    """Where today's price sits against the 20-day and 52-week extremes."""
    out = {"hi20": None, "lo20": None, "state": None, "from_52w_high": None, "from_52w_low": None,
           "new_52w": None}
    if len(daily) >= 20:
        out["hi20"] = max(b.h for b in daily[-20:])
        out["lo20"] = min(b.l for b in daily[-20:])
    if ltp and out["hi20"]:
        if ltp > out["hi20"]:
            out["state"] = "20-day high"
        elif ltp < out["lo20"]:
            out["state"] = "20-day low"
    s = stats or {}
    if ltp and s.get("high_52w"):
        out["from_52w_high"] = round((ltp / s["high_52w"] - 1) * 100, 2)
        out["from_52w_low"] = round((ltp / s["low_52w"] - 1) * 100, 2)
        if (day_high or ltp) > s["high_52w"]:
            out["new_52w"] = "high"
        elif (day_low or ltp) < s["low_52w"]:
            out["new_52w"] = "low"
    return out


def _pct_rank(values: list[float], x: float) -> float:
    """Share of values below x, 0..1."""
    if not values:
        return 0.5
    return sum(1 for v in values if v < x) / len(values)


def quiet(daily: list[Bar]) -> dict | None:
    """How tightly a stock has been trading, judged against its own recent past.

    Three readings, each 0 (as wide as it gets) to 100 (as tight as it gets):
      * band:  today's 20-day Bollinger bandwidth against its last 60 values,
      * range: the last 10 sessions' high-low box against the 60 boxes before,
      * atr:   5-day ATR against 40-day ATR (a short-term squeeze).
    The score is their average. NR7 (yesterday's range the smallest of 7) is flagged.
    """
    if len(daily) < 80:
        return None
    closes = [b.c for b in daily]
    widths = []
    for i in range(len(closes) - 60, len(closes) + 1):
        win = closes[i - 20:i]
        m = sum(win) / 20
        widths.append(4 * pstdev(win) / m if m else 0.0)
    band = 100 * (1 - _pct_rank(widths[:-1], widths[-1]))
    boxes = []
    for i in range(len(daily) - 60, len(daily) + 1):
        win = daily[i - 10:i]
        boxes.append((max(b.h for b in win) - min(b.l for b in win)) / win[-1].c)
    box = 100 * (1 - _pct_rank(boxes[:-1], boxes[-1]))
    a5, a40 = atr(daily[-6:], 5), atr(daily[-41:], 40)
    ratio = a5 / a40 if a5 and a40 else 1.0
    squeeze = max(0.0, min(100.0, (1.4 - ratio) / 0.8 * 100))          # 1.4x -> 0, 0.6x -> 100
    ranges = [b.h - b.l for b in daily[-7:]]
    last10 = daily[-10:]
    return {
        "score": round((band + box + squeeze) / 3),
        "band": round(band), "range": round(box), "atr": round(squeeze), "atr_ratio": round(ratio, 2),
        "box_hi": max(b.h for b in last10), "box_lo": min(b.l for b in last10),
        "box_pct": round(boxes[-1] * 100, 2),
        "nr7": ranges[-1] == min(ranges),
    }
