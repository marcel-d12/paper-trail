"""Vonage Verify: a code by SMS before an accusation is released (the four-eyes step).

An accusation is scored and may be final. Before the cockpit releases one, a
second person confirms it: ``start`` sends a one-time code by SMS to the
approver's phone, ``check`` confirms the code the approver reads out, and the
object then answers ``allows(subject)`` with yes until a stated time
("verified until"). ``subject`` is any text that identifies what the approver
was shown, for example a hash of the accusation draft: a code releases exactly
that and nothing else. A request this object did not start releases nothing.

API: Verify v2 (developer.vonage.com/en/api/verify.v2, read 28 Nov 2026):
``POST https://api.nexmo.com/v2/verify`` starts a verification and
``POST https://api.nexmo.com/v2/verify/{request_id}`` checks a code, both with
HTTP Basic authentication (API key and secret). Verify v2 is the current
version, the legacy API is deprecated. Basic is used because the environment
holds a key and a secret; a JWT would need a Vonage application and its
private key.

The phone number comes from ``APPROVER_PHONE`` in the environment, written as
+<country><number>. It never stands in code, in a dry run or in a cache file.

Cache: a live ``start`` or ``check`` never reads the cache, because a second
``start`` must send a second SMS and an old "completed" must never confirm a
new code. Successful answers are written to ``cache/vonage/`` so the flow can
be shown offline: ``VonageVerify(replay=True)`` answers from those files only
and marks every answer as a replay. ``allows()`` says no to a replayed
verification unless the caller accepts replays, which only a mock demo may.

The cockpit (``server.app``) uses this as a gate when ``cockpit.accuse_four_eyes_sms`` is
true: the code is asked for the digest of one accusation draft and checked before the
accusation is handed to the client. A mock or a rehearsal gets ``SimulatedVerify``
instead: the same calls, a code made up on this machine, no key, no number, no connection.

Usage:
    uv run python -m partners.vonage_verify start                    # dry run: the request that would be sent
    uv run python -m partners.vonage_verify check REQUEST_ID CODE    # dry run
    uv run python -m partners.vonage_verify start --approved-by-marcel
"""

from __future__ import annotations

import argparse
import base64
import hmac
import json
import re
import sys
import time
from pathlib import Path
from secrets import randbelow, token_hex
from typing import Callable

from engine.env import env
from partners._common import (Cache, Http, NetworkError, body_text, json_body, mode_flags, not_available, request_key,
                              require_approval, scrub, send, show, switched_on, timestamp)

PARTNER = "vonage"
KEYS = ("VONAGE_API_KEY", "VONAGE_API_SECRET")
PHONE = "APPROVER_PHONE"
URL = "https://api.nexmo.com/v2/verify"
TIMEOUT = 15.0
BRAND = "Paper Trail"     # named in the SMS; the SDK allows 16 characters, the reference 18
CODE_LENGTH = 6
CODE_VALID_S = 300        # sent as channel_timeout: how long the code can be entered
RELEASE_WINDOW_S = 600    # how long a confirmed code keeps the gate open
REQUEST_ID = re.compile(r"[A-Za-z0-9_-]{8,64}")   # a UUID today; it becomes part of the URL, so nothing else may pass
CODE = re.compile(r"[A-Za-z0-9]{4,10}")
REJECTIONS = {  # HTTP status of a check that is an answer about the code, not a failure of the service
    400: "wrong code",
    404: "unknown or expired request: start again",
    409: "this request does not expect a code now",
    410: "too many wrong codes: start again",
}
NO_KEYS = "VONAGE_API_KEY / VONAGE_API_SECRET are not set or VONAGE_ENABLED is off"


def enabled() -> bool:
    """True if the credentials are there and the switch is on. ``start`` also needs APPROVER_PHONE."""
    return switched_on(PARTNER, *KEYS)


