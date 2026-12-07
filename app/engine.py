"""Strength scoring, order-block detection, levels and the ranked board.

Pure functions over plain data: no I/O, no clocks. Every rule only looks at closed
5-minute bars (plus the live price for distances), so nothing is drawn from a bar that
is still moving and there is no look-ahead.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from statistics import mean, median

from .models import Bar, StockInput

TICK = 0.05
SWING_K = 2            # a swing high needs 2 lower highs on each side
OB_LOOKBACK = 15       # bars searched back from a break for the order-block candle
NOISE_BARS = 1         # 09:15 bar is opening noise; strength path starts at 09:20
OR_BARS = 3            # 09:15, 09:20, 09:25 = first 15 minutes


# ---------------------------------------------------------------- helpers

def round_tick(x: float, mode: str = "nearest") -> float:
    n = x / TICK
    if mode == "down":
        n = math.floor(n + 1e-9)
    elif mode == "up":
        n = math.ceil(n - 1e-9)
    else:
        n = round(n)
    return round(n * TICK, 2)


def avg_daily_range(daily: list[Bar], n: int = 50) -> float | None:
    """Mean (high - low) / open over the last n sessions, as a fraction.

    Each day's range is measured against its own open, so splits and bonuses don't
    distort it. One-off huge days are clipped at 3x the median.
    """
    rows = [(b.h - b.l) / b.o for b in daily[-n:] if b.o > 0 and b.h >= b.l]
    if len(rows) < 5:
        return None
    cap = 3 * median(rows)
    return mean(min(r, cap) for r in rows) or None


def efficiency(path: list[float]) -> float:
    """Net move / distance travelled. 1 = straight line, near 0 = chop."""
    if len(path) < 2:
        return 0.0
    travel = sum(abs(b - a) for a, b in zip(path, path[1:]))
    if travel <= 0:
        return 0.0
    return abs(path[-1] - path[0]) / travel


def swing_points(bars: list[Bar], k: int = SWING_K) -> tuple[list[tuple[int, float]], list[tuple[int, float]]]:
    """Confirmed swing highs and lows as (index, price). Needs k closed bars after the pivot."""
    highs, lows = [], []
    for i in range(k, len(bars) - k):
        left, right = bars[i - k:i], bars[i + 1:i + k + 1]
        if bars[i].h > max(b.h for b in left) and bars[i].h >= max(b.h for b in right):
            highs.append((i, bars[i].h))
        if bars[i].l < min(b.l for b in left) and bars[i].l <= min(b.l for b in right):
            lows.append((i, bars[i].l))
    return highs, lows


def _dedupe(levels: list[tuple[float, str]], tol: float) -> list[tuple[float, str]]:
    out: list[tuple[float, str]] = []
    for price, kind in levels:
        if out and abs(price - out[-1][0]) <= tol:
            if kind not in out[-1][1]:
                out[-1] = (out[-1][0], out[-1][1] + " + " + kind)
            continue
        out.append((price, kind))
    return out


# ---------------------------------------------------------------- volume at price

def volume_profile(bars: list[Bar], bins: int = 24) -> dict | None:
    """Volume traded at each price, with the buying part estimated from candles.

    Each bar's volume is spread evenly across the price bins it covered. The buying
    share of a bar is where it closed within its range (close at the high = all
    buying, at the low = all selling): an estimate, not real trade-by-trade data.
    """
    bars = [b for b in bars if b.v > 0]
    if not bars:
        return None
    lo, hi = min(b.l for b in bars), max(b.h for b in bars)
    if hi <= lo:
        return None
    step = (hi - lo) / bins
    vol, buy = [0.0] * bins, [0.0] * bins
    turnover = delta = 0.0
    for b in bars:
        rng = b.h - b.l
        bf = (b.c - b.l) / rng if rng > 0 else 0.5
        i0 = min(bins - 1, int((b.l - lo) / step))
        i1 = min(bins - 1, int((b.h - lo) / step))
        per = b.v / (i1 - i0 + 1)
        for i in range(i0, i1 + 1):
            vol[i] += per
            buy[i] += per * bf
        typical = (b.h + b.l + b.c) / 3
        turnover += b.v * typical
        delta += (2 * bf - 1) * b.v * typical
    total = sum(vol)
    poc_i = max(range(bins), key=lambda i: vol[i])
    lo_i = hi_i = poc_i
    acc = vol[poc_i]
    while acc < 0.7 * total and (lo_i > 0 or hi_i < bins - 1):
        down = vol[lo_i - 1] if lo_i > 0 else -1.0
        up = vol[hi_i + 1] if hi_i < bins - 1 else -1.0
        if up >= down:
            hi_i += 1
            acc += vol[hi_i]
        else:
            lo_i -= 1
            acc += vol[lo_i]
    return {
        "lo": lo, "hi": hi, "step": step, "vol": vol, "buy": buy,
        "poc": lo + (poc_i + 0.5) * step,
        "val": lo + lo_i * step, "vah": lo + (hi_i + 1) * step,
        "buy_share": sum(buy) / total,
        "delta_cr": delta / 1e7,
        "delta_frac": delta / turnover if turnover else 0.0,
    }


def _lean(x: float, band: float) -> str:
    return "bull" if x > band else "bear" if x < -band else "flat"


def flow_checks(a: "Analysis") -> list[dict]:
    """Five order-flow readings. A reading the data source can't supply is 'unknown'."""
    ltp = a.ltp
    checks = []
    if a.vwap:
        d = (ltp / a.vwap - 1) * 100
        checks.append({"key": "vwap", "label": "Price vs VWAP", "text": f"{d:+.2f}% from VWAP", "lean": _lean(d, 0.05)})
    else:
        checks.append({"key": "vwap", "label": "Price vs VWAP", "text": "Unknown: no VWAP from this source", "lean": None})
    if a.poc:
        d = (ltp / a.poc - 1) * 100
        checks.append({"key": "poc", "label": "Price vs POC", "text": f"{d:+.2f}% from the busiest price", "lean": _lean(d, 0.05)})
    else:
        checks.append({"key": "poc", "label": "Price vs POC", "text": "Unknown: no volume yet", "lean": None})
    if a.buy_share is not None:
        s = a.buy_share * 100
        checks.append({"key": "buy", "label": "Buy share", "text": f"{s:.0f}% of volume was buying", "lean": _lean(s - 50, 5)})
        sign = "+" if a.delta_cr >= 0 else "−"
        checks.append({"key": "delta", "label": "Volume delta", "text": f"{sign}₹{abs(a.delta_cr):,.1f} cr net",
                       "lean": _lean(a.delta_frac, 0.05)})
    else:
        checks.append({"key": "buy", "label": "Buy share", "text": "Unknown: no volume yet", "lean": None})
        checks.append({"key": "delta", "label": "Volume delta", "text": "Unknown: no volume yet", "lean": None})
    if a.book_ratio is not None:
        r = a.book_ratio * 100
        checks.append({"key": "book", "label": "Order book", "text": f"{r:.0f}% of resting orders are bids", "lean": _lean(r - 50, 5)})
    else:
        checks.append({"key": "book", "label": "Order book", "text": "Unknown: no order-book depth from this source", "lean": None})
    return checks


