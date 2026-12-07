from fastapi.testclient import TestClient

from app.config import Settings
from app.server import create_app


def client():
    return TestClient(create_app(Settings(mode="demo", demo_start="12:00", demo_speed=1)))


def test_page_and_snapshot():
    with client() as c:
        r = c.get("/")
        assert r.status_code == 200 and "ZoneScope" in r.text
        s = c.get("/api/snapshot").json()
        assert s["mode"] == "demo"
        assert len(s["bullish"]) == 20 and len(s["bearish"]) == 20
        assert s["counts"]["total"] == len(s["strip"]) > 150
        assert len(s["picks"]["bullish"]) == 3
        row = s["bullish"][0]
        for key in ("symbol", "chg", "strength", "rank", "conv", "rule", "alignment"):
            assert key in row


def test_stock_detail_and_unknown_symbol():
    with client() as c:
        s = c.get("/api/snapshot").json()
        sym = s["picks"]["bullish"][0]
        d = c.get(f"/api/stock/{sym}").json()
        assert d["symbol"] == sym and d["bars"] and d["setup"]
        assert any(b["current"] for b in d["blocks"])
        assert c.get("/api/stock/NOPE").status_code == 404
        assert c.get("/api/stock/m&m".replace("&", "%26")).status_code == 200


def test_kite_routes_refuse_in_demo_mode():
    with client() as c:
        assert c.get("/auth/kite/login", follow_redirects=False).status_code == 400


def test_market_overview_and_calendar():
    with client() as c:
        m = c.get("/api/market").json()
        assert m["simulated"] and m["count"] > 150
        assert set(m["indices"]) == {"NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY", "VIX"}
        nifty = m["indices"]["NIFTY"]
        assert nifty["ltp"] and nifty["prev_close"] and nifty["bars"] and nifty["adr_pct"]
        assert nifty["low"] <= nifty["ltp"] <= nifty["high"]
        assert 0 <= m["risk"]["score"] <= 100 and len(m["risk"]["parts"]) == 5
        b = m["breadth"]
        assert b["adv"] + b["dec"] + b["unch"] == m["count"]
        assert m["leaders"][0]["chg"] >= m["leaders"][-1]["chg"] and m["laggards"][0]["chg"] <= m["leaders"][0]["chg"]
        assert sum(s["count"] for s in m["money_map"]) == m["count"]
        imp = m["implied"]["NIFTY"]
        assert imp["range_today"][0] < nifty["ltp"] < imp["range_today"][1]
        cal = c.get("/api/calendar").json()
        assert cal["holidays"] and cal["expiries"]["NIFTY"] and cal["expiries"]["STOCKS"]
        assert all(e["date"] >= cal["today"] for e in cal["expiries"]["NIFTY"])
        assert cal["next_session"] >= cal["today"] and 2026 in cal["holiday_years"]


def test_option_chain_routes_check_their_inputs():
    with client() as c:
        e = c.get("/api/options/expiries?symbol=nifty").json()
        assert e["available"] and e["simulated"] and len(e["expiries"]) >= 4
        ch = c.get(f"/api/options/chain?symbol=NIFTY&expiry={e['expiries'][1]}").json()
        assert ch["expiry"] == e["expiries"][1] and len(ch["strikes"]) >= 30 and ch["lot"] == 75
        assert c.get("/api/options/chain?symbol=NOPE").status_code == 404
        assert c.get("/api/options/chain?symbol=NIFTY&expiry=2020-01-01").status_code == 400
        assert c.get("/api/options/chain?symbol=NIFTY&expiry=soon").status_code == 400
        assert c.get("/api/options/chain?symbol=%3Cscript%3E").status_code == 400
        assert c.get("/api/health").json()["rss_mb"] > 0
