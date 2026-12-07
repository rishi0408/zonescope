"""The public website: log in with Upstox, a board per person, nobody sees anyone else's data."""
import time
from datetime import datetime, timedelta
from urllib.parse import parse_qs, urlparse

from fastapi.testclient import TestClient

from app.config import Settings
from app.feeds import demo_market, make_feed
from app.instruments import Instruments, OptionUnderlying
from app.market_time import IST
from app.server import create_app
from app.upstox_login import LoginError, token_expiry

NOW = datetime(2026, 12, 2, 11, 0, tzinfo=IST)
REDIRECT = "https://zonescope.test/auth/upstox/callback"
LOGINS = {   # code Upstox would hand back -> token response
    "code-asha": {"access_token": "tok-asha", "user_id": "AB1234", "user_name": "Asha K", "email": "a@example.com"},
    "code-asha-2": {"access_token": "tok-asha-2", "user_id": "AB1234", "user_name": "Asha K"},
    "code-bimal": {"access_token": "tok-bimal", "user_id": "CD5678", "user_name": "Bimal"},
}
SYMBOL = {"tok-asha": "ASHA", "tok-asha-2": "ASHA", "tok-bimal": "BIMAL"}
SPOT = {"tok-asha": 24000.0, "tok-asha-2": 24000.0, "tok-bimal": 26000.0}   # each login sees its own chain


class StubUpstox:
    """Stands in for a person's Upstox feed: one stock, named after whose token fed it."""

    def __init__(self, settings, store):
        self.settings, self.store, self.mode = settings, store, "upstox"
        self.started = self.stopped = False

    def start(self):
        self.started = True
        self.store.reset(NOW.date())
        self.store.new_stock(SYMBOL[self.settings.upstox_access_token], "Banks")

    def stop(self):
        self.stopped = True

    def pump(self):
        pass

    def now(self):
        return NOW

    def status(self):
        return {"state": "open", "label": "Live · Upstox", "live": True}

    chain_simulated = False

    def options_meta(self):
        return Instruments(NOW.date().isoformat(), [], {},
                           {"NIFTY": OptionUnderlying("NSE_INDEX|Nifty 50", 75, ["2026-12-08"], [])})

    def fetch_chain(self, symbol, key, expiry):
        spot = SPOT[self.settings.upstox_access_token]
        return demo_market.chain_rows("NIFTY", spot, 0.13, NOW, datetime(2026, 12, 8).date(), 1, 0, 60, True)

    def fetch_option_bars(self, key, sd):
        """Every contract's single candle carries this person's spot as its OI, so mix-ups show."""
        return [(self.store.session_open, 10.0, 1.0, SPOT[self.settings.upstox_access_token])]


def factory(settings, store):
    return make_feed(settings, store) if settings.mode == "demo" else StubUpstox(settings, store)


def exchange(code):
    if code not in LOGINS:
        raise LoginError("Upstox didn't accept this login. Try logging in again.")
    return dict(LOGINS[code])


class Site:
    def __init__(self, tmp_path, **kw):
        self.now = NOW
        self.revoked = []
        s = Settings(site="public", demo_start="12:00", upstox_api_key="key-123", upstox_api_secret="secret-xyz",
                     upstox_redirect_uri=REDIRECT, cache_dir=tmp_path, env_path=tmp_path / ".env", **kw)
        self.app = create_app(s, feed_factory=factory, upstox_exchange=exchange,
                              upstox_revoke=self.revoked.append, clock=lambda: self.now)

    def client(self):
        return TestClient(self.app, base_url="https://testserver")


def login(c, code):
    r = c.get("/auth/upstox/login", follow_redirects=False)
    assert r.status_code == 302
    state = parse_qs(urlparse(r.headers["location"]).query)["state"][0]
    return c.get(f"/auth/upstox/callback?code={code}&state={state}", follow_redirects=False)


