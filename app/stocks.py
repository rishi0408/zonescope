"""The Stocks pages: strength against NIFTY, screens, one stock's sheet and its order book.

Everything is read from one board's own store. The board-wide table behind Strength and
Screens is rebuilt at most once per board refresh (cached on ``store.version``), and the
readings that only depend on daily bars are kept per stock until its daily history changes.

These are readings of price, volume and open interest, not advice.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import date

from . import indicators as ind
from .models import Bar
from .options_math import RATE

PERIODS = ("1d", "1w", "1m", "3m", "6m", "1y")
WEIGHTS = {"1w": 0.15, "1m": 0.25, "3m": 0.30, "6m": 0.20, "1y": 0.10}   # for the strength score
SCREENS = ("basis", "rsi", "trend", "breakouts", "quiet")
STRENGTH_INDICES = ("BANKNIFTY", "FINNIFTY", "MIDCPNIFTY")
BULL = {"Long build-up", "Short covering"}
BEAR = {"Short build-up", "Long unwinding"}


@dataclass
class _Item:
    sym: str
    sector: str
    ltp: float | None
    prev_close: float | None
    day_open: float | None
    vwap: float | None
    volume: float | None
    oi: float | None
    prev_oi: float | None
    fut: float | None
    daily: list[Bar]
    stats: dict
    mtf: dict
    bars: list[Bar]
    depth: tuple | None = None
    circuit: tuple | None = None
    book_buy: float | None = None
    book_sell: float | None = None
    day_range: tuple | None = None
    extra: dict = field(default_factory=dict)


def _item(st) -> _Item:
    bars = list(st.builder.closed) + ([st.builder.partial] if st.builder.partial else [])
    return _Item(st.symbol, st.sector, st.ltp, st.prev_close, st.day_open, st.vwap, st.volume, st.oi,
                 st.prev_oi, st.fut_ltp, list(st.daily), st.stats or {}, st.mtf or {}, bars, st.depth,
                 st.circuit, st.book_buy, st.book_sell, st.day_range)


def _day_hilo(a, it) -> tuple:
    """Today's (high, low): the bars' and the exchange's own, which covers the session even
    before its candles are published."""
    rng = it.day_range or (None, None)
    hs = [x for x in ((a.day_high if a else None), rng[1]) if x]
    ls = [x for x in ((a.day_low if a else None), rng[0]) if x]
    return (max(hs) if hs else None), (min(ls) if ls else None)


def _r(x, n=2):
    return None if x is None else round(x, n)


def _pct(a, b):
    return (a / b - 1) * 100 if a and b else None


# ------------------------------------------------------------------ readings per stock

def _period_returns(ltp, prev_close, stats) -> dict:
    out = {"1d": _pct(ltp, prev_close)}
    for k, v in ind.returns(ltp, stats).items():
        out[k] = v
    return out


def _excess(ret: dict, base: dict) -> dict:
    """Return over NIFTY's in each period, as the % gap of the two growth factors."""
    out = {}
    for k in PERIODS:
        a, b = ret.get(k), base.get(k)
        out[k] = ((1 + a / 100) / (1 + b / 100) - 1) * 100 if a is not None and b is not None else None
    return out


def _quadrant(ex: dict) -> str | None:
    m3, m1 = ex.get("3m"), ex.get("1m")
    if m3 is None or m1 is None:
        return None
    if m3 > 0:
        return "Strong" if m1 > 0 else "Fading"
    return "Recovering" if m1 > 0 else "Weak"


def _timeframes(it: _Item, session_open: int) -> dict:
    """Closes per timeframe: earlier sessions (when the feed has them) plus today, forming bar last."""
    today = it.bars
    c5 = list(it.mtf.get("c5", [])) + [b.c for b in today]
    c15 = list(it.mtf.get("c15", [])) + ind.regroup_closes(today, session_open, 15)
    c60 = list(it.mtf.get("c60", [])) + ind.regroup_closes(today, session_open, 60)
    cd = [b.c for b in it.daily] + ([it.ltp] if it.ltp else [])
    return {"5m": c5, "15m": c15, "60m": c60, "1d": cd}