# ---------------------------------------------------------------- order blocks

@dataclass
class Block:
    side: str                 # "bull" | "bear"
    ob_index: int             # the order-block candle
    break_index: int          # the bar whose close broke structure
    top: float
    bottom: float
    broke: str                # "swing high" | "swing low" | "opening range"
    level: float              # the structure level that was broken
    status: str = "intact"    # intact | broken
    broken_index: int | None = None
    retests: int = 0
    impulse: float = 0.0      # how far the move that left the block ran, in average bars


def _make_block(bars: list[Bar], side: str, start: int, i: int, atr: float,
                broke: str, level: float) -> Block | None:
    window = range(start, i)
    if len(window) == 0:
        return None
    if side == "bull":
        turn = min(window, key=lambda j: bars[j].l)
        opposite = lambda b: b.c < b.o          # last red candle
    else:
        turn = max(window, key=lambda j: bars[j].h)
        opposite = lambda b: b.c > b.o          # last green candle
    ob = None
    for j in range(min(i - 1, turn + 1), max(start, turn - 3) - 1, -1):
        if opposite(bars[j]):
            ob = j
            break
    if ob is None:
        return None     # no opposite candle at the turn: not an order block
    blk = bars[ob]
    # Displacement: the move must leave a fair-value gap or travel >= 1 average bar
    # beyond the block. A slow drift through a level is not an order block.
    if side == "bull":
        gap = any(bars[x].l > bars[x - 2].h for x in range(max(ob + 2, 2), i + 1))
        far = bars[i].c - blk.h >= atr
    else:
        gap = any(bars[x].h < bars[x - 2].l for x in range(max(ob + 2, 2), i + 1))
        far = blk.l - bars[i].c >= atr
    if not (gap or far):
        return None
    leg = bars[ob + 1:i + 1]
    run = (max(b.h for b in leg) - blk.h) if side == "bull" else (blk.l - min(b.l for b in leg))
    return Block(side, ob, i, top=blk.h, bottom=blk.l, broke=broke, level=level,
                 impulse=round(max(0.0, run) / atr, 1) if atr > 0 else 0.0)


