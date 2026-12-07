"""Connecting Upstox from the page: checks, saving to .env, switching the feed live."""
import stat

from fastapi.testclient import TestClient

from app.config import Settings
from app.feeds import make_feed
from app.server import create_app

GOOD = "eyJ0eXAiOiJKV1QifQ." + "a" * 60 + ".sig_part-123"


class StubFeed:
    def __init__(self, settings, store):
        self.mode = settings.mode
        self.settings = settings
        self.started = self.stopped = False

    def start(self):
        self.started = True

    def stop(self):
        self.stopped = True

    def pump(self):
        pass

    def now(self):
        from datetime import datetime
        from app.market_time import IST
        return datetime(2026, 12, 2, 11, 0, tzinfo=IST)

    def status(self):
        return {"state": "open", "label": "Live", "live": True, "session_date": "2026-12-02"}


def factory(settings, store):
    return make_feed(settings, store) if settings.mode == "demo" else StubFeed(settings, store)


def make(tmp_path, check=lambda token: None):
    env = tmp_path / ".env"
    env.write_text("# my settings\nMARKET_MODE=demo\nPORT=8010\nUPSTOX_ACCESS_TOKEN=\n")
    s = Settings(mode="demo", demo_start="12:00", env_path=env, cache_dir=tmp_path)
    return TestClient(create_app(s, upstox_check=check, feed_factory=factory)), env


def test_connect_saves_token_and_switches_live(tmp_path):
    seen = []
    client, env = make(tmp_path, check=lambda t: seen.append(t))
    with client as c:
        r = c.post("/api/connect/upstox", json={"token": "  " + GOOD + "\n"})
        assert r.status_code == 200 and r.json() == {"ok": True, "mode": "upstox"}
        assert seen == [GOOD]                                    # whitespace stripped before the check
        text = env.read_text()
        assert "MARKET_MODE=upstox" in text and f"UPSTOX_ACCESS_TOKEN={GOOD}" in text
        assert "# my settings" in text and "PORT=8010" in text   # other lines kept
        assert stat.S_IMODE(env.stat().st_mode) == 0o600
        assert c.get("/api/connect").json() == {"site": "local", "mode": "upstox", "upstox_token_saved": True, "local": True}
        feed = c.app.state.feed
        assert isinstance(feed, StubFeed) and feed.started and feed.settings.upstox_access_token == GOOD
        assert c.get("/api/snapshot").json()["mode"] == "upstox"
        # and back to demo
        assert c.post("/api/connect/demo", json={}).json()["mode"] == "demo"
        assert feed.stopped and "MARKET_MODE=demo" in env.read_text()


def test_rejected_or_malformed_token_changes_nothing(tmp_path):
    client, env = make(tmp_path, check=lambda t: "Upstox rejected this token.")
    before = env.read_text()
    with client as c:
        r = c.post("/api/connect/upstox", json={"token": GOOD})
        assert r.status_code == 400 and "rejected" in r.json()["error"]
        r = c.post("/api/connect/upstox", json={"token": "short"})
        assert r.status_code == 400 and "full token" in r.json()["error"]
        assert env.read_text() == before
        assert c.get("/api/connect").json()["mode"] == "demo"


def test_connect_only_from_this_apps_page(tmp_path):
    client, env = make(tmp_path)
    with client as c:
        assert c.post("/api/connect/upstox", data={"token": GOOD}).status_code == 415   # form post, not JSON
        r = c.post("/api/connect/upstox", json={"token": GOOD}, headers={"Origin": "https://evil.example"})
        assert r.status_code == 403
        assert "UPSTOX_ACCESS_TOKEN=\n" in env.read_text()
