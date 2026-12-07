"""HTTP server: the page, a JSON API and a Server-Sent Events stream of the board.

Two ways to run it (SITE_MODE):

* local (default): on your own computer. One board, fed by the source in .env. Devices on
  your Wi-Fi can view it; only this computer can change the source.
* public: a website. Visitors see the demo until they log in with Upstox; then they get a
  board of their own, fed with their own login. Nobody sees data fetched with another
  person's account, and the server's own .env token (if any) is never used.
"""
from __future__ import annotations

import asyncio
import base64
import dataclasses
import hashlib
import hmac
import html
import json
import logging
import os
import re
import sys
import secrets
import threading
import time
from contextlib import asynccontextmanager
from datetime import datetime
from urllib.parse import urlparse

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles

from .boards import Account, Board
from .config import ROOT, Settings
from .envfile import set_values
from .feeds import make_feed
from . import market, positioning, stocks
from .feeds.chains import ChainUnavailable
from .market_time import CLOSE, HOLIDAY_YEARS, HOLIDAYS, IST, at, is_trading_day, market_status, next_trading_day
from .upstox_login import LoginError, exchange_code, login_url, revoke, token_expiry

log = logging.getLogger("zonescope.server")
STATIC = ROOT / "static"

SESSION_COOKIE = "zs_session"
STATE_COOKIE = "zs_login_state"
SIDS_PER_ACCOUNT = 5                  # devices one person can be logged in on at once

CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
       "connect-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'")


def check_upstox_token(token: str) -> str | None:
    """None if Upstox accepts the token, else a message for the page."""
    from .feeds.upstox import AuthError, UpstoxClient, UpstoxError
    try:
        UpstoxClient(token, timeout=15).quotes(["NSE_INDEX|Nifty 50"])
    except AuthError:
        return "Upstox rejected this token. Copy it again from My Apps → Analytics (copy icon)."
    except UpstoxError as exc:
        return f"Couldn't check the token with Upstox: {exc}"
    return None


LOCAL_HOSTS = {"127.0.0.1", "::1", "localhost", "testclient"}


def _password_ok(header: str, password: str) -> bool:
    """HTTP Basic auth: any user name, the share password."""
    if not header.startswith("Basic "):
        return False
    try:
        _, _, given = base64.b64decode(header[6:]).decode("utf-8").partition(":")
    except (ValueError, UnicodeDecodeError):
        return False
    return hmac.compare_digest(given.encode(), password.encode())


def _page(title: str, text: str, status: int = 200) -> HTMLResponse:
    """A small self-contained message page (login results)."""
    body = f"""<!doctype html><html lang="en-IN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>{html.escape(title)} · ZoneScope</title>
<style>body{{font:15px/1.5 system-ui,sans-serif;background:#0b1019;color:#e6ebf2;display:grid;place-items:center;min-height:90vh;margin:0}}
main{{max-width:460px;padding:24px}}h1{{font-size:20px}}a{{color:#6aa9ff}}</style></head>
<body><main><h1>{html.escape(title)}</h1><p>{html.escape(text)}</p><p><a href="/">Back to ZoneScope</a></p></main></body></html>"""
    return HTMLResponse(body, status_code=status, headers={"Cache-Control": "no-store"})