def detect_blocks(bars: list[Bar], or_count: int, atr: float,
                  highs: list[tuple[int, float]], lows: list[tuple[int, float]],
                  k: int = SWING_K) -> list[Block]:
    """Walk closed bars in time order and record every order block of the session."""
    blocks: list[Block] = []
    seen: set[tuple[str, int]] = set()
    hi_confirm = {p + k: (p, price) for p, price in highs}
    lo_confirm = {p + k: (p, price) for p, price in lows}
    up_levels: list[list] = []     # [pivot index, price, still unbroken]
    dn_levels: list[list] = []
    or_high = or_low = None
    or_up_done = or_dn_done = False

    for i, bar in enumerate(bars):
        # 1) age the existing blocks with this bar's close
        for b in blocks:
            if b.status != "intact" or i <= b.break_index:
                continue
            prev = bars[i - 1]
            if b.side == "bull":
                if bar.c < b.bottom:
                    b.status, b.broken_index = "broken", i
                elif bar.l <= b.top < prev.l:
                    b.retests += 1
            else:
                if bar.c > b.top:
                    b.status, b.broken_index = "broken", i
                elif bar.h >= b.bottom > prev.h:
                    b.retests += 1

        # 2) breaks of structure (only after the opening range is complete)
        if i >= or_count:
            if or_high is None:
                or_high = max(b.h for b in bars[:or_count])
                or_low = min(b.l for b in bars[:or_count])
            for side in ("bull", "bear"):
                levels = up_levels if side == "bull" else dn_levels
                if side == "bull":
                    hit = [lv for lv in levels if lv[2] and bar.c > lv[1]]
                    or_hit = not or_up_done and bar.c > or_high
                else:
                    hit = [lv for lv in levels if lv[2] and bar.c < lv[1]]
                    or_hit = not or_dn_done and bar.c < or_low
                if not hit and not or_hit:
                    continue
                for lv in hit:
                    lv[2] = False
                if side == "bull" and or_hit:
                    or_up_done = True
                if side == "bear" and or_hit:
                    or_dn_done = True
                if hit:
                    start = max(lv[0] for lv in hit)
                    level = max(lv[1] for lv in hit) if side == "bull" else min(lv[1] for lv in hit)
                    broke = "swing high" if side == "bull" else "swing low"
                else:
                    start = 0
                    level = or_high if side == "bull" else or_low
                    broke = "opening range"
                start = max(start, i - OB_LOOKBACK)
                blk = _make_block(bars, side, start, i, atr, broke, level)
                if blk and (side, blk.ob_index) not in seen:
                    seen.add((side, blk.ob_index))
                    blocks.append(blk)

        # 3) swings whose right side completes on this bar become structure levels
        if i in hi_confirm:
            up_levels.append([hi_confirm[i][0], hi_confirm[i][1], True])
        if i in lo_confirm:
            dn_levels.append([lo_confirm[i][0], lo_confirm[i][1], True])
    return blocks


# ---------------------------------------------------------------- one stock

