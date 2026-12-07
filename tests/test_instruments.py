"""The shared, tokenless instrument parse."""
from datetime import date, datetime

from app import instruments
from app.market_time import IST

TODAY = date(2026, 12, 2)


def ms(d):
    return int(datetime(d.year, d.month, d.day, 15, 30, tzinfo=IST).timestamp() * 1000)


ROWS = [
    {"segment": "NSE_INDEX", "instrument_key": "NSE_INDEX|Nifty 50"},
    {"segment": "NSE_INDEX", "instrument_key": "NSE_INDEX|Nifty Bank"},
    {"segment": "NSE_FO", "instrument_type": "FUT", "underlying_type": "EQUITY", "underlying_symbol": "TCS",
     "underlying_key": "NSE_EQ|TCS", "instrument_key": "NSE_FO|F1", "expiry": ms(date(2026, 12, 29))},
    {"segment": "NSE_FO", "instrument_type": "CE", "underlying_type": "EQUITY", "underlying_symbol": "TCS",
     "underlying_key": "NSE_EQ|TCS", "instrument_key": "NSE_FO|O1", "expiry": ms(date(2026, 12, 29)),
     "lot_size": 175, "weekly": False},
    {"segment": "NSE_FO", "instrument_type": "PE", "underlying_type": "EQUITY", "underlying_symbol": "TCS",
     "underlying_key": "NSE_EQ|TCS", "instrument_key": "NSE_FO|O2", "expiry": ms(date(2027, 1, 26)),
     "lot_size": 175, "weekly": False},
    {"segment": "NSE_FO", "instrument_type": "CE", "underlying_type": "INDEX", "underlying_symbol": "NIFTY",
     "underlying_key": "NSE_INDEX|Nifty 50", "instrument_key": "NSE_FO|O3", "expiry": ms(date(2026, 12, 8)),
     "lot_size": 75, "weekly": True},
    {"segment": "NSE_FO", "instrument_type": "CE", "underlying_type": "INDEX", "underlying_symbol": "NIFTY",
     "underlying_key": "NSE_INDEX|Nifty 50", "instrument_key": "NSE_FO|O4", "expiry": ms(date(2026, 12, 2)),
     "lot_size": 75, "weekly": True},
    {"segment": "NSE_FO", "instrument_type": "CE", "underlying_type": "INDEX", "underlying_symbol": "NIFTY",
     "underlying_key": "NSE_INDEX|Nifty 50", "instrument_key": "NSE_FO|O5", "expiry": ms(date(2026, 12, 29)),
     "lot_size": 75, "weekly": False},
    {"segment": "NSE_FO", "instrument_type": "CE", "underlying_type": "INDEX", "underlying_symbol": "NIFTY",
     "underlying_key": "NSE_INDEX|Nifty 50", "instrument_key": "NSE_FO|OLD", "expiry": ms(date(2026, 11, 24)),
     "lot_size": 75, "weekly": False},
    {"segment": "NSE_FO", "instrument_type": "CE", "underlying_type": "INDEX", "underlying_symbol": "SENSEXLIKE",
     "underlying_key": "X|Y", "instrument_key": "NSE_FO|O6", "expiry": ms(date(2026, 12, 29))},
]


def test_build_keeps_what_zonescope_uses():
    got = instruments.build(ROWS, TODAY)
    assert got.universe == [("TCS", "NSE_EQ|TCS", "NSE_FO|F1")]
    assert set(got.options) == {"TCS", "NIFTY"}                       # unknown index ignored
    n = got.options["NIFTY"]
    assert n.lot == 75 and n.expiries == ["2026-12-02", "2026-12-08", "2026-12-29"] and n.monthly == ["2026-12-29"]
    assert got.options["TCS"].monthly == ["2026-12-29", "2027-01-26"]
    assert got.index_keys["NIFTY"] == "NSE_INDEX|Nifty 50" and got.index_keys["VIX"] == "NSE_INDEX|India VIX"


def test_expiry_day_contract_drops_after_the_close():
    got = instruments.build(ROWS, TODAY)
    assert got.expiries("NIFTY", TODAY, after_close=False)[0] == "2026-12-02"
    assert got.expiries("NIFTY", TODAY, after_close=True)[0] == "2026-12-08"
    assert got.expiries("NOPE", TODAY, False) == []


def test_round_trips_through_json():
    got = instruments.build(ROWS, TODAY)
    back = instruments.Instruments.from_json(got.to_json())
    assert back == got


def test_load_downloads_once_and_shares(tmp_path):
    instruments.clear()
    calls = []

    def fetch():
        calls.append(1)
        return ROWS
    try:
        a = instruments.load(TODAY, fetch, tmp_path / "a.json")
        b = instruments.load(TODAY, fetch, tmp_path / "b.json")          # another board, same day
        assert a is b and len(calls) == 1 and (tmp_path / "a.json").exists()
        instruments.clear()
        c = instruments.load(TODAY, fetch, tmp_path / "a.json")          # restart: read from the file
        assert c == a and len(calls) == 1
    finally:
        instruments.clear()
