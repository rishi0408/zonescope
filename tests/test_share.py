"""Viewing ZoneScope from other devices on the Wi-Fi."""
import base64

from fastapi.testclient import TestClient

from app.__main__ import wifi_address
from app.config import Settings
from app.server import create_app

PHONE = ("192.168.1.50", 51000)


def app_with(tmp_path, password=""):
    return create_app(Settings(mode="demo", demo_start="12:00", share_password=password,
                               env_path=tmp_path / ".env", cache_dir=tmp_path))


def basic(user, pw):
    return {"Authorization": "Basic " + base64.b64encode(f"{user}:{pw}".encode()).decode()}


def test_other_devices_can_view_but_not_change_the_source(tmp_path):
    app = app_with(tmp_path)
    with TestClient(app) as here, TestClient(app, client=PHONE) as phone:
        assert phone.get("/").status_code == 200
        assert phone.get("/api/snapshot").json()["mode"] == "demo"
        assert phone.get("/api/funnel").status_code == 200
        assert phone.get("/api/connect").json()["local"] is False
        assert here.get("/api/connect").json()["local"] is True
        assert phone.post("/api/connect/upstox", json={"token": "x" * 60}).status_code == 403
        assert phone.post("/api/connect/demo", json={}).status_code == 403
        assert phone.get("/auth/kite/login", follow_redirects=False).status_code == 403
        assert not (tmp_path / ".env").exists()


def test_share_password_is_asked_of_other_devices_only(tmp_path):
    app = app_with(tmp_path, password="nifty-2026")
    with TestClient(app) as here, TestClient(app, client=PHONE) as phone:
        r = phone.get("/api/snapshot")
        assert r.status_code == 401 and r.headers["www-authenticate"].startswith("Basic")
        assert phone.get("/", headers=basic("me", "wrong")).status_code == 401
        assert phone.get("/static/js/app.js", headers=basic("anyone", "nifty-2026")).status_code == 200
        assert phone.get("/api/snapshot", headers=basic("", "nifty-2026")).status_code == 200
        assert here.get("/api/snapshot").status_code == 200        # this computer is never asked


def test_wifi_address_is_a_private_lan_address_or_none():
    ip = wifi_address()
    assert ip is None or not ip.startswith("127.")