def _static(store, it: _Item) -> dict:
    """Readings from daily bars alone, cached per stock until its daily history changes."""
    key = (len(it.daily), it.daily[-1].t if it.daily else 0)
    cache = store.stocks_static
    hit = cache.get(it.sym)
    if hit and hit[0] == key:
        return hit[1]
    d = it.daily
    out = {
        "quiet": ind.quiet(d),
        "hi20": max(b.h for b in d[-20:]) if len(d) >= 20 else None,
        "lo20": min(b.l for b in d[-20:]) if len(d) >= 20 else None,
        "atr14": ind.atr(d, 14),
    }
    cache[it.sym] = (key, out)
    return out


def _reading(store, it: _Item, a, session_open: int, nifty_ret: dict, expiry: str | None, today: date) -> dict:
    stats = it.stats
    ret = _period_returns(it.ltp, it.prev_close, stats)
    ex = _excess(ret, nifty_ret)
    tf = _timeframes(it, session_open)
    closes = tf["1d"]
    static = _static(store, it)
    e20, e50 = ind.ema(closes, 20), ind.ema(closes, 50)
    sma200, sma50 = stats.get("sma200"), stats.get("sma50")
    stack = None
    if it.ltp and e20 and e50:
        if it.ltp > e20 > e50 and (sma200 is None or e50 > sma200):
            stack = "up"
        elif it.ltp < e20 < e50 and (sma200 is None or e50 < sma200):
            stack = "down"
    m = ind.macd(closes)
    brk = ind.breakout(it.daily, it.ltp, *_day_hilo(a, it), stats)
    or_state = None
    if a and a.or_high and it.ltp:
        or_state = "above" if it.ltp > a.or_high else "below" if it.ltp < a.or_low else "inside"
    avg_vol = stats.get("avg_vol20")
    basis = basis_ann = fair = days = None
    if it.fut and it.ltp:
        basis = (it.fut / it.ltp - 1) * 100
        if expiry:
            days = max(1, (date.fromisoformat(expiry) - today).days)
            basis_ann = basis * 365 / days
            fair = (math.exp(RATE * days / 365) - 1) * 100
    return {
        "sym": it.sym, "sector": it.sector, "ltp": _r(it.ltp), "chg": _r(ret["1d"]),
        "ret": {k: _r(v) for k, v in ret.items()}, "ex": {k: _r(v) for k, v in ex.items()},
        "quad": _quadrant(ex),
        "rsi": {k: _r(ind.rsi(v, 14), 1) for k, v in tf.items()},
        "ema20": _r(e20), "ema50": _r(e50), "sma50": _r(sma50), "sma200": _r(sma200),
        "above200": (it.ltp > sma200) if it.ltp and sma200 else None,
        "stack": stack,
        "macd": {"hist": _r(m["hist"], 3), "cross": m["cross"]} if m else None,
        "ma_cross": stats.get("ma_cross"),
        "hi20": static["hi20"], "lo20": static["lo20"], "brk20": brk["state"],
        "new_52w": brk["new_52w"], "from_high": brk["from_52w_high"], "from_low": brk["from_52w_low"],
        "or": or_state,
        "vol_ratio": _r(it.volume / avg_vol) if it.volume and avg_vol else None,
        "fut": _r(it.fut), "basis": _r(basis, 3), "basis_ann": _r(basis_ann), "fair": _r(fair, 3),
        "carry_gap": _r(basis - fair, 3) if basis is not None and fair is not None else None,
        "days": days, "expiry": expiry if it.fut else None,
        "oi_chg": _r(_pct(it.oi, it.prev_oi)), "buildup": a.buildup if a else None,
        "quiet": static["quiet"],
    }


def _expiries(meta, syms, today: date) -> dict:
    """Each stock future's expiry: its first monthly expiry after today (the contract the feed tracks)."""
    out = {}
    if meta is None:
        return out
    iso = today.isoformat()
    for s in syms:
        u = meta.options.get(s)
        if u is not None:
            out[s] = next((e for e in u.expiries if e > iso), None)
    return out


