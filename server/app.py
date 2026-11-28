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

There is no accusation endpoint in this version.

``--readonly`` shows the real request ledger and the real document cache with a
transport that refuses every call: the page then tells the true state (what was
requested, what the documents say, who is proven) and cannot send anything.
"""

from __future__ import annotations

import hmac
import json
import secrets
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from engine.config import load_config, request_cap
from engine.env import env
from sampling.client import HOST_FILE, PLACEHOLDER_SUFFIX, LiveTransport, MockTransport, SampleClient

REPO_ROOT = Path(__file__).resolve().parent.parent
PAGE = Path(__file__).resolve().parent / "cockpit.html"
SEND_PATH = "/api/send/request"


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
        client: SampleClient | None = None,
        pin: str | None = None,
        cache_dir: Path | None = None,
        ledger_path: Path | None = None,
        config: dict | None = None,
    ) -> None:
        self.dataset_dir = Path(dataset_dir)
        self.dataset = self.dataset_dir.name
        if live and readonly:
            raise ValueError("Choose --live or --readonly, not both.")
        self.mode = "readonly" if readonly else "live" if live else "mock"
        self.config = config or load_config()
        self.session_token = secrets.token_urlsafe(24)
        self.pin = pin if pin is not None else (f"{secrets.randbelow(10 ** 6):06d}" if live else None)
        self.switches = {"cortea": False, "llm": False}  # off at every start
        self.lock = threading.Lock()
        self._files: dict[Path, tuple[float, Any]] = {}
        self.client = client or self._make_client(cache_dir, ledger_path)

    def _make_client(self, cache_dir: Path | None, ledger_path: Path | None) -> SampleClient:
        cap = request_cap(self.dataset, self.config)
        if self.mode == "live":
            transport: Any = LiveTransport(self.dataset, token=env("CORTEA_TOKEN"))
        elif self.mode == "readonly":
            transport = ClosedTransport()
        else:
            transport = MockTransport()
        return SampleClient(transport, case=self.dataset, cap=cap, cache_dir=cache_dir, ledger_path=ledger_path)

    # ---- files ------------------------------------------------------------------------

    def _json(self, name: str) -> Any | None:
        path = self.dataset_dir / name
        if not path.exists():
            return None
        mtime = path.stat().st_mtime
        cached = self._files.get(path)
        if cached and cached[0] == mtime:
            return cached[1]
        data = json.loads(path.read_text(encoding="utf-8"))
        self._files[path] = (mtime, data)
        return data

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
        read_by_entry = {a["transaction_id"]: a for a in reading.get("answers", [])} if self.mode != "mock" else {}
        out = []
        for path in sorted(self.client.cache_dir.glob("*.json")):
            stored = json.loads(path.read_text(encoding="utf-8"))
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
        reading = (self._json("documents.json") or {}) if self.mode != "mock" else {}
        case_states = reading.get("cases", {})
        drafts = {(d["case_id"], d["person_id"]): d
                  for d in ((self._json("accusation_drafts.json") or {}).get("drafts", []) if self.mode != "mock" else [])}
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
                })
            for case_id, cs in case_states.items():
                if cs.get("requested_entries") and case_id in cases:
                    requested_cases.append({"case_id": case_id, "title": cases[case_id]["title"], **{
                        k: cs.get(k) for k in ("status", "proof_level", "probability", "documents_held", "requested_entries")}})
            requested_cases.sort(key=lambda c: (c["status"] != "proven", -(c["proof_level"] or 0), c["case_id"]))
            evidence = {e["evidence_id"]: e for e in run["evidence"]}
            for link in sorted(run["person_case_links"], key=lambda l: (-l["proof_level"], -l["suspicion"]["posterior_probability"])):
                person = persons.get(link["person_id"], {})
                steps = []
                for step in link.get("proof_steps", []):
                    shown = [evidence[e] for e in step["evidence_ids"] if e in evidence][:4]
                    steps.append({"level": step["level"], "statement": step["statement"],
                                  "evidence_total": len(step["evidence_ids"]), "signals": len(step["signal_ids"]),
                                  "evidence": [{"statement": e["statement"], "quote": e["source"]["quote"], "kind": e["kind"],
                                                "where": f"{e['source']['id']}, {e['source']['locator']['unit']} {e['source']['locator']['value']}"}
                                               for e in shown]})
                proof.append({
                    "person": person.get("name"), "employee_number": person.get("employee_number"), "role": person.get("role"),
                    "case_id": link["case_id"], "case_title": cases[link["case_id"]]["title"],
                    "probability": link["suspicion"]["posterior_probability"], "proof_level": link["proof_level"],
                    "status": link["status"], "cleared_reason": link["cleared_reason"],
                    "calculation": link["suspicion"], "proof_steps": steps, "proof_note": link.get("proof_note"),
                    "draft": drafts.get((link["case_id"], link["person_id"])),
                })

        documents = self.documents()
        signals = signals_doc["signals"]
        return {
            "mode": self.mode, "dataset": self.dataset,
            "generated_at": run["dataset"]["generated_at"] if run else None,
            "preliminary": not self.config.get("calibrated", False), "config_note": self.config.get("_note", ""),
            "prior_odds": self.config["prior_odds"],
            "damage_exponent": self.config.get("damage_weight", {}).get("exponent", 0),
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
            "queue": queue[:60], "queue_total": len(queue), "requested_cases": requested_cases,
            "requests": {"cap": self.client.cap, "counted": len(counted), "remaining": self.client.remaining(),
                         "entries": self.ledger_entries()[-60:]},
            "documents": documents,
            "llm_assessment": {"status": "not run", "documents_read": 0,
                               "read_by_code": sum(1 for d in documents for f in d["documents"] if f.get("read_status") == "read"),
                               "unreadable_by_code": sum(1 for d in documents for f in d["documents"]
                                                         if str(f.get("read_status", "")).startswith("unreadable"))},
            "proof": proof[:60], "proof_total": len(proof), "thresholds": thresholds,
            "metrics": {
                "units_used": len(counted), "cap": self.client.cap,
                "cases_total": notes.get("cases_total", cases_open + cases_cleared),
                "open_cases": cases_open, "cleared_cases": cases_cleared,
                "signals_total": len(signals), "signals_open": sum(1 for s in signals if not s["exonerated"]),
                "persons_named": len({p["person"] for p in proof}),
                "persons_ready_to_accuse": sum(1 for p in proof if p["status"] == "ready_to_accuse"),
                "proven_cases": sum(1 for c in requested_cases if c["status"] == "proven"),
                "documents_received": sum(len(d["documents"]) for d in documents),
                "requests_per_open_case": round(len(counted) / cases_open, 3) if cases_open else None,
                "llm_calls": 0,
            },
        }

    # ---- actions ----------------------------------------------------------------------

    def set_switch(self, interface: str, on: bool) -> dict:
        if interface not in self.switches:
            raise Refused(400, f"Unknown interface {interface!r}.")
        if self.mode == "readonly" and on:
            raise Refused(403, "This cockpit is read-only: the interfaces stay off.")
        self.switches[interface] = bool(on)
        return dict(self.switches)

    def _check_pin(self, pin: str | None) -> None:
        if self.mode == "live" and not (pin and self.pin and hmac.compare_digest(str(pin), self.pin)):
            raise Refused(403, "Live mode needs the PIN printed in the server's terminal.")

    def send_request(self, transaction_id: str, pin: str | None = None) -> dict:
        """One transaction ID, after every gate has passed. The caller is the click in the cockpit."""
        if self.mode == "readonly":
            raise Refused(403, "This cockpit is read-only: it shows the real state and cannot send.")
        if not self.switches["cortea"]:
            raise Refused(409, "The Cortea interface is switched off.")
        self._check_pin(pin)
        run = self._json("run.json") or {}
        item = next((r for r in run.get("next_requests", []) if r["transaction_id"] == transaction_id), None)
        if item is None:
            raise Refused(404, "Only an entry from the ranked queue can be requested.")
        with self.lock:
            if transaction_id in self.client.counted_ids():
                raise Refused(409, "This entry was already requested; the stored answer is used.")
            try:
                answer = self.client.request([transaction_id], reason=item["reason"], expected=item["expected"],
                                             approved_by_marcel=True)
            except Exception as error:
                raise Refused(502, f"{type(error).__name__}: {error}") from error
        payload = answer.get(transaction_id)
        documents = payload.get("documents") if isinstance(payload, dict) else None
        return {"transaction_id": transaction_id, "mode": self.mode,
                "status": (payload or {}).get("status", "mock") if isinstance(payload, dict) else "empty",
                "documents": len(documents or []), "remaining": self.client.remaining()}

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


def make_handler(app: Cockpit):
    class Handler(BaseHTTPRequestHandler):
        server_version = "PaperTrailCockpit/0"

        def log_message(self, fmt: str, *args: Any) -> None:  # keep the terminal for the PIN and real events
            return

        def _send(self, status: int, body: Any, content_type: str = "application/json") -> None:
            raw = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", content_type + "; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(raw)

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
                return self._send(200, page.encode("utf-8"), "text/html")
            if path == "/api/state":
                return self._send(200, app.state())
            if path == "/run.json":
                run = app.run_file()
                return self._send(200, run) if run else self._send(404, {"error": "No run file yet."})
            return self._send(404, {"error": "Not found."})

        def do_POST(self) -> None:
            if not self._local():
                return self._send(403, {"error": "Local use only."})
            token = self.headers.get("X-Session-Token") or ""
            if not hmac.compare_digest(token, app.session_token):
                return self._send(403, {"error": "Missing or wrong session token; use the cockpit page."})
            try:
                length = int(self.headers.get("Content-Length") or 0)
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
                if path == "/api/usage":
                    return self._send(200, app.usage(body.get("pin")))
            except Refused as refusal:
                return self._send(refusal.status, {"error": str(refusal)})
            return self._send(404, {"error": "Not found."})

    return Handler


def make_server(app: Cockpit, port: int = 8765) -> ThreadingHTTPServer:
    return ThreadingHTTPServer(("127.0.0.1", port), make_handler(app))