def normalise_phone(text: str | None) -> str | None:
    """The digits the API wants (country code first, no "+" or "00"), or None.

    Only a number written with "+" or "00" is accepted: without the prefix nobody can tell a
    national number from an international one, and the code must not go to a stranger.
    """
    digits = re.sub(r"[\s()./-]", "", text or "")
    if digits.startswith("+"):
        digits = digits[1:]
    elif digits.startswith("00"):
        digits = digits[2:]
    else:
        return None
    return digits if re.fullmatch(r"[1-9]\d{6,14}", digits) else None


def _headers() -> dict[str, str]:
    return {"Authorization": "Basic <base64 of VONAGE_API_KEY:VONAGE_API_SECRET>", "Content-Type": "application/json",
            "Accept": "application/json"}


def start_request(to: str = f"<{PHONE}>") -> dict:
    """The request that starts a verification; without an argument it shows a placeholder for the number."""
    return {"method": "POST", "url": URL, "headers": _headers(),
            "body": {"brand": BRAND, "workflow": [{"channel": "sms", "to": to}],
                     "code_length": CODE_LENGTH, "channel_timeout": CODE_VALID_S}}


def check_request(request_id: str, code: str = "<code>") -> dict:
    return {"method": "POST", "url": f"{URL}/{request_id}", "headers": _headers(), "body": {"code": code}}


