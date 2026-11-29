"""The local cockpit: one page that shows the pipeline and holds the only send button.

The server reads files only (load report, signals, run file, request ledger and
the document cache). It never talks to ClickHouse and never to a language model.

Sending a document request is the one thing here that leaves the machine, so it
is fenced in:

* the server binds to 127.0.0.1 only;
* the default is a mock transport with its own ledger and cache; the counted
  API is used only when the server was started with ``--live``;
* both interface switches are off at every start;
* a send needs the per-start session token that only the served page carries,
  the Cortea switch on, a transaction ID that is in the ranked queue, and in
  live mode the PIN printed in the server's terminal;
* only then ``SampleClient.request(..., approved_by_marcel=True)`` is called:
  the click on "Confirm and send" is Marcel's approval, one transaction ID at a time.

An accusation can be sent from the page as well (``/api/send/accusation``), behind
the same fence and two more bars: it must be the one draft the exporter wrote for
a link that is ready to accuse, and the auditor types the person's employee
number by hand. The page never sends one by itself, and no agent may: the path
lies under ``/api/send/``, which the guard hook blocks for every agent command.

Four eyes (off unless ``cockpit.accuse_four_eyes_sms`` in the config is true):
an accusation then also needs a one-time code that a second person received
by SMS for exactly this draft (Vonage Verify, ``partners.vonage_verify``).
Asking for the code (``/api/send/accusation/code``) is a send too, an SMS to a
private phone, and stands behind the same fence. The code is checked before
anything is handed to the client; the phone number comes from the environment
and neither it nor a code is written anywhere. A mock or a rehearsal uses a
simulated verifier that makes up its own code and never opens a connection.

Budget mode (``/api/send/budget``) is the same fence with one more bar: the
auditor types a number of units. The server then sends the top entry of the
queue, rebuilds the run file, re-ranks and repeats, until the budget is used,
the stop line is reached, the cap is hit or something fails. The typed number
is Marcel's approval for at most that many units; no accusation is ever sent.

After every answer the run file is rebuilt from files (``engine.export`` in
offline mode: signals, cached exporter inputs, request ledger, document cache),
so the page updates by itself. Mock mode writes its rebuilt files to its own
folder and never touches the real run file.

``--readonly`` shows the real request ledger and the real document cache with a
transport that refuses every call: the page then tells the true state (what was
requested, what the documents say, who is proven) and cannot send anything.

``/api/ask`` and ``/api/assistant`` carry questions from the page to the assistant
in the terminal and its answers back (``server.assistant``). They only append to
and read files under ``data/<dataset>/assistant/``; a question is text, never a
go for a send, and an answer is an explanation, never evidence.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import re
import secrets
import shutil
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from engine import export as exporter
from engine import priority
from engine.config import load_config, request_cap
from engine.env import env
from sampling.client import (HOST_FILE, PLACEHOLDER_SUFFIX, CapExceeded, LiveTransport, MockTransport, SampleClient,
                             UnsupportedAccusation)
from server import assistant, sources

REPO_ROOT = Path(__file__).resolve().parent.parent
PAGE = Path(__file__).resolve().parent / "cockpit.html"
ASSISTANT_SCRIPT = Path(__file__).resolve().parent / "assistant.js"   # the question box, shared by the cockpit and the case files
UI_DIST = Path(__file__).resolve().parent.parent / "ui" / "dist"  # the built investigation UI, served under /ui/
UI_TYPES = {".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".json": "application/json",
            ".svg": "image/svg+xml", ".png": "image/png", ".woff2": "font/woff2", ".ico": "image/x-icon"}
SEND_PATH = "/api/send/request"
BUDGET_PATH = "/api/send/budget"
ACCUSE_PATH = "/api/send/accusation"
ACCUSE_CODE_PATH = "/api/send/accusation/code"   # asks for the four-eyes code: an SMS is a send, so it lies under /api/send/ too
ACCUSE_PAUSE_SECONDS = 7.0   # between two accusations: the API refused the eleventh within a minute
CODE_PAUSE_SECONDS = 30.0    # between two codes: a second click must not send a second SMS at once
PIN_ATTEMPTS = 8             # wrong PINs in a row before sending locks until the server is restarted (a new PIN)
QUEUE_ON_PAGE = 500          # proposals handed to the page (it shows 12 until "Show more")
PROOF_ROWS = 60              # rows of the proof table sent to the page; nobody at proof level 3 or ready is ever cut
MAX_BODY = 1_000_000


def draft_digest(draft: dict) -> str:
    """What an accusation would say, as one hash: the page shows a draft, and only that very draft may be sent."""
    core = [draft.get("name"), str(draft.get("employee_id")), list(draft.get("transaction_ids") or []),
            list(draft.get("document_ids") or []), draft.get("reasoning")]
    return hashlib.sha256(json.dumps(core, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()
DERIVED = ("run.json", "documents.json", "accusation_drafts.json", "run_notes.json")  # what a rebuild writes


class Refused(Exception):
    """A request the cockpit will not carry out; ``status`` is the HTTP status."""

    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status


class ClosedTransport:
    """Read-only mode: it claims to be live so that the client uses the live ledger and cache, and refuses every call."""

    live = True

    def fetch_documents(self, transaction_ids: list[str]) -> dict[str, Any]:
        raise RuntimeError("Read-only cockpit: nothing is sent.")

    def send_accusation(self, accusation: dict[str, Any]) -> dict[str, Any]:
        raise RuntimeError("Read-only cockpit: nothing is sent.")


class Cockpit:
    def __init__(
        self,
        dataset_dir: Path,
        *,
        live: bool = False,
        readonly: bool = False,
        rehearsal: bool = False,
        answers_dir: Path | None = None,
        client: SampleClient | None = None,
        pin: str | None = None,
        cache_dir: Path | None = None,
        ledger_path: Path | None = None,
        config: dict | None = None,
        verifier: Any | None = None,
    ) -> None:
        self.dataset_dir = Path(dataset_dir)
        self.dataset = self.dataset_dir.name
        if live and readonly:
            raise ValueError("Choose --live or --readonly, not both.")
        if rehearsal and (live or readonly):
            raise ValueError("A rehearsal is a mock run: it cannot be combined with --live or --readonly.")
        self.mode = "readonly" if readonly else "live" if live else "mock"
        # A rehearsal is mock mode that answers from the documents already on disk for this dataset, starting from an
        # empty ledger of its own: the whole flow (request, documents, proof, ranking) can be practised offline.
        self.rehearsal = bool(rehearsal)
        self.answers_dir = Path(answers_dir) if answers_dir else REPO_ROOT / "cache" / "documents" / "live" / self.dataset_dir.name
        self.config = config or load_config()
        self.session_token = secrets.token_urlsafe(24)
        self.pin = pin if pin is not None else (f"{secrets.randbelow(10 ** 6):06d}" if live else None)
        self.switches = {"cortea": False, "llm": False}  # off at every start
        self.lock = threading.Lock()
        self._files: dict[Path, tuple[float, Any]] = {}
        # Rebuilt files: the real folder for the real ledger, a folder of its own for the mock ledger.
        self.out_dir = self.dataset_dir if self.mode != "mock" else self.dataset_dir / ("rehearsal" if self.rehearsal else "mock")
        if self.rehearsal and client is None:
            if self.out_dir.exists():
                shutil.rmtree(self.out_dir)          # every rehearsal starts from nothing
            cache_dir = cache_dir or self.out_dir / "cache"
            ledger_path = ledger_path or self.out_dir / "requests.jsonl"
        self.client = client or self._make_client(cache_dir, ledger_path)
        self.refresh_lock = threading.Lock()
        self.budget_lock = threading.Lock()
        self.refresh_info: dict[str, Any] = {"possible": (self.dataset_dir / exporter.INPUTS_FILE).exists(),
                                             "last": None, "seconds": None, "error": None}
        self._signature: tuple | None = None
        self.budget_report: dict | None = None
        self._last_accusation = 0.0
        # Sending an accusation from the page is new (built in the night of 29 Nov): on the counted API it stays off
        # until the auditor has said yes and the config says so. A mock or a rehearsal always has it, to practise.
        self.accuse_from_page = self.mode == "mock" or (self.mode == "live" and bool((self.config.get("cockpit") or {}).get("accuse_from_page_live")))
        self._pin_failures = 0
        self.pin_lock = threading.Lock()
        # Four eyes: with the switch off (the default) there is no verifier and the accusation path is what it was.
        # A verifier passed in is used as it is; otherwise only the counted API gets the real service.
        self.four_eyes = self.mode != "readonly" and bool((self.config.get("cockpit") or {}).get("accuse_four_eyes_sms"))
        self.verifier = (verifier if verifier is not None else self._make_verifier()) if self.four_eyes else None
        self.verify_lock = threading.Lock()
        self._code_requests: dict[str, str] = {}     # digest of a draft -> the request ID of the code asked for it
        self._last_code = 0.0
        self._shown_drafts: dict[str, str] = {}      # employee number -> digest of the draft the page was last given
        # The question box: a mock or a rehearsal keeps its own thread (so nothing practised shows up next to the
        # real case), and a read-only server writes nothing at all.
        self.assistant_home = self.out_dir
        if self.mode != "readonly":
            try:
                assistant.folder(self.assistant_home).mkdir(parents=True, exist_ok=True)
            except OSError:
                pass                                 # no question box then; nothing else depends on it
        if self.rehearsal:
            self.refresh(wait=True)      # the queue of a rehearsal is ranked from its own empty ledger, not from the real one

    def _make_client(self, cache_dir: Path | None, ledger_path: Path | None) -> SampleClient:
        cap = request_cap(self.dataset, self.config)
        if self.mode == "live":
            transport: Any = LiveTransport(self.dataset, token=env("CORTEA_TOKEN"))
        elif self.mode == "readonly":
            transport = ClosedTransport()
        elif self.rehearsal:
            transport = MockTransport(documents=self._answers_on_disk())
        else:
            transport = MockTransport()
        return SampleClient(transport, case=self.dataset, cap=cap, cache_dir=cache_dir, ledger_path=ledger_path)

    def _make_verifier(self) -> Any:
        """Who confirms the four-eyes code: Vonage on the counted API, a simulation that never opens a connection in a
        mock or a rehearsal. Imported here, so that nothing of it is loaded while the switch is off."""
        from partners import vonage_verify
        return vonage_verify.VonageVerify() if self.mode == "live" else vonage_verify.SimulatedVerify()

    def _answers_on_disk(self) -> dict[str, Any]:
        """The answers already received for this dataset, per entry: what the rehearsal's mock hands out."""
        answers: dict[str, Any] = {}
        for path in sorted(self.answers_dir.glob("*.json")) if self.answers_dir.is_dir() else []:
            try:
                payload = json.loads(path.read_text(encoding="utf-8")).get("payload")
            except (OSError, ValueError):
                continue
            if isinstance(payload, dict) and payload.get("documents"):
                answers[path.stem] = payload
        # The engine names one entry of a case; we may hold another one (a different invoice of the same supplier, a
        # different pay run of the same employee). In a rehearsal such an entry is answered with the documents of the
        # held entry of the same subject, and the answer says so. Subjects that stand for a whole process are left out.
        signals_file = self.dataset_dir / "signals.json"
        if answers and signals_file.exists():
            by_subject: dict[tuple[str, str], list[str]] = {}
            try:
                signals = json.loads(signals_file.read_text(encoding="utf-8")).get("signals", [])
            except (OSError, ValueError):
                signals = []
            for signal in signals:
                if signal.get("subject_type") in (None, "process") or not signal.get("subject") or not signal.get("entry_number"):
                    continue
                by_subject.setdefault((signal["subject_type"], signal["subject"]), []).append(signal["entry_number"])
            for entries in by_subject.values():
                held = next((e for e in entries if e in answers and "rehearsal_stand_in_for" not in answers[e]), None)
                if held is None:
                    continue
                for entry in entries:
                    if entry not in answers:
                        answers[entry] = {**answers[held], "rehearsal_stand_in_for": entry,
                                          "note": f"rehearsal: the documents of {held}, another entry of the same case"}
        return answers

    # ---- files ------------------------------------------------------------------------

    def _rebuilt(self, name: str) -> bool:
        """True when this derived file belongs to the ledger of the active mode (mock mode: only its own rebuild does)."""
        return self.mode != "mock" or (self.out_dir / name).exists()

    def _json(self, name: str) -> Any | None:
        path = self.dataset_dir / name
        if name in DERIVED and (self.out_dir / name).exists():
            path = self.out_dir / name
        if not path.exists():
            return None
        mtime = path.stat().st_mtime
        cached = self._files.get(path)
        if cached and cached[0] == mtime:
            return cached[1]
        data = json.loads(path.read_text(encoding="utf-8"))
        self._files[path] = (mtime, data)
        return data

    # ---- rebuilding the run file from files (no database, no network) -------------------

    def _state_signature(self) -> tuple:
        """Changes whenever the request ledger, the document cache or the signals change."""
        def stamp(path: Path) -> tuple:
            try:
                st = path.stat()
                return (path.name, st.st_mtime_ns, st.st_size)
            except OSError:
                return (path.name, 0, 0)
        cached = tuple(sorted(stamp(p) for p in self.client.cache_dir.glob("*.json"))) if self.client.cache_dir.exists() else ()
        return (stamp(self.client.ledger_path), cached, stamp(self.dataset_dir / "signals.json"),
                stamp(self.dataset_dir / exporter.INPUTS_FILE))

    def refresh(self, wait: bool = True) -> bool:
        """Read the stored answers again, recompute proof and suspicion, re-rank and write the run file. Files only."""
        if not (self.dataset_dir / exporter.INPUTS_FILE).exists():
            self.refresh_info.update(possible=False)
            return False
        if not self.refresh_lock.acquire(blocking=wait):
            return False
        try:
            started = time.time()
            signature = self._state_signature()
            try:
                exporter.export(self.dataset_dir, ledger_path=self.client.ledger_path, cache_dir=self.client.cache_dir,
                                offline=True, out_dir=self.out_dir, config=self.config)
            except Exception as error:  # the page keeps the last good files and says why
                self.refresh_info.update(possible=True, error=f"{type(error).__name__}: {error}"[:400])
                self._signature = signature  # do not retry the same failing state on every poll
                return False
            self._signature = signature
            self.refresh_info.update(possible=True, last=time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                                     seconds=round(time.time() - started, 2), error=None)
            return True
        finally:
            self.refresh_lock.release()

    def refresh_if_stale(self, wait: bool = False) -> None:
        """Called on every state request: rebuild when an answer arrived (or anything else changed) since the last rebuild."""
        if self.mode == "readonly":
            return                       # a viewer: the files are shown as they are, nothing is written
        if (self.dataset_dir / exporter.INPUTS_FILE).exists() and self._state_signature() != self._signature:
            self.refresh(wait=wait)

    def ledger_entries(self) -> list[dict]:
        return [e for e in self.client.ledger() if e.get("case") == self.dataset]

    def run_file(self) -> dict | None:
        """The run file with the request ledger of the active mode."""
        run = self._json("run.json")
        if run is None:
            return None
        return {**run, "request_ledger": self.ledger_entries(), "request_cap": self.client.cap}

    def documents(self) -> list[dict]:
        """The stored answers, each document with what the reader found in it (from the exporter's ``documents.json``)."""
        reading = self._json("documents.json") or {}
        read_by_entry = {a["transaction_id"]: a for a in reading.get("answers", [])} if self._rebuilt("documents.json") else {}
        out = []
        for path in sorted(self.client.cache_dir.glob("*.json")):
            try:
                stored = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue                 # being written right now, or torn: the next poll reads it
            if not isinstance(stored, dict):
                continue
            payload = stored.get("payload") or {}
            docs = payload.get("documents") if isinstance(payload, dict) else None
            read = read_by_entry.get(stored.get("transaction_id")) or {}
            read_docs = {d["document_id"]: d for d in read.get("documents", [])}
            facts_by_doc: dict[str, list[dict]] = {}
            for fact in read.get("facts", []):
                facts_by_doc.setdefault(fact["document_id"], []).append(
                    {k: fact.get(k) for k in ("type", "code", "label", "statement", "quote", "unit", "locator", "person_name")})
            documents = []
            for d in (docs or []):
                if not isinstance(d, dict):
                    continue
                item = {k: d.get(k) for k in ("document_id", "filename", "content_type", "bytes", "local_path")}
                found = read_docs.get(d.get("document_id"))
                facts = facts_by_doc.get(d.get("document_id"), [])
                item.update(read_status=found["read_status"] if found else "not read yet: run the exporter",
                            title=found["title"] if found else "", fields=found["fields"] if found else None,
                            facts=[f for f in facts if f["type"] in ("control", "link", "register", "weakness", "person_named")],
                            roles=sorted({f"{f['label']}: {f['person_name']}" for f in facts if f["type"] == "person_in_role"}),
                            messages=sum(1 for f in facts if f["type"] == "message"))
                documents.append(item)
            out.append({
                "transaction_id": stored.get("transaction_id"),
                "status": (payload.get("status") if isinstance(payload, dict) else None) or ("mock" if self.mode == "mock" else "stored"),
                "note": payload.get("note") if isinstance(payload, dict) else None,
                "documents": documents, "facts_total": read.get("facts_total"),
                "unavailable": payload.get("unavailable", []) if isinstance(payload, dict) else [],
            })
        return out

    # ---- state for the page -----------------------------------------------------------

    def state(self) -> dict:
        self.refresh_if_stale()
        report = self._json("load_report.json") or {}
        signals_doc = self._json("signals.json") or {"report": {"rules": []}, "signals": []}
        run = self._json("run.json")
        notes = self._json("run_notes.json") or {}
        counted = self.client.counted_ids()
        host = HOST_FILE.read_text(encoding="utf-8").strip() if HOST_FILE.exists() else ""

        checks = (report.get("checks") or {})
        ledger_check = checks.get("ledger") or {}
        totals = ledger_check.get("totals") or {}
        tb = checks.get("trial_balances") or {}
        refs = (checks.get("entry_references") or {}).get("columns") or []
        row_counts = checks.get("row_counts") or {}
        data_checks = []
        if report:
            data_checks = [
                {"name": "Row counts match the files", "ok": all(v.get("ok") for v in row_counts.values()),
                 "detail": f"{len(row_counts)} tables"},
                {"name": "Debits equal credits", "ok": bool(ledger_check.get("sums_to_zero")),
                 "detail": f"debit {totals.get('debit')}, credit {totals.get('credit')}"},
                {"name": "Every entry balances", "ok": (ledger_check.get("unbalanced_entries") or {}).get("count") == 0,
                 "detail": f"{(ledger_check.get('unbalanced_entries') or {}).get('count')} unbalanced entries"},
                {"name": "Trial balances agree with the ledger", "ok": tb.get("difference_count") == 0,
                 "detail": f"{tb.get('files')} files, {tb.get('rows_compared')} rows, {tb.get('difference_count')} differences"},
                {"name": "Entry references in the records resolve", "ok": all(not c.get("not_found") for c in refs),
                 "detail": f"{sum(c.get('refs', 0) for c in refs)} references in {len(refs)} tables"},
                {"name": "Entry numbers without gaps",
                 "ok": all(s.get("missing_numbers") == 0 for s in (ledger_check.get("sequences") or {}).get("entry_number", [])),
                 "detail": "sequence check"},
            ]
        data = {
            "loaded": bool(report),
            "ledger_lines": totals.get("line_count"),
            "entries": (ledger_check.get("distinct_values") or {}).get("entry_number"),
            "first_date": totals.get("first_date"), "last_date": totals.get("last_date"),
            "preparers": (ledger_check.get("distinct_values") or {}).get("preparer_id"),
            "record_files": (report.get("records") or {}).get("files"),
            "documents_with_text": len((report.get("records") or {}).get("documents") or {}),
            "tables": len(report.get("tables") or {}),
            "checks": data_checks,
            "not_testable": report.get("not_testable") or [],
        }

        queue, proof, cases_open, cases_cleared = [], [], 0, 0
        requested_cases: list[dict] = []
        thresholds = self.config["thresholds"]
        reading = (self._json("documents.json") or {}) if self._rebuilt("documents.json") else {}
        case_states = reading.get("cases", {})
        drafts: dict[tuple, dict] = {}
        shown: dict[str, str] = {}
        for d in ((self._json("accusation_drafts.json") or {}).get("drafts", []) if self._rebuilt("accusation_drafts.json") else []):
            digest = draft_digest(d)
            shown[str(d.get("employee_id") or "")] = digest
            for covered in (d.get("case_ids") or [d.get("case_id")]):
                drafts[(covered, d.get("person_id"))] = {**d, "sha256": digest, "case_ids": d.get("case_ids") or [d.get("case_id")]}
        self._shown_drafts = shown
        layer_b = priority.settings(self.config)
        if run:
            thresholds = run["thresholds"]
            cases = {c["case_id"]: c for c in run["cases"]}
            persons = {p["person_id"]: p for p in run["persons"]}
            cases_open = sum(c["queue"] == "fraud_candidate" for c in run["cases"])
            cases_cleared = sum(c["queue"] == "cleared" for c in run["cases"])
            case_of_entry: dict[str, str] = {}
            for s in run["signals"]:
                for src in s["sources"]:
                    if src.get("transaction_id"):
                        case_of_entry.setdefault(src["transaction_id"], s["case_id"])
            links_by_case: dict[str, list[dict]] = {}
            for link in run["person_case_links"]:
                links_by_case.setdefault(link["case_id"], []).append(link)
            for rank, item in enumerate(run["next_requests"], start=1):
                case_id = case_of_entry.get(item["transaction_id"])
                if case_id is None:                  # a follow-up asks an entry outside the case's own signals
                    named = re.match(r"(C-\d+)\b", item.get("reason") or "")
                    case_id = named.group(1) if named and named.group(1) in cases else None
                open_links = [l for l in links_by_case.get(case_id, []) if l["status"] != "cleared"]
                best = max(open_links, key=lambda l: l["suspicion"]["posterior_probability"], default=None)
                queue.append({
                    "rank": rank, "transaction_id": item["transaction_id"], "case_id": case_id,
                    "case_title": cases[case_id]["title"] if case_id in cases else "",
                    "kind": cases[case_id]["kind"] if case_id in cases else "",
                    "probability": item.get("probability", item["expected_gain"]), "cost": item["cost"],
                    "priority": item["expected_gain"], "damage_weight": item.get("damage_weight"),
                    "reason": item["reason"], "expected": item["expected"],
                    "calculation": best["suspicion"] if best else None,
                    "on_the_lines": [persons[l["person_id"]]["name"] for l in open_links if l["person_id"] in persons],
                    "flagged_amount": item.get("flagged_amount", (cases[case_id]["amount"] or {}).get("net") if case_id in cases else None),
                    "already_sent": item["transaction_id"] in counted,
                    "follow_up": bool(item.get("follow_up")),
                    "proof_level": max((l["proof_level"] for l in open_links), default=0),
                    "case_status": (case_states.get(case_id) or {}).get("status", "open"),
                    "documents_held": (case_states.get(case_id) or {}).get("documents_held", 0),
                    # Layer B: the parts of the score, shown separately
                    "expected_persons": item.get("expected_persons", item.get("probability", item["expected_gain"])),
                    "optimism_bonus": item.get("optimism_bonus", 0.0),
                    "below_stop_line": bool(item.get("below_stop_line")),
                    "family": item.get("family"), "family_evidence": item.get("family_evidence"),
                    "answers_held": item.get("answers_held", 0),
                })
            for case_id, cs in case_states.items():
                if cs.get("requested_entries") and case_id in cases:
                    requested_cases.append({"case_id": case_id, "title": cases[case_id]["title"], **{
                        k: cs.get(k) for k in ("status", "proof_level", "probability", "documents_held", "requested_entries")}})
            requested_cases.sort(key=lambda c: (c["status"] != "proven", -(c["proof_level"] or 0), c["case_id"]))
            evidence = {e["evidence_id"]: e for e in run["evidence"]}
            for link in sorted(run["person_case_links"], key=lambda l: (-l["proof_level"], -l["suspicion"]["posterior_probability"], l["case_id"])):
                person = persons.get(link["person_id"], {})
                steps = []
                for step in link.get("proof_steps", []):
                    shown = [evidence[e] for e in step["evidence_ids"] if e in evidence][:4]
                    steps.append({"level": step["level"], "statement": step["statement"],
                                  "evidence_total": len(step["evidence_ids"]), "signals": len(step["signal_ids"]),
                                  "evidence": [{"statement": e["statement"], "quote": e["source"]["quote"], "kind": e["kind"],
                                                "where": f"{e['source']['id']}, {e['source']['locator']['unit']} {e['source']['locator']['value']}",
                                                "method": (e.get("verification") or {}).get("method"),
                                                "source": {"type": e["source"].get("source_type"), "id": e["source"]["id"],
                                                           "unit": e["source"]["locator"]["unit"], "value": e["source"]["locator"]["value"],
                                                           "tx": e["source"].get("transaction_id") or ""}}
                                               for e in shown]})
                case = cases[link["case_id"]]
                proof.append({
                    "person": person.get("name"), "employee_number": person.get("employee_number"), "role": person.get("role"),
                    "person_id": link["person_id"], "case_kind": case.get("kind"), "case_summary": case.get("summary"),
                    "image_quotes": sum(1 for step in link.get("proof_steps", []) for e in step["evidence_ids"] if e in evidence
                                        and (evidence[e].get("verification") or {}).get("method") not in (None, "copied_from_text")),
                    "case_amount": (case.get("amount") or {}).get("net"), "case_currency": (case.get("amount") or {}).get("currency"),
                    "case_id": link["case_id"], "case_title": case["title"],
                    "probability": link["suspicion"]["posterior_probability"], "proof_level": link["proof_level"],
                    "status": link["status"], "cleared_reason": link["cleared_reason"],
                    "calculation": link["suspicion"], "proof_steps": steps, "proof_note": link.get("proof_note"),
                    "draft": drafts.get((link["case_id"], link["person_id"])),
                })

        documents = self.documents()
        signals = signals_doc["signals"]
        return {
            "mode": self.mode, "rehearsal": self.rehearsal, "dataset": self.dataset,
            "generated_at": run["dataset"]["generated_at"] if run else None,
            "preliminary": not self.config.get("calibrated", False), "config_note": self.config.get("_note", ""),
            "prior_odds": self.config["prior_odds"],
            "damage_exponent": self.config.get("damage_weight", {}).get("exponent", 0),
            "schedule": self.config.get("schedule"),
            "accuse_from_page": self.accuse_from_page,
            "four_eyes": self.four_eyes_state(),
            "accusations_open": [{"employee_id": a["employee_id"], "name": a["name"], "ts": a["ts"]}
                                 for a in self.accusations() if a["answer"] is None],
            "switches": dict(self.switches),
            "interfaces": {
                "cortea": {"on": self.switches["cortea"], "mode": self.mode,
                           "host_configured": bool(host) and not host.endswith(PLACEHOLDER_SUFFIX),
                           "token_present": bool(env("CORTEA_TOKEN")),
                           "pin_required": self.mode == "live"},
                "llm": {"on": self.switches["llm"], "status": "off, not run", "calls": 0},
                "clickhouse": {"database": report.get("database"), "loaded": bool(report),
                               "note": "Used by the loader and the rules. This page reads files only."},
            },
            "data": data,
            "rules": [r for r in signals_doc["report"]["rules"] if not r["rule"].startswith("00")],
            "dropped_unresolved": signals_doc["report"].get("dropped_unresolved", 0),
            "llm_pre_assessment": {"status": "off, not run", "cases_assessed": 0},
            # the page lists the top of the queue; an auditor who wants a particular entry further down (the invoice behind
            # a credit note, say) must be able to find it there, so the list is long enough for that
            "queue": queue[:QUEUE_ON_PAGE], "queue_total": len(queue), "requested_cases": requested_cases,
            # Layer B: what the answers so far say about each kind of case, where the tool would stop, and the curve
            "stop": notes.get("stop"),
            "families": notes.get("families", []),
            "curve": notes.get("curve"),
            "layer_b": {k: layer_b[k] for k in ("family_pseudo_count", "optimism_bonus_sd_multiple", "repeat_request_discount",
                                                "max_follow_ups_per_case", "stop_below_expected_persons_per_unit")},
            "refresh": dict(self.refresh_info),
            "budget": {"max_units": int(layer_b["budget_max_units"]), "per_kind_default": layer_b.get("budget_max_per_kind"),
                       "running": self.budget_lock.locked(),
                       "possible": self.mode != "readonly" and self.refresh_info["possible"],
                       "last_report": self.budget_report},
            "requests": {"cap": self.client.cap, "counted": len(counted), "remaining": self.client.remaining(),
                         "entries": self.ledger_entries()[-60:]},
            "accused": [{"employee_id": a["employee_id"], "name": a["name"], "ts": a["ts"]} for a in self.accusations() if a["accepted"]],
            "documents": documents,
            "llm_assessment": {"status": "not run", "documents_read": 0,
                               "read_by_code": sum(1 for d in documents for f in d["documents"] if f.get("read_status") == "read"),
                               "unreadable_by_code": sum(1 for d in documents for f in d["documents"]
                                                         if str(f.get("read_status", "")).startswith("unreadable"))},
            "proof": self._proof_rows(proof, thresholds), "proof_total": len(proof), "thresholds": thresholds,
            "metrics": {
                "units_used": len(counted), "cap": self.client.cap,
                "cases_total": notes.get("cases_total", cases_open + cases_cleared),
                "open_cases": cases_open, "cleared_cases": cases_cleared,
                "signals_total": len(signals), "signals_open": sum(1 for s in signals if not s["exonerated"]),
                "persons_named": len({p["person"] for p in proof}),
                # persons, not links, and nobody who was already accused through this ledger on another case
                "persons_ready_to_accuse": len({str(p["employee_number"]) for p in proof if p["status"] == "ready_to_accuse"}
                                               - {a["employee_id"] for a in self.accusations() if a["accepted"]}),
                "proven_cases": sum(1 for c in requested_cases if c["status"] == "proven"),
                "documents_received": sum(len(d["documents"]) for d in documents),
                "requests_per_open_case": round(len(counted) / cases_open, 3) if cases_open else None,
                "llm_calls": 0,
            },
        }

    @staticmethod
    def _proof_rows(proof: list[dict], thresholds: dict) -> list[dict]:
        """The rows the page gets: everybody who is ready, accused or at the proof threshold, then the rest up to the limit."""
        level = int(thresholds.get("accuse_min_proof_level", 3))
        must = [p for p in proof if p["status"] in ("ready_to_accuse", "accused") or p["proof_level"] >= level]
        rest = [p for p in proof if p not in must]
        return must + rest[:max(0, PROOF_ROWS - len(must))]

    # ---- actions ----------------------------------------------------------------------

    def set_switch(self, interface: str, on: bool) -> dict:
        if interface not in self.switches:
            raise Refused(400, f"Unknown interface {interface!r}.")
        if self.mode == "readonly" and on:
            raise Refused(403, "This cockpit is read-only: the interfaces stay off.")
        self.switches[interface] = bool(on)
        return dict(self.switches)

    def _check_pin(self, pin: str | None) -> None:
        """Live mode only. A wrong PIN counts; after a few in a row sending locks until the server is restarted,
        so that nothing on this machine can try all six digits."""
        if self.mode != "live":
            return
        with self.pin_lock:
            if self._pin_failures >= PIN_ATTEMPTS:
                raise Refused(403, "Too many wrong PINs: sending is locked. Restart the server (it prints a new PIN).")
            if pin and self.pin and hmac.compare_digest(str(pin), self.pin):
                self._pin_failures = 0
                return
            if pin:                                  # an empty field is no attempt
                self._pin_failures += 1
                print(f"wrong PIN ({self._pin_failures} of {PIN_ATTEMPTS} before sending locks)", file=sys.stderr, flush=True)
            raise Refused(403, "Live mode needs the PIN printed in the server's terminal.")

    def send_request(self, transaction_id: str, pin: str | None = None) -> dict:
        """One transaction ID, after every gate has passed. The caller is the click in the cockpit."""
        if self.mode == "readonly":
            raise Refused(403, "This cockpit is read-only: it shows the real state and cannot send.")
        if not self.switches["cortea"]:
            raise Refused(409, "The Cortea interface is switched off.")
        self._check_pin(pin)
        if self.budget_lock.locked():
            raise Refused(409, "A budget is being spent. Wait until it has finished, or switch the interface off to end it.")
        if transaction_id in self.client.counted_ids():
            raise Refused(409, "This entry was already requested; the stored answer is used.")
        self.refresh_if_stale(wait=True)  # the queue the click refers to must be the current one
        if not self.switches["cortea"]:   # the rebuild takes time: the auditor's brake counts until the last moment
            raise Refused(409, "The Cortea interface was switched off. Nothing was sent.")
        run = self._json("run.json") or {}
        item = next((r for r in run.get("next_requests", []) if r["transaction_id"] == transaction_id), None)
        if item is None:
            raise Refused(404, "Only an entry from the ranked queue can be requested.")
        return self._send_one(item)

    def _send_one(self, item: dict) -> dict:
        """Send one queue entry through the client, then rebuild the run file so the page and the ranking follow."""
        transaction_id = item["transaction_id"]
        with self.lock:
            if not self.switches["cortea"]:
                raise Refused(409, "The Cortea interface was switched off. Nothing was sent.")
            if transaction_id in self.client.counted_ids():
                raise Refused(409, "This entry was already requested; the stored answer is used.")
            try:
                answer = self.client.request([transaction_id], reason=item["reason"], expected=item["expected"],
                                             approved_by_marcel=True)
            except CapExceeded as error:
                raise Refused(409, f"The cap is reached: {error}") from error
            except Exception as error:
                raise Refused(502, f"{type(error).__name__}: {error}") from error
        payload = answer.get(transaction_id)
        documents = payload.get("documents") if isinstance(payload, dict) else None
        step = {"transaction_id": transaction_id, "mode": self.mode,
                "status": (payload or {}).get("status", "mock") if isinstance(payload, dict) else "empty",
                "documents": len(documents or []), "remaining": self.client.remaining(),
                "family": item.get("family"), "refreshed": self.refresh()}
        if step["refreshed"]:  # what the answer did to its case, as the proof engine sees it
            cases = (self._json("documents.json") or {}).get("cases", {})
            mine = next((dict(c, case_id=k) for k, c in cases.items() if transaction_id in c.get("requested_entries", [])), None)
            if mine:
                step.update(case_id=mine["case_id"], case_title=mine.get("title"), case_status=mine.get("status"),
                            outcome=mine.get("outcome"), proof_level=mine.get("proof_level"))
        return step

    def _units(self, units: Any) -> int:
        """The number the auditor typed: a whole number of units between 1 and the configured maximum."""
        maximum = int(priority.settings(self.config)["budget_max_units"])
        text = str(units).strip() if isinstance(units, (int, str)) and not isinstance(units, bool) else ""
        if not (text.isascii() and text.isdigit()) or not 1 <= int(text) <= maximum:
            raise Refused(400, f"Budget mode needs the number of units, typed by the auditor: a whole number from 1 to {maximum}.")
        return int(text)

    def send_budget(self, units: Any, pin: str | None = None, per_kind: Any = None) -> dict:
        """Spend at most ``units`` on the top of the queue, re-ranking after every answer.

        The same fence as a single send, plus the typed number: that number is Marcel's approval for at most that
        many units. The loop ends when the budget is used, the next request falls below the stop line, the cap is
        reached, the queue is empty or something fails. It requests documents only; it never accuses anyone.

        ``per_kind`` limits how many of these units go to one kind of case: several cases of one kind are often the
        work of one person (two employee records created by the same hand, two suppliers switched to one account),
        so after a few answers the auditor should look before the tool asks for the rest. A follow-up on a case
        that is half proven is not counted against the limit.
        """
        if self.mode == "readonly":
            raise Refused(403, "This cockpit is read-only: it shows the real state and cannot send.")
        if not self.switches["cortea"]:
            raise Refused(409, "The Cortea interface is switched off.")
        self._check_pin(pin)
        number = self._units(units)
        limit = None
        if per_kind not in (None, ""):
            if not (str(per_kind).strip().isascii() and str(per_kind).strip().isdigit()) or int(str(per_kind).strip()) < 1:
                raise Refused(400, "The limit per kind of case must be a whole number of at least 1, or empty for no limit.")
            limit = int(str(per_kind).strip())
        if not (self.dataset_dir / exporter.INPUTS_FILE).exists():
            raise Refused(409, "Budget mode re-ranks after every answer and needs the cached exporter inputs: "
                               "run 'python -m engine.export' once with the database.")
        if not self.budget_lock.acquire(blocking=False):
            raise Refused(409, "A budget is already being spent.")
        try:
            steps: list[dict] = []
            spent_on: dict[str, int] = {}                # units of this budget per kind of case
            stopped = "budget used"
            if not self.refresh():
                raise Refused(500, f"The run file could not be rebuilt: {self.refresh_info.get('error')}")
            while len(steps) < number:
                if not self.switches["cortea"]:  # the auditor's brake: switching the interface off ends the budget
                    stopped = "interface switched off"
                    break
                if self.client.remaining() <= 0:
                    stopped = "cap reached"
                    break
                counted = set(self.client.counted_ids())
                queue = (self._json("run.json") or {}).get("next_requests", [])
                open_items = [r for r in queue if r["transaction_id"] not in counted]
                item = next((r for r in open_items if limit is None or r.get("follow_up")
                             or spent_on.get(str(r.get("family")), 0) < limit), None)
                if item is None:
                    stopped = "queue empty" if not open_items else f"every kind of case left in the queue reached the limit of {limit} per budget"
                    break
                if item.get("below_stop_line"):
                    held_back = any(not r.get("below_stop_line") for r in open_items)
                    stopped = (f"every kind of case above the stop line reached the limit of {limit} per budget" if held_back
                               else "stop line reached")
                    break
                try:
                    step = self._send_one(item)
                except Refused as refusal:
                    stopped = f"error: {refusal}"
                    break
                if not item.get("follow_up"):
                    spent_on[str(item.get("family"))] = spent_on.get(str(item.get("family")), 0) + 1
                steps.append({**step, "score": item.get("expected_gain"), "expected_persons": item.get("expected_persons"),
                              "family": item.get("family"), "follow_up": bool(item.get("follow_up"))})
                if not step["refreshed"]:
                    stopped = f"error: the run file could not be rebuilt ({self.refresh_info.get('error')})"
                    break
            report = {"mode": self.mode, "units_released": number, "units_used": len(steps), "stopped_because": stopped,
                      "per_kind": limit,
                      "steps": steps, "remaining": self.client.remaining(),
                      "finished_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                      "stop": (self._json("run_notes.json") or {}).get("stop")}
            self.budget_report = report
            return report
        finally:
            self.budget_lock.release()

    def accusations(self) -> list[dict]:
        """Every accusation sent through this ledger with whether it stands: the API took it (an HTTP status below
        400), or no answer was recorded (it may have arrived before the connection dropped, so it counts as standing)."""
        out: list[dict] = []
        for entry in self.ledger_entries():
            if entry.get("event") == "accusation_sent":
                out.append({"employee_id": str(entry.get("employee_id")), "name": entry.get("name"), "ts": entry.get("ts"),
                            "accepted": True, "answer": None})
            elif entry.get("event") == "accusation_answer":
                waiting = next((a for a in reversed(out) if a["answer"] is None and a["employee_id"] == str(entry.get("employee_id"))), None)
                if waiting is not None:
                    answer = entry.get("answer") or {}
                    status = answer.get("http_status")
                    waiting["answer"] = answer
                    waiting["accepted"] = not (isinstance(status, int) and status >= 400) and not (
                        self.dataset != "practice" and answer.get("recorded") is False)
        return out

    def settle_accusation(self, employee_number: Any, pin: str | None = None) -> dict:
        """An accusation left this machine and no answer was recorded. Ask the API for the list of standing accusations
        (not metered) and write down what it says: it stands, or it never arrived and may be sent again."""
        if self.mode != "live":
            raise Refused(409, "Only the counted API has a list of standing accusations; this server does not talk to it.")
        if not self.switches["cortea"]:
            raise Refused(409, "The Cortea interface is switched off.")
        self._check_pin(pin)
        number = str(employee_number or "").strip()
        waiting = next((a for a in self.accusations() if a["employee_id"] == number and a["answer"] is None), None)
        if waiting is None:
            raise Refused(409, f"No accusation of employee {number} is waiting for an answer.")
        try:
            listed = self.client.transport.list_accusations()
        except Exception as error:
            raise Refused(502, f"{type(error).__name__}: {error}") from error
        standing = [a for a in (listed.get("accusations") or []) if isinstance(a, dict)
                    and (str(a.get("employee_id")) == number or (a.get("name") and a.get("name") == waiting["name"]))]
        if standing:
            answer = {"http_status": 200, "recorded": True, "accusation_id": standing[0].get("accusation_id"),
                      "settled_from_list": True, "message": "found in the API's list of standing accusations"}
        else:
            answer = {"http_status": 599, "recorded": False, "settled_from_list": True,
                      "message": "not in the API's list of standing accusations: it never arrived"}
        self.client.settle_accusation(number, answer)
        self.refresh(wait=True)
        return {"employee_id": number, "name": waiting["name"], "stands": bool(standing), "answer": answer}

    # ---- four eyes: a code by SMS for exactly one draft (off unless the config says so) ----------

    def four_eyes_state(self) -> dict:
        """For the page: whether the code gate is on and which draft has a code open or confirmed. Digests and a time
        only: no phone number, no code, no request ID."""
        if not self.four_eyes or self.verifier is None:
            return {"on": False}
        confirmed = self.verifier.state()
        return {"on": True, "simulated": bool(getattr(self.verifier, "simulated", False)),
                "asked_for": sorted(self._code_requests),
                "confirmed_for": confirmed.get("subject") if confirmed.get("verified") else None,
                "confirmed_until": confirmed.get("verified_until") if confirmed.get("verified") else None}

    def _released(self, digest: str) -> bool:
        """True while a confirmed code for exactly this draft is valid. A replayed recording releases only in a mock."""
        return bool(self.verifier.allows(digest, accept_replay=self.mode == "mock"))

    def start_accusation_code(self, employee_number: Any, case_id: Any = None, pin: str | None = None,
                              draft_sha256: Any = None) -> dict:
        """Ask for the four-eyes code of one draft. On the counted API this sends an SMS to the approver's phone, which
        is a send (a cost, a private number): the caller is the auditor's click, behind the same fence as the
        accusation. The number is read from the environment by the verifier; nothing of it comes from the page."""
        if self.mode == "readonly":
            raise Refused(403, "This cockpit is read-only: it shows the real state and cannot send.")
        if not self.switches["cortea"]:
            raise Refused(409, "The Cortea interface is switched off.")
        self._check_pin(pin)
        if not self.accuse_from_page:
            raise Refused(403, "Sending an accusation from the page is switched off for the counted API "
                               "(cockpit.accuse_from_page_live in config/engine.json). No code was sent.")
        if not self.four_eyes or self.verifier is None:
            raise Refused(409, "The four-eyes code is switched off (cockpit.accuse_four_eyes_sms in config/engine.json). No code was sent.")
        number = str(employee_number or "").strip()
        shown = self._shown_drafts.get(number)       # what the page was last given for this person, before any rebuild below
        self.refresh_if_stale(wait=True)             # a code is bound to its draft: it must be asked for the current one
        if self.refresh_info.get("error"):
            raise Refused(409, "The run file could not be rebuilt after the last answer, so the draft on screen may be out of date. "
                               f"No code was sent. ({self.refresh_info['error']})")
        if not self.switches["cortea"]:
            raise Refused(409, "The Cortea interface was switched off. No code was sent.")
        stored = (self._json("accusation_drafts.json") or {}) if self._rebuilt("accusation_drafts.json") else {}
        drafts = [d for d in stored.get("drafts", []) if number and str(d.get("employee_id") or "") == number and not d.get("probe")]
        if case_id:
            drafts = [d for d in drafts if case_id in (d.get("case_ids") or [d.get("case_id")])]
        if len(drafts) != 1:
            raise Refused(409, f"Expected exactly one draft that is ready for employee number {number}"
                               f"{' and case ' + str(case_id) if case_id else ''}, found {len(drafts)}. No code was sent.")
        digest = draft_digest(drafts[0])
        seen = str(draft_sha256).strip() if draft_sha256 else shown
        if seen and seen != digest:
            raise Refused(409, "The draft changed since it was shown (a new answer arrived or the run was rebuilt). "
                               "No code was sent: open the briefing again and read the draft as it is now.")
        with self.verify_lock:
            if self._released(digest):
                return {"status": "confirmed", "simulated": bool(getattr(self.verifier, "simulated", False)),
                        "message": "A code for this draft is already confirmed; no new one was sent."}
            wait = CODE_PAUSE_SECONDS - (time.monotonic() - self._last_code)
            if self._last_code and wait > 0:
                raise Refused(429, f"Wait {wait:.0f} more second(s) before asking for another code. No code was sent.")
            try:
                started = self.verifier.start(subject=digest, approved_by_marcel=True)   # the auditor's click, behind the fence above
            except Exception as error:               # the type only: a message could carry what must not be shown
                raise Refused(502, f"The code could not be sent ({type(error).__name__}). Nothing was sent.") from error
            status = started.get("status") if isinstance(started, dict) else None
            request_id = started.get("request_id") if isinstance(started, dict) else None
            if status != "sent" or not request_id:
                if status == "in_progress":          # the service still holds an open code for this number
                    raise Refused(409, "A code sent earlier is still open for the approver's phone. Use it for the draft it was "
                                       "sent for, or wait until it has expired and ask again. No new code was sent.")
                reason = str((started or {}).get("reason") or "no answer") if isinstance(started, dict) else "no answer"
                raise Refused(503, f"No code was sent: {reason[:200]}. The terminal command still sends an accusation; "
                                   "the four-eyes code can be switched off in the config.")
            self._last_code = time.monotonic()
            self._code_requests = {digest: str(request_id)}   # one phone, one open code: an older one is void
            answer = {"status": "sent", "code_valid_s": started.get("code_valid_s"),
                      "simulated": bool(getattr(self.verifier, "simulated", False))}
            if answer["simulated"] and started.get("code"):
                answer["code"] = started["code"]     # a rehearsal sends no SMS: the page shows the made-up code instead
            return answer

    def _check_code(self, digest: str, code: Any) -> None:
        """Refuse unless the approver's code for exactly this draft is confirmed. Called before anything is handed to
        the client, so a wrong or missing code sends nothing, starts no pause and marks nobody. The code is passed
        to the verifier and kept nowhere."""
        if self.verifier is None:
            raise Refused(503, "The four-eyes code is switched on but has no verifier. Nothing was sent.")
        with self.verify_lock:
            if self._released(digest):
                return
            request_id = self._code_requests.get(digest)
            if request_id is None:
                raise Refused(409, "Four eyes: no code was asked for this draft, and a code releases only the draft it was "
                                   "sent for. Ask for a code in the briefing. Nothing was sent.")
            text = str(code or "").strip()
            if not text:
                raise Refused(400, "Four eyes: type the code the approver received. Nothing was sent.")
            try:
                checked = self.verifier.check(request_id, text, approved_by_marcel=True)
            except Exception as error:
                raise Refused(502, f"The code could not be checked ({type(error).__name__}). Nothing was sent.") from error
            status = checked.get("status") if isinstance(checked, dict) else None
            if status == "verified" and self._released(digest):
                return
            if status == "verified":                 # confirmed, but not for this draft or only as a replayed recording
                raise Refused(403, "Four eyes: the confirmed code does not release this draft. Nothing was sent.")
            reason = str(checked.get("reason") or "") if isinstance(checked, dict) else ""
            raise Refused(403 if status == "rejected" else 503, f"Four eyes: {reason[:200] or 'the code was not confirmed'}. Nothing was sent.")

    def send_accusation(self, employee_number: Any, typed: Any, case_id: Any = None, pin: str | None = None,
                        draft_sha256: Any = None, code: Any = None) -> dict:
        """One accusation, after every gate has passed. The caller is the auditor's click in the briefing, with the
        person's employee number typed by hand. Only the exporter's own draft for a link that is ready can be sent."""
        if self.mode == "readonly":
            raise Refused(403, "This cockpit is read-only: it shows the real state and cannot send.")
        if not self.switches["cortea"]:
            raise Refused(409, "The Cortea interface is switched off.")
        self._check_pin(pin)
        if not self.accuse_from_page:
            raise Refused(403, "Sending an accusation from the page is switched off for the counted API until the auditor "
                               "confirms it (cockpit.accuse_from_page_live in config/engine.json). Use the terminal command. Nothing was sent.")
        number = str(employee_number or "").strip()
        if not number or str(typed or "").strip() != number:
            raise Refused(400, "To confirm, type the person's employee number exactly as the briefing shows it. Nothing was sent.")
        shown = self._shown_drafts.get(number)       # what the page was last given for this person, before any rebuild below
        self.refresh_if_stale(wait=True)
        if self.refresh_info.get("error"):           # the files on disk are older than the last answer: what the page shows may be refuted
            raise Refused(409, "The run file could not be rebuilt after the last answer, so the draft on screen may be out of date. "
                               f"Nothing was sent. ({self.refresh_info['error']})")
        if not self.switches["cortea"]:
            raise Refused(409, "The Cortea interface was switched off. Nothing was sent.")
        stored = (self._json("accusation_drafts.json") or {}) if self._rebuilt("accusation_drafts.json") else {}
        drafts = [d for d in stored.get("drafts", []) if str(d.get("employee_id") or "") == number and not d.get("probe")]
        if case_id:                                  # one draft may cover several cases of the person
            drafts = [d for d in drafts if case_id in (d.get("case_ids") or [d.get("case_id")])]
        if len(drafts) != 1:
            raise Refused(409, f"Expected exactly one draft that is ready for employee number {number}"
                               f"{' and case ' + str(case_id) if case_id else ''}, found {len(drafts)}. Nothing was sent.")
        draft = drafts[0]
        seen = str(draft_sha256).strip() if draft_sha256 else shown
        if seen and seen != draft_digest(draft):
            raise Refused(409, "The draft changed since it was shown (a new answer arrived or the run was rebuilt). "
                               "Nothing was sent: open the briefing again and read the draft as it is now.")
        earlier = [a for a in self.accusations() if a["employee_id"] == number]
        if any(a["accepted"] and a["answer"] is None for a in earlier):
            raise Refused(409, f"An accusation of employee {number} left this machine and no answer was recorded: it may stand. "
                               "Nothing was sent. Check the API's list of accusations before sending it again.")
        if any(a["accepted"] for a in earlier):
            raise Refused(409, f"Employee {number} was already accused through this ledger. Nothing was sent.")
        if self.four_eyes:                           # the approver's code, for the draft that is about to be sent
            self._check_code(draft_digest(draft), code)
        with self.lock:
            if not self.switches["cortea"]:
                raise Refused(409, "The Cortea interface was switched off. Nothing was sent.")
            pause = ACCUSE_PAUSE_SECONDS - (time.monotonic() - self._last_accusation)
            if self._last_accusation and pause > 0:
                raise Refused(429, f"Wait {pause:.0f} more second(s): the API refuses accusations in quick succession. Nothing was sent.")
            self._last_accusation = time.monotonic()         # also when the call fails: the API saw an attempt
            try:
                answer = self.client.accuse(name=draft["name"], employee_id=number, transaction_ids=draft["transaction_ids"],
                                            document_ids=draft["document_ids"], reasoning=draft["reasoning"], approved_by_marcel=True,
                                            replace=bool(earlier))   # only after a refusal: an accusation the API took is never sent twice
            except UnsupportedAccusation as error:
                raise Refused(409, f"Not sent: {error}") from error
            except RuntimeError as error:            # already accused, or the approval gate of the client
                raise Refused(409, f"Not sent: {error}") from error
            except Exception as error:               # the network or the API: the ledger says whether it left
                raise Refused(502, f"{type(error).__name__}: {error}") from error
        status = answer.get("http_status") if isinstance(answer, dict) else None
        if isinstance(status, int) and status >= 400:        # the API did not take it: it does not stand, and it may be sent again
            detail = answer.get("message") or answer.get("detail") or answer.get("error") or answer
            raise Refused(502, f"The API refused the accusation (HTTP {status}): {str(detail)[:300]}. It does not stand; you can send it again.")
        if self.dataset != "practice" and isinstance(answer, dict) and answer.get("recorded") is False:
            raise Refused(502, f"The API answered that the accusation was not recorded: {str(answer.get('message'))[:300]}. It does not stand.")
        if self.four_eyes and self.verifier is not None:     # the accusation is out: the next one needs a new code
            with self.verify_lock:
                self.verifier.close()
                self._code_requests = {}
        refreshed = self.refresh(wait=True)
        return {"mode": self.mode, "name": draft["name"], "employee_id": number, "case_id": draft.get("case_id"),
                "entries": len(draft["transaction_ids"]), "documents": len(draft["document_ids"]), "answer": answer, "refreshed": refreshed}

    def usage(self, pin: str | None = None) -> dict:
        if self.mode == "readonly":
            raise Refused(403, "This cockpit is read-only: it does not call the counted API.")
        if self.mode != "live":
            raise Refused(409, "Usage is read from the counted API; this server runs in mock mode.")
        if not self.switches["cortea"]:
            raise Refused(409, "The Cortea interface is switched off.")
        self._check_pin(pin)
        try:
            return self.client.transport.usage()
        except Exception as error:
            raise Refused(502, f"{type(error).__name__}: {error}") from error


NO_FRAMING = {"X-Frame-Options": "DENY", "Content-Security-Policy": "frame-ancestors 'none'"}


def make_handler(app: Cockpit):
    class Handler(BaseHTTPRequestHandler):
        server_version = "PaperTrailCockpit/0"

        def log_message(self, fmt: str, *args: Any) -> None:  # keep the terminal for the PIN and real events
            return

        def _send(self, status: int, body: Any, content_type: str = "application/json", headers: dict[str, str] | None = None) -> None:
            raw = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            textual = content_type.startswith("text/") or content_type in ("application/json", "image/svg+xml")
            self.send_header("Content-Type", content_type + ("; charset=utf-8" if textual else ""))
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            for name, value in (headers or {}).items():
                self.send_header(name, value)
            self.end_headers()
            self.wfile.write(raw)

        def _source(self, path: str) -> None:
            """The original behind a citation, the cited passage marked (read-only; see ``server.sources``)."""
            params = sources.parse(self.path.split("?", 1)[1] if "?" in self.path else "")
            where = {"dataset_dir": app.dataset_dir, "cache_dir": app.client.cache_dir}
            try:
                if path == "/source":
                    return self._send(200, sources.page(params, run=app.run_file(), **where).encode("utf-8"), "text/html")
                if path == "/source/raw":
                    return self._send(200, sources.raw_document(params, **where).encode("utf-8"), "text/html",
                                      {"Content-Security-Policy": sources.RAW_CSP})
                raw, media = sources.media_file(params, **where)
                return self._send(200, raw, media)
            except sources.NotFound as error:
                return self._send(404, {"error": str(error)})
            except (OSError, ValueError) as error:   # an unreadable file is reported, never guessed at
                return self._send(404, {"error": f"The source could not be shown: {type(error).__name__}"})

        def _local(self) -> bool:
            """Refuse requests addressed to any name but this machine (DNS rebinding)."""
            host = (self.headers.get("Host") or "").rsplit(":", 1)[0]
            return host in ("127.0.0.1", "localhost")

        def do_GET(self) -> None:
            if not self._local():
                return self._send(403, {"error": "Local use only."})
            path = self.path.split("?", 1)[0]
            if path == "/":
                page = PAGE.read_text(encoding="utf-8").replace("__SESSION_TOKEN__", app.session_token)
                return self._send(200, page.encode("utf-8"), "text/html", NO_FRAMING)
            if path == "/api/state":
                return self._send(200, app.state())
            if path == "/api/assistant":
                if app.mode == "readonly":           # a viewer keeps no thread and writes none
                    return self._send(200, {"thread": [], "listening": False, "open": 0, "disabled": True})
                return self._send(200, assistant.thread(app.assistant_home))
            if path == "/assistant.js":
                return self._send(200, ASSISTANT_SCRIPT.read_bytes(), "text/javascript")
            if path in ("/run.json", "/ui/run.json"):  # the UI asks for the run file next to its own page
                run = app.run_file()
                return self._send(200, run) if run else self._send(404, {"error": "No run file yet."})
            if path in ("/source", "/source/raw", "/source/file"):
                return self._source(path)
            if path == "/ui":
                self.send_response(302)
                self.send_header("Location", "/ui/")
                self.send_header("Content-Length", "0")
                return self.end_headers()
            if path.startswith("/ui/"):
                root = UI_DIST.resolve()
                target = (root / (path[len("/ui/"):] or "index.html")).resolve()
                if root != target and root not in target.parents:
                    return self._send(404, {"error": "Not found."})
                if not target.is_file():
                    return self._send(404, {"error": "The UI is not built. Run: cd ui && npm ci && npm run build"})
                raw = target.read_bytes()
                if target.name == "index.html":      # the case files carry the same question box as the cockpit
                    box = (f'<script>window.PT_SESSION = "{app.session_token}";</script>'
                           '<script src="/assistant.js" defer></script>').encode("utf-8")
                    raw = raw.replace(b"</body>", box + b"</body>", 1) if b"</body>" in raw else raw + box
                return self._send(200, raw, UI_TYPES.get(target.suffix, "application/octet-stream"),
                                  NO_FRAMING if target.name == "index.html" else None)
            return self._send(404, {"error": "Not found."})

        def do_POST(self) -> None:
            if not self._local():
                return self._send(403, {"error": "Local use only."})
            token = self.headers.get("X-Session-Token") or ""
            if not hmac.compare_digest(token, app.session_token):
                return self._send(403, {"error": "Missing or wrong session token; use the cockpit page."})
            try:
                length = int(self.headers.get("Content-Length") or 0)
                if not 0 <= length <= MAX_BODY:
                    raise ValueError("the body is too large")
                body = json.loads(self.rfile.read(length) or b"{}") if length else {}
                if not isinstance(body, dict):
                    raise ValueError("body must be a JSON object")
            except ValueError as error:
                return self._send(400, {"error": f"Bad request body: {error}"})
            path = self.path.split("?", 1)[0]
            try:
                if path == "/api/switch":
                    return self._send(200, {"switches": app.set_switch(str(body.get("interface")), bool(body.get("on")))})
                if path == SEND_PATH:
                    return self._send(200, app.send_request(str(body.get("transaction_id") or ""), body.get("pin")))
                if path == BUDGET_PATH:
                    return self._send(200, app.send_budget(body.get("units"), body.get("pin"), body.get("per_kind")))
                if path == ACCUSE_PATH:
                    return self._send(200, app.send_accusation(body.get("employee_number"), body.get("typed"), body.get("case_id"),
                                                               body.get("pin"), body.get("draft_sha256"), body.get("code")))
                if path == ACCUSE_CODE_PATH:
                    return self._send(200, app.start_accusation_code(body.get("employee_number"), body.get("case_id"),
                                                                     body.get("pin"), body.get("draft_sha256")))
                if path == "/api/usage":
                    return self._send(200, app.usage(body.get("pin")))
                if path == "/api/accusations/settle":
                    return self._send(200, app.settle_accusation(body.get("employee_number"), body.get("pin")))
                if path == "/api/ask":
                    if app.mode == "readonly":
                        return self._send(403, {"error": "This cockpit is read-only: it stores no question. Ask in the terminal."})
                    try:
                        stored = assistant.ask(app.assistant_home, body.get("text"), body.get("context"),
                                               mode="rehearsal" if app.rehearsal else app.mode, dataset=app.dataset)
                    except ValueError as error:
                        return self._send(400, {"error": str(error)})
                    return self._send(200, {"id": stored["id"], **assistant.thread(app.assistant_home)})
            except Refused as refusal:
                return self._send(refusal.status, {"error": str(refusal)})
            return self._send(404, {"error": "Not found."})

    return Handler


def make_server(app: Cockpit, port: int = 8765) -> ThreadingHTTPServer:
    return ThreadingHTTPServer(("127.0.0.1", port), make_handler(app))
