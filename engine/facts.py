"""Typed facts, derived by code from the fields of the documents behind one ledger entry.

A fact is something a document says literally (a person named in a role, an
approval route of "override", a register without an entry), or a cross-check
that code computes against the free data and cites (the first payment on a
payee account is the payroll entry of an employee). Nothing here is an opinion
and nothing is typed by a model: every fact carries the document, the place and
the verbatim quote it rests on.

Everything is driven by field labels and value patterns; no name, number or ID
of any dataset appears in this file.
"""

from __future__ import annotations

import csv
import re
from dataclasses import asdict, dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any, Iterable

from engine.documents import COPIED, READ, Document, Field, norm_key
from engine.parse import parse_decimal, parse_record_csv, snake

PERSON_VALUE = re.compile(r"^(?P<name>[^()]+?)\s*\((?P<token>[^()\s]+)\)$")
ACCOUNT_VALUE = re.compile(r"^[A-Z]{2,8}[-_ ]?\d{5,}$")
NONE_RECORDED = "none recorded"
MESSAGE_KEYS = {"from", "to", "cc", "sent", "subject"}
OWNERSHIP_WORDS = ("member", "owner", "shareholder", "holder", "holding", "director", "officer", "manager", "partner",
                   "proprietor", "signatory", "beneficial")
DISCLOSURE_WORDS = ("disclos", "outside interest", "conflict of interest")
PAYROLL_WORDS = ("payroll", "salar", "wage", "expense")

EARLY_TOLERANCE_DAYS = 7   # paid up to a week before the due date is ordinary: the company pays in two runs a week
SHORT_TERMS_DAYS = 10      # terms this short make "paid within days" the contract, when the dates themselves are not on file

COUNTERPARTY_KEYS = ("supplier", "vendor", "payee", "beneficiary name", "entity", "counterparty", "customer")
NAME_ON_ACCOUNT_KEYS = ("payee name as keyed", "payee name", "account holder", "holder", "beneficiary name", "beneficiary",
                        "counterparty", "payee", "name", "supplier")
DATE_FORMATS = ("%Y-%m-%d", "%m/%d/%Y", "%d.%m.%Y", "%d %b %Y", "%d %B %Y", "%B %d, %Y", "%b %d, %Y")

# what a fact is about, for the question "do two independent sources agree?"
ACTING, IDENTITY, REGISTER, CORRESPONDENCE, CONTROL, REFERENCE = "acting", "identity", "register", "correspondence", "control", "reference"
RECEIPT, PERSONNEL = "receipt", "personnel"

# A person named under one of these labels did not act on the entry: they are its subject, its payee or somebody's
# manager. Such a naming is a reference, never an acting role.
PASSIVE_ROLE_KEYS = ("manager", "supervisor", "line manager", "reports to", "counterparty", "claimant", "employee", "payee",
                     "beneficiary", "account holder", "holder")
TIME_WORDS = ("timesheet", "attendance", "time record", "time sheet")
HOUR_WORDS = ("hours", "hrs", "days worked")
WITHDRAWN_WORDS = ("resignation_withdrawn", "resignation withdrawn", "withdrawn", "withdrawal of resignation", "rescind")
LEAVING_WORDS = ("terminat", "resign", "leaver", "dismiss", "end of contract")
OWNER_TABLE_WORDS = ("member", "shareholder", "partner", "owner", "director", "officer", "manager", "proprietor", "signator",
                     "beneficial")
HOUSEHOLD_WORDS = ("household", "emergency contact", "next of kin", "dependant", "dependent", "spouse", "partner")


def parse_any_date(text: str | None) -> date | None:
    """A date in one of the usual spellings, or the date part of a timestamp; None when it is not a date."""
    text = " ".join((text or "").split())[:32]
    if not text:
        return None
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            pass
    stamp = re.match(r"(\d{4}-\d{2}-\d{2})[ T]\d", text)
    return datetime.strptime(stamp.group(1), "%Y-%m-%d").date() if stamp else None


def norm_text(text: str | None) -> str:
    return " ".join((text or "").lower().split())


@dataclass
class Fact:
    type: str                 # person_in_role | person_named | control | weakness | link | register | message | entry_ref | account_ref
    code: str                 # machine name of what was found
    label: str                # the field label, verbatim
    value: str                # the field value, verbatim
    statement: str            # one sentence built by code
    family: str
    person_id: str | None = None      # the user ID the fact points at (key of the staff records)
    person_name: str | None = None
    document_id: str = ""
    filename: str = ""
    document_title: str = ""
    transaction_id: str = ""
    unit: str = "line"
    locator: str = ""
    quote: str = ""
    support: list[dict] = field(default_factory=list)   # further cited sources the fact rests on
    detail: dict = field(default_factory=dict)
    source_type: str = "requested_document"             # or "free_file": a record of the free data, cited by path and line
    verification: str = "copied_from_text"              # how the field behind the fact was verified (see engine.documents)

    def as_dict(self) -> dict:
        return asdict(self)


def entry_pattern_from(sample: str) -> re.Pattern:
    """The shape of an entry number in this ledger, learned from one example."""
    parts = []
    for run in re.finditer(r"[A-Za-z]+|\d+|[^A-Za-z\d]+", sample.strip()):
        text = run.group(0)
        if text[0].isdigit():
            parts.append(r"\d{%d}" % len(text))
        elif text[0].isalpha():
            parts.append("[A-Za-z]{%d}" % len(text))
        else:
            parts.append(re.escape(text))
    return re.compile(r"(?<![A-Za-z0-9])" + "".join(parts) + r"(?![A-Za-z0-9])")


class Context:
    """The free data the facts are checked against: staff records and the ledger entries that documents refer to."""

    def __init__(self, staff: dict[str, dict], entries: dict[str, dict] | None = None,
                 entry_pattern: re.Pattern | None = None, disclosures: dict | None = None) -> None:
        self.staff = staff
        self.entries = entries or {}
        self.entry_pattern = entry_pattern or re.compile(r"(?!x)x")  # matches nothing
        self.disclosures = disclosures  # the free register of disclosed interests (``load_disclosures``), or None
        self.by_token: dict[str, str] = {}
        names: dict[str, list[str]] = {}
        for user_id, row in staff.items():
            for token in (user_id, row.get("person_id"), row.get("employee_no")):
                if token:
                    self.by_token.setdefault(str(token), user_id)
            if row.get("name"):
                names.setdefault(" ".join(row["name"].split()), []).append(user_id)
        self.by_name = {name: users[0] for name, users in names.items() if len(users) == 1}  # only unambiguous names

    def person(self, token: str | None) -> str | None:
        return self.by_token.get(str(token).strip()) if token else None

    def name_of(self, user_id: str | None) -> str | None:
        return (self.staff.get(user_id or "") or {}).get("name")

    def staff_source(self, user_id: str) -> dict | None:
        row = self.staff.get(user_id)
        if not row or not row.get("quote"):
            return None
        return {"source_type": "free_file", "id": row["file"], "transaction_id": None, "unit": "line",
                "locator": str(row["line"]), "quote": row["quote"],
                "statement": f"The staff records list {row['name']} with employee number {row['employee_no']}."}

    def employee_of_entry(self, entry: dict) -> str | None:
        """The employee a payroll or expense entry belongs to, or None when the entry does not say so unambiguously."""
        text = f"{entry.get('memo', '')} {entry.get('document_number', '')}"
        tokens = set(re.findall(r"employee\W+(\d+)", text, flags=re.I))
        if not tokens and any(w in (entry.get("source") or "").lower() for w in PAYROLL_WORDS):
            tokens = set(re.findall(r"(?<!\d)\d{3,}(?!\d)", text))
        users = {self.by_token[t] for t in tokens if t in self.by_token}
        return users.pop() if len(users) == 1 else None


def _source(fact_field: Field) -> dict:
    return {"unit": fact_field.unit, "locator": fact_field.locator, "quote": fact_field.quote or fact_field.value,
            "verification": fact_field.verification}


def _is_none(value: str) -> bool:
    return value.strip().lower() == NONE_RECORDED


