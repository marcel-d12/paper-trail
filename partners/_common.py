"""Shared plumbing of the partner modules.

Every partner module follows the same rules:

* **Switchable.** ``enabled()`` is true only if the key is in the environment
  and ``<PARTNER>_ENABLED`` is not set to off. A partner that is switched off,
  has no key or cannot be reached answers ``{"status": "not_available",
  "reason": ...}``; it never raises for that.
* **Nothing leaves the machine unasked.** A call that would send something
  needs ``approved_by_marcel=True`` (sending a document to a provider is a send
  too) and raises ``ApprovalRequired`` without it. An answer that is already on
  disk needs neither approval nor network.
* **The HTTP layer is a function passed in**, so tests script the answers. The
  default (urllib) is only looked up after the approval check has passed.
* **A key is read from the environment at the moment of sending.** It is never
  written to a cache file, a dry run or an error message: a prepared request
  carries a placeholder such as ``<TAVILY_API_KEY>`` in its place.
* **Only successful answers are cached**, under ``cache/<partner>/``, named by
  the hash of the request.
"""

from __future__ import annotations

import argparse
import hashlib
import http.client
import json
import os
import threading
import time
import urllib.error
import urllib.request
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any, Callable

from engine.env import env
from sampling.client import ApprovalRequired

REPO_ROOT = Path(__file__).resolve().parent.parent
CACHE_ROOT = REPO_ROOT / "cache"
OFF = {"0", "off", "false", "no"}
USER_AGENT = "partner-client/1.0"

# (method, url, headers, body, timeout in seconds) -> (status, headers, body)
Http = Callable[[str, str, dict[str, str], bytes | None, float], tuple[int, dict[str, str], bytes]]