class VonageVerify:
    def __init__(self, *, http: Http | None = None, cache_dir: Path | str | None = None,
                 clock: Callable[[], float] = time.time, replay: bool = False,
                 release_window_s: float = RELEASE_WINDOW_S) -> None:
        self.http = http
        self.cache = Cache(PARTNER, cache_dir)
        self.clock = clock
        self.replay = replay
        self.release_window_s = release_window_s
        self._subjects: dict[str, str] = {}   # request ID -> what its code is for
        self._verified: dict | None = None    # the last confirmed code

    # ---- the two calls ----------------------------------------------------------------

    def start(self, phone_number: str | None = None, *, subject: str = "", approved_by_marcel: bool = False) -> dict:
        """Send a code by SMS. The number is APPROVER_PHONE unless the caller passes the one it read from there."""
        to = normalise_phone(phone_number if phone_number is not None else env(PHONE))
        if to is None:
            return not_available(PARTNER, f"{PHONE} is not set or not written as +<country><number>")
        request = start_request(to)
        key = request_key("start", request["body"])
        if self.replay:
            stored = self._recorded(key, "start")
            if stored is None:
                return not_available(PARTNER, "replay: no recorded start for this number", replay=True)
            request_id = stored["response"]["request_id"]
            self._subjects[request_id] = subject
            return {"status": "sent", "request_id": request_id, "code_valid_s": CODE_VALID_S, "replay": True}
        if not enabled():
            return not_available(PARTNER, NO_KEYS)
        require_approval(approved_by_marcel, "One SMS with a code to the approver's phone (Vonage Verify)")
        auth, secrets = self._auth()
        try:
            status, _, raw = send(request, auth, self.http, TIMEOUT)
        except NetworkError as error:
            return not_available(PARTNER, f"no answer from Vonage: {error}")
        body = json_body(raw)
        request_id = body.get("request_id")
        if status == 202 and isinstance(request_id, str) and REQUEST_ID.fullmatch(request_id):
            self._subjects[request_id] = subject
            self.cache.put(key, {"kind": "start", "request": start_request()["body"], "response": {"request_id": request_id},
                                 "at": timestamp(self.clock())})
            return {"status": "sent", "request_id": request_id, "code_valid_s": CODE_VALID_S, "replay": False}
        problem = _problem(status, body, raw, to, *secrets)
        if status == 409:  # a code for this number is still open; its subject stays what it was
            return {"status": "in_progress", "request_id": request_id if isinstance(request_id, str) else None,
                    "reason": problem, "replay": False}
        return not_available(PARTNER, problem)

    def check(self, request_id: str, code: str, *, approved_by_marcel: bool = False) -> dict:
        """Confirm the code. Only a "completed" from the service (or its recording, in replay mode) verifies."""
        request_id, code = str(request_id).strip(), str(code).strip()
        if not REQUEST_ID.fullmatch(request_id) or not CODE.fullmatch(code):
            return {"status": "rejected", "reason": "not a request ID with a code of 4 to 10 letters or digits", "replay": self.replay}
        key = request_key("check", request_id, code)
        if self.replay:
            if self._recorded(key, "check") is None:
                return not_available(PARTNER, "replay: no recorded check for this request and code", replay=True)
            return self._confirm(request_id, replay=True)
        if not enabled():
            return not_available(PARTNER, NO_KEYS)
        require_approval(approved_by_marcel, "One code check (Vonage Verify)")
        auth, secrets = self._auth()
        try:
            status, _, raw = send(check_request(request_id, code), auth, self.http, TIMEOUT)
        except NetworkError as error:
            return not_available(PARTNER, f"no answer from Vonage: {error}")
        body = json_body(raw)
        if status == 200 and body.get("status") == "completed":
            self.cache.put(key, {"kind": "check", "request": {"request_id": request_id, "code": "<not stored>"},
                                 "response": {"request_id": request_id, "status": "completed"}, "at": timestamp(self.clock())})
            return self._confirm(request_id, replay=False)
        problem = _problem(status, body, raw, code, *secrets)
        if status in REJECTIONS:
            return {"status": "rejected", "reason": REJECTIONS[status], "detail": problem, "replay": False}
        return not_available(PARTNER, problem)

    # ---- the state a server asks before it releases an accusation ---------------------

    def allows(self, subject: str = "", *, accept_replay: bool = False) -> bool:
        """True while a confirmed code for exactly this subject is still valid."""
        verified = self._verified
        return bool(verified and self.clock() < verified["until"] and verified["subject"] == subject
                    and (accept_replay or not verified["replay"]))

    def state(self) -> dict:
        """ "Verified until <time>", for the page."""
        verified = self._verified
        if verified is None or self.clock() >= verified["until"]:
            return {"verified": False, "verified_until": None, "subject": None, "replay": self.replay}
        return {"verified": True, "verified_until": timestamp(verified["until"]), "subject": verified["subject"],
                "replay": verified["replay"]}

    def close(self) -> None:
        """Forget the confirmation. Call it once the accusation is out: the next one needs a new code."""
        self._verified = None

    # ---- internals --------------------------------------------------------------------

    def _confirm(self, request_id: str, replay: bool) -> dict:
        until = self.clock() + self.release_window_s
        # a request this object did not start has no subject: it verifies, but releases nothing
        self._verified = {"subject": self._subjects.get(request_id), "until": until, "replay": replay}
        return {"status": "verified", "request_id": request_id, "verified_until": timestamp(until), "replay": replay}

    def _recorded(self, key: str, kind: str) -> dict | None:
        stored = self.cache.get(key)
        return stored if stored and stored.get("kind") == kind and isinstance(stored.get("response"), dict) else None

    @staticmethod
    def _auth() -> tuple[dict[str, str], tuple[str, ...]]:
        """The real header, and everything in it that must never show up in a message."""
        key, secret = (env(name) or "" for name in KEYS)
        token = base64.b64encode(f"{key}:{secret}".encode("utf-8")).decode("ascii")
        return {"Authorization": f"Basic {token}"}, (key, secret, token)


