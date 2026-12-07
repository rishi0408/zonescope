"""The day's instrument list, boiled down to what ZoneScope uses.

Upstox publishes every NSE instrument in one public file (no login needed). Parsing it
takes a lot of memory, so it is read once per day per server and shared by every board:
it holds no one's token or data. What's kept is small: the F&O stock universe, the index
keys, and for each option underlying its instrument key, lot size and expiry dates.
"""
from __future__ import annotations

import json
import logging
import threading
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path

from .market_time import IST
from .models import INDICES

log = logging.getLogger("zonescope.instruments")

# Option underlying symbol in the instrument list -> our index id
INDEX_UNDERLYINGS = {"NIFTY": "NIFTY", "BANKNIFTY": "BANKNIFTY", "FINNIFTY": "FINNIFTY", "MIDCPNIFTY": "MIDCPNIFTY"}


@dataclass
class OptionUnderlying:
    key: str                          # instrument key Upstox's option chain wants
    lot: int = 0
    expiries: list[str] = field(default_factory=list)   # ISO dates, soonest first
    monthly: list[str] = field(default_factory=list)    # the ones that are monthly contracts


@dataclass
class Instruments:
    day: str
    universe: list[tuple[str, str, str]]             # (symbol, equity key, nearest future key)
    index_keys: dict[str, str]                        # index id -> instrument key
    options: dict[str, OptionUnderlying]              # NIFTY, BANKNIFTY, ..., stock symbols

    def to_json(self) -> str:
        return json.dumps({
            "day": self.day, "universe": self.universe, "index_keys": self.index_keys,
            "options": {k: [v.key, v.lot, v.expiries, v.monthly] for k, v in self.options.items()},
        })

    @classmethod
    def from_json(cls, text: str) -> "Instruments":
        d = json.loads(text)
        return cls(d["day"], [tuple(x) for x in d["universe"]], d["index_keys"],
                   {k: OptionUnderlying(*v) for k, v in d["options"].items()})

    def expiries(self, underlying: str, today: date, after_close: bool) -> list[str]:
        """Contracts still trading: drop today's expiry once the 15:30 close has passed."""
        u = self.options.get(underlying)
        if u is None:
            return []
        iso = today.isoformat()
        return [e for e in u.expiries if e > iso or (e == iso and not after_close)]


def _exp(ms) -> date | None:
    try:
        return datetime.fromtimestamp(ms / 1000, IST).date()
    except (TypeError, ValueError, OSError):
        return None


def build(rows: list[dict], today: date) -> Instruments:
    best: dict[str, tuple[date, str, str]] = {}
    opts: dict[str, dict] = {}
    index_keys = {iid: key for iid, (_, key, _) in INDICES.items()}
    present = set()
    for r in rows:
        seg, itype = r.get("segment"), r.get("instrument_type")
        if seg == "NSE_INDEX":
            present.add(r.get("instrument_key"))
            continue
        if seg != "NSE_FO":
            continue
        sym, ukey, utype = r.get("underlying_symbol"), r.get("underlying_key"), r.get("underlying_type")
        exp_d = _exp(r.get("expiry"))
        if not sym or not ukey or exp_d is None or exp_d < today:
            continue
        if itype == "FUT" and utype == "EQUITY" and exp_d > today:   # skip a contract expiring today
            if sym not in best or exp_d < best[sym][0]:
                best[sym] = (exp_d, ukey, r["instrument_key"])
        if itype in ("CE", "PE"):
            oid = INDEX_UNDERLYINGS.get(sym) if utype == "INDEX" else sym if utype == "EQUITY" else None
            if oid is None:
                continue
            o = opts.setdefault(oid, {"key": ukey, "lot": 0, "exp": set(), "weekly": set()})
            o["exp"].add(exp_d)
            if r.get("weekly"):
                o["weekly"].add(exp_d)
            if r.get("lot_size") and not o["lot"]:
                try:
                    o["lot"] = int(r["lot_size"])
                except (TypeError, ValueError):
                    pass
            if utype == "INDEX":
                index_keys[oid] = ukey      # the key Upstox itself uses for this index
    if present:
        for iid, key in list(index_keys.items()):
            if key not in present:
                log.warning("Index %s: key %s is not in today's instrument list", iid, key)
    options = {}
    for oid, o in opts.items():
        exps = sorted(o["exp"])
        options[oid] = OptionUnderlying(o["key"], o["lot"], [d.isoformat() for d in exps],
                                        [d.isoformat() for d in exps if d not in o["weekly"]])
    universe = sorted((s, e, f) for s, (_, e, f) in best.items())
    return Instruments(today.isoformat(), universe, index_keys, options)


_lock = threading.Lock()
_shared: dict[str, Instruments] = {}


def clear() -> None:
    """Forget the shared copy (tests)."""
    with _lock:
        _shared.clear()


def load(today: date, fetch_rows, cache_file: Path | None = None) -> Instruments:
    """Today's instruments: from this server's memory, a cached file, or a fresh download."""
    day = today.isoformat()
    with _lock:
        got = _shared.get(day)
        if got is not None:
            return got
        if cache_file is not None and cache_file.exists():
            try:
                got = Instruments.from_json(cache_file.read_text())
            except (ValueError, TypeError, KeyError):
                got = None
        if got is None:
            rows = fetch_rows()
            got = build(rows, today)
            del rows
            if cache_file is not None and got.universe:
                cache_file.parent.mkdir(parents=True, exist_ok=True)
                cache_file.write_text(got.to_json())
        if got.universe:
            _shared.clear()               # only today's copy is kept
            _shared[day] = got
        return got
