"""The engine's tunable numbers live in one JSON file, so the UI can show every one of them by name."""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

CONFIG_FILE = Path(__file__).resolve().parent.parent / "config" / "engine.json"


@lru_cache(maxsize=4)
def load_config(path: Path = CONFIG_FILE) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def request_cap(dataset: str, config: dict | None = None) -> int:
    caps = (config or load_config())["request_cap"]
    return int(caps.get(dataset, caps["default"]))
