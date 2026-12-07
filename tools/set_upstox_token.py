"""Save your Upstox Analytics Token into .env without showing it.

Run from the project folder:  .venv/bin/python tools/set_upstox_token.py
Get the token at https://account.upstox.com/developer/apps#analytics (Generate Token).
"""
from __future__ import annotations

import getpass
import os
import re
import stat
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ENV = ROOT / ".env"
EXAMPLE = ROOT / ".env.example"


def set_line(text: str, key: str, value: str) -> str:
    pattern = re.compile(rf"^{re.escape(key)}=.*$", re.M)
    line = f"{key}={value}"
    return pattern.sub(line, text, count=1) if pattern.search(text) else text.rstrip("\n") + f"\n{line}\n"


def main() -> None:
    text = ENV.read_text() if ENV.exists() else EXAMPLE.read_text()
    print("Paste your Upstox Analytics Token and press Enter. Nothing is shown while you paste.\n")
    token = getpass.getpass("Upstox Analytics Token: ").strip()
    if not token:
        print("\nNothing saved.")
        return
    if not re.fullmatch(r"[A-Za-z0-9._\-]+", token) or len(token) < 40:
        print("\nNothing saved: that doesn't look like a full token. Copy it again with the copy icon.")
        return
    text = set_line(text, "MARKET_MODE", "upstox")
    text = set_line(text, "UPSTOX_ACCESS_TOKEN", token)
    ENV.write_text(text)
    os.chmod(ENV, stat.S_IRUSR | stat.S_IWUSR)
    print(f"\nSaved to {ENV.name} ({len(token)} characters) and switched to Upstox mode. You can close this tab.")


if __name__ == "__main__":
    main()