def _score(rows: list[dict]) -> None:
    """Strength score 1-99: where each stock's weighted return over NIFTY ranks among all stocks."""
    raw = []
    for r in rows:
        num = den = 0.0
        for k, w in WEIGHTS.items():
            v = r["ex"].get(k)
            if v is not None:
                num += w * v
                den += w
        raw.append(num / den if den else None)
    known = sorted(v for v in raw if v is not None)
    n = len(known)
    for r, v in zip(rows, raw):
        if v is None or n == 0:
            r["score"] = None
            continue
        below = sum(1 for x in known if x < v)
        r["score"] = 1 + round(98 * below / max(1, n - 1))


# ------------------------------------------------------------------ the board-wide table

def table(store, meta=None) -> dict:
    """Every stock's readings (cached per board refresh)."""
    if store.snapshot is None:
        store.compute()
    with store.lock:
        version = store.version
        cached = store.stocks_cache
        if cached and cached[0] == version:
            return cached[1]
        items = [_item(st) for st in store.stocks.values()]
        analyses = dict(store.analyses)
        session_open, session_date = store.session_open, store.session_date
        nifty = store.indices.get("NIFTY")
        nifty_ret = _period_returns(nifty.ltp, nifty.prev_close, nifty.stats) if nifty else {}
        others = [(iid, ix.name, ix.ltp, ix.prev_close, dict(ix.stats))
                  for iid, ix in store.indices.items() if iid in STRENGTH_INDICES]
    today = session_date or date.today()
    exp = _expiries(meta, [it.sym for it in items], today)
    rows = [_reading(store, it, analyses.get(it.sym), session_open, nifty_ret, exp.get(it.sym), today)
            for it in items if it.ltp and it.prev_close]
    _score(rows)
    indices = []
    for iid, name, ltp, pc, stats in others:
        ret = _period_returns(ltp, pc, stats)
        indices.append({"id": iid, "name": name, "ret": {k: _r(v) for k, v in ret.items()},
                        "ex": {k: _r(v) for k, v in _excess(ret, nifty_ret).items()}})
    out = {"rows": rows, "nifty": {k: _r(v) for k, v in nifty_ret.items()}, "indices": indices,
           "has_mtf": any(it.mtf.get("c5") for it in items)}
    with store.lock:
        if store.version == version:
            store.stocks_cache = (version, out)
    return out


def _sectors(rows: list[dict]) -> list[dict]:
    groups: dict[str, list[dict]] = {}
    for r in rows:
        groups.setdefault(r["sector"], []).append(r)
    out = []
    for sec, rs in groups.items():
        ex = {}
        for k in PERIODS:
            vals = [r["ex"][k] for r in rs if r["ex"].get(k) is not None]
            ex[k] = round(sum(vals) / len(vals), 2) if vals else None
        scores = [r["score"] for r in rs if r["score"] is not None]
        ranked = sorted((r for r in rs if r["score"] is not None), key=lambda r: r["score"], reverse=True)
        out.append({"sector": sec, "count": len(rs), "ex": ex,
                    "score": round(sum(scores) / len(scores)) if scores else None,
                    "best": ranked[0]["sym"] if ranked else None, "worst": ranked[-1]["sym"] if ranked else None})
    out.sort(key=lambda s: (s["score"] is None, -(s["score"] or 0)))
    return out


def strength(store, meta=None) -> dict:
    t = table(store, meta)
    keep = ("sym", "sector", "ltp", "chg", "ret", "ex", "quad", "score")
    rows = sorted(({k: r[k] for k in keep} for r in t["rows"]),
                  key=lambda r: (r["score"] is None, -(r["score"] or 0)))
    quads = {q: sum(1 for r in rows if r["quad"] == q) for q in ("Strong", "Fading", "Weak", "Recovering")}
    return {"periods": list(PERIODS), "nifty": t["nifty"], "indices": t["indices"], "rows": rows,
            "sectors": _sectors(t["rows"]), "quads": quads,
            "weights": WEIGHTS}


_SCREEN_FIELDS = {
    "basis": ("fut", "basis", "basis_ann", "fair", "carry_gap", "days", "expiry", "oi_chg", "buildup"),
    "rsi": ("rsi",),
    "trend": ("ema20", "ema50", "sma50", "sma200", "above200", "stack", "macd", "ma_cross"),
    "breakouts": ("hi20", "lo20", "brk20", "new_52w", "from_high", "from_low", "or", "vol_ratio"),
    "quiet": ("quiet",),
}


