"""Log in with Upstox (OAuth 2.0 authorization code flow), for the public website.

1. The page sends the visitor to Upstox's login dialog with this site's API key.
2. Upstox sends them back to UPSTOX_REDIRECT_URI with a one-time code.
3. The server swaps the code for an access token (with the API secret, server to server).

The token stays in the server's memory only. It is never written to disk, logged or sent
to the browser, and lasts until 03:30 IST the next day.
"""
from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from .market_time import IST

log = logging.getLogger("zonescope.login")

DIALOG_URL = "https://api.upstox.com/v2/login/authorization/dialog"
TOKEN_URL = "https://api.upstox.com/v2/login/authorization/token"
LOGOUT_URL = "https://api.upstox.com/v2/logout"
UA = "ZoneScope/1.0"


class LoginError(Exception):
    """A message safe to show the visitor."""


def login_url(api_key: str, redirect_uri: str, state: str) -> str:
    return DIALOG_URL + "?" + urlencode({"response_type": "code", "client_id": api_key,
                                         "redirect_uri": redirect_uri, "state": state})


def exchange_code(code: str, api_key: str, api_secret: str, redirect_uri: str, timeout: float = 20) -> dict:
    """Swap the one-time code for the visitor's access token and profile fields."""
    body = urlencode({"code": code, "client_id": api_key, "client_secret": api_secret,
                      "redirect_uri": redirect_uri, "grant_type": "authorization_code"}).encode()
    req = Request(TOKEN_URL, data=body, method="POST",
                  headers={"Content-Type": "application/x-www-form-urlencoded",
                           "Accept": "application/json", "User-Agent": UA})
    try:
        with urlopen(req, timeout=timeout) as r:
            data = json.load(r)
    except HTTPError as e:
        log.warning("Upstox token exchange refused: HTTP %s", e.code)
        raise LoginError("Upstox didn't accept this login. Try logging in again.") from None
    except (URLError, OSError, ValueError):
        raise LoginError("Couldn't reach Upstox to finish the login. Try again in a minute.") from None
    if isinstance(data, dict) and isinstance(data.get("data"), dict):
        data = data["data"]
    if not isinstance(data, dict) or not data.get("access_token"):
        raise LoginError("Upstox didn't return a login token. Try logging in again.")
    return data


def revoke(token: str, timeout: float = 10) -> None:
    """End the Upstox session for this token (best effort)."""
    req = Request(LOGOUT_URL, method="DELETE",
                  headers={"Authorization": f"Bearer {token}", "Accept": "application/json", "User-Agent": UA})
    try:
        urlopen(req, timeout=timeout).close()
    except (HTTPError, URLError, OSError):
        pass


def token_expiry(now: datetime) -> datetime:
    """Upstox tokens last until the next 03:30 IST."""
    now = now.astimezone(IST)
    cut = now.replace(hour=3, minute=30, second=0, microsecond=0)
    return cut if now < cut else cut + timedelta(days=1)
