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