def _days(value: str) -> int | None:
    """A number of days out of a terms value such as '30 days', 'net 30' or '5'; None when it is not one."""
    found = re.fullmatch(r"(?:net\s*)?(\d{1,3})(?:\s*days?)?(?:\s*net)?", value.strip().lower())
    return int(found.group(1)) if found else None


def document_facts(document: Document, document_id: str, transaction_id: str, ctx: Context) -> list[Fact]:
    """Everything one document says that code can read literally."""
    if document.status != READ:
        return []
    title = document.title or document.filename
    base = {"document_id": document_id, "filename": document.filename, "document_title": title, "transaction_id": transaction_id}
    facts: list[Fact] = []

    def add(kind: str, code: str, f: Field, statement: str, family: str, person: str | None = None, **detail: Any) -> Fact:
        fact = Fact(type=kind, code=code, label=f.key, value=f.value, statement=statement, family=family, person_id=person,
                    person_name=ctx.name_of(person), detail=detail, **base, **_source(f))
        facts.append(fact)
        return fact

    is_disclosure = any(w in title.lower() for w in DISCLOSURE_WORDS)
    is_register = "register" in title.lower() or is_disclosure
    roles: dict[str, tuple[str, Field]] = {}

    for f in document.fields:
        if f.kind not in ("pair", "cell"):
            continue
        key = norm_key(f.key)
        value = f.value
        # ---- a person named with an ID the staff records know
        named = PERSON_VALUE.match(value)
        user = ctx.person(named.group("token")) if named else None
        if user and f.verification != COPIED and norm_text(named.group("name")) != norm_text(ctx.name_of(user)):
            # a model read this: an ID whose printed name differs from the staff record is a misread, not a person
            add(UNCONFIRMED, "unconfirmed_read", f,
                f"{title}: the read shows '{value}' under '{f.key}', but the staff records list this ID as "
                f"{ctx.name_of(user)}. The read is not trusted and carries no weight.", UNCONFIRMED,
                would_be="person_in_role", why="the printed name does not fit the ID in the staff records")
            continue
        if user:
            if key in MESSAGE_KEYS:
                pass  # handled with the message below
            elif is_disclosure and f.kind == "cell":
                add("register", "interest_disclosed", f,
                    f"{title}: an entry is on file for {ctx.name_of(user)} ({f.key}: {value}).", REGISTER, user)
            else:
                roles.setdefault(key, (user, f))
                passive = key in PASSIVE_ROLE_KEYS
                add("person_in_role", "person_in_passive_role" if passive else "person_in_role", f,
                    f"{title} names {ctx.name_of(user)} under '{f.key}'.",
                    REGISTER if is_register else REFERENCE if passive else ACTING, user, role=f.key)
        elif value in ctx.by_name and key not in MESSAGE_KEYS:
            user = ctx.by_name[value]
            context = f"{f.section} {f.key}".lower()
            owner = any(w in context for w in OWNERSHIP_WORDS)
            where = f"'{f.section}' / '{f.key}'" if f.kind == "cell" and f.section else f"'{f.key}'"
            add("person_named", "person_named_as_owner" if owner else "person_named_by_name", f,
                f"{title} carries the name {value} under {where}; the staff records list one employee of exactly this name.",
                IDENTITY if owner else REFERENCE, user, matched_by="name", section=f.section)
        # ---- references
        for found in ctx.entry_pattern.finditer(value):
            add("entry_ref", "entry_ref", f, f"{title} refers to ledger entry {found.group(0)} under '{f.key}'.", REFERENCE,
                entry=found.group(0))
        if "account" in key and ACCOUNT_VALUE.match(value):
            add("account_ref", "account_ref", f, f"{title} gives account {value} under '{f.key}'.", REFERENCE, account=value,
                row=f.row, table=f.table)
        # ---- things read literally
        if "approval route" in key and value.strip().lower() == "override":
            add("control", "approval_route_override", f,
                f"{title} records the approval route as 'override': the entry was approved outside the workflow.", CONTROL)
        if f.kind == "pair" and _is_none(value):
            code = "no_address_on_record" if "address" in key else "no_reason_recorded" if "reason" in key else "none_recorded"
            add("weakness", code, f, f"{title} holds 'None recorded' under '{f.key}'.", CONTROL)
        elif f.kind == "pair" and "adjustment" in key and value.strip() not in ("-", ""):
            add("register", "later_adjustment_recorded", f, f"{title} records a later adjustment under '{f.key}': {value}.", REGISTER)
        if f.kind == "pair" and "leave date" in key and parse_any_date(value):
            add("register", "leave_date_recorded", f, f"{title} records a leave date of {value}.", PERSONNEL,
                leave_date=parse_any_date(value).isoformat())
        if f.kind == "pair" and "duplicate check" in key and "overrid" in key and user and named:
            about = document.get("journal entry")
            add("control", "duplicate_check_overridden", f,
                f"{title}: the duplicate check was overridden by {ctx.name_of(user)}"
                f"{' on ' + about.value if about else ''}.", CONTROL, user, record=about.value if about else None)
        if f.kind == "pair" and key in ("manager", "line manager", "supervisor", "reports to"):
            if _is_none(value) or value.strip() in ("-", ""):
                add("control", "no_manager_recorded", f, f"{title} records no manager for this employee ('{value}').", PERSONNEL)
            else:
                add("register", "manager_recorded", f, f"{title} records a manager: {value}.", PERSONNEL)
        if "account entered" in key and user and named:
            add("control", "payee_account_entered_by", f,
                f"{title}: the payee's account was entered by {ctx.name_of(user)} ('{f.key}').", CONTROL, user)
        if ("payment terms" in key or key.startswith("terms")) and (days := _days(value)) is not None:
            add("register", "payment_terms_stated", f, f"{title} states payment terms of {days} days ('{f.key}': {value}).",
                REGISTER, days=days)

    # ---- who did what on this one document
    prepared, approved, recorded = roles.get("prepared by"), roles.get("approved by"), roles.get("approval recorded by")
    for fact in facts:
        if fact.code == "approval_route_override":
            actor = recorded or approved
            if actor:
                fact.person_id, fact.person_name = actor[0], ctx.name_of(actor[0])
                fact.statement += f" The approval is recorded by {ctx.name_of(actor[0])}."
    if prepared and approved and prepared[0] == approved[0]:
        add("control", "prepared_and_approved_by_same_person", approved[1],
            f"{title} names {ctx.name_of(approved[0])} both as preparer and as approver.", CONTROL, approved[0])
    if prepared and recorded and prepared[0] == recorded[0]:
        add("control", "approval_recorded_by_preparer", recorded[1],
            f"{title}: the approval was recorded by {ctx.name_of(recorded[0])}, who also prepared the entry.", CONTROL, recorded[0])

    # ---- tables: change history, empty tables, registers
    for number, rows in document.tables().items():
        first = rows[0] if rows else {}
        first_cell = next(iter(first.values()), None)
        if len(rows) == 1 and first_cell is not None and _is_none(first_cell.value):
            what = first_cell.section if first_cell.section and first_cell.section != document.title else first_cell.key
            add("weakness", "empty_table", first_cell, f"{title}: '{what}' holds no entry ('None recorded').", CONTROL,
                table=number, heading=what)
            empty_heading = norm_text(f"{title} {what} {' '.join(norm_key(k) for k in first)}")
            if "adjustment" in empty_heading:
                add("register", "no_later_adjustment_recorded", first_cell,
                    f"{title}: no later adjustment is recorded for this entry ('None recorded').", REGISTER, table=number)
            if any(w in empty_heading for w in TIME_WORDS) or any(w in empty_heading for w in HOUR_WORDS):
                add("control", "no_time_records", first_cell, f"{title}: no time record is on file ('None recorded').", PERSONNEL,
                    table=number)
            filtered = document.get("filter")
            user = ctx.person(filtered.value) if filtered else None
            if is_disclosure and user:
                add("register", "no_disclosure_on_file", first_cell,
                    f"{title}, filtered on {filtered.value}: no entry is on file for {ctx.name_of(user)}.", REGISTER, user)
            continue
        real = [r for r in rows if any(c.value.strip() not in ("-", "") and not _is_none(c.value) for c in r.values())]
        columns = [norm_key(k) for k in first]
        heading = norm_text(f"{first_cell.section if first_cell else ''} {' '.join(columns)}")
        said = lambda r: "; ".join(f"{k}: {c.value}" for k, c in r.items() if c.value.strip() not in ("-", ""))
        if real:
            lead = next(iter(real[0].values()))
            if columns and "adjustment" in columns[0] or "adjustment" in norm_text(first_cell.section if first_cell else ""):
                add("register", "later_adjustment_recorded", lead, f"{title}: a later adjustment is recorded ({said(real[0])}).",
                    REGISTER, table=number)
            if any(w in f"{norm_text(title)} {heading}" for w in ("contract", "agreement")) and any(
                    w in c for c in columns for w in ("contract", "agreement", "reference")):
                add("register", "contract_on_file", lead, f"{title}: an agreement is on file ({said(real[0])}).", REGISTER, table=number)
            if any(w in heading for w in ("hr action", "personnel action")):
                for r in real:
                    text = norm_text(" ".join(c.value for c in r.values()))
                    when = next((d.isoformat() for d in (parse_any_date(c.value) for c in r.values()) if d), None)
                    if any(w in text for w in WITHDRAWN_WORDS):
                        add("register", "resignation_withdrawn_recorded", next(iter(r.values())),
                            f"{title}: a resignation was withdrawn ({said(r)}).", PERSONNEL, effective_on=when)
                    elif any(w in text for w in ("rehire", "re-hire", "reinstat", "returned from leave")):
                        add("register", "rehire_recorded", next(iter(r.values())), f"{title}: a rehire is recorded ({said(r)}).", PERSONNEL,
                            effective_on=when)
                    elif any(w in text for w in ("unpaid leave", "leave of absence", "sabbatical")):
                        add("register", "unpaid_leave_recorded", next(iter(r.values())), f"{title}: a leave is recorded ({said(r)}).", PERSONNEL,
                            effective_on=when)
                    elif any(w in text for w in LEAVING_WORDS):
                        add("register", "termination_recorded", next(iter(r.values())), f"{title}: a leaving is recorded ({said(r)}).", PERSONNEL,
                            effective_on=when)
            # time records: which periods carry hours
            hour_columns = [k for k in first if any(w in norm_key(k) for w in HOUR_WORDS)]
            if hour_columns and (any(w in f"{norm_text(title)} {heading}" for w in TIME_WORDS) or len(hour_columns) >= 1):
                period_column = next((k for k in first if any(w in norm_key(k) for w in ("period", "month", "week", "date"))), next(iter(first)))
                worked: dict[str, dict] = {}
                for r in real:
                    hours = sum((parse_decimal(r[k].value) or 0) for k in hour_columns if k in r)
                    if hours > 0 and period_column in r:
                        worked[norm_text(r[period_column].value)] = {"locator": r[period_column].locator, "quote": r[period_column].quote or r[period_column].value}
                if worked:
                    periods = list(worked)
                    add("register", "time_records_present", lead,
                        f"{title}: time records with hours are on file for {len(periods)} period(s), {periods[0]} to {periods[-1]}.", PERSONNEL,
                        periods=periods, period_rows=worked)
                else:
                    add("control", "no_time_records", lead, f"{title}: the time records carry no hours.", PERSONNEL, table=number)
            if any("new account" in c for c in columns) and not any("remittance" in c for c in columns):
                new_column = next(k for k in first if "new account" in norm_key(k))
                for r in real:
                    add("control", "payroll_bank_changed", r[new_column], f"{title}: the pay account was changed ({said(r)}).", PERSONNEL,
                        new_account=r[new_column].value)
            shown_column = next((k for k in first if "shown to" in norm_key(k)), None)
            if shown_column:
                items = [r[shown_column].value for r in real if shown_column in r]
                add("register", "approval_basis", lead, f"{title}: shown to the approver: {'; '.join(items)}.", REGISTER, items=items)
                if not any(w in norm_text(" ".join(items)) for w in ("contract", "agreement", "invoice", "purchase order", "order")):
                    add("weakness", "approved_without_agreement", lead,
                        f"{title}: nothing shown to the approver was a contract, an agreement, an order or an invoice ({'; '.join(items)}).",
                        CONTROL, items=items)
            if any("remittance account" in c and "new" in c for c in columns):
                add("control", "bank_details_changed", lead, f"{title}: the remittance account was changed ({said(real[0])}).", CONTROL,
                    table=number)
            # expense lines: what was claimed against what the receipt says, and one receipt used twice
            words = {k: norm_key(k).replace(".", "").split() for k in first}
            claimed_col = next((k for k, w in words.items() if "claimed" in w), None)
            receipt_amount = next((k for k, w in words.items() if "receipt" in w and (len(w) == 1 or {"amount", "total", "value"} & set(w))), None)
            receipt_ref = next((k for k, w in words.items() if "receipt" in w and {"no", "number", "ref", "reference", "id"} & set(w)), None)
            seen_receipts: dict[str, Field] = {}
            for r in real:
                if claimed_col and receipt_amount and claimed_col in r and receipt_amount in r:
                    claimed, receipt = parse_decimal(r[claimed_col].value), parse_decimal(r[receipt_amount].value)
                    if claimed is not None and receipt is not None and claimed > receipt:
                        add("control", "claim_exceeds_receipt", r[claimed_col],
                            f"{title}: a line claims {r[claimed_col].value} against a receipt of {r[receipt_amount].value}.", RECEIPT,
                            claimed=str(claimed), receipt=str(receipt), receipt_locator=r[receipt_amount].locator,
                            receipt_quote=r[receipt_amount].quote)
                if receipt_ref and receipt_ref in r and r[receipt_ref].value.strip() not in ("-", ""):
                    number_of_receipt = norm_text(r[receipt_ref].value)
                    if number_of_receipt in seen_receipts:
                        add("control", "same_receipt_claimed_twice", r[receipt_ref],
                            f"{title}: receipt {r[receipt_ref].value} is claimed on two lines.", RECEIPT,
                            first_locator=seen_receipts[number_of_receipt].locator)
                    seen_receipts.setdefault(number_of_receipt, r[receipt_ref])
        for row in rows:
            cells = {norm_key(k): v for k, v in row.items()}
            what, new = cells.get("field"), next((v for k, v in cells.items() if k.startswith("new")), None)
            who = next((v for k, v in cells.items() if k.startswith("changed by") or k == "user"), None)
            if not (what and new and who):
                continue
            named = PERSON_VALUE.match(who.value)
            user = ctx.person(named.group("token")) if named else None
            changed_at = next((v.value for k, v in cells.items() if k.startswith("changed at")), None)
            record_type = norm_text(cells["record type"].value) if "record type" in cells else ""
            if "approv" in what.value.lower() and new.value.lower().startswith("approv"):
                add("control", "approval_set_by", new,
                    f"{title}: {who.value} set '{what.value}' to '{new.value}'.", CONTROL, user, changed_at=changed_at)
            elif "dup" in what.value.lower() and "overrid" in new.value.lower():
                add("control", "duplicate_check_overridden", new,
                    f"{title}: {who.value} set '{what.value}' to '{new.value}'"
                    f"{' on ' + cells['record'].value if 'record' in cells else ''}.", CONTROL, user, changed_at=changed_at,
                    record=cells["record"].value if "record" in cells else None)
            elif any(w in record_type for w in ("payroll", "employee", "personnel", "hr", "people", "staff")) and any(
                    w in what.value.lower() for w in ("status", "bank", "account", "leave", "active")):
                add("control", "payroll_record_changed", new,
                    f"{title}: {who.value} set '{what.value}' to '{new.value}' on a {record_type} record.", CONTROL, user,
                    changed_at=changed_at, record=cells["record"].value if "record" in cells else None)

    # ---- messages: sender, addressee and text stay together
    message: dict[str, Field] = {}

    def close_message() -> None:
        sender = message.get("from")
        text = message.get("text")
        if sender and text:
            named = PERSON_VALUE.match(sender.value)
            user = ctx.person(named.group("token")) if named else None
            add("message", "message", text,
                f"{title}: message from {sender.value} to {message['to'].value if 'to' in message else 'unknown'}"
                f"{' on ' + message['sent'].value if 'sent' in message else ''}: \"{text.value}\"", CORRESPONDENCE, user,
                to=message["to"].value if "to" in message else None, sent=message["sent"].value if "sent" in message else None,
                subject=message["subject"].value if "subject" in message else None)
        message.clear()

    for f in document.fields:
        key = norm_key(f.key)
        if f.kind == "pair" and key == "from":
            close_message()
            message["from"] = f
        elif f.kind == "pair" and key in MESSAGE_KEYS and message:
            message[key] = f
        elif f.kind == "text" and message and "text" not in message:
            message["text"] = f
    close_message()
    return facts