def screen(store, name: str, meta=None) -> dict:
    """One screen's rows: the common columns plus that screen's own."""
    if name not in SCREENS:
        raise KeyError(name)
    t = table(store, meta)
    cols = ("sym", "sector", "ltp", "chg", "score") + _SCREEN_FIELDS[name]
    rows = [{k: r.get(k) for k in cols} for r in t["rows"]]
    if name == "basis":
        rows = [r for r in rows if r["basis"] is not None]
        rows.sort(key=lambda r: r["basis"], reverse=True)
    elif name == "rsi":
        rows.sort(key=lambda r: -(r["rsi"]["1d"] or 0))
    elif name == "trend":
        rows.sort(key=lambda r: ({"up": 0, None: 1, "down": 2}[r["stack"]], -(r["score"] or 0)))
    elif name == "breakouts":
        def rank(r):
            hit = (r["new_52w"] is not None) * 2 + (r["brk20"] is not None)
            return (-hit, -(r["vol_ratio"] or 0))
        rows.sort(key=rank)
    elif name == "quiet":
        rows = [r for r in rows if r["quiet"]]
        rows.sort(key=lambda r: -r["quiet"]["score"])
    return {"name": name, "rows": rows, "has_mtf": t["has_mtf"], "nifty": t["nifty"]}


# ------------------------------------------------------------------ one stock

def _signal(name: str, lean: str | None, text: str) -> dict:
    return {"name": name, "lean": lean, "text": text}


def _signals(r: dict, a, it: _Item) -> list[dict]:
    out = []
    ltp = it.ltp
    if it.vwap and ltp:
        side = "bull" if ltp > it.vwap else "bear" if ltp < it.vwap else None
        out.append(_signal("VWAP", side, f"Price is {'above' if side == 'bull' else 'below' if side else 'at'} "
                                         f"today's VWAP ({it.vwap:,.2f})."))
    if r["ema20"] and ltp:
        side = "bull" if ltp > r["ema20"] else "bear"
        out.append(_signal("20-day EMA", side, f"Price is {'above' if side == 'bull' else 'below'} "
                                               f"the 20-day EMA ({r['ema20']:,.2f})."))
    if r["sma50"] and r["sma200"]:
        side = "bull" if r["sma50"] > r["sma200"] else "bear"
        mc = r["ma_cross"]
        extra = ""
        if mc:
            when = "in the last session" if mc["ago"] == 0 else f"{mc['ago'] + 1} sessions ago"
            extra = f" They crossed {when}."
        out.append(_signal("50 vs 200-day", side, f"The 50-day average is {'above' if side == 'bull' else 'below'} "
                                                  f"the 200-day.{extra}"))
    rd = r["rsi"].get("1d")
    if rd is not None:
        side = "bull" if rd >= 60 else "bear" if rd <= 40 else None
        word = "strong" if side == "bull" else "weak" if side == "bear" else "middling"
        out.append(_signal("Daily RSI", side, f"14-day RSI is {rd:.0f}: {word}."
                           + (" Above 70 is stretched." if rd > 70 else " Below 30 is stretched." if rd < 30 else "")))
    if r["macd"]:
        h, cross = r["macd"]["hist"], r["macd"]["cross"]
        side = "bull" if h > 0 else "bear" if h < 0 else None
        text = f"MACD is {'above' if side == 'bull' else 'below'} its signal line"
        if cross:
            text += f" and crossed {'up' if cross == 'up' else 'down'} today"
        out.append(_signal("Daily MACD", side, text + "."))
    m1 = r["ex"].get("1m")
    if m1 is not None:
        side = "bull" if m1 > 0 else "bear" if m1 < 0 else None
        out.append(_signal("Vs NIFTY", side, f"Over a month it has {'beaten' if m1 > 0 else 'trailed'} "
                                             f"NIFTY by {abs(m1):.1f}%."))
    if r["hi20"] and ltp:
        if r["brk20"] == "20-day high":
            out.append(_signal("20-day range", "bull", f"Trading above the 20-day high ({r['hi20']:,.2f})."))
        elif r["brk20"] == "20-day low":
            out.append(_signal("20-day range", "bear", f"Trading below the 20-day low ({r['lo20']:,.2f})."))
        else:
            out.append(_signal("20-day range", None, f"Inside the 20-day range "
                                                     f"({r['lo20']:,.2f} to {r['hi20']:,.2f})."))
    if r["buildup"]:
        side = "bull" if r["buildup"] in BULL else "bear" if r["buildup"] in BEAR else None
        oi = f" (futures OI {r['oi_chg']:+.1f}%)" if r["oi_chg"] is not None else ""
        out.append(_signal("Futures", side, f"{r['buildup']}{oi}."))
    if it.book_buy and it.book_sell:
        share = it.book_buy / (it.book_buy + it.book_sell)
        side = "bull" if share >= 0.6 else "bear" if share <= 0.4 else None
        out.append(_signal("Order book", side, f"Pending buy orders are {share * 100:.0f}% of all pending "
                                               f"orders."))
    return out