def test_visitors_see_the_demo_until_they_log_in(tmp_path):
    site = Site(tmp_path)
    with site.client() as c:
        assert c.get("/api/connect").json() == {"site": "public", "mode": "demo", "logged_in": False,
                                                "name": None, "login_ready": True, "local": False}
        snap = c.get("/api/snapshot").json()
        assert snap["mode"] == "demo" and snap["site"] == "public"
        r = c.get("/auth/upstox/login", follow_redirects=False)
        url = urlparse(r.headers["location"])
        q = parse_qs(url.query)
        assert (url.netloc, url.path) == ("api.upstox.com", "/v2/login/authorization/dialog")
        assert q["client_id"] == ["key-123"] and q["redirect_uri"] == [REDIRECT] and q["response_type"] == ["code"]
        assert "secret-xyz" not in r.headers["location"]
        cookie = r.headers["set-cookie"]
        assert "HttpOnly" in cookie and "Secure" in cookie and "Path=/auth/" in cookie


def test_each_person_gets_their_own_board(tmp_path):
    site = Site(tmp_path)
    with site.client() as asha, site.client() as bimal, site.client() as visitor:
        r = login(asha, "code-asha")
        assert r.status_code == 303 and r.headers["location"] == "/"
        cookie = r.headers["set-cookie"]
        assert "zs_session=" in cookie and "HttpOnly" in cookie and "Secure" in cookie and "samesite=lax" in cookie.lower()
        assert login(bimal, "code-bimal").status_code == 303

        assert asha.get("/api/symbols").json() == ["ASHA"]
        assert bimal.get("/api/symbols").json() == ["BIMAL"]
        assert len(visitor.get("/api/symbols").json()) > 200          # still the demo
        assert asha.get("/api/snapshot").json()["mode"] == "upstox"
        assert visitor.get("/api/snapshot").json()["mode"] == "demo"
        assert asha.get("/api/stock/BIMAL").status_code == 404        # can't reach someone else's board

        me = asha.get("/api/connect").json()
        assert me["logged_in"] and me["name"] == "Asha K" and me["mode"] == "upstox"
        for path in ("/api/connect", "/api/snapshot", "/api/funnel", "/api/symbols"):
            body = asha.get(path).text
            assert "tok-asha" not in body and "a@example.com" not in body and "AB1234" not in body

        board = site.app.state.accounts
        assert len(board) == 2
        for acct in board.values():
            assert "AB1234" not in acct.key and acct.board.settings.cache_dir.parent.name == "users"


def test_bad_or_replayed_logins_are_refused(tmp_path):
    site = Site(tmp_path)
    with site.client() as c:
        r = c.get("/auth/upstox/callback?code=code-asha&state=forged", follow_redirects=False)
        assert r.status_code == 400 and "Login expired" in r.text
        login_page = c.get("/auth/upstox/login", follow_redirects=False)
        state = parse_qs(urlparse(login_page.headers["location"]).query)["state"][0]
        r = c.get(f"/auth/upstox/callback?code=nope&state={state}", follow_redirects=False)
        assert r.status_code == 400 and "accept this login" in r.text
        r = c.get(f"/auth/upstox/callback?state={state}&error=access_denied", follow_redirects=False)
        assert r.status_code == 400 and "demo" in r.text
        assert "zs_session" not in c.cookies and not site.app.state.accounts


def test_public_site_ignores_server_tokens_and_local_controls(tmp_path):
    site = Site(tmp_path, mode="upstox", upstox_access_token="server-own-token")
    with site.client() as c:
        assert c.get("/api/snapshot").json()["mode"] == "demo"
        assert c.post("/api/connect/upstox", json={"token": "x" * 60}).status_code == 404
        assert c.post("/api/connect/demo", json={}).status_code == 404
        assert c.get("/auth/kite/login", follow_redirects=False).status_code == 404
        assert not (tmp_path / ".env").exists()
        r = c.get("/")
        assert "script-src 'self'" in r.headers["content-security-policy"]
        assert r.headers["x-frame-options"] == "DENY" and "strict-transport-security" in r.headers


