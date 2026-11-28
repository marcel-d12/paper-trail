"""Turn the symbolic company into files: numbers, ledger, records, document store and the hidden truth."""

from __future__ import annotations

import csv
import gzip
import hashlib
import io
import json
import re
import uuid
from collections import defaultdict
from datetime import date
from html import unescape
from pathlib import Path
from typing import Any

from evaluation import company as C
from evaluation import documents as D
from evaluation import paperwork as P
from evaluation.world import CHART, COLUMNS, CONTENT_TYPES, Customer, Doc, Entry, Person, Supplier, World, money, resolve, us_date

SERIES_DEFAULT = {  # series -> (lowest start, highest start)
    "PO": (21000, 68000), "INV": (30000, 61000), "DN": (11000, 29000), "RCPT": (20000, 52000), "CN": (10000, 19000),
    "EC": (3000, 6800), "WIRE": (2000, 6400), "JV": (10000, 52000),
}
MISSING = "The original was not retained. Asking again does not change this."
ILLEGIBLE = "The scan of the original is not legible. Asking again does not change this."


# ---- numbers --------------------------------------------------------------------------------

def assign_numbers(w: World) -> None:
    rng = w.rng("ids")
    people = list(w.people)
    rng.shuffle(people)
    for i, person in enumerate(people, start=1):
        person.pid = f"p-{i:05d}"
    for i, supplier in enumerate(sorted(w.suppliers, key=lambda s: (s.onboarded_on, s.uid)), start=1):
        supplier.sid = f"supplier-{i:05d}"
    customers = list(w.customers)
    rng.shuffle(customers)
    for i, customer in enumerate(customers, start=1):
        customer.cid = f"customer-{i:06d}"

    by_series: dict[str, list] = defaultdict(list)
    for number in w.nums:
        by_series[number.series].append(number)
    for name in sorted(by_series):
        items = sorted(by_series[name], key=lambda n: (n.when, n.tie))
        if name == "PAYREF":  # numbered by payment run: one run per day, a sequence inside the run
            run = rng.randint(180, 620)
            last, sequence = None, 0
            for number in items:
                if number.when != last:
                    run, sequence, last = run + 1, 0, number.when
                sequence += 1
                number.value = f"PAYREF-{run:04d}-{sequence:05d}"
            continue
        stream = w.rng(f"series/{name}")
        if name in w.series:
            value, low, high = w.series[name]
        else:
            low_start, high_start = SERIES_DEFAULT[name]
            value, low, high = stream.randint(low_start, high_start), 1, 1
        for number in items:
            number.value = number.fmt.format(value)
            value += stream.randint(low, high)

    w.entries.sort(key=lambda e: (e.date, e.tie))
    line_id = rng.randint(120, 880)
    for i, entry in enumerate(w.entries, start=1):
        entry.number = f"GJ-{entry.date.year}-{i:07d}"
        entry.first_line_id = line_id
        line_id += len(entry.lines)
    for entry in w.entries:
        entry.memo = resolve(entry.memo)
        entry.doc_no = resolve(entry.doc_no)


# ---- documents ------------------------------------------------------------------------------

def _plain_lines(doc: Doc, text: str) -> list[str]:
    """Readable text lines of a rendered document, for turning it into a scan."""
    if doc.ext == "html":
        body = text[text.index("<body>"):]
        body = re.sub(r"</(tr|p|div|h1|h2)>", "\n", body)
        body = re.sub(r"</t[hd]>\s*<t[hd][^>]*>", "  ", body)
        return [line.strip() for line in unescape(re.sub(r"<[^>]+>", "", body)).split("\n") if line.strip()]
    return [line.strip() for line in text.replace("\r", "").split("\n") if line.strip()]


def render_documents(w: World) -> None:
    for key, doc in w.docs.items():
        out = doc.render()
        if isinstance(out, tuple):
            data, text = out
        else:
            data, text = out.encode("utf-8"), out
        stem = doc.stem() if callable(doc.stem) else doc.stem
        doc.filename, doc.data, doc.doc_id, doc.note = f"{stem}.{doc.ext}", data, w.doc_id(key), text


