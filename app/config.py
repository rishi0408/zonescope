"""Settings, read from environment variables (and .env if present)."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _load_dotenv() -> None:
    try:
        from dotenv import load_dotenv
    except ImportError:  # optional dependency
        return
    load_dotenv(ROOT / ".env")


def _num(name: str, default, cast):
    raw = os.getenv(name)
    if raw is None or raw.strip() == "":
        return default
    try:
        return cast(raw)
    except ValueError:
        return default


@dataclass
class Settings:
    site: str = "local"                # local = your own computer | public = a website where people log in with Upstox
    mode: str = "demo"                 # demo | upstox | kite
    host: str = "127.0.0.1"            # 0.0.0.0 = also reachable from other devices on your Wi-Fi
    port: int = 8010
    share_password: str = ""           # if set, other devices must enter it (this computer never does)

    upstox_access_token: str = ""      # read-only Analytics Token (1-year)
    upstox_quote_seconds: float = 5.0  # live quote poll interval

    # Public website: "Log in with Upstox" (OAuth). From your Upstox developer app.
    upstox_api_key: str = ""
    upstox_api_secret: str = ""
    upstox_redirect_uri: str = ""      # e.g. https://zonescope.example.com/auth/upstox/callback
    max_users: int = 10                # live boards at once (each logged-in person gets their own)
    idle_minutes: float = 20.0         # stop a person's board this long after their last page closes

    kite_api_key: str = ""
    kite_api_secret: str = ""
    kite_access_token: str = ""

    demo_speed: float = 20.0           # session minutes per real minute
    demo_seed: int = 7
    demo_start: str = "10:00"          # session time (IST) the replay starts at

    refresh_seconds: float = 0.0       # 0 = auto (demo 1.5 s, kite 5 s)
    board_size: int = 20
    picks: int = 3
    sector_cap: int = 2
    event_risk_adr: float = 2.5        # a fall of this many ADRs marks event risk
    adr_lookback: int = 50

    cache_dir: Path = field(default_factory=lambda: ROOT / ".cache")
    env_path: Path = field(default_factory=lambda: ROOT / ".env")

    @classmethod
    def from_env(cls) -> "Settings":
        _load_dotenv()
        return cls(
            site="public" if os.getenv("SITE_MODE", "").strip().lower() == "public" else "local",
            mode=os.getenv("MARKET_MODE", "demo").strip().lower(),
            host=os.getenv("HOST", "127.0.0.1"),
            port=_num("PORT", 8010, int),
            share_password=os.getenv("SHARE_PASSWORD", "").strip(),
            upstox_access_token=os.getenv("UPSTOX_ACCESS_TOKEN", "").strip(),
            upstox_quote_seconds=max(2.0, _num("UPSTOX_QUOTE_SECONDS", 5.0, float)),
            upstox_api_key=os.getenv("UPSTOX_API_KEY", "").strip(),
            upstox_api_secret=os.getenv("UPSTOX_API_SECRET", "").strip(),
            upstox_redirect_uri=os.getenv("UPSTOX_REDIRECT_URI", "").strip(),
            max_users=max(1, _num("MAX_USERS", 10, int)),
            idle_minutes=max(1.0, _num("IDLE_MINUTES", 20.0, float)),
            kite_api_key=os.getenv("KITE_API_KEY", "").strip(),
            kite_api_secret=os.getenv("KITE_API_SECRET", "").strip(),
            kite_access_token=os.getenv("KITE_ACCESS_TOKEN", "").strip(),
            demo_speed=_num("DEMO_SPEED", 20.0, float),
            demo_seed=_num("DEMO_SEED", 7, int),
            demo_start=os.getenv("DEMO_START", "10:00").strip(),
            refresh_seconds=_num("REFRESH_SECONDS", 0.0, float),
            board_size=_num("BOARD_SIZE", 20, int),
            picks=_num("PICKS", 3, int),
            sector_cap=_num("SECTOR_CAP", 2, int),
            event_risk_adr=_num("EVENT_RISK_ADR", 2.5, float),
            adr_lookback=_num("ADR_LOOKBACK", 50, int),
        )

    @property
    def public(self) -> bool:
        return self.site == "public"

    @property
    def login_ready(self) -> bool:
        """Public site has what it needs for "Log in with Upstox"."""
        return bool(self.upstox_api_key and self.upstox_api_secret and self.upstox_redirect_uri)

    def refresh_interval(self) -> float:
        if self.refresh_seconds > 0:
            return self.refresh_seconds
        return 1.5 if self.mode == "demo" else 5.0
