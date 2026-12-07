"""Sector map for NSE F&O stocks.

In Kite mode the stock list itself comes from the live NFO futures list, so this map
only labels sectors; any symbol missing here is shown under "Others". In demo mode
these symbols are the synthetic market.
"""
from __future__ import annotations

SECTORS: dict[str, list[str]] = {
    "Banks": [
        "HDFCBANK", "ICICIBANK", "SBIN", "AXISBANK", "KOTAKBANK", "INDUSINDBK",
        "BANKBARODA", "PNB", "CANBK", "FEDERALBNK", "IDFCFIRSTB", "AUBANK",
        "BANDHANBNK", "BANKINDIA", "UNIONBANK", "INDIANB", "YESBANK", "RBLBANK",
        "CUB", "KARURVYSYA", "MAHABANK", "UJJIVANSFB",
    ],
    "Financials": [
        "BAJFINANCE", "BAJAJFINSV", "SHRIRAMFIN", "CHOLAFIN", "MUTHOOTFIN",
        "MANAPPURAM", "LICHSGFIN", "PFC", "RECLTD", "IRFC", "SBICARD", "M&MFIN",
        "LTF", "POONAWALLA", "ABCAPITAL", "JIOFIN", "IIFL", "IREDA", "HUDCO",
        "PNBHOUSING", "360ONE", "PEL",
    ],
    "Insurance & AMC": [
        "HDFCLIFE", "SBILIFE", "ICICIPRULI", "ICICILIFE", "ICICIGI", "LICI", "HDFCAMC",
        "MFSL", "NAM-INDIA",
    ],
    "Capital Markets": ["BSE", "MCX", "CDSL", "CAMS", "ANGELONE", "KFINTECH", "NUVAMA",
                        "ANANDRATHI", "MOTILALOFS"],
    "IT": [
        "TCS", "INFY", "HCLTECH", "WIPRO", "TECHM", "LTIM", "MPHASIS", "COFORGE",
        "PERSISTENT", "OFSS", "KPITTECH", "TATAELXSI", "TATATECH", "CYIENT", "LTTS",
        "LTM", "SAGILITY",
    ],
    "Auto": [
        "MARUTI", "M&M", "TATAMOTORS", "TMPV", "BAJAJ-AUTO", "HEROMOTOCO", "EICHERMOT",
        "TVSMOTOR", "ASHOKLEY", "BOSCHLTD", "MOTHERSON", "BHARATFORG", "EXIDEIND",
        "SONACOMS", "TIINDIA", "UNOMINDA", "BALKRISIND", "MRF", "APOLLOTYRE",
        "ATHERENERG", "FORCEMOT", "HYUNDAI",
    ],
    "Pharma & Health": [
        "SUNPHARMA", "DRREDDY", "CIPLA", "DIVISLAB", "LUPIN", "AUROPHARMA",
        "ZYDUSLIFE", "TORNTPHARM", "ALKEM", "BIOCON", "GLENMARK", "LAURUSLABS",
        "MANKIND", "APOLLOHOSP", "MAXHEALTH", "FORTIS", "SYNGENE", "PPLPHARMA",
    ],
    "FMCG": [
        "HINDUNILVR", "ITC", "NESTLEIND", "BRITANNIA", "DABUR", "MARICO", "GODREJCP",
        "COLPAL", "TATACONSUM", "VBL", "UNITDSPR", "PATANJALI", "GODFRYPHLP", "RADICO",
    ],
    "Metals & Mining": [
        "TATASTEEL", "JSWSTEEL", "HINDALCO", "VEDL", "SAIL", "JINDALSTEL", "NMDC",
        "NATIONALUM", "HINDZINC", "COALINDIA", "HINDCOPPER",
    ],
    "Oil & Gas": [
        "RELIANCE", "ONGC", "IOC", "BPCL", "HINDPETRO", "GAIL", "PETRONET", "OIL", "IGL",
    ],
    "Power": [
        "NTPC", "POWERGRID", "TATAPOWER", "ADANIGREEN", "ADANIENSOL", "NHPC",
        "JSWENERGY", "TORNTPOWER", "CESC", "INOXWIND", "SUZLON", "ADANIPOWER",
        "PREMIERENE", "WAAREEENER",
    ],
    "Capital Goods": [
        "LT", "BHEL", "SIEMENS", "ABB", "CGPOWER", "HAL", "BEL", "BDL", "MAZDOCK",
        "CUMMINSIND", "POLYCAB", "KEI", "HAVELLS", "SOLARINDS", "SUPREMEIND", "ASTRAL",
        "APLAPOLLO", "BLUESTARCO", "VOLTAS", "APARINDS", "COCHINSHIP", "DATAPATTNS",
        "ENRIN", "GVT&D", "POWERINDIA",
    ],
    "Electronics": ["DIXON", "KAYNES", "PGEL", "AMBER", "SYRMA"],
    "Infra & Logistics": [
        "ADANIENT", "ADANIPORTS", "GMRAIRPORT", "CONCOR", "NBCC", "RVNL", "DELHIVERY",
        "INDIGO",
    ],
    "Cement": ["ULTRACEMCO", "GRASIM", "SHREECEM", "AMBUJACEM", "DALBHARAT"],
    "Consumer": [
        "TITAN", "ASIANPAINT", "PIDILITIND", "TRENT", "DMART", "NYKAA", "ETERNAL",
        "SWIGGY", "PAYTM", "POLICYBZR", "NAUKRI", "INDHOTEL", "JUBLFOOD",
        "KALYANKJIL", "PAGEIND", "IRCTC", "CROMPTON", "VMM",
    ],
    "Telecom": ["BHARTIARTL", "IDEA", "INDUSTOWER"],
    "Realty": ["DLF", "GODREJPROP", "OBEROIRLTY", "LODHA", "PRESTIGE", "PHOENIXLTD"],
    "Chemicals": ["UPL", "PIIND", "SRF", "COROMANDEL", "ACUTAAS", "NAVINFLUOR"],
}

# Index futures to leave out of the stock universe.
INDEX_FUT_NAMES = {"NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY", "NIFTYNXT50", "SENSEX", "BANKEX"}

_SECTOR_OF = {sym: sector for sector, syms in SECTORS.items() for sym in syms}


def sector_of(symbol: str) -> str:
    return _SECTOR_OF.get(symbol, "Others")


def demo_universe() -> list[tuple[str, str]]:
    """(symbol, sector) pairs for the synthetic market. TMPV duplicates TATAMOTORS, so skip it."""
    return [(sym, sec) for sec, syms in SECTORS.items() for sym in syms if sym != "TMPV"]
