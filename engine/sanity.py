"""One screen that says whether a dataset's free data stands as loaded, before anything is requested.

It brings together what the load and the rule run already checked (row counts, the ledger's balance, the trial
balances, the entries the client's own records cite, the role mapping, the status of every rule) and adds the few
things the night before the final showed to matter: employees who share a name (a name alone then ties nobody),
rows of the register of interests that resolve to no employee, users on ledger lines that the staff records do
not hold, and roles whose memo names no counterparty. Files only: no database, no network, nothing is sent.

    uv run python -m engine.sanity data/final        # prints the screen and writes data/final/sanity.json

It earns its keep when a dataset arrives changed: a first glance at what broke before anybody trusts the queue.
"""

from __future__ import annotations

import csv
import gzip
import io
import json
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Any

from engine.config import load_config, request_cap

OK, WARN, FAIL, UNTESTED = "ok", "look", "FAIL", "not testable"
NOBODY = {"", "-", "system", "none", "n/a"}
PARTY_ROLES = ("supplier_", "customer_", "credit_note")


def _json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def load_checks(report: dict | None) -> list[tuple[str, str, str]]:
    if not report:
        return [(UNTESTED, "Load report", "no load_report.json: the dataset was never loaded here")]
    checks = report.get("checks") or {}
    out = []
    counts = checks.get("row_counts") or {}
    bad = sorted(t for t, v in counts.items() if isinstance(v, dict) and not v.get("ok"))
    out.append((FAIL if bad else OK, "Row counts", f"{len(counts)} tables match their files" if not bad else "differ in: " + ", ".join(bad[:8])))
    ledger = checks.get("ledger") or {}
    totals = ledger.get("totals") or {}
    unbalanced = (ledger.get("unbalanced_entries") or {}).get("count", 0)
    wrong = [text for flag, text in ((not ledger.get("sums_to_zero"), "the ledger does not sum to zero"),
                                     (unbalanced, f"{unbalanced} unbalanced entries"),
                                     (ledger.get("duplicate_entry_line_pairs"), f"{ledger.get('duplicate_entry_line_pairs')} duplicate entry lines"),
                                     (ledger.get("entries_with_more_than_one_date"), f"{ledger.get('entries_with_more_than_one_date')} entries with two dates")) if flag]
    out.append((FAIL if wrong else OK, "Ledger", "; ".join(wrong) if wrong else
                f"{totals.get('line_count', '?')} lines from {totals.get('first_date', '?')} to {totals.get('last_date', '?')}, debit equals credit, every entry balances"))
    tb = checks.get("trial_balances") or {}
    if tb.get("files"):
        diff = int(tb.get("difference_count") or 0) + int(tb.get("footer_difference_count") or 0)
        out.append((FAIL if diff else OK, "Trial balances", f"{tb.get('files')} files, {tb.get('rows_compared', '?')} rows compared, {diff} difference(s)"))
    else:
        out.append((UNTESTED, "Trial balances", "no trial balance among the records"))
    cited = (checks.get("entry_references") or {}).get("documents") or []
    lost = sum(len(d.get("not_found") or []) for d in cited)
    out.append((WARN if lost else OK, "Entries cited by the client's records",
                f"{sum(d.get('distinct_refs', 0) for d in cited)} cited in {len(cited)} record files, {lost} not in the ledger"))
    for text in (report.get("not_testable") or []) + (report.get("load_not_testable") or []):
        out.append((UNTESTED, "Load", str(text)[:200]))
    return out


def rule_checks(signals: dict | None) -> list[tuple[str, str, str]]:
    if not signals:
        return [(UNTESTED, "Rules", "no signals.json: the rules never ran here")]
    report = signals.get("report") or {}
    roles = report.get("roles") or {}
    out = []
    errors, unmapped = roles.get("setup_errors") or [], roles.get("unmapped") or []
    out.append((FAIL if errors else OK, "Rule setup", "; ".join(str(e)[:120] for e in errors[:4]) if errors else "no error while the entries were shaped"))
    out.append((WARN if unmapped else OK, "Role mapping", "not mapped: " + ", ".join(map(str, unmapped[:10])) if unmapped else "every role of the role file found its accounts and records"))
    rules = report.get("rules") or []
    failed = [r["rule"] for r in rules if r.get("failed")]
    untested = [r["rule"] for r in rules if r.get("status") != "ok" and not r.get("failed")]
    ran = [r for r in rules if r.get("status") == "ok"]
    out.append((FAIL if failed or not ran else OK, "Rules that ran", f"{len(ran)} of {len(rules)}; {len(signals.get('signals') or [])} signals"
                + (f"; broke on the database: {', '.join(failed[:6])}" if failed else "")))
    if untested:
        out.append((WARN, "Rules not testable on this dataset", ", ".join(untested[:12])))
    silent = [r["rule"] for r in ran if not r.get("candidates")]
    if silent:
        out.append((OK, "Rules that ran and found nothing", ", ".join(silent[:14])))
    if report.get("dropped_unresolved"):
        out.append((WARN, "Signals dropped", f"{report['dropped_unresolved']} signal(s) whose ledger line did not resolve"))
    # invoices, payments and credit notes always name their counterparty; a payroll run or a tax remittance does not
    weak = [f"{r['role']} ({r['party']} of {r['entries']})" for r in roles.get("entry_roles") or []
            if str(r.get("role")).startswith(PARTY_ROLES) and r.get("entries") and (r.get("party") or 0) / r["entries"] < 0.9]
    out.append((WARN if weak else OK, "Counterparty read from the memo", "below nine in ten for: " + ", ".join(weak[:8]) if weak else
                "invoices, payments and credit notes name their counterparty in at least nine of ten entries"))
    return out


