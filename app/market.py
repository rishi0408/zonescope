"""Whole-market readings for the Overview page: Risk Dial, breadth, leaders and the Money Map.

Everything here is read from one board's own store, so each account only ever sees its
own data. The result is cached on ``store.version`` (one rebuild per board refresh).
"""
from __future__ import annotations

import math

from .engine import BUILDUP_SIDE

# Risk Dial parts: (key, label, weight). A part with no data drops out and the rest are re-weighted.
PARTS = (
    ("breadth", "Advancing stocks", 0.25),
    ("vwap", "Stocks above VWAP", 0.20),
    ("trend", "NIFTY move vs its usual range", 0.20),
    ("fear", "India VIX change (inverted)", 0.20),
    ("flow", "Bullish futures build-up", 0.15),
)

LABELS = ((30, "Risk-off"), (45, "Defensive"), (55, "Balanced"), (70, "Leaning risk-on"), (101, "Risk-on"))


def dial_label(score: float) -> str:
    for upto, label in LABELS:
        if score < upto:
            return label
    return LABELS[-1][1]


def risk_dial(adv: int, dec: int, above: int, below: int, bull_flow: int, all_flow: int,
              nifty_chg: float | None, nifty_adr: float | None, vix_chg: float | None) -> dict:
    """Score 0-100: higher means traders are leaning into risk today."""
    raw: dict[str, float | None] = {
        "breadth": 100 * adv / (adv + dec) if adv + dec >= 10 else None,
        "vwap": 100 * above / (above + below) if above + below >= 10 else None,
        "trend": (50 + 50 * math.tanh(nifty_chg / (0.6 * nifty_adr)))
        if nifty_chg is not None and nifty_adr else None,
        "fear": 50 - 50 * math.tanh(vix_chg / 6) if vix_chg is not None else None,
        "flow": 100 * bull_flow / all_flow if all_flow >= 10 else None,
    }
    parts, total, weight = [], 0.0, 0.0
    for key, label, w in PARTS:
        v = raw[key]
        parts.append({"key": key, "label": label, "weight": w,
                      "value": round(v, 1) if v is not None else None})
        if v is not None:
            total += v * w
            weight += w
    if weight == 0:
        return {"score": None, "label": "Waiting for data", "parts": parts, "coverage": 0}
    score = total / weight
    return {"score": round(score, 1), "label": dial_label(score), "parts": parts,
            "coverage": round(weight, 2)}


def _row(a) -> dict:
    return {"sym": a.symbol, "sector": a.sector, "ltp": round(a.ltp, 2), "chg": round(a.chg, 2),
            "turnover": round(a.turnover), "oi_chg": round(a.oi_chg, 2) if a.oi_chg is not None else None,
            "buildup": a.buildup}


def build(analyses: list, nifty_chg: float | None, nifty_adr: float | None,
          vix_chg: float | None) -> dict:
    live = [a for a in analyses if a.ltp and a.prev_close]
    adv = sum(1 for a in live if a.chg > 0)
    dec = sum(1 for a in live if a.chg < 0)
    above = sum(1 for a in live if a.vwap_side == "above")
    below = sum(1 for a in live if a.vwap_side == "below")
    buildups: dict[str, int] = {k: 0 for k in BUILDUP_SIDE}
    for a in live:
        if a.buildup in buildups:
            buildups[a.buildup] += 1
    all_flow = sum(buildups.values())
    bull_flow = buildups["Long build-up"] + buildups["Short covering"]

    rows = [_row(a) for a in live]
    by_chg = sorted(rows, key=lambda r: r["chg"], reverse=True)
    by_turn = sorted((r for r in rows if r["turnover"]), key=lambda r: r["turnover"], reverse=True)

    sectors: dict[str, dict] = {}
    for r in rows:
        s = sectors.setdefault(r["sector"], {"sector": r["sector"], "turnover": 0, "stocks": []})
        s["stocks"].append(r)
        s["turnover"] += r["turnover"]
    for s in sectors.values():
        s["stocks"].sort(key=lambda r: r["turnover"], reverse=True)
        t = s["turnover"]
        s["chg"] = round(sum(r["chg"] * r["turnover"] for r in s["stocks"]) / t, 2) if t else \
            round(sum(r["chg"] for r in s["stocks"]) / len(s["stocks"]), 2)
        s["adv"] = sum(1 for r in s["stocks"] if r["chg"] > 0)
        s["count"] = len(s["stocks"])

    return {
        "count": len(live),
        "breadth": {"adv": adv, "dec": dec, "unch": len(live) - adv - dec,
                    "above_vwap": above, "below_vwap": below, "buildups": buildups},
        "risk": risk_dial(adv, dec, above, below, bull_flow, all_flow, nifty_chg, nifty_adr, vix_chg),
        "leaders": by_chg[:6],
        "laggards": by_chg[::-1][:6],
        "active": by_turn[:8],
        "money_map": sorted(sectors.values(), key=lambda s: s["turnover"], reverse=True),
    }


def overview(store) -> dict:
    """Cached per board refresh; computing it is cheap but the Overview polls often."""
    if store.snapshot is None:
        store.compute()
    with store.lock:
        version = store.version
        if store.market_cache and store.market_cache[0] == version:
            return store.market_cache[1]
        analyses = list(store.analyses.values())
        nifty, vix = store.indices["NIFTY"], store.indices["VIX"]
        nifty_chg, nifty_adr, vix_chg = nifty.chg(), nifty.adr_pct(), vix.chg()
    out = build(analyses, nifty_chg, nifty_adr, vix_chg)
    with store.lock:
        if store.version == version:
            store.market_cache = (version, out)
    return out
