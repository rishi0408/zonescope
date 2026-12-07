"""Futures positioning: who is adding or cutting futures positions, stock by stock and by sector.

Price change and the nearest future's open-interest change together say what kind of
positions are moving (long build-up, short build-up, short covering, long unwinding).
Everything comes from one board's own store; the result is cached on ``store.version``.
"""
from __future__ import annotations

from .engine import BUILDUP_SIDE

KINDS = tuple(BUILDUP_SIDE)        # Long build-up, Short covering, Short build-up, Long unwinding


def _rows(store) -> list[dict]:
    with store.lock:
        analyses = dict(store.analyses)
        stocks = [(st.symbol, st.sector, st.ltp, st.prev_close, st.oi, st.prev_oi, st.fut_ltp)
                  for st in store.stocks.values()]
    rows = []
    for sym, sector, ltp, prev_close, oi, prev_oi, fut in stocks:
        if not ltp or not prev_close:
            continue
        a = analyses.get(sym)
        chg = (ltp / prev_close - 1) * 100
        oi_chg = (oi / prev_oi - 1) * 100 if oi and prev_oi else None
        price = fut or ltp
        rows.append({
            "sym": sym, "sector": sector, "ltp": round(ltp, 2), "chg": round(chg, 2),
            "fut": round(fut, 2) if fut else None,
            "basis": round((fut / ltp - 1) * 100, 3) if fut else None,
            "oi": oi, "oi_chg": round(oi_chg, 2) if oi_chg is not None else None,
            "oi_add_value": round((oi - prev_oi) * price) if oi and prev_oi else None,
            "buildup": a.buildup if a else None,
        })
    return rows


def _sectors(rows: list[dict]) -> list[dict]:
    out: dict[str, dict] = {}
    for r in rows:
        s = out.setdefault(r["sector"], {"sector": r["sector"], "count": 0, "kinds": {k: 0 for k in KINDS},
                                         "oi": 0.0, "prev_oi": 0.0, "value_add": 0.0, "chg_sum": 0.0})
        s["count"] += 1
        s["chg_sum"] += r["chg"]
        if r["buildup"] in s["kinds"]:
            s["kinds"][r["buildup"]] += 1
        if r["oi_chg"] is not None:
            s["oi"] += r["oi"]
            s["prev_oi"] += r["oi"] / (1 + r["oi_chg"] / 100)
            s["value_add"] += r["oi_add_value"] or 0
    result = []
    for s in out.values():
        bull = s["kinds"]["Long build-up"] + s["kinds"]["Short covering"]
        bear = s["kinds"]["Short build-up"] + s["kinds"]["Long unwinding"]
        result.append({
            "sector": s["sector"], "count": s["count"], "kinds": s["kinds"],
            "chg": round(s["chg_sum"] / s["count"], 2),
            "oi_chg": round((s["oi"] / s["prev_oi"] - 1) * 100, 2) if s["prev_oi"] else None,
            "value_add": round(s["value_add"]),
            "tilt": round((bull - bear) / max(1, bull + bear) * 100),
        })
    result.sort(key=lambda s: s["tilt"], reverse=True)
    return result


def overview(store) -> dict:
    """Every stock's positioning plus sector totals (cached per board refresh)."""
    if store.snapshot is None:
        store.compute()
    with store.lock:
        version = store.version
        cached = getattr(store, "positioning_cache", None)
        if cached and cached[0] == version:
            return cached[1]
    rows = _rows(store)
    counts = {k: sum(1 for r in rows if r["buildup"] == k) for k in KINDS}
    top = {k: sorted((r for r in rows if r["buildup"] == k), key=lambda r: abs(r["oi_chg"] or 0), reverse=True)[:8]
           for k in KINDS}
    with_oi = [r for r in rows if r["oi_chg"] is not None]
    out = {
        "count": len(rows), "with_oi": len(with_oi), "counts": counts, "top": top,
        "sectors": _sectors(rows), "rows": sorted(rows, key=lambda r: abs(r["oi_chg"] or 0), reverse=True),
    }
    with store.lock:
        if store.version == version:
            store.positioning_cache = (version, out)
    return out


def stock_series(store, symbol: str) -> dict | None:
    """One stock's price and futures OI through today's session (OI as ZoneScope sampled it)."""
    with store.lock:
        st = store.stocks.get(symbol)
        if st is None:
            return None
        bars = list(st.builder.closed) + ([st.builder.partial] if st.builder.partial else [])
        return {"sym": symbol, "price": [[b.t, round(b.c, 2)] for b in bars],
                "oi": [[t, oi] for t, oi in st.oi_bars], "prev_oi": st.prev_oi, "t0": store.session_open}
