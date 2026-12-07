"""Update KEY=value lines in .env, keeping every other line, readable only by you."""
from __future__ import annotations

import os
import re
import stat
from pathlib import Path


def set_values(path: Path, values: dict[str, str], template: Path | None = None) -> None:
    if path.exists():
        text = path.read_text()
    elif template is not None and template.exists():
        text = template.read_text()
    else:
        text = ""
    for key, value in values.items():
        line = f"{key}={value}"
        pattern = re.compile(rf"^{re.escape(key)}=.*$", re.M)
        if pattern.search(text):
            text = pattern.sub(lambda _m: line, text, count=1)
        else:
            text = text.rstrip("\n") + f"\n{line}\n"
    path.write_text(text)
    os.chmod(path, stat.S_IRUSR | stat.S_IWUSR)