@dataclass
class Analysis:
    symbol: str
    sector: str
    ready: bool = False
    ltp: float | None = None
    chg: float = 0.0               # % vs previous close
    adr: float = 0.0               # fraction
    move_adr: float = 0.0          # move from today's open, in ADRs
    eff: float = 0.0
    strength: float = 0.0
    side: str | None = None
    event_risk: bool = False
    atr: float = 0.0
    vwap: float | None = None
    vwap_side: str | None = None
    oi_chg: float | None = None
    buildup: str | None = None
    day_high: float | None = None
    day_low: float | None = None
    or_high: float | None = None
    or_low: float | None = None
    prev_close: float | None = None
    blocks: list[Block] = field(default_factory=list)
    current: Block | None = None
    setup: dict | None = None
    highs: list = field(default_factory=list)
    lows: list = field(default_factory=list)
    bars: list[Bar] = field(default_factory=list)
    partial: Bar | None = None
    # order flow
    profile: dict | None = None
    poc: float | None = None
    val: float | None = None
    vah: float | None = None
    buy_share: float | None = None
    delta_cr: float = 0.0
    delta_frac: float = 0.0
    book_ratio: float | None = None
    turnover: float = 0.0          # rupees traded today
    checks: list = field(default_factory=list)
    agree: int = 0
    known: int = 0
    # filled in by build_board
    score: int = 0
    p: float = 50.0
    rank: int | None = None
    side_n: int = 0
    rank_change: int | None = None
    entered: bool = False
    pick: bool = False
    rule: str = ""
    alignment: dict = field(default_factory=dict)
    conv: int = 0


def _buildup(chg: float, oi_chg: float | None) -> str | None:
    if oi_chg is None or chg == 0 or oi_chg == 0:
        return None
    if chg > 0:
        return "Long build-up" if oi_chg > 0 else "Short covering"
    return "Short build-up" if oi_chg > 0 else "Long unwinding"


BUILDUP_SIDE = {
    "Long build-up": "bull", "Short covering": "bull",
    "Short build-up": "bear", "Long unwinding": "bear",
}


def analyze(st: StockInput, session_open: int, event_risk_adr: float = 2.5,
            adr_lookback: int = 50) -> Analysis:
    a = Analysis(symbol=st.symbol, sector=st.sector, bars=st.bars, partial=st.partial,
                 prev_close=st.prev_close)
    adr = avg_daily_range(st.daily, adr_lookback)
    if adr is None or not st.ltp or not st.day_open or not st.prev_close:
        return a
    a.ready = True
    ltp = a.ltp = st.ltp
    a.adr = adr
    a.chg = (ltp / st.prev_close - 1) * 100

    # Strength: today's move in ADRs, discounted by how choppy the path was since 09:20.
    noise_end = session_open + NOISE_BARS * 300
    path_bars = [b for b in st.bars if b.t >= noise_end]
    path = [path_bars[0].o] + [b.c for b in path_bars] if path_bars else [st.day_open]
    if path[-1] != ltp:
        path.append(ltp)
    a.eff = efficiency(path)
    a.move_adr = (ltp / st.day_open - 1) / adr
    a.strength = a.move_adr * a.eff
    a.side = "bull" if a.strength > 0 else "bear" if a.strength < 0 else None
    a.event_risk = a.chg <= -event_risk_adr * adr * 100

    every = st.bars + ([st.partial] if st.partial else [])
    a.day_high = max([b.h for b in every] + [ltp])
    a.day_low = min([b.l for b in every] + [ltp])
    a.atr = mean(b.h - b.l for b in st.bars[-20:]) if len(st.bars) >= 3 else adr * st.day_open / 9
    a.atr = max(a.atr, ltp * 0.0005, TICK)

    if st.vwap:
        a.vwap = st.vwap
        a.vwap_side = "above" if ltp > st.vwap else "below" if ltp < st.vwap else None
    if st.oi and st.prev_oi:
        a.oi_chg = (st.oi / st.prev_oi - 1) * 100
    a.buildup = _buildup(a.chg, a.oi_chg)

    prof = volume_profile(every)
    if prof:
        a.profile = prof
        a.poc, a.val, a.vah = prof["poc"], prof["val"], prof["vah"]
        a.buy_share, a.delta_cr, a.delta_frac = prof["buy_share"], prof["delta_cr"], prof["delta_frac"]
    if st.book_buy and st.book_sell:
        a.book_ratio = st.book_buy / (st.book_buy + st.book_sell)
    if st.volume and st.vwap:
        a.turnover = st.volume * st.vwap
    else:
        a.turnover = sum((b.h + b.l + b.c) / 3 * b.v for b in every)
    a.checks = flow_checks(a)
    a.known = sum(1 for c in a.checks if c["lean"] is not None)
    a.agree = sum(1 for c in a.checks if a.side and c["lean"] == a.side)

    or_end = session_open + OR_BARS * 300
    or_bars = [b for b in st.bars if b.t < or_end]
    or_complete = bool(or_bars) and any(b.t >= or_end - 300 for b in or_bars)
    if or_bars:
        a.or_high, a.or_low = max(b.h for b in or_bars), min(b.l for b in or_bars)
    a.highs, a.lows = swing_points(st.bars)
    if or_complete:
        a.blocks = detect_blocks(st.bars, len(or_bars), a.atr, a.highs, a.lows)

    if a.side and not a.event_risk:
        mine = [b for b in a.blocks if b.side == a.side and b.status == "intact"]
        if mine:
            a.current = max(mine, key=lambda b: b.break_index)
            a.setup = build_setup(a, st)
    return a


