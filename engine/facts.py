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
from pathlib import Path
from typing import Any, Iterable

from engine.documents import READ, Document, Field, norm_key
from engine.parse import snake

PERSON_VALUE = re.compile(r"^(?P<name>[^()]+?)\s*\((?P<token>[^()\s]+)\)$")
ACCOUNT_VALUE = re.compile(r"^[A-Z]{2,8}[-_ ]?\d{5,}$")
NONE_RECORDED = "none recorded"
MESSAGE_KEYS = {"from", "to", "cc", "sent", "subject"}
OWNERSHIP_WORDS = ("member", "owner", "shareholder", "holder", "holding", "director", "officer", "manager", "partner",
                   "proprietor", "signatory", "beneficial")
DISCLOSURE_WORDS = ("disclos", "outside interest", "conflict of interest")
PAYROLL_WORDS = ("payroll", "salar", "wage", "expense")

# what a fact is about, for the question "do two independent sources agree?"
ACTING, IDENTITY, REGISTER, CORRESPONDENCE, CONTROL, REFERENCE = "acting", "identity", "register", "correspondence", "control", "reference"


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
                 entry_pattern: re.Pattern | None = None) -> None:
        self.staff = staff
        self.entries = entries or {}
        self.entry_pattern = entry_pattern or re.compile(r"(?!x)x")  # matches nothing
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
    return {"unit": fact_field.unit, "locator": fact_field.locator, "quote": fact_field.quote or fact_field.value}


def _is_none(value: str) -> bool:
    return value.strip().lower() == NONE_RECORDED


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
        if user:
            if key in MESSAGE_KEYS:
                pass  # handled with the message below
            elif is_disclosure and f.kind == "cell":
                add("register", "interest_disclosed", f,
                    f"{title}: an entry is on file for {ctx.name_of(user)} ({f.key}: {value}).", REGISTER, user)
            else:
                roles.setdefault(key, (user, f))
                add("person_in_role", "person_in_role", f,
                    f"{title} names {ctx.name_of(user)} under '{f.key}'.", REGISTER if is_register else ACTING, user, role=f.key)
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
            filtered = document.get("filter")
            user = ctx.person(filtered.value) if filtered else None
            if is_disclosure and user:
                add("register", "no_disclosure_on_file", first_cell,
                    f"{title}, filtered on {filtered.value}: no entry is on file for {ctx.name_of(user)}.", REGISTER, user)
            continue
        for row in rows:
            cells = {norm_key(k): v for k, v in row.items()}
            what, new = cells.get("field"), next((v for k, v in cells.items() if k.startswith("new")), None)
            who = next((v for k, v in cells.items() if k.startswith("changed by") or k == "user"), None)
            if what and new and who and "approv" in what.value.lower() and new.value.lower().startswith("approv"):
                named = PERSON_VALUE.match(who.value)
                user = ctx.person(named.group("token")) if named else None
                add("control", "approval_set_by", new,
                    f"{title}: {who.value} set '{what.value}' to '{new.value}'.", CONTROL, user,
                    changed_at=next((v.value for k, v in cells.items() if k.startswith("changed at")), None))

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


def answer_facts(documents: Iterable[tuple[str, Document]], transaction_id: str, ctx: Context) -> list[Fact]:
    """The facts of all documents behind one entry, plus the cross-checks that need several of them."""
    documents = list(documents)
    facts: list[Fact] = []
    for document_id, document in documents:
        facts.extend(document_facts(document, document_id, transaction_id, ctx))

    # who prepared the requested entry: the documents say it, else the ledger
    preparer = next((f.person_id for f in facts if f.type == "person_in_role" and norm_key(f.label) == "prepared by"), None)
    if preparer is None:
        preparer = ctx.person((ctx.entries.get(transaction_id) or {}).get("preparer_id"))
    for fact in [f for f in facts if f.code == "approval_set_by"]:
        if fact.person_id and fact.person_id == preparer:
            facts.append(Fact(**{**fact.as_dict(), "code": "approval_set_by_preparer",
                                 "statement": fact.statement + f" {fact.person_name} also prepared the entry."}))

    # ---- an account that received the requested payment and that an employee was paid on
    by_document: dict[str, list[Fact]] = {}
    for fact in facts:
        by_document.setdefault(fact.document_id, []).append(fact)
    paid_into: dict[str, Fact] = {}
    for fact in facts:
        if fact.type != "account_ref":
            continue
        label = norm_key(fact.label)
        same_row_entry = any(o.type == "entry_ref" and o.detail.get("entry") == transaction_id and o.locator == fact.locator
                             and fact.detail.get("row") for o in by_document[fact.document_id])
        if "benefici" in label or "payee" in label or "counterparty" in label or "remittance" in label or same_row_entry:
            paid_into.setdefault(fact.value, fact)
    for document_id, document in documents:
        mine = by_document.get(document_id, [])
        subject = next((f for f in mine if f.type == "account_ref" and norm_key(f.label) == "account" and not f.detail.get("row")), None)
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
            facts.append(Fact(
                type="link", code="counterparty_account_is_employee_account", label=ref.label, value=ref.value,
                statement=(f"Account {subject.value}, which received the payment behind {transaction_id}, was first paid by "
                           f"{entry['entry_number']} ('{ref.label}' in {ref.document_title}). The ledger shows that entry as "
                           f"'{entry.get('memo', '')}' (source {entry.get('source', '')}), and the staff records list employee "
                           f"{row['employee_no']} as {row['name']}: the payee's account is an account this employee is paid on."),
                family=IDENTITY, person_id=user, person_name=row["name"], document_id=ref.document_id, filename=ref.filename,
                document_title=ref.document_title, transaction_id=transaction_id, unit=ref.unit, locator=ref.locator,
                quote=ref.quote, support=support, detail={"account": subject.value, "entry": entry["entry_number"]}))
    return facts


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