UNCONFIRMED = "unconfirmed"   # type and family of what a vision read shows but nothing confirms
SHOWN_UNCONFIRMED = ("person_in_role", "person_named", "control", "weakness", "register", "link")


def unconfirmed_facts(documents: list[tuple[str, Document]], transaction_id: str, ctx: Context) -> list[Fact]:
    """What the unconfirmed fields of a vision read would say, kept visible and without any weight.

    Such a fact names no person (``person_id`` is empty), has its own type, code and family, and so matches
    nothing the proof looks for. The name it would point at stays readable in the statement.
    """
    out: list[Fact] = []
    for document_id, document in documents:
        loose = document.unconfirmed()
        if not loose:
            continue
        view = Document(path=document.path, filename=document.filename, content_type=document.content_type, status=document.status,
                        title=document.title, fields=loose, reader=document.reader)
        notes = {(f.key, f.value, f.locator): f.note for f in loose}
        for fact in document_facts(view, document_id, transaction_id, ctx):
            if fact.type not in SHOWN_UNCONFIRMED:
                continue
            why = notes.get((fact.label, fact.value, fact.locator)) or "not confirmed by a second read or a ledger amount"
            out.append(Fact(**{**fact.as_dict(), "type": UNCONFIRMED, "code": "unconfirmed_read", "family": UNCONFIRMED,
                               "person_id": None, "verification": "unverified",
                               "detail": {**fact.detail, "would_be": fact.code, "would_point_at": fact.person_name, "why": why},
                               "statement": f"Unconfirmed vision read, no weight ({why}): {fact.statement}"}))
    return out


