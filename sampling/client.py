"""The only module that may talk to the counted document-request API.

Every transaction ID sent to the live API counts on the public leaderboard, and
every accusation is scored. This client therefore:

* never sends an ID twice (responses are cached on disk),
* writes every ID to an append-only ledger *before* it is sent,
* enforces a hard cap on the number of counted IDs,
* refuses any live call that Marcel has not approved explicitly,
* routes accusations through the same gate.

Development and tests use ``MockTransport``. ``LiveTransport`` is a stub until
the API reference is known; nothing about endpoints or payloads is guessed here.
"""

from __future__ import annotations

import json
import re
import time
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

REPO_ROOT = Path(__file__).resolve().parent.parent
HOST_FILE = REPO_ROOT / ".claude" / "hooks" / "sample-api-host.txt"
PLACEHOLDER_SUFFIX = ".invalid"


class ApprovalRequired(RuntimeError):
    """A live call was attempted without ``approved_by_marcel=True``."""


class CapExceeded(RuntimeError):
    """The call would push the number of counted IDs above the hard cap."""


class NotConfigured(RuntimeError):
    """The live API host or protocol is not known yet."""


class UnsupportedAccusation(RuntimeError):
    """An accusation cites documents that were never requested."""


class Transport(Protocol):
    live: bool

    def fetch_documents(self, transaction_ids: list[str]) -> dict[str, Any]:
        """Return one JSON-serialisable payload per transaction ID."""

    def send_accusation(self, accusation: dict[str, Any]) -> dict[str, Any]:
        """Send one accusation and return the API's answer."""


@dataclass
class MockTransport:
    """Offline stand-in with the same interface. Never counts, never leaves the machine."""

    documents: dict[str, Any] = field(default_factory=dict)
    live: bool = False
    sent_ids: list[str] = field(default_factory=list)
    sent_accusations: list[dict[str, Any]] = field(default_factory=list)

    def fetch_documents(self, transaction_ids: list[str]) -> dict[str, Any]:
        self.sent_ids.extend(transaction_ids)
        return {
            tid: self.documents.get(tid, {"documents": [], "note": "mock: nothing behind this ID"})
            for tid in transaction_ids
        }

    def send_accusation(self, accusation: dict[str, Any]) -> dict[str, Any]:
        self.sent_accusations.append(accusation)
        return {"status": "mock-accepted"}


def read_api_host(host_file: Path = HOST_FILE) -> str:
    """Host of the counted API, shared with the shell guard hook."""
    host = host_file.read_text(encoding="utf-8").strip() if host_file.exists() else ""
    if not host or host.endswith(PLACEHOLDER_SUFFIX):
        raise NotConfigured(
            f"{host_file} still holds the placeholder. Put the real API host there first "
            "(the shell guard reads the same file)."
        )
    return host


def download_free(dataset: str, file_id: str, dest_dir: Path, host_file: Path = HOST_FILE) -> Path:
    """Fetch one of the free, unmetered downloads (the ledger or the records zip).

    Only ``GET /api/{dataset}/downloads/{file_id}`` is built here; it needs no
    token and costs no unit. A file that already exists is not fetched again.
    """
    if dataset not in ("practice", "final") or not re.fullmatch(r"[a-z0-9_-]{1,40}", file_id):
        raise ValueError(f"Not a free download: {dataset!r}/{file_id!r}")
    dest_dir.mkdir(parents=True, exist_ok=True)
    existing = sorted(dest_dir.glob(f"{file_id}.*")) + sorted(dest_dir.glob(f"{file_id}__*"))
    if existing:
        return existing[0]
    url = f"https://{read_api_host(host_file)}/api/{dataset}/downloads/{file_id}"
    request = urllib.request.Request(url, headers={"User-Agent": "paper-trail"})
    with urllib.request.urlopen(request, timeout=120) as response:
        match = re.search(r'filename="?([^";]+)', response.headers.get("Content-Disposition", ""))
        name = Path(match.group(1)).name if match else file_id
        target = dest_dir / f"{file_id}__{name}"
        partial = target.with_suffix(target.suffix + ".part")
        with partial.open("wb") as fh:
            while chunk := response.read(1 << 20):
                fh.write(chunk)
        partial.rename(target)
    return target


class LiveTransport:
    """Stub. Implement against the official API reference, not against guesses."""

    live = True

    def __init__(self, host_file: Path = HOST_FILE) -> None:
        self.host = read_api_host(host_file)

    def fetch_documents(self, transaction_ids: list[str]) -> dict[str, Any]:
        raise NotConfigured("LiveTransport.fetch_documents: API reference not implemented yet.")

    def send_accusation(self, accusation: dict[str, Any]) -> dict[str, Any]:
        raise NotConfigured("LiveTransport.send_accusation: API reference not implemented yet.")


