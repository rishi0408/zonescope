"""Save your Kite Connect API key and secret into .env without echoing them.

Run from the project folder:  .venv/bin/python tools/set_kite_keys.py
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
    print("Paste each value and press Enter. Nothing is shown while you paste.\n")
    key = getpass.getpass("Kite API key: ").strip()
    secret = getpass.getpass("Kite API secret: ").strip()
    if not key or not secret:
        print("\nNothing saved: both values are needed.")
        return
    for name, val in (("API key", key), ("API secret", secret)):
        if not re.fullmatch(r"[A-Za-z0-9]+", val):
            print(f"\nNothing saved: the {name} should be letters and digits only. Check for extra characters.")
            return
    text = set_line(text, "MARKET_MODE", "kite")
    text = set_line(text, "KITE_API_KEY", key)
    text = set_line(text, "KITE_API_SECRET", secret)
    ENV.write_text(text)
    os.chmod(ENV, stat.S_IRUSR | stat.S_IWUSR)
    print(f"\nSaved to {ENV.name} (key {len(key)} chars, secret {len(secret)} chars). You can close this tab.")


if __name__ == "__main__":
    main()