def answer_facts(documents: Iterable[tuple[str, Document]], transaction_id: str, ctx: Context,
                 extra: list[Fact] | None = None) -> list[Fact]:
    """The facts of all documents behind one entry, plus the cross-checks that need several of them.

    Only fields that are verified count: a vision read's unconfirmed fields are left out of every fact and
    cross-check and are listed separately, visible and weightless (``unconfirmed_facts``).
    """
    everything = list(documents)
    documents = [(document_id, document.trusted()) for document_id, document in everything]
    facts: list[Fact] = []
    for document_id, document in documents:
        facts.extend(document_facts(document, document_id, transaction_id, ctx))
    facts.extend(extra or [])   # ties between a counterparty here and an employee's private details in another answer

    # who prepared the requested entry: the documents say it, else the ledger
    preparer = next((f.person_id for f in facts if f.type == "person_in_role" and norm_key(f.label) == "prepared by"), None)
    if preparer is None:
        preparer = ctx.person((ctx.entries.get(transaction_id) or {}).get("preparer_id"))
    for fact in [f for f in facts if f.code == "approval_set_by"]:
        if fact.person_id and fact.person_id == preparer:
            facts.append(Fact(**{**fact.as_dict(), "code": "approval_set_by_preparer",
                                 "statement": fact.statement + f" {fact.person_name} also prepared the entry."}))
    for fact in [f for f in facts if f.code == "payee_account_entered_by"]:
        if fact.person_id and fact.person_id == preparer:
            facts.append(Fact(**{**fact.as_dict(), "code": "payee_account_entered_by_preparer",
                                 "statement": fact.statement + f" {fact.person_name} also prepared the payment: the payee was set up "
                                                               "and paid by the same person."}))

    # ---- an account that received the requested payment and that an employee was paid on
    by_document: dict[str, list[Fact]] = {}
    for fact in facts:
        by_document.setdefault(fact.document_id, []).append(fact)
    names_on = account_names(documents)
    paid_into: dict[str, Fact] = {}
    for fact in facts:
        if fact.type != "account_ref":
            continue
        label = norm_key(fact.label)
        same_row_entry = any(o.type == "entry_ref" and o.detail.get("entry") == transaction_id and o.locator == fact.locator
                             and fact.detail.get("row") for o in by_document[fact.document_id])
        if "benefici" in label or "payee" in label or "counterparty" in label or "remittance" in label or same_row_entry:
            paid_into.setdefault(fact.value, fact)
    subject_account: dict[str, str] = {}
    for document_id, document in documents:
        mine = by_document.get(document_id, [])
        subject = next((f for f in mine if f.type == "account_ref" and norm_key(f.label) == "account" and not f.detail.get("row")), None)
        if subject is not None:
            subject_account[document_id] = subject.value
        if subject is None or subject.value not in paid_into:
            continue
        for ref in [f for f in mine if f.type == "entry_ref" and f.detail.get("entry") != transaction_id]:
            entry = ctx.entries.get(ref.detail["entry"])
            user = ctx.employee_of_entry(entry) if entry else None
            if not user:
                continue
            row = ctx.staff[user]
            beneficiary = paid_into[subject.value]
            support = [
                {"source_type": "requested_document", "id": beneficiary.document_id, "transaction_id": transaction_id,
                 "unit": beneficiary.unit, "locator": beneficiary.locator, "quote": beneficiary.quote,
                 "statement": f"{beneficiary.document_title}: the payment behind {transaction_id} went to account {subject.value} ('{beneficiary.label}')."},
                {"source_type": "ledger", "id": entry["file"], "transaction_id": entry["entry_number"], "unit": "line",
                 "locator": str(entry["line"]), "quote": entry["quote"],
                 "statement": f"The ledger shows {entry['entry_number']} as '{entry.get('memo', '')}' (source {entry.get('source', '')})."},
            ]
            staff_source = ctx.staff_source(user)
            if staff_source:
                support.append(staff_source)
            # Whose name is the account keyed under? An employee's account is a tie to somebody else only when the
            # payee is supposed to be somebody else. A reimbursement or a salary paid to the named employee is routine.
            names = names_on.get(subject.value, set())
            foreign = sorted(n for n in names if n != norm_text(row["name"]))
            paid = (f"Account {subject.value}, which received the payment behind {transaction_id}, was first paid by "
                    f"{entry['entry_number']} ('{ref.label}' in {ref.document_title}). The ledger shows that entry as "
                    f"'{entry.get('memo', '')}' (source {entry.get('source', '')}), and the staff records list employee "
                    f"{row['employee_no']} as {row['name']}")
            if foreign:
                code, family = "counterparty_account_is_employee_account", IDENTITY
                statement = (f"{paid}: the payee's account is an account this employee is paid on, "
                             f"while the documents key it under the name '{foreign[0]}'.")
            elif names:
                code, family = "payment_to_employees_own_account", REFERENCE
                statement = (f"{paid}. The documents key the account under this employee's own name: "
                             "a payment to the named person, not a tie to somebody else.")
            else:
                code, family = "employee_account_without_payee_name", REFERENCE
                statement = (f"{paid}. No document names the payee of this account, so nothing shows that it was meant "
                             "to belong to somebody else.")
            facts.append(Fact(
                type="link", code=code, label=ref.label, value=ref.value, statement=statement,
                family=family, person_id=user, person_name=row["name"], document_id=ref.document_id, filename=ref.filename,
                document_title=ref.document_title, transaction_id=transaction_id, unit=ref.unit, locator=ref.locator,
                quote=ref.quote, support=support, detail={"account": subject.value, "entry": entry["entry_number"],
                                                          "names_on_account": sorted(names)}))

    # ---- the holder of an account is the tie to a counterparty only if the account is keyed under another name
    for fact in facts:
        if fact.code != "person_named_as_owner" or fact.document_id not in subject_account:
            continue
        if not any(w in norm_key(fact.label) for w in ("holder", "account")):
            continue
        others = {n for n in names_on.get(subject_account[fact.document_id], set()) if n != norm_text(fact.value)}
        if not others:
            fact.code, fact.family = "account_holder_is_named_payee", REFERENCE
            fact.statement += " The account is keyed under this same name: the holder is the named payee."

    facts.extend(cross_checks(documents, facts, transaction_id, ctx, paid_into))
    facts.extend(unconfirmed_facts(everything, transaction_id, ctx))
    return facts