class SimulatedVerify:
    """The same calls without Vonage, for a mock or a rehearsal: nothing may leave the machine there.

    ``start`` makes up a code and hands it back (the page shows it where an SMS would arrive), ``check`` compares
    it. It reads no key and no phone number and opens no connection, and every answer says ``simulated``. One
    code is open at a time, as with one phone, and three wrong codes end it, so the flow feels like the real one.
    """

    simulated = True
    WRONG_CODES = 3

    def __init__(self, *, clock: Callable[[], float] = time.time, release_window_s: float = RELEASE_WINDOW_S,
                 make_code: Callable[[], str] | None = None) -> None:
        self.clock = clock
        self.release_window_s = release_window_s
        self.make_code = make_code or (lambda: f"{randbelow(10 ** CODE_LENGTH):0{CODE_LENGTH}d}")
        self._open: dict | None = None        # the one started request: its ID, subject, code, end and wrong codes
        self._verified: dict | None = None

    def start(self, phone_number: str | None = None, *, subject: str = "", approved_by_marcel: bool = False) -> dict:
        code = self.make_code()
        self._open = {"request_id": f"simulated-{token_hex(8)}", "subject": subject, "code": code,
                      "until": self.clock() + CODE_VALID_S, "wrong": 0}
        return {"status": "sent", "request_id": self._open["request_id"], "code_valid_s": CODE_VALID_S, "replay": False,
                "simulated": True, "code": code}

    def check(self, request_id: str, code: str, *, approved_by_marcel: bool = False) -> dict:
        started, request_id, code = self._open, str(request_id).strip(), str(code).strip()
        if started is None or started["request_id"] != request_id or self.clock() >= started["until"]:
            return {"status": "rejected", "reason": REJECTIONS[404], "replay": False, "simulated": True}
        if not hmac.compare_digest(code, started["code"]):
            started["wrong"] += 1
            if started["wrong"] >= self.WRONG_CODES:
                self._open = None
                return {"status": "rejected", "reason": REJECTIONS[410], "replay": False, "simulated": True}
            return {"status": "rejected", "reason": REJECTIONS[400], "replay": False, "simulated": True}
        until = self.clock() + self.release_window_s
        self._open, self._verified = None, {"subject": started["subject"], "until": until}
        return {"status": "verified", "request_id": request_id, "verified_until": timestamp(until), "replay": False,
                "simulated": True}

    def allows(self, subject: str = "", *, accept_replay: bool = False) -> bool:
        verified = self._verified
        return bool(verified and self.clock() < verified["until"] and verified["subject"] == subject)

    def state(self) -> dict:
        verified = self._verified
        if verified is None or self.clock() >= verified["until"]:
            return {"verified": False, "verified_until": None, "subject": None, "replay": False, "simulated": True}
        return {"verified": True, "verified_until": timestamp(verified["until"]), "subject": verified["subject"],
                "replay": False, "simulated": True}

    def close(self) -> None:
        self._open = self._verified = None


def _problem(status: int, body: dict, raw: bytes, *secrets: str) -> str:
    """The service's explanation (RFC 7807: title and detail), safe to show."""
    text = " ".join(str(body[k]) for k in ("title", "detail") if body.get(k)) or body_text(raw)
    return scrub(f"HTTP {status}: {text}".strip(), *secrets)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Vonage Verify: send or check an approval code. Dry run unless approved.")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("start", parents=[mode_flags()], help=f"send a code by SMS to {PHONE}")
    check = commands.add_parser("check", parents=[mode_flags()], help="check the code of a started request")
    check.add_argument("request_id")
    check.add_argument("code")
    args = parser.parse_args(argv)
    verify = VonageVerify()
    if not args.approved_by_marcel:
        if args.command == "start":
            phone = "set, international format" if normalise_phone(env(PHONE)) else "NOT set or not written as +<country><number>"
            print(f"{PHONE}: {phone}. One SMS would go to that number.")
            print(show(start_request()))
        else:
            print(show(check_request(args.request_id if REQUEST_ID.fullmatch(args.request_id) else "<invalid request id>")))
        print(f"Vonage is {'on' if enabled() else 'off: ' + NO_KEYS}.\nDry run: nothing was sent.")
        return 0
    result = verify.start(approved_by_marcel=True) if args.command == "start" else verify.check(
        args.request_id, args.code, approved_by_marcel=True)
    print(json.dumps(result, ensure_ascii=False, indent=1))
    return 0 if result["status"] in ("sent", "verified") else 1


if __name__ == "__main__":
    sys.exit(main())
