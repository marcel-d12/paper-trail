"""Keys come from environment variables; ``~/.config/bbh/keys.env`` is read once as a fallback."""

from __future__ import annotations

import os
import re
from pathlib import Path

KEYS_FILE = Path.home() / ".config" / "bbh" / "keys.env"
_loaded = False


def env(name: str, default: str | None = None) -> str | None:
    global _loaded
    if not _loaded and KEYS_FILE.exists():
        for line in KEYS_FILE.read_text(encoding="utf-8").splitlines():
            m = re.match(r"\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*?)\s*$", line)
            if m and not line.lstrip().startswith("#"):
                value = m.group(2)
                if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
                    value = value[1:-1]
                os.environ.setdefault(m.group(1), value)
        _loaded = True
    return os.environ.get(name) or default