def staff_checks(dataset_dir: Path, signals: dict | None) -> list[tuple[str, str, str]]:
    inputs = _json(dataset_dir / "export_inputs.json") or {}
    staff = inputs.get("staff") or {}
    if not staff:
        return [(UNTESTED, "Staff records", "no staff in export_inputs.json")]
    out = []
    names = Counter(" ".join(str(row.get("name") or "").lower().split()) for row in staff.values())
    shared = {n: c for n, c in names.items() if n and c > 1}
    out.append((WARN if shared else OK, "Employees who share a name", f"{len(shared)} name(s) held by {sum(shared.values())} employees: for them a name alone "
                "ties nobody, only an ID does" if shared else f"none among {len(staff)} employees: a name identifies one person"))
    tokens = {str(t) for user, row in staff.items() for t in (user, row.get("person_id"), row.get("employee_no")) if t}
    columns = ((signals or {}).get("report", {}).get("roles", {}).get("ledger_columns") or {})
    wanted = {columns.get("preparer_id"), columns.get("approver_id")} - {None}
    ledger = max((p for p in (dataset_dir / "raw").glob("*") if p.is_file() and "ledger" in p.name.lower()), key=lambda p: p.stat().st_size, default=None)
    if ledger is None or not wanted:
        out.append((UNTESTED, "Users on ledger lines", "no ledger file or no user columns mapped"))
    else:
        opener = gzip.open if ledger.name.endswith(".gz") else open
        with opener(ledger, "rb") as raw:
            reader = csv.reader(io.TextIOWrapper(raw, encoding="utf-8", errors="replace", newline=""))
            header = next(reader, [])
            index = [i for i, h in enumerate(header) if re.sub(r"[^a-z0-9]+", "_", h.strip().lower()).strip("_") in wanted]
            seen: Counter = Counter()
            for row in reader:
                for i in index:
                    if i < len(row):
                        seen[row[i].strip()] += 1
        users = {u: n for u, n in seen.items() if u.lower() not in NOBODY}
        unknown = {u: n for u, n in users.items() if u not in tokens}
        out.append((WARN if unknown else OK, "Users on ledger lines", f"{len(unknown)} of {len(users)} user IDs are not in the staff records "
                    f"({sum(unknown.values())} lines)" if unknown else f"all {len(users)} user IDs resolve to the staff records"))
    try:
        from engine.facts import load_disclosures        # the reader of the free register, as the engine uses it
        register = load_disclosures(dataset_dir / "records", staff)
    except Exception as error:                            # a register this reader cannot take is worth knowing, not a crash
        register = None
        out.append((WARN, "Register of interests", f"could not be read: {type(error).__name__}"))
    else:
        if register is None:
            out.append((UNTESTED, "Register of interests", "none among the records: nothing can be said about declarations"))
        else:
            rows = register.get("rows") or []
            orphan = sum(1 for r in rows if not r.get("user"))
            out.append((WARN if orphan else OK, "Register of interests", f"{len(rows)} rows, {orphan} of them resolve to no employee"
                        + (": for those nothing about a declaration may be concluded" if orphan else "")))
    return out


def setting_checks(dataset_dir: Path) -> list[tuple[str, str, str]]:
    config = load_config()
    cap = request_cap(dataset_dir.name, config)
    thresholds = config.get("thresholds") or {}
    out = [(WARN if not cap else OK, "Unit cap for this dataset", f"{cap}" + (": every request is refused until it is set" if not cap else "")),
           (OK, "Accusation thresholds", f"proof level {thresholds.get('accuse_min_proof_level')} and suspicion {thresholds.get('accuse_min_probability')}")]
    profile = _json(Path(__file__).resolve().parent.parent / "config" / "document_profile.json")
    out.append((OK if profile else WARN, "Document profile", f"{len(profile['kinds'])} kinds of document known to the drift check" if profile else
                "missing: python -m engine.doc_check profile <cache> builds it"))
    return out


def run(dataset_dir: Path) -> list[dict]:
    dataset_dir = Path(dataset_dir)
    signals = _json(dataset_dir / "signals.json")
    rows = (load_checks(_json(dataset_dir / "load_report.json")) + rule_checks(signals) + staff_checks(dataset_dir, signals)
            + setting_checks(dataset_dir))
    return [{"status": status, "check": check, "detail": detail} for status, check, detail in rows]


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 1:
        print(__doc__)
        return 2
    folder = Path(argv[0])
    if not folder.is_dir():
        print(f"No dataset folder {folder}")
        return 2
    results = run(folder)
    for r in results:
        print(f"{r['status']:13s} {r['check']}: {r['detail']}")
    counts = Counter(r["status"] for r in results)
    print(f"\n{counts.get(OK, 0)} ok, {counts.get(WARN, 0)} to look at, {counts.get(UNTESTED, 0)} not testable, {counts.get(FAIL, 0)} failed. Nothing was requested and nothing was sent.")
    (folder / "sanity.json").write_text(json.dumps(results, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    return 1 if counts.get(FAIL) else 0


if __name__ == "__main__":
    raise SystemExit(main())