def build_setup(a: Analysis, st: StockInput) -> dict:
    """Zone, the level where the setup is wrong, the liquidity ahead and R:R."""
    blk, bars, ltp, atr = a.current, st.bars, a.ltp, a.atr
    n = len(bars)
    z = round_tick((blk.top + blk.bottom) / 2)
    buf = max(ltp * 0.0006, TICK)
    adr_abs = a.adr * st.day_open
    bull = blk.side == "bull"

    def unbroken_highs():
        return [(h, "swing high") for p, h in a.highs if all(bars[j].c <= h for j in range(p + 1, n))]

    def unbroken_lows():
        return [(l, "swing low") for p, l in a.lows if all(bars[j].c >= l for j in range(p + 1, n))]

    if bull:
        stop = round_tick(blk.bottom - buf, "down")
        base = max(ltp, blk.top)
        cands = unbroken_highs() + [(a.day_high, "day high")]
        if st.prev_high:
            cands.append((st.prev_high, "prev-day high"))
        cands += [(b.bottom, "supply block") for b in a.blocks if b.side == "bear" and b.status == "intact"]
        targets = _dedupe(sorted(c for c in cands if c[0] > base + 0.15 * atr), 0.3 * atr)
        if not targets:
            first = a.day_low + adr_abs
            targets.append((first if first > base + 0.15 * atr else base + 0.35 * adr_abs, "projected"))
        if len(targets) < 2:
            targets.append((targets[-1][0] + 0.35 * adr_abs, "projected"))
        below = unbroken_lows() + [(st.day_open, "day open")]
        if st.prev_close and a.day_low > st.prev_close:
            below.append((st.prev_close, "open gap"))
        below += [(b.top, "older block") for b in a.blocks
                  if b is not blk and b.side == "bull" and b.status == "intact"]
        extras = _dedupe(sorted((c for c in below if c[0] < stop - 0.1 * atr), reverse=True), 0.3 * atr)[:3]
        risk = z - stop
        reward = targets[1][0] - z
        if ltp > blk.top:
            state, dist = "above zone", (ltp - blk.top) / atr
        elif ltp >= blk.bottom:
            state, dist = "in zone", 0.0
        else:
            state, dist = "below block", (blk.bottom - ltp) / atr
    else:
        stop = round_tick(blk.top + buf, "up")
        base = min(ltp, blk.bottom)
        cands = unbroken_lows() + [(a.day_low, "day low")]
        if st.prev_low:
            cands.append((st.prev_low, "prev-day low"))
        cands += [(b.top, "demand block") for b in a.blocks if b.side == "bull" and b.status == "intact"]
        targets = _dedupe(sorted((c for c in cands if c[0] < base - 0.15 * atr), reverse=True), 0.3 * atr)
        if not targets:
            first = a.day_high - adr_abs
            targets.append((first if first < base - 0.15 * atr else base - 0.35 * adr_abs, "projected"))
        if len(targets) < 2:
            targets.append((targets[-1][0] - 0.35 * adr_abs, "projected"))
        above = unbroken_highs() + [(st.day_open, "day open")]
        if st.prev_close and a.day_high < st.prev_close:
            above.append((st.prev_close, "open gap"))
        above += [(b.bottom, "older block") for b in a.blocks
                  if b is not blk and b.side == "bear" and b.status == "intact"]
        extras = _dedupe(sorted(c for c in above if c[0] > stop + 0.1 * atr), 0.3 * atr)[:3]
        risk = stop - z
        reward = z - targets[1][0]
        if ltp < blk.bottom:
            state, dist = "below zone", (blk.bottom - ltp) / atr
        elif ltp <= blk.top:
            state, dist = "in zone", 0.0
        else:
            state, dist = "above block", (ltp - blk.top) / atr

    t1, t2 = targets[0], targets[1]
    return {
        "side": blk.side,
        "z": z,
        "stop": stop,
        "t1": round_tick(t1[0]), "t1_kind": t1[1], "t1_proj": t1[1] == "projected",
        "t2": round_tick(t2[0]), "t2_kind": t2[1], "t2_proj": t2[1] == "projected",
        "rr": round(reward / risk, 2) if risk > 0 else None,
        "risk": round(risk, 2),
        "extras": [{"price": round_tick(p), "kind": k} for p, k in extras],
        "block_top": round(blk.top, 2),
        "block_bottom": round(blk.bottom, 2),
        "broke": blk.broke,
        "retests": blk.retests,
        "impulse": blk.impulse,
        "state": state,
        "dist_atr": round(dist, 2),
        "dist_pct": round((ltp / z - 1) * 100, 2),
        "formed_t": bars[blk.break_index].t,
    }