def account_names(documents: list[tuple[str, Document]]) -> dict[str, set[str]]:
    """For every account number in the documents, the names it is keyed under (payee, holder, beneficiary, counterparty)."""
    def is_name_key(key: str) -> bool:
        return key in NAME_ON_ACCOUNT_KEYS or "payee name" in key

    def clean(value: str) -> str:
        named = PERSON_VALUE.match(value)
        return norm_text(named.group("name") if named else value)

    out: dict[str, set[str]] = {}
    for _, document in documents:
        if document.status != READ:
            continue
        pairs = [f for f in document.fields if f.kind == "pair"]
        accounts = [(norm_key(f.key), f.value) for f in pairs if "account" in norm_key(f.key) and ACCOUNT_VALUE.match(f.value)]
        names = [(norm_key(f.key), f.value) for f in pairs if is_name_key(norm_key(f.key)) and not _is_none(f.value)]
        for account_key, account in accounts:
            for name_key, name in names:
                if account_key == "account" or account_key.split()[0] == name_key.split()[0]:
                    out.setdefault(account, set()).add(clean(name))
        for rows in document.tables().values():
            for row in rows:
                cells = {norm_key(k): v.value for k, v in row.items()}
                held = [v for k, v in cells.items() if "account" in k and ACCOUNT_VALUE.match(v)]
                named = [v for k, v in cells.items() if is_name_key(k) and v.strip() not in ("-", "") and not _is_none(v)]
                for account in held:
                    for name in named:
                        out.setdefault(account, set()).add(clean(name))
    return out


def counterparties(documents: list[tuple[str, Document]], ctx: Context) -> tuple[set[str], set[str]]:
    """Names and IDs of the counterparty the documents are about (supplier, payee, beneficiary), lower-cased."""
    names: set[str] = set()
    ids: set[str] = set()
    for _, document in documents:
        if document.status != READ:
            continue
        about_party = any(w in document.title.lower() for w in ("supplier", "vendor", "payee"))
        for f in document.fields:
            if f.kind not in ("pair", "cell"):
                continue
            key, value = norm_key(f.key), f.value.strip()
            if not value or value == "-" or _is_none(value) or parse_any_date(value) or ACCOUNT_VALUE.match(value):
                continue
            wanted = any(w in key for w in COUNTERPARTY_KEYS) or (about_party and key in ("name", "number"))
            if not wanted or any(w in key for w in ("address", "account", "invoice", "contract", "category", "terms", " by", " on")):
                continue
            named = PERSON_VALUE.match(value)
            if named:
                if ctx.person(named.group("token")):
                    continue                                   # an employee, not a counterparty
                names.add(norm_text(named.group("name")))
                ids.add(named.group("token").lower())
            elif value in ctx.by_name:
                continue
            elif re.fullmatch(r"[A-Za-z]+[-_]?\d+", value):
                ids.add(value.lower())
            elif re.search(r"[A-Za-z]{3}", value):
                names.add(norm_text(value))
    return names, ids