class NetworkError(RuntimeError):
    """The service gave no answer at all (no route, refused, timed out)."""

    def __init__(self, message: str, timed_out: bool = False) -> None:
        super().__init__(message)
        self.timed_out = timed_out


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """A redirect is an answer, not an instruction: urllib would carry the key header to the new host."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


OPENER = urllib.request.build_opener(_NoRedirect)


def urllib_http(method: str, url: str, headers: dict[str, str], body: bytes | None, timeout: float) -> tuple[int, dict[str, str], bytes]:
    """The default HTTP layer. An HTTP error status (or a redirect) is an answer, not an exception."""
    request = urllib.request.Request(url, data=body, method=method, headers={"User-Agent": USER_AGENT, **headers})
    try:
        with OPENER.open(request, timeout=timeout) as response:
            return response.status, dict(response.headers.items()), response.read()
    except urllib.error.HTTPError as error:
        return error.code, dict(error.headers.items()), error.read()
    except (OSError, http.client.HTTPException) as error:  # URLError, refused connections and timeouts are OSErrors
        reason = getattr(error, "reason", error)
        timed_out = isinstance(error, TimeoutError) or isinstance(reason, TimeoutError)
        raise NetworkError(f"{type(reason).__name__}: {reason}", timed_out) from None


def send(request: dict, auth: dict[str, str], http: Http | None, timeout: float) -> tuple[int, dict[str, str], bytes]:
    """Send one prepared request. ``auth`` takes the place of the placeholder headers."""
    body = request.get("body")
    if body is not None and not isinstance(body, bytes):
        body = json.dumps(body, ensure_ascii=False).encode("utf-8")
    status, headers, raw = (http or urllib_http)(request["method"], request["url"], {**request["headers"], **auth}, body, timeout)
    return status, {k.lower(): v for k, v in headers.items()}, raw


def switched_on(partner: str, *names: str) -> bool:
    """True if every named variable is set and ``<PARTNER>_ENABLED`` is not off."""
    if (env(f"{partner.upper()}_ENABLED") or "on").strip().lower() in OFF:
        return False
    return all(env(name) for name in names)


def not_available(partner: str, reason: str, **more: Any) -> dict:
    return {"status": "not_available", "partner": partner, "reason": reason, **more}


def require_approval(approved: bool, what: str) -> None:
    if not approved:
        raise ApprovalRequired(
            f"{what} would leave the machine. Show Marcel the dry run and call again with "
            "approved_by_marcel=True after his go for exactly this."
        )


def request_key(*parts: Any) -> str:
    """Hash of a request: sha256 over its canonical JSON form. Bytes count by their own hash."""
    def plain(part: Any) -> Any:
        if isinstance(part, (bytes, bytearray)):
            return {"sha256": hashlib.sha256(part).hexdigest(), "bytes": len(part)}
        return part

    blob = json.dumps([plain(p) for p in parts], sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


class Cache:
    """One file per request under ``cache/<partner>/``."""

    def __init__(self, partner: str, directory: Path | str | None = None) -> None:
        self.dir = Path(directory) if directory else CACHE_ROOT / partner

    def file(self, key: str, suffix: str = ".json") -> Path:
        return self.dir / f"{key}{suffix}"

    def get(self, key: str) -> dict | None:
        try:
            return json.loads(self.file(key).read_text(encoding="utf-8"))
        except (OSError, ValueError):  # missing or torn: a miss
            return None

    def put(self, key: str, record: dict) -> None:
        self.put_bytes(key, ".json", json.dumps(record, ensure_ascii=False, indent=1).encode("utf-8"))

    def put_bytes(self, key: str, suffix: str, data: bytes) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        partial = self.dir / f".{key}{suffix}.{os.getpid()}.{threading.get_ident()}.part"
        partial.write_bytes(data)
        partial.replace(self.file(key, suffix))


def json_body(raw: bytes) -> dict:
    """The JSON object in a response body, or an empty dict."""
    try:
        body = json.loads(raw.decode("utf-8")) if raw else {}
    except ValueError:
        return {}
    return body if isinstance(body, dict) else {}


def body_text(raw: bytes, limit: int = 200) -> str:
    return " ".join(raw[:limit].decode("utf-8", "replace").split())


def scrub(text: str, *secrets: str | None) -> str:
    """A text that is safe to show: a secret that a service echoed back is cut out."""
    for secret in secrets:
        if secret:
            text = text.replace(secret, "<redacted>")
    return text


def retry_after(headers: dict[str, str], now: float | None = None) -> float | None:
    """Seconds named by a ``Retry-After`` header (a number or an HTTP date), or None."""
    value = (headers.get("retry-after") or "").strip()
    if not value:
        return None
    try:
        return max(float(value), 0.0)
    except ValueError:
        pass
    try:
        return max(parsedate_to_datetime(value).timestamp() - (time.time() if now is None else now), 0.0)
    except (TypeError, ValueError):
        return None


def timestamp(now: float | None = None) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S%z", time.localtime(now))


def show(request: dict) -> str:
    """A prepared request as text, for a dry run. Bytes are shown as size and hash."""
    def plain(value: Any) -> Any:
        if isinstance(value, (bytes, bytearray)):
            return f"<{len(value)} bytes, sha256 {hashlib.sha256(value).hexdigest()}>"
        if isinstance(value, dict):
            return {k: plain(v) for k, v in value.items()}
        if isinstance(value, list):
            return [plain(v) for v in value]
        return value

    return json.dumps(plain(request), ensure_ascii=False, indent=2)


def mode_flags() -> argparse.ArgumentParser:
    """The two modes every partner CLI has: a dry run unless Marcel's flag is given."""
    flags = argparse.ArgumentParser(add_help=False)
    mode = flags.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="print what would be sent and send nothing (the default)")
    mode.add_argument("--approved-by-marcel", action="store_true",
                      help="really send. Only Marcel passes this, after he has seen the dry run.")
    return flags


def cli_parser(description: str) -> argparse.ArgumentParser:
    return argparse.ArgumentParser(description=description, parents=[mode_flags()])