def test_logout_stops_the_board_and_ends_the_upstox_session(tmp_path):
    site = Site(tmp_path)
    with site.client() as c:
        login(c, "code-asha")
        c.get("/api/snapshot")
        feed = next(iter(site.app.state.accounts.values())).board.feed
        assert c.post("/auth/logout", json={}, headers={"Origin": "https://evil.example"}).status_code == 403
        r = c.post("/auth/logout", json={}, headers={"Origin": "https://testserver"})
        assert r.status_code == 200
        assert site.revoked == ["tok-asha"] and feed.stopped
        assert c.get("/api/connect").json()["logged_in"] is False
        assert c.get("/api/snapshot").json()["mode"] == "demo"


def test_a_full_server_turns_new_people_away(tmp_path):
    site = Site(tmp_path, max_users=1)
    with site.client() as asha, site.client() as bimal:
        assert login(asha, "code-asha").status_code == 303
        r = login(bimal, "code-bimal")
        assert r.status_code == 503 and "full" in r.text
        assert site.revoked == ["tok-bimal"]                    # the unused login is ended at Upstox
        assert bimal.get("/api/connect").json()["logged_in"] is False
        assert login(asha, "code-asha-2").status_code == 303   # someone already in can log in again


def test_logging_in_again_or_on_another_device_shares_one_board(tmp_path):
    site = Site(tmp_path)
    with site.client() as laptop, site.client() as phone:
        login(laptop, "code-asha")
        laptop.get("/api/snapshot")
        first = next(iter(site.app.state.accounts.values())).board
        login(phone, "code-asha-2")
        assert len(site.app.state.accounts) == 1
        assert phone.get("/api/symbols").json() == laptop.get("/api/symbols").json() == ["ASHA"]
        board = next(iter(site.app.state.accounts.values())).board
        assert board is first and board.feed.settings.upstox_access_token == "tok-asha-2"


def test_idle_boards_stop_and_expired_logins_end(tmp_path):
    site = Site(tmp_path)
    with site.client() as c:
        login(c, "code-asha")
        c.get("/api/snapshot")
        acct = next(iter(site.app.state.accounts.values()))
        board = acct.board
        board.last_seen = time.monotonic() - 3600               # nobody has looked for an hour
        site.app.state.reap()
        assert acct.board is None and board.feed.stopped
        assert c.get("/api/symbols").json() == ["ASHA"]           # coming back starts a fresh board
        assert acct.board is not None and acct.board is not board

        site.now = acct.expires + timedelta(minutes=1)            # 03:30 IST: Upstox token has expired
        site.app.state.reap()
        assert not site.app.state.accounts
        assert c.get("/api/connect").json()["logged_in"] is False


def test_upstox_tokens_last_until_the_next_0330_ist():
    assert token_expiry(datetime(2026, 12, 2, 11, 0, tzinfo=IST)) == datetime(2026, 12, 3, 3, 30, tzinfo=IST)
    assert token_expiry(datetime(2026, 12, 2, 2, 0, tzinfo=IST)) == datetime(2026, 12, 2, 3, 30, tzinfo=IST)


def test_a_tunnel_on_this_computer_does_not_count_as_local(tmp_path):
    app = create_app(Settings(mode="demo", demo_start="12:00", env_path=tmp_path / ".env", cache_dir=tmp_path))
    with TestClient(app) as c:
        r = c.post("/api/connect/demo", json={}, headers={"X-Forwarded-For": "203.0.113.9"})
        assert r.status_code == 403 and not (tmp_path / ".env").exists()
        assert c.get("/api/connect", headers={"X-Forwarded-For": "203.0.113.9"}).json()["local"] is False