def cross_checks(documents: list[tuple[str, Document]], facts: list[Fact], transaction_id: str, ctx: Context,
                 paid_into: dict[str, Fact]) -> list[Fact]:
    """Facts that need several documents, the ledger or a free register. Each cites what it rests on."""
    out: list[Fact] = []

    def fields(test) -> list[tuple[str, Document, Field]]:
        return [(document_id, document, f) for document_id, document in documents if document.status == READ
                for f in document.fields if f.kind in ("pair", "cell") and test(norm_key(f.key), f)]

    def from_field(document_id: str, document: Document, f: Field, kind: str, code: str, statement: str, family: str,
                   person: str | None = None, **detail: Any) -> Fact:
        return Fact(type=kind, code=code, label=f.key, value=f.value, statement=statement, family=family, person_id=person,
                    person_name=ctx.name_of(person), document_id=document_id, filename=document.filename,
                    document_title=document.title or document.filename, transaction_id=transaction_id, detail=detail, **_source(f))

    # ---- the payment went to an account that is not the one in the supplier's master data
    remittance = {f.value for _, _, f in fields(lambda k, f: "remittance account" in k and "new" not in k and ACCOUNT_VALUE.match(f.value))}
    if remittance:
        for document_id, document, f in fields(lambda k, f: "benefici" in k and "account" in k and ACCOUNT_VALUE.match(f.value)):
            if f.value in remittance:
                continue
            keyed = document.get("beneficiary account keyed manually by")
            named = PERSON_VALUE.match(keyed.value) if keyed else None
            user = ctx.person(named.group("token")) if named else None
            out.append(from_field(document_id, document, f, "control", "payment_to_other_account",
                                  f"{document.title or document.filename}: the payment went to account {f.value}, which is not the "
                                  f"remittance account in the supplier's master data ({', '.join(sorted(remittance))})"
                                  f"{'; keyed manually by ' + keyed.value if user else ''}.", CONTROL, user,
                                  account=f.value, remittance=sorted(remittance)))

    # ---- a counterparty address that is the address of an employee or of somebody in the employee's household
    personal: dict[str, tuple[str, str, Document, Field]] = {}
    for document_id, document in documents:
        if document.status != READ:
            continue
        owner = next((ctx.person(f.value) for f in document.pairs() if norm_key(f.key) in ("person id", "employee number", "employee no")
                      and ctx.person(f.value)), None)
        if not owner:
            continue
        for f in document.fields:
            if f.kind in ("pair", "cell") and "address" in norm_key(f.key) and len(norm_text(f.value)) > 8 and not _is_none(f.value):
                personal.setdefault(norm_text(f.value), (owner, document_id, document, f))
    if personal:
        for document_id, document, f in fields(lambda k, f: "address" in k and norm_text(f.value) in personal):
            owner, personal_id, personal_document, personal_field = personal[norm_text(f.value)]
            if personal_id == document_id:
                continue
            is_party = any(w in f"{document.title} {f.key}".lower() for w in ("payee", "supplier", "vendor", "registry", "registered", "holder", "keyed"))
            names = {n for names in account_names([(document_id, document)]).values() for n in names}
            if not is_party or norm_text(ctx.name_of(owner)) in names:
                continue
            fact = from_field(document_id, document, f, "link", "counterparty_address_is_employee_address",
                              f"{document.title or document.filename} gives the address '{f.value}' under '{f.key}'; the same address stands "
                              f"under '{personal_field.key}' in {personal_document.title or personal_document.filename} of {ctx.name_of(owner)}.",
                              IDENTITY, owner, address=f.value)
            fact.support = [{"source_type": "requested_document", "id": personal_id, "transaction_id": transaction_id,
                             "unit": personal_field.unit, "locator": personal_field.locator, "quote": personal_field.quote or personal_field.value,
                             "statement": f"{personal_document.title or personal_document.filename}: '{personal_field.key}' is '{personal_field.value}'."}]
            out.append(fact)

    # ---- pay after a recorded leave date
    entry = ctx.entries.get(transaction_id) or {}
    paid_on = parse_any_date(entry.get("posting_date"))
    rehired = any(f.code in ("rehire_recorded", "unpaid_leave_recorded") for f in facts)
    for leave in [f for f in facts if f.code == "leave_date_recorded"]:
        left = parse_any_date(leave.detail.get("leave_date"))
        if not (left and paid_on and left < paid_on):
            continue
        support = []
        if entry.get("quote"):
            support.append({"source_type": "ledger", "id": entry["file"], "transaction_id": entry["entry_number"], "unit": "line",
                            "locator": str(entry["line"]), "quote": entry["quote"],
                            "statement": f"The ledger posts {entry['entry_number']} on {entry.get('posting_date', '')}: '{entry.get('memo', '')}'."})
        out.append(Fact(**{**leave.as_dict(), "type": "control", "code": "paid_after_leave_date", "family": PERSONNEL, "support": support,
                           "statement": f"{leave.document_title} records a leave date of {leave.value}; the pay behind {transaction_id} "
                                        f"was posted on {paid_on.isoformat()}, after it"
                                        f"{'' if not rehired else ' (a rehire or leave is recorded as well)'}.",
                           "detail": {"leave_date": left.isoformat(), "paid_on": paid_on.isoformat()}}))
        for change in [f for f in facts if f.code == "payroll_record_changed" and f.person_id]:
            changed = parse_any_date(change.detail.get("changed_at"))
            if changed and changed > left:
                out.append(Fact(**{**change.as_dict(), "code": "payroll_record_changed_after_leave",
                                   "statement": change.statement + f" This was after the recorded leave date {left.isoformat()}."}))

    # ---- paid on the contract terms, or well before them
    terms = [f for f in facts if f.code == "payment_terms_stated" and isinstance(f.detail.get("days"), int)]
    if terms:
        shortest = min(terms, key=lambda f: f.detail["days"])
        days = shortest.detail["days"]
        first_date = lambda *keys: next((d for _, _, f in fields(lambda k, f: k in keys) if (d := parse_any_date(f.value))), None)
        invoiced, paid = first_date("invoice date"), first_date("payment date", "value date", "paid on")
        told = {"terms_days": days, "invoice_date": invoiced.isoformat() if invoiced else None, "payment_date": paid.isoformat() if paid else None}
        if invoiced and paid:
            after = (paid - invoiced).days
            early_by = days - after
            if early_by <= EARLY_TOLERANCE_DAYS:
                out.append(Fact(**{**shortest.as_dict(), "code": "paid_on_contract_terms", "detail": {**told, "days_after_invoice": after},
                                   "statement": f"{shortest.document_title} states payment terms of {days} days; the invoice of {invoiced.isoformat()} "
                                                f"was paid on {paid.isoformat()}, {after} day(s) after its date"
                                                f"{', ' + str(early_by) + ' day(s) before it was due' if early_by > 0 else ''}: on the contract terms."}))
            else:
                out.append(Fact(**{**shortest.as_dict(), "type": "weakness", "code": "paid_well_before_terms", "family": CONTROL,
                                   "detail": {**told, "days_after_invoice": after, "early_by": early_by},
                                   "statement": f"{shortest.document_title} states payment terms of {days} days; the invoice of {invoiced.isoformat()} "
                                                f"was paid on {paid.isoformat()}, {early_by} days before it was due."}))
        elif days <= SHORT_TERMS_DAYS:
            out.append(Fact(**{**shortest.as_dict(), "code": "paid_on_contract_terms", "detail": told,
                               "statement": f"{shortest.document_title} states payment terms of {days} days: paying within days is on the "
                                            "contract terms for this supplier."}))

    # ---- the pay period of the requested entry against the time records, and whose name the pay account is keyed under
    entry = ctx.entries.get(transaction_id) or {}
    paid_on = parse_any_date(entry.get("posting_date"))
    period_field = next((f for _, _, f in fields(lambda k, f: k in ("pay period", "period") and f.kind == "pair")), None)
    period = norm_text(period_field.value) if period_field else (paid_on.strftime("%Y-%m") if paid_on else None)
    for records in [f for f in facts if f.code == "time_records_present"]:
        if not period:
            continue
        row = (records.detail.get("period_rows") or {}).get(period)
        if row:
            out.append(Fact(**{**records.as_dict(), "code": "time_record_for_pay_period", "locator": row["locator"], "quote": row["quote"],
                               "detail": {"period": period},
                               "statement": f"{records.document_title}: hours are recorded for the pay period {period} of {transaction_id}."}))
        else:
            out.append(Fact(**{**records.as_dict(), "type": "control", "code": "no_time_record_for_pay_period", "detail": {"period": period},
                               "statement": f"{records.document_title}: no hours are recorded for the pay period {period} of {transaction_id}, "
                                            f"although other periods carry hours."}))
    subject_user = next((ctx.person(f.value) for _, document in documents if document.status == READ for f in document.pairs()
                         if norm_key(f.key) in ("person id", "employee number", "employee no") and ctx.person(f.value)), None)
    if subject_user:
        names_on = account_names(documents)
        own = norm_text(ctx.name_of(subject_user))
        for _, document, f in fields(lambda k, f: k in ("paid to account", "payroll account", "pay account") and ACCOUNT_VALUE.match(f.value)):
            names = names_on.get(f.value, set())
            others = sorted(n for n in names if n != own)
            if others:
                holder = next((u for u in (ctx.by_name.get(n.title()) for n in others) if u), None)
                holder = holder or next((u for u, row in ctx.staff.items() if norm_text(row.get("name")) in others), None)
                fact = Fact(type="link" if holder else "control", code="pay_account_held_by_other", label=f.key, value=f.value,
                            statement=f"{document.title or document.filename}: the pay of {ctx.name_of(subject_user)} goes to account {f.value}, "
                                      f"which the documents key under the name '{others[0]}'.",
                            family=IDENTITY if holder else PERSONNEL, person_id=holder, person_name=ctx.name_of(holder),
                            document_id=next(i for i, d in documents if d is document), filename=document.filename,
                            document_title=document.title or document.filename, transaction_id=transaction_id,
                            detail={"account": f.value, "names_on_account": sorted(names)}, **_source(f))
                out.append(fact)
                break

    # ---- the free register of disclosed interests
    register = ctx.disclosures
    if register and register.get("files"):
        names, ids = counterparties(documents, ctx)
        onboarded = min((d for d in (parse_any_date(f.value) for _, _, f in fields(lambda k, f: "onboarded on" in k)) if d), default=None)
        matching = [r for r in register["rows"] if disclosure_matches(r, names, ids)]
        tied = list(dict.fromkeys(f.person_id for f in facts + out if f.family == IDENTITY and f.person_id))

        def register_fact(code: str, statement: str, row: dict | None, person: str | None, **detail: Any) -> Fact:
            info = register["files"][0] if row is None else next(f for f in register["files"] if f["file"] == row["file"])
            return Fact(type="register", code=code, label="register entry" if row else "register searched in full",
                        value=row["quote"] if row else info["header_quote"], statement=statement, family=REGISTER, person_id=person,
                        person_name=ctx.name_of(person), document_id=info["file"], filename=info["file"], document_title=info["title"],
                        transaction_id=transaction_id, unit="line", locator=str(row["line"] if row else info["header_line"]),
                        quote=row["quote"] if row else info["header_quote"], detail=detail, source_type="free_file")

        for row in matching:
            if row["user"] in tied:
                continue                                      # told below, with the onboarding date
            who = ctx.name_of(row["user"]) or row["employee"]
            out.append(register_fact("related_party_disclosed",
                                     f"{row['title']} ({row['file']}, line {row['line']}): {who} declared on {row['filed_on'] or 'an unknown date'}: "
                                     f"{row['nature'] or 'an interest'}{' in ' + row['supplier'] if row['supplier'] not in ('', '-') else ''}.",
                                     row, row["user"], filed_on=row["filed_on"]))
        for user in tied:
            mine = sorted((r for r in matching if r["user"] == user), key=lambda r: r["filed_on"] or "9999")
            who = ctx.name_of(user)
            if mine:
                row = mine[0]
                filed = parse_any_date(row["filed_on"])
                late = bool(filed and onboarded and filed > onboarded)
                when = (f"after the onboarding date {onboarded.isoformat()}" if late else
                        f"on or before the onboarding date {onboarded.isoformat()}" if filed and onboarded else
                        "no onboarding date is on file to compare it with")
                out.append(register_fact("interest_disclosed_late" if late else "interest_disclosed",
                                         f"{row['title']} ({row['file']}, line {row['line']}): an entry is on file for {who}, filed on "
                                         f"{row['filed_on'] or 'an unknown date'}, {when}"
                                         f"{' (' + row['supplier'] + ')' if row['supplier'] not in ('', '-') else ''}.",
                                         row, user, filed_on=row["filed_on"], onboarded_on=onboarded.isoformat() if onboarded else None))
            else:
                total = len(register["rows"])
                about = ", ".join(sorted(names))[:160] or "this counterparty"
                out.append(register_fact("no_disclosure_in_register",
                                         f"{register['files'][0]['title']} ({', '.join(f['file'] for f in register['files'])}) was searched "
                                         f"in full ({total} entr{'y' if total == 1 else 'ies'}): it holds no declaration by {who} for {about}.",
                                         None, user, rows_searched=total))
    return out


