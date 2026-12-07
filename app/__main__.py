"""Run with:  python -m app"""
import logging
import socket

import uvicorn

from .config import Settings


def wifi_address() -> str | None:
    """This computer's address on the local network (no traffic is sent)."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("10.255.255.255", 1))
            ip = s.getsockname()[0]
            return None if ip.startswith("127.") else ip
    except OSError:
        return None


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    s = Settings.from_env()
    if s.public:
        print("ZoneScope website (SITE_MODE=public)")
        print(f"  Listening on {s.host}:{s.port}. Visitors see the demo until they log in with Upstox.")
        if s.login_ready:
            print(f"  Upstox login returns to {s.upstox_redirect_uri}")
        else:
            missing = [k for k, v in (("UPSTOX_API_KEY", s.upstox_api_key), ("UPSTOX_API_SECRET", s.upstox_api_secret),
                                      ("UPSTOX_REDIRECT_URI", s.upstox_redirect_uri)) if not v]
            print(f"  Log in with Upstox is OFF until you set: {', '.join(missing)}")
        print(f"  Up to {s.max_users} live boards at once; idle boards stop after {s.idle_minutes:g} minutes.")
        # Behind the host's HTTPS proxy: trust its X-Forwarded-* headers.
        uvicorn.run("app.server:app", host=s.host, port=s.port, log_level="warning",
                    proxy_headers=True, forwarded_allow_ips="*", timeout_graceful_shutdown=3)
        return
    print(f"ZoneScope ({s.mode} mode)")
    print(f"  On this computer:  http://127.0.0.1:{s.port}")
    if s.host in ("0.0.0.0", "::"):
        ip = wifi_address()
        if ip:
            print(f"  On your Wi-Fi:     http://{ip}:{s.port}   (phones and laptops on the same network)")
        if s.share_password:
            print("  Other devices will be asked for the share password (any user name).")
        else:
            print("  No SHARE_PASSWORD set: anyone on this network can view the board.")
    print("  Stop with Ctrl+C or close this window.")
    # Open live streams never end on their own, so don't wait more than a moment for them on Ctrl+C.
    uvicorn.run("app.server:app", host=s.host, port=s.port, log_level="warning", timeout_graceful_shutdown=3)


if __name__ == "__main__":
    main()