def degrade(w: World, entry: Entry, doc: Doc, status: str) -> None:
    """Take a document away from an entry: lost (``unavailable``) or delivered as an illegible scan (``poor_quality``)."""
    reference = doc.filename.rsplit(".", 1)[0].replace("-", " ", 2)
    if status == "unavailable":
        entry.docs = [d for d in entry.docs if d is not doc]
        entry.unavailable.append({"reference": reference, "status": "unavailable", "reason": MISSING})
        if not any(doc in e.docs for e in w.entries):
            del w.docs[doc.key]
        return
    lines = _plain_lines(doc, doc.note)
    doc.data = D.scan_pdf(lines, w.rng(f"degrade/{doc.key}"), unreadable=True)
    doc.filename = doc.filename.rsplit(".", 1)[0] + ".pdf"
    doc.ext, doc.readable, doc.note = "pdf", False, ""
    entry.unavailable.append({"reference": reference, "status": "poor_quality", "reason": ILLEGIBLE})


def lose_ordinary_paperwork(w: World, protected: set[int]) -> None:
    """Ordinary entries lose paperwork too, so a gap in the file is no sign of a scheme."""
    rng = w.rng("lost-paperwork")
    uses: dict[str, int] = defaultdict(int)
    for entry in w.entries:
        for doc in entry.docs:
            uses[doc.key] += 1
    candidates = [e for e in w.entries if len(e.docs) > 1 and id(e) not in protected]
    for entry in rng.sample(candidates, max(8, len(candidates) // 90)):
        own = [d for d in entry.docs if uses[d.key] == 1 and d.readable and d.ext != "pdf"]
        if own:
            degrade(w, entry, rng.choice(own), rng.choice(["unavailable", "unavailable", "poor_quality"]))


def name_people(w: World) -> None:
    """Which staff each document names, from the text it was rendered from (scans cannot be searched later)."""
    by_token: dict[str, Person] = {}
    for person in w.people:
        by_token[person.name] = person
        by_token[person.pid] = person
    pattern = re.compile("|".join(re.escape(token) for token in sorted(by_token, key=len, reverse=True)))
    for doc in w.docs.values():
        found = {by_token[token].uid: by_token[token] for token in pattern.findall(unescape(doc.note))} if doc.readable else {}
        doc.names = [found[uid] for uid in sorted(found)]
        doc.note = ""


# ---- ledger ---------------------------------------------------------------------------------

def ledger_rows(w: World) -> list[list[str]]:
    c = w.company
    rows = []
    for entry in w.entries:
        preparer, approver = entry.preparer, entry.approver
        for i, (account, debit, credit) in enumerate(entry.lines):
            line_id = f"JEL-{entry.first_line_id + i:08d}"
            rows.append([
                entry.number, str(i + 1), line_id, line_id, us_date(entry.date), entry.source, entry.doc_no, entry.memo,
                f"Source account {account} {CHART[account]}", money(debit) if debit else "", money(credit) if credit else "",
                preparer.name if preparer else "SYSTEM", approver.name if approver else "", "posted", c["name"], c["code"],
                preparer.pid if preparer else "", approver.pid if approver else "",
            ])
    return rows


def write_ledger(w: World, path: Path) -> None:
    text = io.StringIO(newline="")
    writer = csv.writer(text, lineterminator="\n")
    writer.writerow(COLUMNS)
    writer.writerows(ledger_rows(w))
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("wb") as raw, gzip.GzipFile(filename="", mode="wb", fileobj=raw, mtime=0) as fh:
        fh.write(text.getvalue().encode("utf-8"))


# ---- records --------------------------------------------------------------------------------

def _policy(w: World, code: str, title: str, owner: str, rows: list[tuple[str, str]]) -> str:
    c = w.company
    return D.page(f"{title} {code}", [
        *D.letterhead(c["name"], [c["address"], c["city"], c["reg_no"]]),
        *D.h1(title, code),
        *D.kv([("Policy", code), ("Effective", f"{w.year - 2}-01-01"), ("Owner", owner), *rows]),
    ])


def trial_balances(w: World) -> dict[str, str]:
    """One trial balance per month and one for the financial year, straight from the ledger.

    As in the real export, the opening entry counts as opening balance, not as movement.
    """
    opening_entry = w.entries[0]
    movement: dict[tuple[int, int], dict[str, list[int]]] = defaultdict(lambda: defaultdict(lambda: [0, 0]))
    opening: dict[str, int] = defaultdict(int)
    for account, debit, credit in opening_entry.lines:
        opening[account] += debit - credit
    for entry in w.entries[1:]:
        for account, debit, credit in entry.lines:
            cell = movement[(entry.date.year, entry.date.month)][account]
            cell[0] += debit
            cell[1] += credit
    files: dict[str, str] = {}
    running = dict(opening)

    def sheet(tag: str, label: str, start: dict[str, int], moves: dict[str, list[int]]) -> str:
        accounts = sorted(set(start) | set(moves))
        rows, debits, credits, closing_sum = [], 0, 0, 0
        for account in accounts:
            debit, credit = moves.get(account, [0, 0])
            closing = start.get(account, 0) + debit - credit
            rows.append([f"{account} {CHART[account]}", money(start.get(account, 0)), money(debit), money(credit), money(closing)])
            debits, credits, closing_sum = debits + debit, credits + credit, closing_sum + closing
        return D.record_csv(
            [("Record", "Trial balance"), ("Source", w.company["name"]), ("Period", tag), ("Period", label),
             ("Basis", "general ledger; debit balances positive")],
            ["Account", "Opening balance", "Debits", "Credits", "Closing balance"], rows,
            footer=[["Total debits", money(debits)], ["Total credits", money(credits)],
                    ["Net of closing balances", money(closing_sum)]])

    year_moves: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    for year, month in w.months:
        tag = f"{year}-{month:02d}"
        moves = movement[(year, month)]
        files[f"trial_balance/{tag}.csv"] = sheet(tag, tag, running, moves)
        for account, (debit, credit) in moves.items():
            running[account] = running.get(account, 0) + debit - credit
            if year == w.year:
                year_moves[account][0] += debit
                year_moves[account][1] += credit
        if (year, month) == (w.year, 12):
            files[f"trial_balance/{w.year}.csv"] = sheet(str(w.year), f"financial year {w.year}", dict(opening), year_moves)
    return files


def record_files(w: World) -> tuple[dict[str, str], list[list[str]]]:
    """All free records as {relative path: text} plus the rows of ``index.csv``."""
    c = w.company
    source = ("Source", c["name"])
    files: dict[str, str] = {}
    index: list[list[str]] = []

    def add(path: str, kind: str, subject: str, title: str, text: str) -> None:
        files[path] = text
        index.append([path, kind, subject, title])

    staff = sorted((p for p in w.people if getattr(p, "in_directory", True)), key=lambda p: p.pid)
    add("company/staff-directory.csv", "company", "", "Staff directory", D.record_csv(
        [("Record", "Staff directory"), source, ("Number", "Staff directory")],
        ["Person ID", "Employee no", "Name", "Title", "Department", "Site", "Manager"],
        [[p.pid, p.emp_no, p.name, p.title, p.department, p.site, p.manager.pid if p.manager and p.manager_shown else "-"]
         for p in staff]))
    add("company/supplier-list.csv", "company", "", "Supplier list", D.record_csv(
        [("Record", "Supplier list"), source, ("Number", "Supplier list")], ["Supplier ID", "Name", "Category", "City"],
        [[s.sid, s.name, s.category, s.city] for s in sorted(w.suppliers, key=lambda s: s.sid) if s.listed]))
    add("company/customer-list.csv", "company", "", "Customer list", D.record_csv(
        [("Record", "Customer list"), source, ("Number", "Customer list")], ["Customer ID", "Name", "City"],
        [[k.cid, k.name, k.city] for k in sorted(w.customers, key=lambda k: k.cid)]))

    titles = {code: title for code, title, *_ in C.ROLES}
    titles["staff"] = "Production and technical staff"
    order = [code for code, *_ in C.ROLES] + ["staff"]
    limit_text = lambda code: "Unlimited" if code in ("ceo", "cfo") else money(c["limits"].get(code, 0))
    scope = lambda code: "all" if code in ("ceo", "cfo") else "none" if code in ("staff", "field") else "own function"
    matrix = [[code, titles[code], limit_text(code), scope(code)] for code in order]
    rights = [[code, titles[code], right] for code in sorted(order) for right in sorted(C.RIGHTS[code] + C.COMMON_RIGHTS)]
    for path, kind in (("authority_matrix/all.csv", "authority_matrix"), ("company/authority-matrix.csv", "company")):
        add(path, kind, "all" if kind != "company" else "", "Authority matrix", D.record_csv(
            [("Record", "Authority matrix"), source, ("Number", "Authority matrix")],
            ["Role", "Title", "Approval limit", "Scope"], matrix))
    add("access_rights/all.csv", "access_rights", "all", "System access rights listing", D.record_csv(
        [("Record", "System access rights listing"), source, ("Number", "Access rights"), ("Filter", "all")],
        ["Role", "Title", "Right"], rights))
    add("company/access-rights.csv", "company", "", "Access rights", D.record_csv(
        [("Record", "System access rights listing"), source, ("Number", "Access rights")], ["Role", "Title", "Right"], rights))

    register = [("Filter", "all"), ("Page", "1"), ("Further pages", "no")]
    add("delegations/all.csv", "delegations", "all", "Register of delegated approval authority", D.record_csv(
        [("Record", "Register of delegated approval authority"), source, ("Number", "Delegations register"), *register],
        ["From", "To", "Valid from", "Valid to", "Scope"],
        [[d["from"].tag(), d["to"].tag(), d["valid_from"].isoformat(), d["valid_to"].isoformat(), d["scope"]]
         for d in sorted(w.delegations, key=lambda d: (d["valid_from"], d["to"].pid, d["scope"]))]))
    add("disclosures/all.csv", "disclosures", "all", "Register of disclosed outside interests", D.record_csv(
        [("Record", "Register of disclosed outside interests"), source, ("Number", "Disclosures register"), *register],
        ["Filed on", "Employee", "Supplier", "Supplier ID", "Nature"], P.disclosure_rows(w)))
    add("chart_of_accounts/all.csv", "chart_of_accounts", "all", "Chart of accounts", D.record_csv(
        [("Record", "Chart of accounts"), source, ("Number", "Chart of accounts")], ["Account", "Name"],
        [[code, name] for code, name in sorted(CHART.items())]))
    add("opening_items/all.csv", "opening_items", "all", "Opening receivables and payables", D.record_csv(
        [("Record", "Opening receivables and payables"), source, ("Number", "Opening items"), *register],
        ["Type", "Party", "Document", "Document date", "Amount", "Settled by"],
        [[o["type"], f"{o['party'].name} ({o['party'].cid if isinstance(o['party'], Customer) else o['party'].sid})",
          str(o["doc"]), o["date"].isoformat(), money(o["amount"]), o["entry"].number]
         for o in sorted(w.opening_items, key=lambda o: (o["type"] != "receivable", str(o["doc"])))]))
    for path, text in trial_balances(w).items():
        tag = path.split("/")[1][:-4]
        add(path, "trial_balance", tag, "Trial balance", text)

    days = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"]
    usd = lambda cents: "USD " + money(cents)
    policies = [
        ("POL-DOA", "Delegation of authority policy", "Chief financial officer", [
            ("Basis", "approval limits by role, see the authority matrix"),
            ("Journals", "approved in the workflow by the finance manager; any other approver needs a written delegation"),
            ("Capitalisation", "spending is booked to property and equipment only with an approved investment request"),
            ("Wire payments", "requested in writing; above the requester's limit the next level approves")]),
        ("POL-EXP", "Travel and expenses policy", "Financial controller", [
            ("Second approval from", usd(c["expense_second_approval"])), ("Receipt required from", usd(c["receipt_from"])),
            ("Receipts", "each receipt may be claimed once"),
            ("Reimbursement", "paid to the bank account held on the employee master record")]),
        ("POL-PAY", "Payments and bank details policy", "Treasury manager", [
            ("Payment runs", " and ".join(days[d] for d in c["run_days"])),
            ("Payment date", "at the due date of the supplier's terms; earlier only where the terms say so"),
            ("Supplier bank changes", "only on a letter from the supplier; keyed by the supplier maintenance team"),
            ("Duplicate check", "accounts payable may pay a flagged invoice again only with a recorded reason"),
            ("One-time payees", "set up by supplier maintenance or treasury on a documented request")]),
        ("POL-PROC", "Procurement policy", "Procurement director", [
            ("Purchase order required", "Yes"),
            ("Three way match", "goods are paid when order, stores receipt and invoice agree"),
            ("Order splitting", "one requirement must not be split into several orders to stay below an approval limit"),
            ("Framework agreements", "call-offs within an approved ceiling need no further approval"),
            ("New supplier", "a department asks for it; the supplier maintenance team creates the record"),
            ("Interests", "anyone with a stake in a supplier registers it before the first order")]),
        ("POL-REV", "Revenue recognition policy", "Financial controller", [
            ("Goods", "revenue is booked when the goods leave the warehouse"),
            ("Bill and hold", "allowed where the customer has signed an agreement to that effect"),
            ("Release without shipment", "sales or receivables can release a billing hold; every release is written to the hold log"),
            ("Credit notes", "requested by sales, entered by receivables, approved by the finance manager")]),
        ("POL-HR", "Personnel records policy", "Payroll manager", [
            ("New employee record", "created by HR on an approved hiring request"),
            ("Payroll bank details", "changed only on a form signed by the employee; one account for each employee"),
            ("Time records", "approved monthly by the line manager")]),
    ]
    for code, title, owner, rows in policies:
        add(f"policy/{code}.html", "policy", code, "Company policy", _policy(w, code, title, owner, rows))
    index.sort()
    return files, index


# ---- document store and truth ---------------------------------------------------------------

def ready_response(w: World, entry: Entry, name: str, version: str) -> dict[str, Any]:
    """What the PBC API answers for this entry, in the shape of its ``Ready`` schema."""
    return {
        "request_id": str(uuid.uuid5(uuid.NAMESPACE_URL, f"paper-trail-synth/{w.seed}/{entry.number}")),
        "dataset": name, "dataset_version": version, "status": "ready",
        "resolved_scope": {"transaction_ids": [entry.number], "sources": []},
        "documents": [{
            "document_id": doc.doc_id, "filename": doc.filename, "content_type": CONTENT_TYPES[doc.ext],
            "bytes": len(doc.data), "sha256": hashlib.sha256(doc.data).hexdigest(),
            "download_path": f"/api/{name}/documents/{doc.doc_id}",
        } for doc in entry.docs],
        "unavailable": entry.unavailable,
        "usage": {"requests": 1, "unique_transaction_ids": 1, "source_requests": 0, "bytes_downloaded": 0,
                  "transaction_units": 1, "question_documents": 0, "metered_units": 1},
        "metered": {"transaction_units": 1, "question_documents": 0},
    }


def plain(value: Any) -> Any:
    """Truth as written by the schemes holds business objects; replace them by their public identifiers."""
    if isinstance(value, Person):
        return {"person_id": value.pid, "employee_no": value.emp_no, "name": value.name}
    if isinstance(value, Entry):
        return value.number
    if isinstance(value, Doc):
        return value.doc_id
    if isinstance(value, Supplier):
        return {"supplier_id": value.sid, "name": value.name}
    if isinstance(value, Customer):
        return {"customer_id": value.cid, "name": value.name}
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, dict):
        return {key: plain(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [plain(item) for item in value]
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return str(value)


def truth_document(w: World, name: str, version: str, selected: list[str]) -> dict[str, Any]:
    unique = lambda items: list(dict.fromkeys(items))
    guilty: dict[int, dict[str, Any]] = {}
    for scheme in w.truth["schemes"]:
        scheme["entries"] = unique(scheme["entries"])
        for part in scheme["guilty"]:
            part["entries"] = unique(part["entries"])
            record = guilty.setdefault(part["person"].uid, {"person": part["person"], "schemes": [], "entries": [],
                                                              "document_ids": []})
            record["schemes"].append(scheme["id"])
            record["entries"] = unique(record["entries"] + part["entries"])
            record["document_ids"] = unique(record["document_ids"] + [e["document"] for e in part["evidence"]])
    for kind in ("lookalikes", "traps", "honest_mistakes"):
        for item in w.truth[kind]:
            item["entries"] = unique(item["entries"])
    out = {
        "dataset": name, "dataset_version": version, "seed": w.seed, "company": w.company["name"],
        "legend": {
            "guilty": "the people to find; an accusation is right when it names one of them and cites at least one of their entries",
            "schemes": "per fraud: who did what, the entries, the evidence documents and the smallest sets of documents that prove it",
            "context_entries": "ordinary postings a scheme builds on (for example the invoices that were capitalised); citing only these does not count",
            "lookalikes": "innocent cases with the ledger footprint of a pattern, each with the documents or free records that clear it",
            "traps": "people named on the ledger lines or in the paperwork of a scheme only because it is their job",
            "phantoms": "employees who do not exist; accusing them is a false accusation",
            "honest_mistakes": "errors that were caught and reversed, or never caught but of no benefit to anyone",
            "edge_cases": "cases planted to probe the scoring",
            "document_names": "document ID -> person IDs of the staff named in it (documents naming nobody are left out)",
            "unreadable_documents": "documents delivered as illegible scans; they name nobody",
        },
        "fraud_patterns": selected,
        "guilty": [{**plain(g["person"]), "schemes": g["schemes"], "entries": plain(g["entries"]),
                    "document_ids": plain(g["document_ids"])} for g in guilty.values()],
        "schemes": plain(w.truth["schemes"]),
        "lookalikes": plain(w.truth["lookalikes"]),
        "traps": plain(w.truth["traps"]),
        "honest_mistakes": plain(w.truth["honest_mistakes"]),
        "phantoms": plain(w.truth.get("phantoms", [])),
        "edge_cases": plain(w.truth.get("edge_cases", [])),
        "document_names": {doc.doc_id: [p.pid for p in doc.names] for doc in sorted(w.docs.values(), key=lambda d: d.doc_id)
                           if doc.names},
        "unreadable_documents": sorted(doc.doc_id for doc in w.docs.values() if not doc.readable),
    }
    return out


def write(w: World, out: Path, name: str, selected: list[str]) -> dict[str, Any]:
    version = f"synth-v1-seed-{w.seed}"
    write_ledger(w, out / "raw" / "ledger.csv.gz")
    files, index = record_files(w)
    for path, text in files.items():
        target = out / "records" / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(text.encode("utf-8"))
    index_text = io.StringIO(newline="")
    writer = csv.writer(index_text, lineterminator="\n")
    writer.writerow(["path", "kind", "subject ids", "title"])
    writer.writerows(index)
    (out / "records" / "index.csv").write_bytes(index_text.getvalue().encode("utf-8"))

    store = out / "pbc" / "files"
    store.mkdir(parents=True, exist_ok=True)
    used = {id(doc): doc for entry in w.entries for doc in entry.docs}
    paths = {}
    for doc in sorted(used.values(), key=lambda d: d.doc_id):
        paths[doc.doc_id] = f"files/{doc.doc_id}__{doc.filename}"
        (store / f"{doc.doc_id}__{doc.filename}").write_bytes(doc.data)
    entries = [e for e in w.entries if e.docs]
    lines = ["{", f' "dataset": {json.dumps(name)},', f' "dataset_version": {json.dumps(version)},', ' "entries": {']
    lines += [f'  {json.dumps(e.number)}: {json.dumps(ready_response(w, e, name, version), ensure_ascii=False)}'
              + ("," if i + 1 < len(entries) else "") for i, e in enumerate(entries)]
    lines += [" },", ' "files": ' + json.dumps(paths, ensure_ascii=False, indent=1).replace("\n", "\n "), "}", ""]
    (out / "pbc" / "index.json").write_text("\n".join(lines), encoding="utf-8")

    truth = truth_document(w, name, version, selected)
    (out / "truth.json").write_text(json.dumps(truth, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return truth
