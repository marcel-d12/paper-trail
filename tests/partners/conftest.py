"""No partner test may reach a partner: no keys, no sockets, no real cache.

The machine these tests run on holds real keys in ``~/.config/bbh/keys.env``,
and ``engine.env.env`` loads that file on first use. Every test in this folder
therefore starts with the key names removed, the keys file switched off, every
way of opening a connection replaced by a failure, and the cache redirected to
a temporary folder (the Gemini daily counter lives there too).
"""

from __future__ import annotations

import socket
import urllib.request

import pytest

import engine.env
import partners._common as common

NAMES = [
    "TAVILY_API_KEY", "VONAGE_API_KEY", "VONAGE_API_SECRET", "GEMINI_API_KEY", "GRADIUM_API_KEY", "APPROVER_PHONE",
    "TAVILY_ENABLED", "VONAGE_ENABLED", "GEMINI_ENABLED", "GRADIUM_ENABLED",
    "GEMINI_TIER", "GRADIUM_VOICE_ID", "GRADIUM_HOST",
]


@pytest.fixture(autouse=True)
def sealed(monkeypatch, tmp_path):
    for name in NAMES:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(engine.env, "_loaded", True)  # the real keys file is never read
    monkeypatch.setattr(engine.env, "KEYS_FILE", tmp_path / "no-keys.env")
    monkeypatch.setattr(common, "CACHE_ROOT", tmp_path / "cache")

    def refuse(*args, **kwargs):
        raise AssertionError("a partner test tried to open a network connection")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)
    monkeypatch.setattr(urllib.request, "urlopen", refuse)
    monkeypatch.setattr(common.OPENER, "open", refuse)