# ---------------------------------------------------------------- the board

@dataclass
class BoardSettings:
    board_size: int = 20
    picks: int = 3
    sector_cap: int = 2


def build_board(analyses: list[Analysis], prev_ranks: dict, cfg: BoardSettings) -> dict:
    """Cross-stock work: percentiles, sides, ranks, picks, sectors, breadth, conviction."""
    ready = [a for a in analyses if a.ready]
    n = len(ready)
    for i, a in enumerate(sorted(ready, key=lambda x: x.strength)):
        a.p = 100.0 * i / (n - 1) if n > 1 else 50.0

    bulls = sorted((a for a in ready if a.side == "bull"), key=lambda a: -a.strength)
    bears = sorted((a for a in ready if a.side == "bear"), key=lambda a: a.strength)

    by_sector: dict[str, list[Analysis]] = {}
    for a in ready:
        by_sector.setdefault(a.sector, []).append(a)
    sector_avg = {s: mean(x.chg for x in xs) for s, xs in by_sector.items()}
    sectors = sorted(
        (
            {
                "name": s,
                "avg": round(sector_avg[s], 2),
                "strength": round(mean(x.strength for x in xs), 3),
                "n": len(xs),
                "up": sum(1 for x in xs if x.chg > 0),
                "cells": [[x.symbol, round(x.chg, 2)] for x in sorted(xs, key=lambda x: -x.chg)],
            }
            for s, xs in by_sector.items()
        ),
        key=lambda r: -r["avg"],
    )
    breadth_side = "bull" if len(bulls) > len(bears) else "bear" if len(bears) > len(bulls) else None

    ranks: dict[str, tuple[str, int]] = {}
    for side, lst in (("bull", bulls), ("bear", bears)):
        picked = 0
        per_sector: dict[str, int] = {}
        for i, a in enumerate(lst):
            a.rank, a.side_n = i + 1, len(lst)
            prev = prev_ranks.get(a.symbol)
            a.rank_change = prev[1] - a.rank if prev and prev[0] == side else None
            a.entered = a.rank <= cfg.board_size and (prev is None or prev[0] != side or prev[1] > cfg.board_size)
            ranks[a.symbol] = (side, a.rank)

            if a.event_risk:
                a.rule = "NOT PICKED · event risk"
            elif a.setup is None:
                a.rule = "NOT PICKED · no intact block"
            elif picked >= cfg.picks:
                a.rule = f"NOT PICKED · outside top {cfg.picks}"
            elif per_sector.get(a.sector, 0) >= cfg.sector_cap:
                a.rule = "NOT PICKED · sector cap"
            else:
                picked += 1
                per_sector[a.sector] = per_sector.get(a.sector, 0) + 1
                a.pick = True
                a.rule = f"PICK · {'BULLISH' if side == 'bull' else 'BEARISH'} #{picked}"

            want = "above" if side == "bull" else "below"
            sec = sector_avg.get(a.sector, 0.0)
            a.alignment = {
                "board": a.rank <= cfg.board_size,
                "sector": sec > 0 if side == "bull" else sec < 0,
                "breadth": breadth_side == side,
                "vwap": a.vwap_side == want,
            }
            rank_score = a.p / 100 if side == "bull" else 1 - a.p / 100
            oi_score = 0.5 if a.buildup is None else float(BUILDUP_SIDE[a.buildup] == side)
            conv = (0.45 * rank_score + 0.20 * a.eff + 0.10 * a.alignment["vwap"]
                    + 0.10 * oi_score + 0.10 * a.alignment["sector"] + 0.05 * a.alignment["breadth"])
            a.conv = max(0, min(99, int(round(conv * 99))))
            a.score = setup_score(a)

    board_syms = {a.symbol for a in bulls[:cfg.board_size] + bears[:cfg.board_size]}
    strip = [
        {
            "s": a.symbol,
            "c": round(a.chg, 2),
            "side": a.side,
            "b": a.symbol in board_syms,
            "pk": a.pick,
            "er": a.event_risk,
        }
        for a in ready
    ]
    return {
        "bullish": [row(a) for a in bulls[:cfg.board_size]],
        "bearish": [row(a) for a in bears[:cfg.board_size]],
        "picks": {
            "bullish": [a.symbol for a in bulls if a.pick],
            "bearish": [a.symbol for a in bears if a.pick],
        },
        "counts": {"bullish": len(bulls), "bearish": len(bears), "total": n},
        "breadth": {
            "advancing": sum(1 for a in ready if a.chg > 0),
            "declining": sum(1 for a in ready if a.chg < 0),
            "unchanged": sum(1 for a in ready if a.chg == 0),
        },
        "sectors": sectors,
        "leading": sectors[0] if sectors else None,
        "lagging": sectors[-1] if sectors else None,
        "strip": strip,
        "ranks": ranks,
    }