def create_app(settings: Settings | None = None, feed=None, upstox_check=check_upstox_token,
               feed_factory=make_feed, upstox_exchange=None, upstox_revoke=revoke, clock=None) -> FastAPI:
    settings = settings or Settings.from_env()
    public = settings.public
    clock = clock or (lambda: datetime.now(IST))
    if public:
        # The shared board is always the demo: one person's login or token never feeds other people's pages.
        if settings.mode != "demo" or settings.upstox_access_token or settings.kite_access_token:
            log.warning("Public site: ignoring MARKET_MODE/UPSTOX_ACCESS_TOKEN; visitors log in with their own Upstox.")
        settings = dataclasses.replace(settings, mode="demo", upstox_access_token="", kite_access_token="")
    if upstox_exchange is None:
        def upstox_exchange(code: str) -> dict:
            s = cur["settings"]
            return exchange_code(code, s.upstox_api_key, s.upstox_api_secret, s.upstox_redirect_uri)

    main = Board(settings, feed_factory, feed=feed, keep_warm=not public)
    cur = {"settings": settings}
    accounts: dict[str, Account] = {}
    sessions: dict[str, str] = {}          # session id -> account key
    lock = threading.RLock()
    secure_cookies = settings.upstox_redirect_uri.startswith("https://")

    # ---------------------------------------------------------------- boards

    def all_boards() -> list[Board]:
        with lock:
            return [main] + [a.board for a in accounts.values() if a.board is not None]

    def account_settings(acct: Account) -> Settings:
        base = cur["settings"]
        return dataclasses.replace(base, mode="upstox", upstox_access_token=acct.token,
                                   cache_dir=base.cache_dir / "users" / acct.key)

    def drop_account(acct: Account) -> None:
        with lock:
            accounts.pop(acct.key, None)
            for sid in acct.sids:
                sessions.pop(sid, None)
            board, acct.board = acct.board, None
        if board is not None:
            board.stop()

    def account_for(request: Request) -> Account | None:
        if not public:
            return None
        sid = request.cookies.get(SESSION_COOKIE, "")
        with lock:
            acct = accounts.get(sessions.get(sid, ""))
        if acct is not None and clock() >= acct.expires:
            drop_account(acct)
            return None
        return acct

    def board_for(request: Request) -> Board:
        acct = account_for(request)
        if acct is None:
            return main
        with lock:
            if acct.board is None:
                acct.board = Board(account_settings(acct), feed_factory)
                acct.board.start()
            board = acct.board
        board.touch()
        return board

    def reap() -> None:
        """Drop expired logins; stop boards nobody has looked at for IDLE_MINUTES."""
        now, mono = clock(), time.monotonic()
        idle = cur["settings"].idle_minutes * 60
        with lock:
            accts = list(accounts.values())
        for acct in accts:
            if now >= acct.expires:
                drop_account(acct)
            elif acct.board is not None and not acct.board.subscribers and mono - acct.board.last_seen > idle:
                with lock:
                    board, acct.board = acct.board, None
                board.stop()

    async def refresher():
        while True:
            now = time.monotonic()
            for board in all_boards():
                if not board.due(now):
                    continue
                board.next_at = now + board.interval()
                try:
                    snap = await asyncio.to_thread(board.compute)
                    board.publish(json.dumps(snap, separators=(",", ":")))
                except Exception:  # noqa: BLE001
                    log.exception("refresh failed")
            await asyncio.sleep(0.25)

    async def reaper():
        while True:
            await asyncio.sleep(30)
            try:
                reap()
            except Exception:  # noqa: BLE001
                log.exception("reaper failed")

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        main.start()
        tasks = [asyncio.create_task(refresher())]
        if public:
            tasks.append(asyncio.create_task(reaper()))
        try:
            yield
        finally:
            for t in tasks:
                t.cancel()
            for board in all_boards():
                board.stop()

    app = FastAPI(title="ZoneScope", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.board = main
    app.state.store = main.store
    app.state.feed = main.feed
    app.state.accounts = accounts
    app.state.reap = reap
    app.mount("/static", StaticFiles(directory=STATIC), name="static")

    def is_local(request: Request) -> bool:
        if public or not request.client or request.client.host not in LOCAL_HOSTS:
            return False
        # A tunnel or reverse proxy on this computer makes outside visitors look local.
        return not (request.headers.get("x-forwarded-for") or request.headers.get("forwarded"))

    @app.middleware("http")
    async def gate(request: Request, call_next):
        path = request.url.path
        password = cur["settings"].share_password
        if public:
            if path.startswith(("/api/connect/", "/auth/kite/")):
                return JSONResponse({"detail": "Not available on the public site."}, 404)
            if password and not _password_ok(request.headers.get("authorization", ""), password):
                return Response("ZoneScope needs the site password.", 401,
                                headers={"WWW-Authenticate": 'Basic realm="ZoneScope", charset="UTF-8"'})
        elif not is_local(request):
            # Devices on your Wi-Fi can view the board. Only this computer can log in or change the source.
            if path.startswith(("/auth/", "/api/connect/")):
                return JSONResponse({"detail": "Only from the computer running ZoneScope."}, 403)
            if password and not _password_ok(request.headers.get("authorization", ""), password):
                return Response("ZoneScope needs the share password.", 401,
                                headers={"WWW-Authenticate": 'Basic realm="ZoneScope", charset="UTF-8"'})
        return await call_next(request)

    @app.middleware("http")
    async def headers(request: Request, call_next):
        resp = await call_next(request)
        if request.url.path.startswith("/static/"):
            resp.headers["Cache-Control"] = "no-cache"    # cheap 304s, updates show without a hard refresh
        resp.headers.setdefault("Content-Security-Policy", CSP)
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["X-Frame-Options"] = "DENY"
        resp.headers["Referrer-Policy"] = "same-origin"
        if public and secure_cookies:
            resp.headers["Strict-Transport-Security"] = "max-age=31536000"
        return resp

    @app.get("/", include_in_schema=False)
    def index():
        return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-cache"})

    @app.get("/api/health")
    def health():
        return {"ok": True, "site": cur["settings"].site, "version": main.store.version, "rss_mb": _rss_mb()}

    @app.get("/api/snapshot")
    def snapshot(request: Request):
        return board_for(request).snapshot()

    @app.get("/api/funnel")
    def funnel(request: Request, sort: str = "score", sector: str = ""):
        return board_for(request).store.funnel(sort, sector or None)

    @app.get("/api/symbols")
    def symbols(request: Request):
        return board_for(request).store.symbols()

    @app.get("/api/stock/{symbol}")
    def stock(request: Request, symbol: str):
        d = board_for(request).store.detail(symbol.upper())
        if d is None:
            raise HTTPException(404, f"Unknown symbol {symbol}")
        return d

    # ------------------------------------------------------------ market-wide pages

    @app.get("/api/market")
    def market_overview(request: Request):
        board = board_for(request)
        snap = board.snapshot()
        out = market.overview(board.store)
        implied = {sym: board.chains.summary(sym) for sym in ("NIFTY", "BANKNIFTY")}
        return {"asof": snap.get("asof"), "asof_label": snap.get("asof_label"), "status": snap.get("status"),
                "simulated": board.settings.mode == "demo", "t0": board.store.session_open,
                "indices": board.store.index_series(),
                "implied": implied, **out}

    @app.get("/api/calendar")
    def calendar(request: Request):
        board = board_for(request)
        now = board.feed.now()
        today = now.date()
        years = {today.year, today.year + 1}
        holidays = [{"date": d.isoformat(), "name": n, "past": d < today}
                    for d, n in sorted(HOLIDAYS.items()) if d.year in years]
        expiries, reason = {}, None
        try:
            meta = board.chains.meta()
            for sym in ("NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY"):
                u = meta.options.get(sym)
                if u is not None:
                    expiries[sym] = [{"date": e, "monthly": e in u.monthly} for e in board.chains.expiries(sym)[:6]]
            stock = next((u for k, u in sorted(meta.options.items()) if k not in expiries and u.monthly), None)
            if stock is not None:
                after = now >= at(today, CLOSE)
                expiries["STOCKS"] = [{"date": e, "monthly": True} for e in stock.monthly
                                      if e > today.isoformat() or (e == today.isoformat() and not after)][:3]
        except ChainUnavailable as exc:
            reason = str(exc)
        trading_today = is_trading_day(today) and now < at(today, CLOSE)
        nxt = today if trading_today else next_trading_day(today)
        return {"today": today.isoformat(), "status": market_status(now), "next_session": nxt.isoformat(),
                "holiday_years": sorted(HOLIDAY_YEARS), "holidays": holidays, "expiries": expiries, "reason": reason,
                "simulated": board.settings.mode == "demo"}

    _SYM = re.compile(r"^[A-Z0-9&_-]{1,24}$")
    _DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

    def _symbol(symbol: str) -> str:
        sym = symbol.strip().upper()
        if not _SYM.match(sym):
            raise HTTPException(400, "Bad symbol")
        return sym

    @app.get("/api/options/underlyings")
    def option_underlyings(request: Request):
        board = board_for(request)
        try:
            names = board.chains.underlyings()
        except ChainUnavailable as exc:
            return {"available": False, "reason": str(exc), "indices": [], "stocks": []}
        with board.store.lock:
            stocks = [s for s in names if s in board.store.stocks]
        order = ("NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY", "NIFTYNXT50")
        index = sorted((s for s in names if s not in set(stocks)), key=lambda s: (order.index(s) if s in order else 9, s))
        return {"available": True, "indices": index, "stocks": stocks,
                "simulated": board.chains.simulated}

    @app.get("/api/options/expiries")
    def option_expiries(request: Request, symbol: str):
        board, sym = board_for(request), _symbol(symbol)
        try:
            return {"symbol": sym, "available": True, "expiries": board.chains.expiries(sym),
                    "simulated": board.chains.simulated}
        except KeyError:
            raise HTTPException(404, f"No options on {sym}") from None
        except ChainUnavailable as exc:
            return {"symbol": sym, "available": False, "reason": str(exc), "expiries": []}

    @app.get("/api/options/chain")
    def option_chain(request: Request, symbol: str, expiry: str = ""):
        board, sym = board_for(request), _symbol(symbol)
        if expiry and not _DATE.match(expiry):
            raise HTTPException(400, "Expiry must look like 2026-12-29")
        try:
            return {**board.chains.chain(sym, expiry or None), "live": market_status(board.feed.now())["live"]}
        except KeyError:
            raise HTTPException(404, f"No options on {sym}") from None
        except ValueError:
            raise HTTPException(400, f"{expiry} isn't a {sym} expiry that's trading") from None
        except ChainUnavailable as exc:
            return {"symbol": sym, "available": False, "reason": str(exc)}

    @app.get("/api/options/strike-oi")
    def option_strike_oi(request: Request, symbol: str, expiry: str = ""):
        board, sym = board_for(request), _symbol(symbol)
        if expiry and not _DATE.match(expiry):
            raise HTTPException(400, "Expiry must look like 2026-12-29")
        try:
            return {**board.strikes.get(sym, expiry or None), "live": market_status(board.feed.now())["live"]}
        except KeyError:
            raise HTTPException(404, f"No options on {sym}") from None
        except ValueError:
            raise HTTPException(400, f"{expiry} isn't a {sym} expiry that's trading") from None
        except ChainUnavailable as exc:
            return {"symbol": sym, "state": "unavailable", "reason": str(exc)}

    @app.get("/api/futures/positioning")
    def futures_positioning(request: Request, sector: str = "", symbol: str = ""):
        board = board_for(request)
        store = board.store
        out = dict(positioning.overview(store))
        if sector:
            out["rows"] = [r for r in out["rows"] if r["sector"] == sector]
        if symbol:
            sym = _symbol(symbol)
            series = positioning.stock_series(store, sym)
            if series is None:
                raise HTTPException(404, f"{sym} isn't in the F&O list")
            out["stock"] = series
        out.update(sector=sector or None, simulated=store.s.mode == "demo",
                   status=market_status(board.feed.now()), asof=int(board.feed.now().timestamp()))
        return out

    # ------------------------------------------------------------ stocks pages

    def _option_meta(board):
        try:
            return board.chains.meta()
        except ChainUnavailable:
            return None

    def _stamp(board) -> dict:
        now = board.feed.now()
        return {"simulated": board.settings.mode == "demo", "status": market_status(now),
                "asof": int(now.timestamp()), "mode": board.settings.mode}

    @app.get("/api/stocks/strength")
    def stocks_strength(request: Request):
        board = board_for(request)
        return {**stocks.strength(board.store, _option_meta(board)), **_stamp(board)}

    @app.get("/api/screens/{name}")
    def stocks_screen(request: Request, name: str):
        board = board_for(request)
        try:
            out = stocks.screen(board.store, name.strip().lower(), _option_meta(board))
        except KeyError:
            raise HTTPException(404, f"No screen called {name}") from None
        return {**out, **_stamp(board)}

    @app.get("/api/stock/{symbol}/sheet")
    def stock_sheet(request: Request, symbol: str):
        board, sym = board_for(request), _symbol(symbol)
        out = stocks.sheet(board.store, sym, _option_meta(board))
        if out is None:
            raise HTTPException(404, f"{sym} isn't in the F&O list")
        return {**out, **_stamp(board)}

    @app.get("/api/stock/{symbol}/depth")
    def stock_depth(request: Request, symbol: str):
        board, sym = board_for(request), _symbol(symbol)
        out = stocks.depth(board.store, sym)
        if out is None:
            raise HTTPException(404, f"{sym} isn't in the F&O list")
        return {**out, **_stamp(board)}

    @app.get("/api/stream")
    async def stream(request: Request):
        board = board_for(request)
        q: asyncio.Queue = asyncio.Queue(maxsize=2)
        board.subscribers.add(q)

        async def events():
            try:
                if board.store.snapshot:
                    yield f"data: {json.dumps(board.store.snapshot, separators=(',', ':'))}\n\n"
                while board.running or board is main:
                    if await request.is_disconnected():
                        break
                    try:
                        payload = await asyncio.wait_for(q.get(), timeout=15)
                        yield f"data: {payload}\n\n"
                    except asyncio.TimeoutError:
                        yield ": keep-alive\n\n"
                    board.touch()
            finally:
                board.subscribers.discard(q)

        return StreamingResponse(events(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    # ---------------------------------------------------------------- data source (your own computer)

    def _local_only(request: Request) -> None:
        """The token form is for this computer only, and only from this app's own page."""
        if not is_local(request):
            raise HTTPException(403, "Only from this computer.")
        origin = request.headers.get("origin")
        if origin and urlparse(origin).hostname not in LOCAL_HOSTS:
            raise HTTPException(403, "Only from ZoneScope's own page.")
        if "application/json" not in request.headers.get("content-type", ""):
            raise HTTPException(415, "Send JSON.")

    @app.get("/api/connect")
    def connect_status(request: Request):
        s = cur["settings"]
        if public:
            acct = account_for(request)
            return {"site": "public", "mode": "upstox" if acct else "demo", "logged_in": acct is not None,
                    "name": acct.name if acct else None, "login_ready": s.login_ready, "local": False}
        return {"site": "local", "mode": main.settings.mode,
                "upstox_token_saved": bool(main.settings.upstox_access_token), "local": is_local(request)}

    def switch_feed(new_settings: Settings) -> None:
        main.switch(new_settings)
        cur["settings"] = new_settings
        app.state.feed = main.feed

    @app.post("/api/connect/upstox")
    async def connect_upstox(request: Request):
        _local_only(request)
        try:
            body = await request.json()
        except ValueError:
            raise HTTPException(400, "Send JSON.") from None
        token = re.sub(r"\s+", "", str(body.get("token", "")))
        if not re.fullmatch(r"[A-Za-z0-9._\-]{40,4096}", token):
            return JSONResponse({"ok": False, "error": "That doesn't look like a full token. Use the copy icon next to it on Upstox."}, 400)
        error = await asyncio.to_thread(upstox_check, token)
        if error:
            return JSONResponse({"ok": False, "error": error}, 400)
        s = cur["settings"]
        set_values(s.env_path, {"MARKET_MODE": "upstox", "UPSTOX_ACCESS_TOKEN": token}, template=ROOT / ".env.example")
        switch_feed(dataclasses.replace(s, mode="upstox", upstox_access_token=token))
        return {"ok": True, "mode": "upstox"}

    @app.post("/api/connect/demo")
    async def connect_demo(request: Request):
        _local_only(request)
        s = cur["settings"]
        set_values(s.env_path, {"MARKET_MODE": "demo"}, template=ROOT / ".env.example")
        switch_feed(dataclasses.replace(s, mode="demo"))
        return {"ok": True, "mode": "demo"}

    # ---------------------------------------------------------------- Log in with Upstox (public site)

    @app.get("/auth/upstox/login", include_in_schema=False)
    def upstox_login():
        s = cur["settings"]
        if not public:
            raise HTTPException(404)
        if not s.login_ready:
            return _page("Login isn't set up yet",
                         "This ZoneScope server is missing its Upstox app settings "
                         "(UPSTOX_API_KEY, UPSTOX_API_SECRET, UPSTOX_REDIRECT_URI).", 503)
        state = secrets.token_urlsafe(24)
        resp = RedirectResponse(login_url(s.upstox_api_key, s.upstox_redirect_uri, state), 302)
        resp.set_cookie(STATE_COOKIE, state, max_age=600, httponly=True, secure=secure_cookies,
                        samesite="lax", path="/auth/")
        return resp

    @app.get("/auth/upstox/callback", include_in_schema=False)
    async def upstox_callback(request: Request, code: str = "", state: str = ""):
        if not public:
            raise HTTPException(404)
        expected = request.cookies.get(STATE_COOKIE, "")
        if not code:
            return _page("Login not completed", "Upstox didn't complete the login. If you cancelled, that's fine: "
                         "you can keep using the demo or log in again.", 400)
        if not (state and expected and hmac.compare_digest(state.encode(), expected.encode())):
            return _page("Login expired", "That login link is old or came from somewhere else. "
                         "Start again with the Log in with Upstox button.", 400)
        try:
            data = await asyncio.to_thread(upstox_exchange, code)
        except LoginError as exc:
            return _page("Login failed", str(exc), 400)
        token = str(data["access_token"])
        uid = str(data.get("user_id") or "") or hashlib.sha256(token.encode()).hexdigest()
        key = hashlib.sha256(f"zonescope:{uid}".encode()).hexdigest()[:20]
        name = re.sub(r"\s+", " ", str(data.get("user_name") or "")).strip()[:60]
        expires = token_expiry(clock())
        with lock:
            acct = accounts.get(key)
            if acct is None and len(accounts) >= cur["settings"].max_users:
                full = True
            else:
                full = False
                if acct is None:
                    acct = accounts[key] = Account(key, token, name, expires)
                else:
                    acct.token, acct.name, acct.expires = token, name, expires
                    if acct.board is not None:
                        acct.board.switch(account_settings(acct))
                sid = secrets.token_urlsafe(32)
                sessions[sid] = key
                acct.sids.append(sid)
                for old in acct.sids[:-SIDS_PER_ACCOUNT]:
                    sessions.pop(old, None)
                acct.sids = acct.sids[-SIDS_PER_ACCOUNT:]
        if full:
            await asyncio.to_thread(upstox_revoke, token)
            return _page("ZoneScope is full right now",
                         f"This server runs at most {cur['settings'].max_users} live boards at once. "
                         "Try again in a few minutes, or keep using the demo.", 503)
        resp = RedirectResponse("/", 303)
        resp.set_cookie(SESSION_COOKIE, sid, max_age=max(60, int((expires - clock()).total_seconds())),
                        httponly=True, secure=secure_cookies, samesite="lax", path="/")
        resp.delete_cookie(STATE_COOKIE, path="/auth/")
        return resp

    @app.post("/auth/logout", include_in_schema=False)
    async def logout(request: Request):
        origin = request.headers.get("origin")
        ours = {request.headers.get("host", ""), urlparse(cur["settings"].upstox_redirect_uri).netloc} - {""}
        if origin and urlparse(origin).netloc not in ours:
            raise HTTPException(403, "Only from ZoneScope's own page.")
        if "application/json" not in request.headers.get("content-type", ""):
            raise HTTPException(415, "Send JSON.")
        acct = account_for(request)
        if acct is not None:
            drop_account(acct)
            await asyncio.to_thread(upstox_revoke, acct.token)
        resp = JSONResponse({"ok": True})
        resp.delete_cookie(SESSION_COOKIE, path="/")
        return resp

    # ---------------------------------------------------------------- Kite login (your own computer)

    @app.get("/auth/kite/login", include_in_schema=False)
    def kite_login():
        settings = cur["settings"]
        if settings.mode != "kite":
            raise HTTPException(400, "Set MARKET_MODE=kite in .env to use Kite.")
        if not settings.kite_api_key:
            raise HTTPException(400, "Add KITE_API_KEY to .env first.")
        from kiteconnect import KiteConnect
        return RedirectResponse(KiteConnect(api_key=settings.kite_api_key).login_url())

    @app.get("/auth/kite/callback", include_in_schema=False)
    def kite_callback(request_token: str = "", status: str = ""):
        settings, feed = cur["settings"], main.feed
        if settings.mode != "kite" or not hasattr(feed, "restart"):
            raise HTTPException(400, "Not in Kite mode.")
        if status != "success" or not request_token:
            return HTMLResponse("Kite login was cancelled. <a href='/'>Back</a>", status_code=400)
        if not settings.kite_api_secret:
            raise HTTPException(400, "Add KITE_API_SECRET to .env first.")
        from kiteconnect import KiteConnect
        from .feeds.kite import save_token
        try:
            session = KiteConnect(api_key=settings.kite_api_key).generate_session(
                request_token, api_secret=settings.kite_api_secret)
        except Exception as exc:  # noqa: BLE001
            return HTMLResponse(f"Kite login failed: {type(exc).__name__}. <a href='/'>Back</a>", status_code=400)
        token = session["access_token"]
        save_token(settings.cache_dir, token)
        feed.restart(token)
        return RedirectResponse("/")

    return app


app = create_app()


def _rss_mb() -> float | None:
    """This process's memory in MB (Render's free plan allows 512)."""
    try:
        with open("/proc/self/statm") as f:
            pages = int(f.read().split()[1])
        return round(pages * os.sysconf("SC_PAGE_SIZE") / 1048576, 1)
    except (OSError, ValueError, IndexError):
        try:
            import resource
            peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
            return round(peak / (1048576 if sys.platform == "darwin" else 1024), 1)
        except Exception:  # noqa: BLE001
            return None