def _series(times: list[int], values: list[float], digits: int = 2) -> list[list]:
    return [[t, round(v, digits)] for t, v in zip(times, values)]


def sheet(store, symbol: str, meta=None) -> dict | None:
    t = table(store, meta)
    r = next((x for x in t["rows"] if x["sym"] == symbol), None)
    with store.lock:
        st = store.stocks.get(symbol)
        if st is None:
            return None
        it = _item(st)
        a = store.analyses.get(symbol)
        session_open = store.session_open
        nifty = store.indices.get("NIFTY")
        n_daily = {b.t: b.c for b in nifty.daily} if nifty else {}
        n_ltp = nifty.ltp if nifty else None
    if r is None:                                  # no price yet
        return {"sym": symbol, "sector": it.sector, "ready": False}
    stats = it.stats
    closes = [b.c for b in it.daily]
    times = [b.t for b in it.daily]
    if it.ltp:
        closes, times = closes + [it.ltp], times + [session_open]
    e20 = ind.ema_series(closes, 20)
    sma50 = [sum(closes[i - 50:i]) / 50 for i in range(50, len(closes) + 1)]
    rs = []
    for tt, c in zip(times, closes):
        nc = n_ltp if tt == session_open else n_daily.get(tt)
        if nc:
            rs.append([tt, c / nc])
    if rs:
        base = rs[0][1]
        rs = [[tt, round(v / base * 100, 2)] for tt, v in rs]
    every = it.bars
    vw, pv, vol = [], 0.0, 0.0
    for b in every:
        pv += (b.h + b.l + b.c) / 3 * b.v
        vol += b.v
        if vol > 0:
            vw.append([b.t, round(pv / vol, 2)])
    day_hilo = _day_hilo(a, it)
    hi, lo = stats.get("high_52w"), stats.get("low_52w")
    if hi and lo and it.ltp:                       # today counts toward the 52 weeks too
        hi, lo = max(hi, day_hilo[0] or it.ltp), min(lo, day_hilo[1] or it.ltp)
    static = _static(store, it)
    atr14 = static["atr14"]
    sig = _signals(r, a, it)
    m = ind.macd(closes)
    macd = None
    if m:
        macd = {k: _r(m[k], 3) for k in ("macd", "signal", "hist")}
        macd["cross"] = m["cross"]
    return {
        "sym": symbol, "sector": it.sector, "ready": True,
        "quote": {
            "ltp": r["ltp"], "chg": r["chg"], "chg_abs": _r(it.ltp - it.prev_close) if it.prev_close else None,
            "prev_close": _r(it.prev_close), "open": _r(it.day_open),
            "high": _r(day_hilo[0]), "low": _r(day_hilo[1]),
            "vwap": _r(it.vwap), "volume": _r(it.volume, 0), "avg_vol20": _r(stats.get("avg_vol20"), 0),
            "vol_ratio": r["vol_ratio"], "turnover": round(a.turnover) if a and a.turnover else None,
            "circuit": list(it.circuit) if it.circuit else None,
            "fut": r["fut"], "basis": r["basis"], "expiry": r["expiry"],
            "oi": it.oi, "oi_chg": r["oi_chg"], "buildup": r["buildup"],
        },
        "range52": {"high": hi, "high_t": stats.get("high_52w_t"), "low": lo, "low_t": stats.get("low_52w_t"),
                    "sessions": stats.get("sessions"), "from_high": r["from_high"], "from_low": r["from_low"],
                    "new": r["new_52w"]} if hi and lo else None,
        "returns": {"stock": r["ret"], "nifty": t["nifty"], "ex": r["ex"]},
        "score": r["score"], "quad": r["quad"],
        "indicators": {
            "rsi": r["rsi"], "macd": macd,
            "ema20": r["ema20"], "ema50": r["ema50"], "sma50": r["sma50"], "sma200": r["sma200"],
            "ma_cross": r["ma_cross"], "atr14": _r(atr14),
            "atr_pct": _r(atr14 / it.prev_close * 100) if atr14 and it.prev_close else None,
            "hv20": _r(stats.get("hv20"), 1), "adr": _r(a.adr * 100) if a and a.adr else None,
        },
        "signals": sig,
        "tally": {"bull": sum(1 for s in sig if s["lean"] == "bull"),
                  "bear": sum(1 for s in sig if s["lean"] == "bear"),
                  "neutral": sum(1 for s in sig if s["lean"] is None)},
        "breakout": {"hi20": r["hi20"], "lo20": r["lo20"], "state": r["brk20"], "or": r["or"],
                     "or_high": _r(a.or_high) if a and a.or_high else None,
                     "or_low": _r(a.or_low) if a and a.or_low else None},
        "quiet": r["quiet"],
        "daily": {"price": _series(times, closes), "ema20": _series(times[19:], e20),
                  "sma50": _series(times[49:], sma50), "today": session_open if it.ltp else None},
        "rs": rs,
        "intraday": {"t0": session_open, "price": [[b.t, round(b.c, 2)] for b in every], "vwap": vw,
                     "prev_close": _r(it.prev_close)},
        "has_mtf": bool(it.mtf.get("c5")),
    }