def test_option_chains_and_market_pages_stay_per_person(tmp_path):
    site = Site(tmp_path)
    with site.client() as asha, site.client() as bimal, site.client() as visitor:
        login(asha, "code-asha")
        login(bimal, "code-bimal")
        a = asha.get("/api/options/chain?symbol=NIFTY").json()
        b = bimal.get("/api/options/chain?symbol=NIFTY").json()
        v = visitor.get("/api/options/chain?symbol=NIFTY").json()
        assert a["summary"]["spot"] == 24000.0 and not a["simulated"]
        assert b["summary"]["spot"] == 26000.0 and not b["simulated"]
        assert v["simulated"] and v["available"]
        assert asha.get("/api/options/chain?symbol=RELIANCE").status_code == 404   # not on Asha's list
        assert visitor.get("/api/options/chain?symbol=RELIANCE").json()["simulated"]
        assert asha.get("/api/market").json()["simulated"] is False
        assert visitor.get("/api/market").json()["simulated"] is True
        for path in ("/api/market", "/api/calendar", "/api/options/chain?symbol=NIFTY"):
            body = asha.get(path).text
            assert "tok-asha" not in body and "AB1234" not in body
        boards = [acct.board for acct in site.app.state.accounts.values()]
        assert len({id(bd.chains) for bd in boards}) == 2


def test_strike_oi_and_futures_pages_stay_per_person(tmp_path):
    site = Site(tmp_path)
    with site.client() as asha, site.client() as bimal, site.client() as visitor:
        login(asha, "code-asha")
        login(bimal, "code-bimal")

        def ready(c):
            for _ in range(50):
                d = c.get("/api/options/strike-oi?symbol=NIFTY").json()
                if d["state"] != "loading":
                    return d
                time.sleep(0.05)
            return d
        a, b, v = ready(asha), ready(bimal), ready(visitor)
        assert a["state"] == b["state"] == v["state"] == "ready"
        assert a["totals"][0][1:] == [9 * 24000.0, 9 * 24000.0] and not a["simulated"]
        assert b["totals"][0][1:] == [9 * 26000.0, 9 * 26000.0] and not b["simulated"]
        assert v["simulated"] and v["totals"][0][1] not in (9 * 24000.0, 9 * 26000.0)

        pa, pv = asha.get("/api/futures/positioning").json(), visitor.get("/api/futures/positioning").json()
        assert pa["simulated"] is False and pa["count"] == 0          # Asha's stub stock has no prices yet
        assert pv["simulated"] is True and pv["count"] > 200
        assert asha.get("/api/futures/positioning?symbol=RELIANCE").status_code == 404   # not on Asha's board
        assert asha.get("/api/futures/positioning?symbol=ASHA").json()["stock"]["sym"] == "ASHA"
        for path in ("/api/options/strike-oi?symbol=NIFTY", "/api/futures/positioning", "/api/options/underlyings"):
            body = asha.get(path).text
            assert "tok-asha" not in body and "AB1234" not in body
        boards = [acct.board for acct in site.app.state.accounts.values()]
        assert len({id(bd.strikes) for bd in boards}) == 2


def test_stocks_pages_stay_per_person(tmp_path):
    site = Site(tmp_path)
    with site.client() as asha, site.client() as visitor:
        login(asha, "code-asha")
        sa, sv = asha.get("/api/stocks/strength").json(), visitor.get("/api/stocks/strength").json()
        assert sa["simulated"] is False and sa["rows"] == []           # Asha's stub stock has no prices yet
        assert sv["simulated"] is True and len(sv["rows"]) > 200
        qa = asha.get("/api/screens/quiet").json()
        assert qa["simulated"] is False and qa["rows"] == []
        assert asha.get("/api/stock/RELIANCE/sheet").status_code == 404   # not on Asha's board
        assert asha.get("/api/stock/RELIANCE/depth").status_code == 404
        assert visitor.get("/api/stock/RELIANCE/sheet").json()["simulated"] is True
        assert visitor.get("/api/stock/ASHA/sheet").status_code == 404     # nor Asha's on the demo
        for path in ("/api/stocks/strength", "/api/screens/basis", "/api/stock/ASHA/sheet", "/api/stock/ASHA/depth"):
            r = asha.get(path)
            assert r.status_code == 200, path
            assert "tok-asha" not in r.text and "AB1234" not in r.text and "a@example.com" not in r.text