def setup_score(a: Analysis) -> int:
    """0-99: half conviction, a third order-flow agreement, the rest order-block quality."""
    s = a.setup
    if s is None:
        ob_q = 0.0
    elif s["retests"] == 0:
        ob_q = 1.0 if s["dist_atr"] <= 1.5 else 0.7
    else:
        ob_q = 0.5 if s["retests"] == 1 else 0.3
    agree = a.agree / a.known if a.known else 0.0
    return max(0, min(99, int(round(99 * (0.5 * a.conv / 99 + 0.35 * agree + 0.15 * ob_q)))))


def row(a: Analysis) -> dict:
    s = a.setup
    return {
        "symbol": a.symbol,
        "sector": a.sector,
        "ready": a.ready,
        "ltp": round(a.ltp, 2) if a.ltp else None,
        "chg": round(a.chg, 2),
        "strength": round(a.strength, 2),
        "move_adr": round(a.move_adr, 2),
        "eff": round(a.eff, 2),
        "adr": round(a.adr * 100, 2),
        "p": round(a.p, 1),
        "side": a.side,
        "rank": a.rank,
        "side_n": a.side_n,
        "rank_change": a.rank_change,
        "entered": a.entered,
        "pick": a.pick,
        "rule": a.rule,
        "event_risk": a.event_risk,
        "conv": a.conv,
        "vwap": round(a.vwap, 2) if a.vwap else None,
        "vwap_side": a.vwap_side,
        "oi_chg": round(a.oi_chg, 2) if a.oi_chg is not None else None,
        "buildup": a.buildup,
        "alignment": a.alignment,
        "align_n": sum(1 for v in a.alignment.values() if v),
        "setup": s,
        "score": a.score,
        "checks": a.checks,
        "agree": a.agree,
        "known": a.known,
        "poc": round(a.poc, 2) if a.poc else None,
        "val": round(a.val, 2) if a.val else None,
        "vah": round(a.vah, 2) if a.vah else None,
    }


# ---------------------------------------------------------------- funnel view

FUNNEL_SORTS = {        # key(analysis, side): higher ranks first
    "score": lambda a, side: a.score,
    "strength": lambda a, side: abs(a.strength),
    "chg": lambda a, side: a.chg if side == "bull" else -a.chg,   # the move in the side's own direction
    "conv": lambda a, side: a.conv,
}