def depth(store, symbol: str) -> dict | None:
    """Top-5 order book, pending totals, circuit band and today's volume at price."""
    with store.lock:
        st = store.stocks.get(symbol)
        if st is None:
            return None
        it = _item(st)
        a = store.analyses.get(symbol)
    day_hilo = _day_hilo(a, it)
    bids, asks = (it.depth or ([], []))
    bid_q, ask_q = sum(q for _, q, _ in bids), sum(q for _, q, _ in asks)
    spread = mid = None
    if bids and asks:
        spread = asks[0][0] - bids[0][0]
        mid = (asks[0][0] + bids[0][0]) / 2
    prof = None
    p = a.profile if a else None
    if p:
        rows = [[round(p["lo"] + i * p["step"], 2), round(p["lo"] + (i + 1) * p["step"], 2),
                 round(v), round(b)] for i, (v, b) in enumerate(zip(p["vol"], p["buy"]))]
        prof = {"rows": rows, "poc": _r(p["poc"]), "val": _r(p["val"]), "vah": _r(p["vah"]),
                "buy_share": _r(p["buy_share"] * 100, 1)}
    circuit = list(it.circuit) if it.circuit else None
    return {
        "sym": symbol, "sector": it.sector, "ltp": _r(it.ltp), "chg": _r(_pct(it.ltp, it.prev_close)),
        "vwap": _r(it.vwap), "day_high": _r(day_hilo[0]), "day_low": _r(day_hilo[1]),
        "bids": [list(x) for x in bids], "asks": [list(x) for x in asks],
        "bid_qty": bid_q, "ask_qty": ask_q,
        "imbalance": _r(bid_q / (bid_q + ask_q) * 100, 1) if bid_q + ask_q else None,
        "spread": _r(spread), "spread_pct": _r(spread / mid * 100, 3) if spread is not None and mid else None,
        "mid": _r(mid),
        "book": {"buy": it.book_buy, "sell": it.book_sell,
                 "share": _r(it.book_buy / (it.book_buy + it.book_sell) * 100, 1)
                 if it.book_buy and it.book_sell else None},
        "circuit": circuit,
        "to_upper": _r(_pct(circuit[1], it.ltp)) if circuit and it.ltp else None,
        "to_lower": _r(_pct(circuit[0], it.ltp)) if circuit and it.ltp else None,
        "profile": prof,
    }