PERSONNEL_TITLE_WORDS = ("personnel", "employee file", "staff file", "hr file", "employee record")


def _owner_of(document: Document, ctx: Context) -> str | None:
    """The employee a document is about (it carries their person ID or employee number as a field), else None."""
    return next((ctx.person(f.value) for f in document.pairs()
                 if norm_key(f.key) in ("person id", "employee number", "employee no") and ctx.person(f.value)), None)


def private_details(stored: list[tuple[str, list[tuple[str, Document]]]], ctx: Context) -> list[dict]:
    """What the personnel files on disk say about employees' private side: home address, accounts, household members."""
    out: list[dict] = []

    def note(user: str, kind: str, f: Field, tid: str, document_id: str, document: Document, **more: Any) -> None:
        out.append({"user": user, "kind": kind, "value": norm_text(f.value), "raw": f.value, "label": f.key, "transaction_id": tid,
                    "document_id": document_id, "title": document.title or document.filename, "unit": f.unit, "locator": f.locator,
                    "quote": f.quote or f.value, **more})

    for tid, documents in stored:
        for document_id, document in documents:
            if document.status != READ or not any(w in norm_text(document.title) for w in PERSONNEL_TITLE_WORDS):
                continue
            owner = _owner_of(document, ctx)
            if not owner:
                continue
            for f in document.pairs():
                key = norm_key(f.key)
                if _is_none(f.value) or f.value.strip() in ("", "-"):
                    continue
                if "address" in key and len(norm_text(f.value)) > 8:
                    note(owner, "address", f, tid, document_id, document)
                elif "account" in key and ACCOUNT_VALUE.match(f.value):
                    note(owner, "account", f, tid, document_id, document)
            for rows in document.tables().values():
                first = rows[0] if rows else {}
                first_cell = next(iter(first.values()), None)
                columns = [norm_key(k) for k in first]
                heading = norm_text(f"{first_cell.section if first_cell else ''} {' '.join(columns)}")
                if not (any(w in heading for w in HOUSEHOLD_WORDS) or "relationship" in columns):
                    continue
                for r in rows:
                    cells = {norm_key(k): v for k, v in r.items()}
                    name = cells.get("contact") or cells.get("name")
                    relation = cells.get("relationship")
                    if name is None or _is_none(name.value) or name.value.strip() in ("", "-"):
                        continue
                    note(owner, "household_name", name, tid, document_id, document, relation=relation.value if relation else "")
                    address = next((v for k, v in cells.items() if "address" in k), None)
                    if address is not None and len(norm_text(address.value)) > 8 and not _is_none(address.value):
                        note(owner, "household_address", address, tid, document_id, document, relation=relation.value if relation else "",
                             of=name.value)
    return out


def counterparty_details(documents: list[tuple[str, Document]], ctx: Context) -> list[dict]:
    """Names, owners, addresses and accounts of the counterparties in the documents behind one entry."""
    out: list[dict] = []
    for document_id, document in documents:
        if document.status != READ or _owner_of(document, ctx):
            continue                                        # a document about an employee is not about a counterparty
        title = norm_text(document.title)
        about_party = any(w in title for w in ("supplier", "vendor", "payee", "registry", "bank details", "account holder", "customer"))
        own_names = {norm_text(PERSON_VALUE.match(f.value).group("name") if PERSON_VALUE.match(f.value) else f.value)
                     for f in document.pairs() if any(k in norm_key(f.key) for k in ("payee name", "account holder", "entity", "beneficiary name"))}

        def note(kind: str, f: Field, **more: Any) -> None:
            out.append({"kind": kind, "value": norm_text(f.value), "raw": f.value, "label": f.key, "document_id": document_id,
                        "document": document, "title": document.title or document.filename, "names": own_names, "field": f, **more})

        for f in document.fields:
            if f.kind not in ("pair", "cell") or _is_none(f.value) or f.value.strip() in ("", "-"):
                continue
            key = norm_key(f.key)
            section = norm_text(f.section)
            if "address" in key and len(norm_text(f.value)) > 8 and (about_party or any(w in key for w in ("registered", "keyed", "holder", "invoicing"))):
                note("address", f)
            elif "account" in key and ACCOUNT_VALUE.match(f.value) and (about_party or any(w in key for w in ("benefici", "remittance", "payee"))):
                note("account", f)
            elif f.kind == "cell" and key == "name" and any(w in section for w in OWNER_TABLE_WORDS):
                note("owner_name", f, role=f.section)
    return out


def entity_ties(stored: list[tuple[str, list[tuple[str, Document]]]], ctx: Context) -> dict[str, list[Fact]]:
    """Ties between a counterparty and an employee, found across ALL documents on disk.

    A tie is stated whenever one of an employee's private details (home address, pay or expense account, a household
    member or that member's address, all from a personnel file) equals a detail of a counterparty (registered or keyed
    address, account, an owner, member, partner or officer). The two documents usually come from different requests:
    the personnel file arrives with the employee's own payroll or expense entries. Each tie cites both quotes.
    Returns the facts per transaction ID of the answer that holds the counterparty's document.
    """
    private = private_details(stored, ctx)
    if not private:
        return {}
    by_value: dict[tuple[str, str], list[dict]] = {}
    for item in private:
        group = {"address": "address", "household_address": "address", "account": "account", "household_name": "name"}[item["kind"]]
        by_value.setdefault((group, item["value"]), []).append(item)
    out: dict[str, list[Fact]] = {}
    seen: set[tuple] = set()
    for tid, documents in stored:
        for detail in counterparty_details(documents, ctx):
            group = {"address": "address", "account": "account", "owner_name": "name"}[detail["kind"]]
            for mine in by_value.get((group, detail["value"]), []):
                user = mine["user"]
                if norm_text(ctx.name_of(user)) in detail["names"]:
                    continue                                 # the employee's own account or address, keyed under their own name
                key = (tid, detail["document_id"], group, detail["value"], user, mine["kind"])
                if key in seen:
                    continue
                seen.add(key)
                who = ctx.name_of(user)
                if mine["kind"] == "household_name":
                    code = "counterparty_owner_is_household_member"
                    told = (f"{detail['title']} names {detail['raw']} under '{detail.get('role') or detail['label']}'; the personnel file of {who} "
                            f"lists {mine['raw']} as {mine.get('relation') or 'a household member'}.")
                elif mine["kind"] == "household_address":
                    code = "counterparty_address_is_household_address"
                    told = (f"{detail['title']} gives the address '{detail['raw']}' under '{detail['label']}'; the personnel file of {who} "
                            f"lists the same address for {mine.get('of') or 'a household member'} ({mine.get('relation') or 'household'}).")
                elif mine["kind"] == "address":
                    code = "counterparty_address_is_employee_address"
                    told = (f"{detail['title']} gives the address '{detail['raw']}' under '{detail['label']}'; the same address is the "
                            f"'{mine['label']}' in the personnel file of {who}.")
                else:
                    code = "counterparty_account_is_employee_account"
                    told = (f"{detail['title']} gives account {detail['raw']} under '{detail['label']}'; the same account is the "
                            f"'{mine['label']}' in the personnel file of {who}.")
                f = detail["field"]
                fact = Fact(type="link", code=code, label=f.key, value=f.value, statement=told, family=IDENTITY, person_id=user,
                            person_name=who, document_id=detail["document_id"], filename=detail["document"].filename,
                            document_title=detail["title"], transaction_id=tid, detail={"matched": mine["kind"], "value": detail["raw"]},
                            **_source(f))
                fact.support = [{"source_type": "requested_document", "id": mine["document_id"], "transaction_id": mine["transaction_id"],
                                 "unit": mine["unit"], "locator": mine["locator"], "quote": mine["quote"],
                                 "statement": f"{mine['title']} of {who}: '{mine['label']}' is '{mine['raw']}'."}]
                staff_source = ctx.staff_source(user)
                if staff_source:
                    fact.support.append(staff_source)
                out.setdefault(tid, []).append(fact)
    return out