def _mini_profile(a: Analysis, bins: int = 12) -> dict | None:
    p = a.profile
    if not p:
        return None
    k = len(p["vol"]) // bins
    vol = [sum(p["vol"][i * k:(i + 1) * k]) for i in range(bins)]
    buy = [sum(p["buy"][i * k:(i + 1) * k]) for i in range(bins)]
    top = max(vol) or 1.0
    return {
        "lo": round(p["lo"], 2), "hi": round(p["hi"], 2),
        "v": [round(100 * v / top) for v in vol],
        "b": [round(100 * b / v) if v else 50 for b, v in zip(buy, vol)],
    }


def _path(a: Analysis) -> list[float]:
    pc = a.prev_close or 1.0
    return [round((b.c / pc - 1) * 100, 2) for b in a.bars] + [round(a.chg, 2)]


def _card(a: Analysis) -> dict:
    every = a.bars + ([a.partial] if a.partial else [])
    vwap, pv, vol = [], 0.0, 0.0
    for b in every:
        pv += (b.h + b.l + b.c) / 3 * b.v
        vol += b.v
        vwap.append(round(pv / vol, 2) if vol else round(b.c, 2))
    return {"closes": [round(b.c, 2) for b in every], "vwap": vwap,
            "lo": round(min(b.l for b in every), 2) if every else None,
            "hi": round(max(b.h for b in every), 2) if every else None}


def funnel(analyses: list[Analysis], sort: str = "score", sector: str | None = None, size: int = 20) -> dict:
    """Flow paths for every stock and the ranked funnel for each side."""
    ready = [a for a in analyses if a.ready]
    pool = [a for a in ready if not sector or a.sector == sector]
    key = FUNNEL_SORTS.get(sort, FUNNEL_SORTS["score"])
    out = {"sort": sort if sort in FUNNEL_SORTS else "score", "sector": sector or None}
    for side in ("bull", "bear"):
        ranked = sorted((a for a in pool if a.side == side), key=lambda a: key(a, side), reverse=True)
        top = ranked[:size]
        rows = []
        for i, a in enumerate(top):
            r = row(a)
            r["frank"] = i + 1
            r["mini"] = _mini_profile(a)
            rows.append(r)
        out[side] = {"count": len(ranked), "rows": rows,
                     "cards": [dict(row=rows[i], **_card(a)) for i, a in enumerate(top[:3])]}
    on_funnel = {r["symbol"] for side in ("bull", "bear") for r in out[side]["rows"]}
    out["flow"] = [{"s": a.symbol, "side": a.side, "sec": a.sector, "f": a.symbol in on_funnel, "p": _path(a)}
                   for a in pool if a.side]
    out["total"] = len(pool)
    return out


def detail(a: Analysis, session_open: int) -> dict:
    """Chart payload for one stock."""
    every = a.bars + ([a.partial] if a.partial else [])
    vwap, pv, vol = [], 0.0, 0.0
    for b in every:
        pv += (b.h + b.l + b.c) / 3 * b.v
        vol += b.v
        if vol > 0:
            vwap.append([b.t, round(pv / vol, 2)])
    blocks = []
    for b in a.blocks:
        blocks.append({
            "side": b.side,
            "t_ob": a.bars[b.ob_index].t,
            "t_break": a.bars[b.break_index].t,
            "t_end": a.bars[b.broken_index].t if b.broken_index is not None else None,
            "top": round(b.top, 2),
            "bottom": round(b.bottom, 2),
            "status": b.status,
            "retests": b.retests,
            "broke": b.broke,
            "current": b is a.current,
        })
    return {
        "symbol": a.symbol,
        "sector": a.sector,
        "session_open": session_open,
        "bar_seconds": 300,
        "bars": [b.as_list() for b in a.bars],
        "partial": a.partial.as_list() if a.partial else None,
        "vwap": vwap,
        "prev_close": a.prev_close,
        "or_high": a.or_high,
        "or_low": a.or_low,
        "day_high": a.day_high,
        "day_low": a.day_low,
        "blocks": blocks,
        "setup": a.setup,
        "row": row(a),
    }