class SampleClient:
    """Cache, ledger, cap and approval gate around a transport.

    ``case`` separates the practice case from the main case. Until Cortea says
    otherwise, IDs on the practice case are treated as counted too.
    """

    def __init__(
        self,
        transport: Transport,
        *,
        case: str,
        cap: int,
        cache_dir: Path | None = None,
        ledger_path: Path | None = None,
    ) -> None:
        self.transport = transport
        self.case = case
        self.cap = cap
        mode = "live" if transport.live else "mock"
        self.cache_dir = cache_dir or REPO_ROOT / "cache" / "documents" / mode / case
        self.ledger_path = ledger_path or REPO_ROOT / "ledger" / f"requests-{mode}.jsonl"
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.ledger_path.parent.mkdir(parents=True, exist_ok=True)

    # ---- ledger -----------------------------------------------------------

    def _append(self, entry: dict[str, Any]) -> None:
        entry = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "case": self.case, **entry}
        with self.ledger_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
            fh.flush()

    def ledger(self) -> list[dict[str, Any]]:
        if not self.ledger_path.exists():
            return []
        with self.ledger_path.open(encoding="utf-8") as fh:
            return [json.loads(line) for line in fh if line.strip()]

    def counted_ids(self, case: str | None = None) -> list[str]:
        """Every ID that counts for a case (default: this one), in order.

        An ID counts from the moment it is logged as sent, until a ``voided``
        entry takes it back. The ledger is replayed in order, so an ID that was
        voided and sent again counts exactly once.
        """
        case = case or self.case
        counted: dict[str, None] = {}
        for e in self.ledger():
            if e["case"] != case:
                continue
            if e["event"] == "sent":
                counted[e["transaction_id"]] = None
            elif e["event"] == "voided":
                counted.pop(e["transaction_id"], None)
        return list(counted)

    def pending_ids(self) -> list[str]:
        """IDs logged as sent with no answer: neither a stored response nor a later ``received`` entry.

        The ledger entry matters because the cache is not committed: in a fresh
        checkout an answered ID must not look as if it never left.
        """
        answered: set[str] = set()
        for e in self.ledger():
            if e["case"] != self.case:
                continue
            if e["event"] == "received":
                answered.add(e["transaction_id"])
            elif e["event"] in ("sent", "voided"):
                answered.discard(e["transaction_id"])
        return [t for t in self.counted_ids() if t not in answered and not self.has_response(t)]

    def remaining(self) -> int:
        return self.cap - len(self.counted_ids())

    # ---- cache ------------------------------------------------------------

    def _cache_file(self, transaction_id: str) -> Path:
        safe = "".join(c if c.isalnum() or c in "-_." else "_" for c in transaction_id)
        return self.cache_dir / f"{safe}.json"

    def has_response(self, transaction_id: str) -> bool:
        """True once an answer is stored, even an empty one ("nothing behind this ID")."""
        return self._cache_file(transaction_id).exists()

    def cached(self, transaction_id: str) -> Any | None:
        path = self._cache_file(transaction_id)
        if not path.exists():
            return None
        return json.loads(path.read_text(encoding="utf-8"))["payload"]

    # ---- document requests ------------------------------------------------

    def plan(self, transaction_ids: list[str]) -> dict[str, Any]:
        """What a request would cost, without sending anything."""
        unique = list(dict.fromkeys(transaction_ids))
        already_sent = set(self.counted_ids())
        new = [t for t in unique if not self.has_response(t) and t not in already_sent]
        lost = [t for t in unique if not self.has_response(t) and t in already_sent]
        return {
            "free_from_cache": [t for t in unique if self.has_response(t)],
            "would_send": new,
            "sent_but_no_response_stored": lost,
            "cost": len(new),
            "remaining_after": self.remaining() - len(new),
        }

    def request(
        self,
        transaction_ids: list[str],
        *,
        reason: str,
        expected: str | None = None,
        approved_by_marcel: bool = False,
    ) -> dict[str, Any]:
        """Return the documents behind the IDs; only IDs never sent before are sent.

        ``reason`` and ``expected`` (what we expect to learn, stated before the
        request) go into the ledger. The call is all-or-nothing against the cap.
        An ID that was sent but whose response was lost is *not* re-sent
        automatically, because a repeat may count twice.
        """
        plan = self.plan(transaction_ids)
        if plan["sent_but_no_response_stored"]:
            raise RuntimeError(
                "These IDs were already sent but no response is stored; resolve by hand, "
                f"a repeat may count twice: {plan['sent_but_no_response_stored']}"
            )
        new = plan["would_send"]
        if new:
            if self.transport.live and not approved_by_marcel:
                raise ApprovalRequired(
                    f"{len(new)} new ID(s) would be sent to the counted API. Show Marcel the ranked "
                    "list with reasons and call again with approved_by_marcel=True after his go."
                )
            if plan["remaining_after"] < 0:
                raise CapExceeded(
                    f"{len(new)} new ID(s) requested, {self.remaining()} left under the cap of {self.cap}."
                )
            for tid in new:  # logged before sending: a crash must never undercount
                self._append({"event": "sent", "transaction_id": tid, "reason": reason, "expected": expected})
            responses = self.transport.fetch_documents(new)
            for tid in new:
                payload = responses.get(tid)
                self._cache_file(tid).write_text(
                    json.dumps({"transaction_id": tid, "payload": payload}, ensure_ascii=False, indent=1),
                    encoding="utf-8",
                )
                self._append({"event": "received", "transaction_id": tid, "empty": not payload})
        return {tid: self.cached(tid) for tid in dict.fromkeys(transaction_ids)}

    def void_pending(
        self,
        *,
        leaderboard_count: int,
        reason: str,
        counted_cases: list[str] | None = None,
        approved_by_marcel: bool = False,
    ) -> list[str]:
        """Take back IDs that were logged as sent but provably never reached the API.

        An ID is logged before the call, so a network failure leaves it blocked.
        The proof that it never counted is the public leaderboard: Marcel reads
        the count there and passes it in. ``counted_cases`` names the cases the
        leaderboard number covers (default: this case only). All pending IDs of
        this case are voided together, and only if the leaderboard shows exactly
        "local count minus pending". Any other number is refused: then some or
        all of them did count and must be resolved by hand. The ledger stays
        append-only; a ``voided`` entry is added, nothing is deleted.
        """
        pending = self.pending_ids()
        if not pending:
            raise RuntimeError("Nothing to void: every sent ID of this case has a stored answer.")
        if self.transport.live and not approved_by_marcel:
            raise ApprovalRequired(
                "Voiding changes what counts as sent. Call again with approved_by_marcel=True "
                "after Marcel has read the leaderboard count himself."
            )
        cases = list(dict.fromkeys(counted_cases or [self.case]))
        if self.case not in cases:
            raise ValueError(f"counted_cases must include this case ({self.case!r}).")
        local = sum(len(self.counted_ids(c)) for c in cases)
        if leaderboard_count != local - len(pending):
            raise RuntimeError(
                f"Leaderboard shows {leaderboard_count}, local ledger has {local} counted ID(s) for {cases}, "
                f"{len(pending)} of them without an answer. Voiding needs exactly {local - len(pending)}; "
                "otherwise some of the pending IDs did count. Resolve by hand."
            )
        for tid in pending:
            self._append({
                "event": "voided", "transaction_id": tid, "reason": reason,
                "leaderboard_count": leaderboard_count, "counted_cases": cases,
            })
        return pending

    def note_outcome(self, transaction_id: str, outcome: str) -> None:
        """Record what the document actually showed (the 'after' to ``expected``)."""
        self._append({"event": "outcome", "transaction_id": transaction_id, "outcome": outcome})

    # ---- accusations ------------------------------------------------------

    def accuse(
        self,
        *,
        name: str,
        employee_number: str,
        document_refs: list[str],
        cited_transaction_ids: list[str],
        approved_by_marcel: bool = False,
        replace: bool = False,
    ) -> dict[str, Any]:
        """Send one accusation. Scored, possibly final: same gate as document requests.

        ``cited_transaction_ids`` must all be in the cache: an accusation may only
        rest on documents we actually hold.
        """
        if not document_refs or not cited_transaction_ids:
            raise UnsupportedAccusation("An accusation needs at least one cited document.")
        missing = [t for t in cited_transaction_ids if not self.cached(t)]
        if missing:
            raise UnsupportedAccusation(f"Cited but never requested: {missing}")
        earlier = [
            e for e in self.ledger()
            if e["event"] == "accusation_sent" and e["case"] == self.case and e["employee_number"] == employee_number
        ]
        if earlier and not replace:
            raise RuntimeError(f"Employee {employee_number} was already accused; pass replace=True to send again.")
        if self.transport.live and not approved_by_marcel:
            raise ApprovalRequired("Accusations are scored. Call again with approved_by_marcel=True after Marcel's go.")
        accusation = {
            "name": name,
            "employee_number": employee_number,
            "document_refs": document_refs,
            "cited_transaction_ids": cited_transaction_ids,
        }
        self._append({"event": "accusation_sent", **accusation})
        answer = self.transport.send_accusation(accusation)
        self._append({"event": "accusation_answer", "employee_number": employee_number, "answer": answer})
        return answer