def latest_personal_entries(ledger_path: Path | None, staff: dict[str, dict], users: set[str]) -> dict[str, dict]:
    """For each wanted employee the most recent payroll (else expense) entry in the ledger file.

    The documents behind such an entry include the employee's personnel file (home address, accounts, household),
    which is what decides a tie between that person and a payee. One pass over the ledger file, no database.
    """
    from engine.parse import open_text

    wanted = {str(staff[u]["employee_no"]): u for u in users if u in staff and staff[u].get("employee_no")}
    if not wanted or ledger_path is None or not Path(ledger_path).exists():
        return {}
    token = re.compile(r"(?<![A-Za-z0-9])(" + "|".join(re.escape(n) for n in wanted) + r")(?![A-Za-z0-9])")
    found: dict[str, dict] = {}
    with open_text(ledger_path) as fh:
        reader = csv.reader(fh)
        header = [snake(h) for h in next(reader, [])]
        index = lambda *words: next((i for i, h in enumerate(header) if all(w in h for w in words)), None)
        entry_col = index("entry", "number") if index("entry", "number") is not None else 0
        memo_col = index("memo") if index("memo") is not None else index("descr")
        doc_col, source_col, date_col = index("document"), index("source"), index("date")
        for row in reader:
            text = " ".join(row[i] for i in (memo_col, doc_col) if i is not None and i < len(row))
            hit = token.search(text)
            if not hit:
                continue
            source = row[source_col] if source_col is not None and source_col < len(row) else ""
            payroll = any(w in f"{source} {text}".lower() for w in ("payroll", "payslip", "salar", "wage"))
            user = wanted[hit.group(1)]
            current = found.get(user)
            if current is None or payroll or not current["payroll"]:
                found[user] = {"entry_number": row[entry_col], "memo": row[memo_col] if memo_col is not None else "", "source": source,
                               "posting_date": row[date_col] if date_col is not None and date_col < len(row) else "", "payroll": payroll}
    return found


def disclosure_matches(row: dict, names: set[str], ids: set[str]) -> bool:
    """Does one register entry speak about this counterparty? By ID, by name, or by the name inside the free text."""
    supplier, supplier_id, nature = norm_text(row.get("supplier")), norm_text(row.get("supplier_id")), norm_text(row.get("nature"))
    if supplier_id and supplier_id in ids:
        return True
    if supplier and supplier != "-" and supplier in names:
        return True
    return any(len(name) >= 5 and name in nature for name in names)


def load_disclosures(records_dir: Path | str | None, staff: dict[str, dict]) -> dict | None:
    """The free register of disclosed interests, read from the record files: every row with its file, line and text.

    Returns None when no such register is among the records (then nothing can be said about declarations).
    """
    if not records_dir or not Path(records_dir).is_dir():
        return None
    by_token: dict[str, str] = {}
    for user_id, row in staff.items():
        for token in (user_id, row.get("person_id"), row.get("employee_no")):
            if token:
                by_token.setdefault(str(token), user_id)
    files, rows = [], []
    for path in sorted(Path(records_dir).rglob("*.csv")):
        try:
            raw = path.read_bytes()
        except OSError:
            continue
        if not any(w in raw[:400].decode("utf-8-sig", errors="replace").lower() for w in DISCLOSURE_WORDS):
            continue
        text = raw.decode("utf-8-sig", errors="replace")
        record = parse_record_csv(text)
        lines = text.split("\n")
        line_text = lambda n: lines[n - 1].rstrip("\r") if 0 < n <= len(lines) else ""
        header = [norm_key(h) for h in record.header]
        if not header:
            continue
        title = next((value for _, key, value in record.meta if norm_key(key) == "record"), path.stem)
        relative = path.relative_to(records_dir).as_posix()
        if not any(w in f"{title} {relative}".lower() for w in DISCLOSURE_WORDS):
            continue                                          # the words stood somewhere else in the file, e.g. in an index
        column = lambda *words, exclude=(): next((i for i, h in enumerate(header) if all(w in h for w in words)
                                                  and not any(x in h for x in exclude)), None)
        person_col = max(range(len(header)), key=lambda i: sum(
            1 for _, cells in record.rows if i < len(cells) and (m := PERSON_VALUE.match(cells[i].strip())) and m.group("token") in by_token))
        date_col = column("filed") if column("filed") is not None else column("date")
        id_col = column("supplier", "id") if column("supplier", "id") is not None else column(" id")
        name_col = column("supplier", exclude=("id",))
        if name_col is None:
            name_col = column("vendor", exclude=("id",)) if column("vendor", exclude=("id",)) is not None else column("company")
        nature_col = column("nature") if column("nature") is not None else len(header) - 1
        cell = lambda cells, i: cells[i].strip() if i is not None and i < len(cells) else ""
        count = 0
        for line, cells in record.rows:
            if not any(c.strip() and c.strip() != "-" for c in cells) or cell(cells, 0).lower() == NONE_RECORDED:
                continue
            named = PERSON_VALUE.match(cell(cells, person_col))
            filed = parse_any_date(cell(cells, date_col))
            rows.append({"file": relative, "title": title, "line": line, "quote": line_text(line),
                         "user": by_token.get(named.group("token")) if named else None, "employee": cell(cells, person_col),
                         "supplier": cell(cells, name_col), "supplier_id": cell(cells, id_col),
                         "filed_on": filed.isoformat() if filed else None, "nature": cell(cells, nature_col)})
            count += 1
        files.append({"file": relative, "title": title, "header_line": record.header_line, "header_quote": line_text(record.header_line),
                      "rows": count})
    return {"files": files, "rows": rows} if files else None


def referenced_entries(documents: Iterable[Document], pattern: re.Pattern) -> set[str]:
    """Every entry number that stands anywhere in the documents (to look them up in the ledger once)."""
    found: set[str] = set()
    for document in documents:
        for f in document.fields:
            found.update(m.group(0) for m in pattern.finditer(f.value))
    return found


# ---- the ledger file, read directly (no database) -------------------------------------------

def lookup_entries(ledger_path: Path, wanted: set[str], dataset_dir: Path | None = None) -> dict[str, dict]:
    """First line of each wanted entry: physical line, verbatim text and the columns found by tolerant name."""
    from engine.parse import open_text  # not the loader: this also runs inside the cockpit, which has no database

    if not wanted or ledger_path is None or not Path(ledger_path).exists():
        return {}
    out: dict[str, dict] = {}
    with open_text(ledger_path) as fh:
        reader = csv.reader(fh)
        header = [snake(h) for h in next(reader, [])]

        def column(*words: str, exclude: tuple[str, ...] = ()) -> int | None:
            for index, name in enumerate(header):
                if all(w in name for w in words) and not any(x in name for x in exclude):
                    return index
            return None

        entry_col = column("entry", "number")
        if entry_col is None:
            entry_col = column("entry") or 0
        columns = {"source": column("source"), "memo": column("memo") if column("memo") is not None else column("descr"),
                   "document_number": column("document"), "posting_date": column("date"),
                   "preparer_id": column("preparer", "id"), "approver_id": column("approver", "id"),
                   "preparer": column("preparer", exclude=("id",)), "approver": column("approver", exclude=("id",))}
        for row in reader:
            if len(row) > entry_col and row[entry_col] in wanted and row[entry_col] not in out:
                out[row[entry_col]] = {"entry_number": row[entry_col], "line": reader.line_num,
                                       **{k: (row[i] if i is not None and i < len(row) else "") for k, i in columns.items()}}
                if len(out) == len(wanted):
                    break
    lines = {info["line"]: number for number, info in out.items()}
    relative = str(Path(ledger_path).relative_to(dataset_dir)) if dataset_dir else Path(ledger_path).name
    with open_text(ledger_path) as fh:
        last = max(lines) if lines else 0
        for number, text in enumerate(fh, start=1):
            if number in lines:
                out[lines[number]].update(quote=text.rstrip("\r\n"), file=relative)
            if number >= last:
                break
    return {k: v for k, v in out.items() if k in v.get("quote", "")}  # an entry whose line does not resolve is not cited
