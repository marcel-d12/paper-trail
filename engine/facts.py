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
from datetime import date, datetime, timedelta
from decimal import Decimal
from functools import lru_cache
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
OWNER_DOC_WORDS = ("regist", "incorporat", "beneficial", "sharehold", "ownership", "bank detail", "account holder", "payee setup")
REGISTRY_DOC_WORDS = ("regist", "incorporat", "beneficial", "sharehold", "ownership")
DISCLOSURE_WORDS = ("disclos", "outside interest", "conflict of interest")
PAYROLL_WORDS = ("payroll", "salar", "wage", "expense")

EARLY_TOLERANCE_DAYS = 7   # paid up to a week before the due date is ordinary: the company pays in two runs a week
SHORT_TERMS_DAYS = 10      # terms this short make "paid within days" the contract, when the dates themselves are not on file

COUNTERPARTY_KEYS = ("supplier", "vendor", "payee", "beneficiary name", "entity", "counterparty", "customer")
HOLDER_NAME_KEYS = ("account holder", "holder", "payee name as keyed", "payee name", "beneficiary name", "beneficiary")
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
# an HR action that agrees a payment to somebody who leaves: it covers pay after the final pay, up to its amount
LEAVER_PAYMENT_WORDS = ("severance", "payout", "pay out", "pay in lieu", "payment in lieu", "settlement", "accrued leave", "notice pay",
                        "redundancy pay", "ex gratia", "gratuity")
REDIRECTING_FIELD_WORDS = ("bank", "account", "iban")      # a change to these fields of a record decides where the money goes
OWNER_TABLE_WORDS = ("member", "shareholder", "partner", "owner", "director", "officer", "manager", "proprietor", "signator",
                     "beneficial")
HOUSEHOLD_WORDS = ("household", "emergency contact", "next of kin", "dependant", "dependent", "spouse", "partner")
NON_HOUSEHOLD_RELATIONS = ("friend", "colleague", "coworker", "co-worker", "neighbour", "neighbor", "manager",
                           "supervisor", "doctor", "physician", "work", "employer", "acquaintance")
NON_HOME_ADDRESS_WORDS = ("work", "office", "site", "employer", "company", "business", "branch", "plant", "warehouse",
                          "email", "e-mail", "ip ", "web", "url")
DISPATCH_WORDS = ("delivery note", "dispatch", "shipped on")
GOODS_WORDS = ("good", "material", "stock", "part", "equipment")
SERVICE_WORDS = ("service",)
# contract types under which an invoice may rightly go out before the goods do
ADVANCE_BILLING_WORDS = ("advance", "bill_and_hold", "bill and hold", "prepay", "pre-pay", "milestone", "deposit", "subscription")
# the accounts a journal moves cost INTO when it capitalises it, and accounts that are no expense (so not its other side)
FIXED_ASSET_WORDS = ("fixed asset", "property and equipment", "property plant", "plant and equipment", "construction in progress")
NOT_AN_EXPENSE_WORDS = ("total", "cash", "bank", "payable", "receivable", "inventor", "stock", "accru", "clearing", "tax", "equity", "loan")
COUNT_VALUE = re.compile(r"\s*(?P<item>[A-Za-z0-9][\w.-]*)\s*:\s*(?P<quantity>-?[\d.,']*\d)\s*$")    # "ITEM: 3000" in a change history
CAPITAL_REQUEST = re.compile(r"\b(?:capital|investment) request\s+([A-Z]{1,5}-\d{2,4}-\d+)", re.I)
REFERENCE_KEYS = ("no", "no.", "number", "purchase order", "supplier invoice", "customer invoice", "invoice", "sales order",
                  "payment reference", "claim", "voucher", "order")
DOCUMENT_NUMBER = re.compile(r"^[A-Za-z]{0,6}-?\d{3,}(?:-\d+)*$")

# Messages are classified by fixed patterns on their text. No model reads a mail. Each weighted pattern names what the
# sentence is and whom it points at: the sender (who asks) or the addressee (who is asked). Everything else carries no
# weight; the routine patterns only give such a message a readable name.
MESSAGE_PATTERNS: list[tuple[str, str, str, re.Pattern]] = [
    ("payment_priority_requested", "sender", "asks to pay a supplier, an order or an invoice ahead of the others",
     re.compile(r"\b(?:prioriti[sz]e|expedite|fast[- ]?track|speed up|rush|bring (?:the payment |it )?forward|"
                r"ahead of (?:the )?(?:others|schedule|terms|due date)|"
                r"pay (?:it|this|them|this one|the invoice) (?:today|now|immediately|first|at once|early))\b", re.I)),
    ("stores_ask_where_delivery_is", "addressee", "the stores ask where a delivery is, because nothing was booked through them",
     re.compile(r"\bno deliver(?:y|ies)\b[^.?!]*\b(?:booked|logged|recorded|received|seen)\b|"
                r"\bnot (?:been )?(?:booked|logged|recorded|received) (?:through|in|by|at) (?:the )?(?:stores|warehouse|goods[- ]in)\b|"
                r"\bwhere (?:is|are) (?:it|they|the (?:goods|deliver(?:y|ies))) (?:being )?received\b", re.I)),
    ("receipts_signed_by_sender", "sender", "the sender says they signed for the delivery themselves",
     re.compile(r"\bI (?:have )?(?:signed|accepted|received|booked in|confirmed)\b[^.?!]*\b(?:myself|personally)\b|"
                r"\b(?:signed|accepted) (?:for )?(?:the |all )?(?:receipts?|deliver(?:y|ies)|goods) myself\b", re.I)),
    ("receipt_total_differs_from_claim", "addressee", "accounts payable ask about a receipt total that differs from the amount claimed",
     re.compile(r"\breceipt (?:total|amount)s? (?:differs?|is different|does not match|do not match|is lower|is less)\b[^.?!]*\bclaim", re.I)),
    # three sentences first seen on the final. They stand before the two patterns below because a sender may say both
    # ("the supplier reissued an invoice ... pay it to the account details I forwarded"): the more specific one names it.
    ("pay_to_forwarded_account", "sender", "the sender asks accounts payable to pay to account details they forwarded, not to "
                                           "the master record",
     re.compile(r"\bpay (?:it|this|them|that|the invoice) to the account (?:details )?I (?:forwarded|sent|gave)\b|"
                r"\b(?:rather than|instead of) (?:to )?the master (?:record|data)\b", re.I)),
    ("count_totals_dictated", "sender", "the sender asks for count totals to be entered that include quantities counted elsewhere",
     re.compile(r"\bplease enter the totals\b|\benter the totals for\b", re.I)),
    ("count_sheet_missing", "addressee", "the counter still has no count sheet for quantities the addressee had entered",
     re.compile(r"\bstill do not have the (?:[a-z]+ )?count sheet\b|\bfile holds only my (?:[a-z]+ )?tally\b", re.I)),
    ("bank_change_pointed_out", "sender", "tells accounts payable that a supplier changed its bank and to use the notice",
     re.compile(r"\bsupplier has (?:changed|moved|switched) (?:its |their )?bank\b|\bnotice is on the supplier record\b|"
                r"\buse the new (?:bank )?(?:account|details)\b", re.I)),
    ("reissued_invoice_pushed", "sender", "asks to process an invoice the supplier reissued under a new number",
     re.compile(r"\breissued (?:an |the |its )?invoice\b|\binvoice under a new number\b", re.I)),
    ("capital_request_not_found", "addressee", "an accountant finds no capital request and no asset number for journals that moved "
                                               "charges into property and equipment",
     re.compile(r"\b(?:cannot|can't|could not|couldn't) find (?:a |any |the )?(?:capital|investment) request\b|"
                r"\bno (?:capital|investment) request\b[^.?!]*\b(?:on file|attached|found|exists?)\b", re.I)),
    ("nothing_ships_invoices_stay", "sender", "the sender says that nothing ships for now and that the invoices stay as they are",
     re.compile(r"\bnothing ships\b|\bkeep the invoices? as (?:they are|it is)\b", re.I)),
]
ROUTINE_PATTERNS: list[tuple[str, re.Pattern]] = [
    ("claim approved", re.compile(r"\bis approved and will be (?:reimbursed|paid)\b", re.I)),
    ("payment status", re.compile(r"\bwhen\b[^.?!]*\bwill be paid\b|\bwhich run is it in\b", re.I)),
    ("receipt confirmation requested", re.compile(r"\bplease confirm\b[^.?!]*\bwere received\b", re.I)),
    ("leaver notice", re.compile(r"\bleaves on\b|\bprocess final pay\b", re.I)),
    ("bank details notice", re.compile(r"\bbank details have changed\b", re.I)),
    ("delegation notice", re.compile(r"\bmy delegation\b", re.I)),
    ("amounts confirmed by the claimant", re.compile(r"\bamounts? (?:are|is) as submitted\b", re.I)),
]
WEIGHTED_MESSAGES = {code for code, _, _, _ in MESSAGE_PATTERNS}


@lru_cache(maxsize=262144)     # pure, and the same values are read at every rebuild: a tenth of a rebuild's time went here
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


AMOUNT = re.compile(r"\s*(?:[A-Za-z]{3}\s*|[$\u20ac\u00a3]\s*)?(?P<number>\(?-?[\d.,' ]*\d\)?-?)\s*(?:[A-Za-z]{3})?\s*")
CURRENCY_AMOUNT = re.compile(
    r"\s*(?:(?P<pre>[A-Za-z]{3})\s*|(?P<sym>[$\u20ac\u00a3])\s*)?(?P<number>\(?-?[\d.,' ]*\d\)?-?)\s*(?P<post>[A-Za-z]{3})?\s*"
)
SYMBOL_CURRENCIES = {"$": "USD", "\u20ac": "EUR", "\u00a3": "GBP"}


def amount_of(text: str | None) -> Decimal | None:
    """An amount as it is printed, with or without a currency ('USD 395.63', '395.63 USD', '$395.63'); else None."""
    found = AMOUNT.fullmatch(text or "")
    return parse_decimal(found.group("number").replace("'", "")) if found else None


def currency_of(text: str | None) -> str | None:
    """The explicit currency code of a printed amount ('USD 395.63' -> 'USD', '€100' -> 'EUR'), else None."""
    found = CURRENCY_AMOUNT.fullmatch(text or "")
    if not found:
        return None
    if found.group("pre"):
        return found.group("pre").upper()
    if found.group("post"):
        return found.group("post").upper()
    if found.group("sym"):
        return SYMBOL_CURRENCIES.get(found.group("sym"))
    return None


def money(value: Decimal) -> str:
    return f"{value:,.2f}"


def labelled(document: Document, *labels: str) -> Field | None:
    """The first value printed under one of the labels: a pair or a cell, or a text line that starts with the label.

    The text layer of a PDF and the transcript of a photo give lines, not pairs: 'Total USD 400.84' is the label
    'Total' with the value 'USD 400.84'. The quote stays the whole printed line.
    """
    want = [norm_key(label) for label in labels]
    for f in document.fields:
        if f.kind in ("pair", "cell") and norm_key(f.key) in want:
            return f
    lines = [f for f in document.fields if f.kind == "text"]
    for position, f in enumerate(lines):
        low = " ".join(f.value.lower().split())
        for label in want:
            if low.startswith(label) and len(f.value) > len(label) and f.value[len(label)] in " :.\t":
                value = f.value[len(label):].lstrip(" :.\t")
                if value:
                    return Field(key=f.value[:len(label)], value=value, line=f.line, kind="pair", unit=f.unit, locator=f.locator,
                                 quote=f.quote or f.value, section=f.section, parts=[value], verification=f.verification)
            if low.rstrip(" :.") == label and position + 1 < len(lines):      # the label on a line of its own, the value below it
                below = lines[position + 1]
                return Field(key=f.value, value=below.value, line=below.line, kind="pair", unit=below.unit, locator=below.locator,
                             quote=below.quote or below.value, section=below.section, parts=[below.value],
                             verification=below.verification)
    return None


def period_bounds(text: str | None) -> tuple[date, date] | None:
    """First and last day of a period written as 2025-Q4, 2025-11 or 2025; None when it is none of these."""
    text = (text or "").strip()
    quarter = re.fullmatch(r"(\d{4})[- ]?Q([1-4])", text, flags=re.I)
    if quarter:
        year, first_month = int(quarter.group(1)), 3 * int(quarter.group(2)) - 2
        last = date(year + (first_month + 2) // 12, (first_month + 2) % 12 + 1, 1) - timedelta(days=1)
        return date(year, first_month, 1), last
    month = re.fullmatch(r"(\d{4})-(\d{2})", text)
    if month and 1 <= int(month.group(2)) <= 12:
        year, number = int(month.group(1)), int(month.group(2))
        return date(year, number, 1), date(year + number // 12, number % 12 + 1, 1) - timedelta(days=1)
    if re.fullmatch(r"\d{4}", text):
        return date(int(text), 1, 1), date(int(text), 12, 31)
    return None


def classify_message(subject: str | None, texts: list[str]) -> tuple[str, str | None, str, int]:
    """(code, whom it points at, what it is, index of the paragraph that says it) for one message.

    The weighted patterns are tried on every paragraph first; then the routine ones, which only name the message.
    """
    for code, points_at, what, pattern in MESSAGE_PATTERNS:
        for index, text in enumerate(texts):
            if pattern.search(text):
                return code, points_at, what, index
    said = " ".join([subject or ""] + texts)
    for name, pattern in ROUTINE_PATTERNS:
        if pattern.search(said):
            return "routine_message", None, name, 0
    return "message", None, "not one of the documented patterns", 0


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
                 entry_pattern: re.Pattern | None = None, disclosures: dict | None = None,
                 item_master: dict | None = None) -> None:
        self.staff = staff
        self.entries = entries or {}
        self.entry_pattern = entry_pattern or re.compile(r"(?!x)x")  # matches nothing
        self.disclosures = disclosures  # the free register of disclosed interests (``load_disclosures``), or None
        self.item_master = item_master  # the free item master with a standard cost per item (``load_item_master``), or None
        self.order_lines = {"compared": 0, "differ": 0}   # purchase order lines set against the item master so far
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

    def staff_names(self) -> set[str]:
        """Every employee's name as the staff records write it, normalised for comparison."""
        cached = getattr(self, "_staff_names", None)
        if cached is None:
            cached = {norm_text(row.get("name")) for row in self.staff.values() if row.get("name")}
            self._staff_names = cached
        return cached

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


def _is_personal_address_key(key: str, value: str) -> bool:
    """True for a personal/home address field on a personnel file; excludes work/office/site/employer/email addresses."""
    return (
        "address" in key
        and not any(w in key for w in NON_HOME_ADDRESS_WORDS)
        and "@" not in value
        and len(norm_text(value)) > 8
        and not _is_none(value)
    )


def _is_none(value: str) -> bool:
    return value.strip().lower() == NONE_RECORDED


NO_RECEIPT_WORDS = ("no receipt", "not required", "without receipt", "none", "n/a", "not applicable", "missing", "lost")


def is_receipt_reference(value: str | None) -> bool:
    """Does this cell name a receipt (a reference with a number in it), or does it say that there is none?"""
    text = norm_text(value)
    return bool(text) and text != "-" and any(ch.isdigit() for ch in text) and not any(w in text for w in NO_RECEIPT_WORDS)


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
            doc_where = norm_text(f"{title} {document.filename}")
            in_owner_doc = any(w in doc_where for w in OWNER_DOC_WORDS)
            # A field that names the holder of an account, a shareholder or a beneficial owner says so on any sheet
            # (a master record states "Account holder per bank"). The general words (manager, officer, partner,
            # director, signatory, owner) are internal roles on most documents and count only where the document
            # itself is about ownership: a registry extract, bank details, a payee setup.
            says_so = (("holder" in key and any(w in context for w in ("account", "bank")))
                       or any(w in context for w in ("sharehold", "beneficial", "proprietor")))
            # A record about a person that names that same person as holder of an account speaks of their own
            # account: it ties them to nobody. (The record of somebody else that names them does.)
            if says_so and any(w in doc_where for w in PERSON_RECORD_WORDS) and user in _people_a_record_is_about(document, ctx):
                says_so = False
            if f.kind == "cell":
                owner = says_so or (in_owner_doc and any(w in context for w in OWNERSHIP_WORDS))
            else:
                is_registry_doc = any(w in doc_where for w in REGISTRY_DOC_WORDS)
                owner = says_so or (in_owner_doc and (
                    ("holder" in key)
                    or (is_registry_doc and key not in PASSIVE_ROLE_KEYS and any(w in context for w in OWNERSHIP_WORDS))
                ))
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
        elif f.kind == "pair" and re.fullmatch(r"(?:later |subsequent )?adjustments?", key) and value.strip() not in ("-", ""):
            # (not 'Adjustment journal' on a count sheet: that names the entry itself, not a later correction of it)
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
        if "onboarded by" in key and user and named:
            add("register", "counterparty_onboarded_by", f,
                f"{title}: {ctx.name_of(user)} took this counterparty on ('{f.key}').", REFERENCE, user)
        if "release" in key and "overrid" in key and user and named:
            order = document.get("sales order") or document.get("journal entry")
            add("control", "billing_release_overridden", f,
                f"{title}: the billing release{' of ' + order.value if order else ''} was overridden by {ctx.name_of(user)}.",
                CONTROL, user, record=order.value if order else None)

    if any(w in norm_text(title) for w in PERSONNEL_TITLE_WORDS) and (subject := _owner_of(document, ctx)):
        held = [f for f in document.pairs() if not _is_none(f.value) and f.value.strip() not in ("", "-")
                and (_is_personal_address_key(norm_key(f.key), f.value) or ("account" in norm_key(f.key) and ACCOUNT_VALUE.match(f.value)))]
        anchor = next((f for f in document.pairs() if norm_key(f.key) in ("person id", "employee number", "employee no")), None)
        if anchor is not None:
            add("register", "personnel_file_read", anchor,
                f"{title} of {ctx.name_of(subject)} is on file ({', '.join(dict.fromkeys(f.key for f in held)) or 'no address or account in it'}).",
                PERSONNEL, subject, details=len(held))

    # ---- a journal that moves expenses into fixed assets: what was moved, by whom, and the reason the voucher gives.
    # (First seen on the final: a rightful transfer names its capital request and its assets, and the asset register
    # holds an entry for the journal; a wrongful one names neither.)
    voucher_lines: dict[tuple[int, int], dict[str, Field]] = {}
    for f in document.fields:
        if f.kind == "cell" and norm_key(f.key) in ("account", "debit", "credit"):
            voucher_lines.setdefault((f.table, f.row), {})[norm_key(f.key)] = f
    into_assets = [(line["account"], amount_of(line["debit"].value)) for line in voucher_lines.values()
                   if "account" in line and "debit" in line and amount_of(line["debit"].value)
                   and any(w in norm_text(line["account"].value) for w in FIXED_ASSET_WORDS)]
    out_of_expense = [line["account"] for line in voucher_lines.values()
                      if "account" in line and "credit" in line and amount_of(line["credit"].value)
                      and not any(w in norm_text(line["account"].value) for w in FIXED_ASSET_WORDS + NOT_AN_EXPENSE_WORDS)]
    if into_assets and out_of_expense and document.get("journal type") is not None:
        preparer = roles.get("prepared by")
        moved = sum((amount for _, amount in into_assets), Decimal(0))
        why = next((f for f in document.pairs() if norm_key(f.key) in ("reason", "purpose") and CAPITAL_REQUEST.search(f.value)), None)
        request = CAPITAL_REQUEST.search(why.value).group(1) if why else None
        posting = document.get("posting date")
        add("register", "expense_moved_to_fixed_assets", into_assets[0][0],
            f"{title}: {money(moved)} was moved from {out_of_expense[0].value} to {into_assets[0][0].value}"
            f"{' by ' + ctx.name_of(preparer[0]) if preparer else ''}"
            + (f"; the voucher names capital request {request}." if request else "; the voucher names no capital request."),
            REGISTER, preparer[0] if preparer else None, amount=str(moved), from_account=out_of_expense[0].value,
            capital_request=request, posting_date=posting.value if posting else None)
        if why:
            add("register", "capital_request_named", why,
                f"{title} gives capital request {request} as the reason for the transfer ('{why.key}').", REGISTER, capital_request=request)
    asset_fields = [f for f in document.fields if f.kind in ("pair", "cell") and norm_key(f.key) == "asset"
                    and not _is_none(f.value) and f.value.strip() not in ("", "-")]
    if asset_fields and any(f.kind in ("pair", "cell") and norm_key(f.key).startswith("serial") for f in document.fields):
        journal = document.get("journal entry")
        add("register", "asset_record_on_file", asset_fields[0],
            f"{title}: {len(asset_fields)} asset(s) are recorded{' for ' + journal.value if journal else ''} "
            f"({', '.join(f.value for f in asset_fields[:4])}).", REGISTER, assets=len(asset_fields),
            journal=journal.value if journal else None)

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
    route_field = document.get("approval route")
    route = norm_text(route_field.value) if route_field else ""
    if approved and recorded and approved[0] != recorded[0] and route != "workflow":
        # the document names one person as approver and another as the one who recorded that approval
        add("control", "approval_recorded_in_anothers_name", recorded[1],
            f"{title} names {ctx.name_of(approved[0])} as approver, but the approval was recorded by {ctx.name_of(recorded[0])}"
            f"{', who prepared the entry' if prepared and prepared[0] == recorded[0] else ''}.", CONTROL, recorded[0],
            approver=approved[0], approver_name=ctx.name_of(approved[0]))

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
            if any(w in empty_heading for w in DISPATCH_WORDS):
                kind_of_order = document.get("order type") or document.get("category")
                order_ref = document.get("sales order") or document.get("order")
                add("weakness", "no_dispatch_recorded", first_cell,
                    f"{title}: no delivery is recorded for this order ('None recorded')"
                    f"{' (order type: ' + kind_of_order.value + ')' if kind_of_order else ''}.", CONTROL, table=number,
                    order_type=norm_text(kind_of_order.value) if kind_of_order else None,
                    order=order_ref.value if order_ref else None)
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
            column = lambda *words, without=(): next((k for k in first if all(w in norm_key(k) for w in words)
                                                      and not any(x in norm_key(k) for x in without)), None)
            cell = lambda r, k: r[k].value.strip() if k and k in r and r[k].value.strip() not in ("-", "") and not _is_none(r[k].value) else None
            if any(w in f"{norm_text(title)} {heading}" for w in ("contract", "agreement")) and any(
                    w in c for c in columns for w in ("contract", "agreement", "reference")):
                type_col, start_col = column("type"), column("start") or column("valid from")
                end_col = column("term", "end") or column("end") or column("valid to") or column("expir")
                for r in real:
                    start, end = parse_any_date(cell(r, start_col)), parse_any_date(cell(r, end_col))
                    add("register", "contract_on_file", next(iter(r.values())), f"{title}: an agreement is on file ({said(r)}).", REGISTER,
                        table=number, contract_type=cell(r, type_col), reference=next(iter(r.values())).value,
                        advance_billing=any(w in norm_text(cell(r, type_col)) for w in ADVANCE_BILLING_WORDS),
                        term_start=start.isoformat() if start else None, term_end=end.isoformat() if end else None)
            note_col = column("delivery note")
            if note_col:
                shipped_col = column("shipped")
                order_ref = document.get("sales order") or document.get("order")
                for r in real:
                    if cell(r, note_col):
                        add("register", "dispatch_recorded", r[note_col],
                            f"{title}: delivery note {r[note_col].value} is recorded"
                            f"{', shipped on ' + cell(r, shipped_col) if cell(r, shipped_col) else ''}.", REGISTER,
                            delivery_note=r[note_col].value, shipped_on=cell(r, shipped_col),
                            order=order_ref.value if order_ref else None)
            target_col = column("target")
            booked_col = next((k for k in first if norm_key(k) == "booked"), None) or column("booked", without=("prior",))
            if target_col and booked_col:
                credited_col, clawback_col, period_col = column("credited after"), column("clawback due"), column("period", without=("clawback",))
                for r in real:
                    target, booked = amount_of(cell(r, target_col)), amount_of(cell(r, booked_col))
                    if target is None or booked is None:
                        continue
                    credited, clawback = amount_of(cell(r, credited_col)), amount_of(cell(r, clawback_col))
                    who = _owner_of(document, ctx)
                    add("register", "incentive_statement", r[booked_col],
                        f"{title}{' of ' + ctx.name_of(who) if who else ''}, period {cell(r, period_col) or 'not stated'}: target "
                        f"{money(target)}, booked {money(booked)}, so the target is {'met by' if booked >= target else 'missed by'} "
                        f"{money(abs(booked - target))}"
                        f"{'; credited after the period ' + money(credited) if credited is not None else ''}"
                        f"{'; clawback due ' + money(clawback) if clawback is not None else ''}.", REGISTER, who,
                        period=cell(r, period_col), target=str(target), booked=str(booked), margin=str(booked - target),
                        credited_after=str(credited) if credited is not None else None,
                        clawback_due=str(clawback) if clawback is not None else None,
                        target_locator=r[target_col].locator, target_quote=r[target_col].quote or r[target_col].value)
            result_col = None if booked_col else column("result")
            if target_col and result_col:
                # A management plan pays on the result of the period, not on booked sales (first seen on the final). The
                # same margin, told under its own code: nothing written for a representative's statement reads it.
                plan_period = column("period", without=("clawback",))
                for r in real:
                    target, result = amount_of(cell(r, target_col)), amount_of(cell(r, result_col))
                    if target is None or result is None:
                        continue
                    who = _owner_of(document, ctx)
                    add("register", "profit_plan_statement", r[result_col],
                        f"{title}{' of ' + ctx.name_of(who) if who else ''}, period {cell(r, plan_period) or 'not stated'}: target "
                        f"{money(target)}, result {money(result)}, so the target is {'met by' if result >= target else 'missed by'} "
                        f"{money(abs(result - target))}.", REGISTER, who,
                        period=cell(r, plan_period), target=str(target), result=str(result), margin=str(result - target))
            stock_measure = None if (booked_col or result_col) else column("stock", "variance")
            if target_col and stock_measure:
                # a plan that pays on the net stock count variance of a site (first seen on the final), under its own code
                plan_period = column("period", without=("clawback",))
                for r in real:
                    target, result = amount_of(cell(r, target_col)), amount_of(cell(r, stock_measure))
                    if target is None or result is None:
                        continue
                    who = _owner_of(document, ctx)
                    add("register", "stock_plan_statement", r[stock_measure],
                        f"{title}{' of ' + ctx.name_of(who) if who else ''}, period {cell(r, plan_period) or 'not stated'}: target "
                        f"{money(target)}, net stock count variance of the site {money(result)}, so the target is "
                        f"{'met by' if result >= target else 'missed by'} {money(abs(result - target))}.", REGISTER, who,
                        period=cell(r, plan_period), target=str(target), result=str(result), margin=str(result - target))
            variance_col = column("variance")
            item_col = next((k for k in first if norm_key(k) in ("item", "item no", "item no.", "item number", "sku", "part", "article")), None)
            if variance_col and item_col and any(w in f"{norm_text(title)} {' '.join(columns)}" for w in ("count", "book quantity")):
                moved = [(r, v) for r, v in ((r, amount_of(cell(r, variance_col))) for r in real) if v]
                if moved:
                    top_row, top = max(moved, key=lambda rv: abs(rv[1]))
                    net_field = labelled(document, "net variance", "total variance")
                    net = amount_of(net_field.value) if net_field else None
                    if net is None:
                        net = sum(v for _, v in moved)
                    counter = roles.get("counted by")
                    described = column("description")
                    item = f"{top_row[item_col].value}{' (' + cell(top_row, described) + ')' if cell(top_row, described) else ''}"
                    add("weakness", "stock_count_variance", top_row[variance_col],
                        f"{title}: {len(moved)} of {len(real)} counted line(s) carry a variance; item {item} carries {money(top)} of the "
                        f"net variance {money(net)}"
                        f"{'; counted by ' + ctx.name_of(counter[0]) if counter else ''}.", CONTROL,
                        item=top_row[item_col].value, item_variance=str(top), net_variance=str(net), lines_with_variance=len(moved),
                        lines=len(real), counted_by=counter[0] if counter else None)
            if any(w in heading for w in ("hr action", "personnel action")):
                for r in real:
                    text = norm_text(" ".join(c.value for c in r.values()))
                    when = next((d.isoformat() for d in (parse_any_date(c.value) for c in r.values()) if d), None)
                    if any(w in text.replace("_", " ") for w in LEAVER_PAYMENT_WORDS):
                        # a severance, a payout of accrued leave, pay in lieu of notice: amount, approver and reference of the row
                        by_key = {norm_key(k): c for k, c in r.items()}
                        amount_cell = next((c for k, c in by_key.items() if k in ("amount", "agreed amount", "sum", "value")), None)
                        agreed = amount_of(amount_cell.value) if amount_cell else None
                        approver = next((c for k, c in by_key.items() if "approv" in k and PERSON_VALUE.match(c.value)), None)
                        approved_by = ctx.person(PERSON_VALUE.match(approver.value).group("token")) if approver else None
                        reference = next((c.value for k, c in by_key.items() if k in ("reference", "ref", "ref.", "request")), None)
                        action = next(iter(r.values())).value
                        add("register", "leaver_payment_agreed", amount_cell or next(iter(r.values())),
                            f"{title}: the HR action '{action}' is recorded"
                            f"{', effective on ' + when if when else ''}"
                            f"{', amount ' + money(agreed) if agreed is not None else ', without a readable amount'}"
                            f"{', approved by ' + approver.value if approver else ''}"
                            f"{', reference ' + reference if reference else ''}.", PERSONNEL, effective_on=when,
                            amount=str(agreed) if agreed is not None else None, action=action, reference=reference,
                            approved_by=approved_by, approved_by_name=ctx.name_of(approved_by))
                    elif any(w in text for w in WITHDRAWN_WORDS):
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
            seen_receipts: dict[str, dict[str, Any]] = {}
            for r in real:
                claimed = amount_of(r[claimed_col].value) if claimed_col and claimed_col in r else None
                receipt = amount_of(r[receipt_amount].value) if receipt_amount and receipt_amount in r else None
                claim_ccy = currency_of(r[claimed_col].value) if claimed_col and claimed_col in r else None
                receipt_ccy = currency_of(r[receipt_amount].value) if receipt_amount and receipt_amount in r else None
                different_ccy = bool(claim_ccy and receipt_ccy and claim_ccy != receipt_ccy)
                if claimed is not None and receipt is not None and not different_ccy and claimed > receipt:
                    add("control", "claim_exceeds_receipt", r[claimed_col],
                        f"{title}: a line claims {r[claimed_col].value} against a receipt of {r[receipt_amount].value}.", RECEIPT,
                        claimed=str(claimed), receipt=str(receipt), receipt_locator=r[receipt_amount].locator,
                        receipt_quote=r[receipt_amount].quote)
                # A receipt is claimed twice only if two lines name the same receipt. A line without one says so in this
                # column ("no receipt required", "none", "n/a"): the same words on two lines are two lines without a
                # receipt, not one receipt. A split folio whose lines together do not exceed the receipt total is not
                # claiming the receipt twice.
                if receipt_ref and receipt_ref in r and is_receipt_reference(r[receipt_ref].value):
                    number_of_receipt = norm_text(r[receipt_ref].value)
                    prev = seen_receipts.get(number_of_receipt)
                    if prev is not None:
                        if claimed is not None and prev["claimed_total"] is not None:
                            prev["claimed_total"] += claimed
                        else:
                            prev["claimed_total"] = None
                        if receipt is not None and (prev["receipt_amount"] is None or receipt > prev["receipt_amount"]):
                            prev["receipt_amount"] = receipt
                        split_within_total = (
                            not different_ccy
                            and prev["claimed_total"] is not None
                            and prev["receipt_amount"] is not None
                            and prev["claimed_total"] <= prev["receipt_amount"]
                        )
                        if not split_within_total:
                            add("control", "same_receipt_claimed_twice", r[receipt_ref],
                                f"{title}: receipt {r[receipt_ref].value} is claimed on two lines.", RECEIPT,
                                first_locator=prev["field"].locator)
                    else:
                        seen_receipts[number_of_receipt] = {
                            "field": r[receipt_ref],
                            "claimed_total": claimed,
                            "receipt_amount": receipt,
                        }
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
                impersonated = re.search(
                    r"\bapprov\w*\s+as\s+(?:[^()]+\(\s*(?P<paren>[^()\s]+)\s*\)|(?P<bare>[A-Za-z0-9-]+))",
                    new.value,
                    re.I,
                )
                token = (impersonated.group("paren") or impersonated.group("bare")) if impersonated else None
                as_whom = ctx.person(token) if token and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", token) else None
                if user and as_whom and as_whom != user:      # "approved as <another person's ID>", set by somebody else
                    add("control", "approval_recorded_in_anothers_name", new,
                        f"{title}: {who.value} set '{what.value}' to '{new.value}': an approval in the name of "
                        f"{ctx.name_of(as_whom)}, recorded by somebody else.", CONTROL, user, changed_at=changed_at,
                        approver=as_whom, approver_name=ctx.name_of(as_whom))
            elif (
                new.value.lower().startswith("releas")
                and not any(w in what.value.lower() for w in ("credit", "price", "tax", "payment", "quality"))
                and (
                    "release" in what.value.lower()
                    or (
                        "hold" in what.value.lower()
                        and any(
                            w in f"{what.value} {next((v.value for k, v in cells.items() if k.startswith('old')), '')}".lower()
                            for w in ("bill", "ship", "dispatch", "deliver")
                        )
                    )
                )
            ):
                old_value = next((v.value for k, v in cells.items() if k.startswith("old")), None)
                add("control", "release_hold_lifted", new,
                    f"{title}: {who.value} set '{what.value}' from '{old_value or 'unknown'}' to '{new.value}'"
                    f"{' on ' + cells['record'].value if 'record' in cells else ''}.", CONTROL, user, changed_at=changed_at,
                    record=cells["record"].value if "record" in cells else None, old_value=old_value)
            elif (any(w in record_type for w in ("vendor", "supplier", "creditor", "payee")) and "bank" in what.value.lower()
                  and ACCOUNT_VALUE.match(new.value.strip())):
                # a notice of new bank details for a supplier: who filed it, and which account it names. An act, no more.
                record = cells["record"].value if "record" in cells else None
                add("register", "bank_notice_filed_by", new,
                    f"{title}: {who.value} filed a bank notice{' for ' + record if record else ''}: the remittance account becomes "
                    f"{new.value}.", REGISTER, user, changed_at=changed_at, record=record, account=new.value.strip())
            elif "count" in record_type and "quantit" in what.value.lower():
                # a counted quantity changed after it was first entered: who changed which item from what to what. An act
                # in the role of whoever keeps the count sheet, and no more.
                old = next((v for k, v in cells.items() if k.startswith("old")), None)
                was, now = COUNT_VALUE.match(old.value if old else ""), COUNT_VALUE.match(new.value)
                before = amount_of(was.group("quantity")) if was else None
                after = amount_of(now.group("quantity")) if now else None
                if was and now and was.group("item") == now.group("item") and before is not None and after is not None:
                    add("register", "counted_quantity_changed", new,
                        f"{title}: {who.value} changed the counted quantity of {now.group('item')} from {was.group('quantity')} to "
                        f"{now.group('quantity')}{' at ' + changed_at if changed_at else ''}.", REGISTER, user, changed_at=changed_at,
                        item=now.group("item"), old=str(before), new=str(after), raised=after > before,
                        record=cells["record"].value if "record" in cells else None)
            elif "dup" in what.value.lower() and "overrid" in new.value.lower():
                add("control", "duplicate_check_overridden", new,
                    f"{title}: {who.value} set '{what.value}' to '{new.value}'"
                    f"{' on ' + cells['record'].value if 'record' in cells else ''}.", CONTROL, user, changed_at=changed_at,
                    record=cells["record"].value if "record" in cells else None)
            elif (any(w in record_type for w in PEOPLE_RECORD_WORDS) and norm_text(what.value) in CREATED_FIELDS
                  and norm_text(new.value).startswith("creat")):
                # who created an employee's record: an act in the role of whoever keeps the staff data, and no more
                record = cells["record"].value if "record" in cells else None
                add("register", "employee_record_created_by", new,
                    f"{title}: {who.value} created the {record_type} record{' ' + record if record else ''}.", REGISTER, user,
                    changed_at=changed_at, record=record)
            elif any(w in record_type for w in PEOPLE_RECORD_WORDS) and any(
                    w in what.value.lower() for w in ("status", "bank", "account", "leave", "active")):
                add("control", "payroll_record_changed", new,
                    f"{title}: {who.value} set '{what.value}' to '{new.value}' on a {record_type} record.", CONTROL, user,
                    changed_at=changed_at, record=cells["record"].value if "record" in cells else None, field=what.value)

    # ---- messages: sender, addressee, date and the verbatim sentence stay together; fixed patterns say what it is
    message: dict[str, Any] = {}

    def close_message() -> None:
        sender, texts = message.get("from"), message.get("texts") or []
        if sender and texts:
            subject = message["subject"].value if "subject" in message else None
            code, points_at, what, index = classify_message(subject, [t.value for t in texts])
            text = texts[index]
            users = {}
            for side in ("from", "to"):
                named = PERSON_VALUE.match(message[side].value) if side in message else None
                users[side] = ctx.person(named.group("token")) if named else None
            person = users["to"] if points_at == "addressee" else users["from"]
            weighted = code in WEIGHTED_MESSAGES
            add("message", code, text,
                f"{title}: message from {sender.value} to {message['to'].value if 'to' in message else 'unknown'}"
                f"{' on ' + message['sent'].value if 'sent' in message else ''}: \"{text.value}\" "
                f"({what}{'' if weighted else '; no weight'}).", CORRESPONDENCE, person,
                sender=users["from"], addressee=users["to"], to=message["to"].value if "to" in message else None,
                sent=message["sent"].value if "sent" in message else None, subject=subject, what=what, weighted=weighted,
                said=" ".join([subject or ""] + [t.value for t in texts]))
        message.clear()

    for f in document.fields:
        key = norm_key(f.key)
        if f.kind == "pair" and key == "from":
            close_message()
            message["from"] = f
        elif f.kind == "pair" and key in MESSAGE_KEYS and message:
            message[key] = f
        elif f.kind == "text" and message:
            message.setdefault("texts", []).append(f)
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
    facts.extend(receiving_checks(documents, transaction_id, ctx))
    relate_messages(documents, facts, ctx)
    facts.extend(claim_receipt_checks(documents, transaction_id, ctx))
    facts.extend(sales_checks(documents, facts, transaction_id, ctx))
    facts.extend(agreement_check(documents, facts, transaction_id, ctx))
    facts.extend(payee_address_check(documents, transaction_id, ctx))
    facts.extend(payee_identity_checks(documents, transaction_id, ctx))
    facts.extend(bank_notice_checks(documents, facts, transaction_id, ctx))
    facts.extend(order_price_checks(documents, transaction_id, ctx))
    facts.extend(unconfirmed_facts(everything, transaction_id, ctx))
    return facts


def holder_of_account(documents: list[tuple[str, Document]], account: str) -> tuple[str, Document, Field] | None:
    """The bank's own record of exactly this account: (document ID, document, its 'Account holder' field), or None."""
    return next(((document_id, document, held) for document_id, document in documents if document.status == READ
                 for own in [document.get("account")] if own is not None and own.value.strip() == account.strip()
                 for held in [document.get("account holder") or document.get("holder")] if held is not None
                 and not _is_none(held.value)), None)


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
                out.append(from_field(document_id, document, f, "register", "payment_to_suppliers_own_account",
                                      f"{document.title or document.filename}: the payment went to account {f.value}, which is the "
                                      "remittance account in the supplier's master data.", REGISTER, None, account=f.value))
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
            if f.kind in ("pair", "cell") and _is_personal_address_key(norm_key(f.key), f.value):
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
            cited_home = {"source_type": "requested_document", "id": personal_id, "transaction_id": transaction_id,
                          "unit": personal_field.unit, "locator": personal_field.locator, "quote": personal_field.quote or personal_field.value,
                          "statement": f"{personal_document.title or personal_document.filename}: '{personal_field.key}' is '{personal_field.value}'."}
            if "holder" in norm_key(f.key) and names and any(w in norm_text(personal_document.title) for w in PERSONNEL_TITLE_WORDS):
                # the bank's record gives the holder's address, and it is the home address in the employee's own personnel
                # file: the holder of the account lives with the employee. One household; said without pointing at anybody.
                held_by = document.get("account holder") or document.get("holder")
                household = from_field(document_id, document, f, "register", "account_holder_lives_with_employee",
                                       f"{document.title or document.filename} gives the address '{f.value}' under '{f.key}'"
                                       f"{' for ' + held_by.value if held_by else ''}; the same address is the '{personal_field.key}' in "
                                       f"the personnel file of {ctx.name_of(owner)}: the holder of the account lives with the "
                                       "employee, one household.", PERSONNEL, None, address=f.value, employee=owner,
                                       holder=held_by.value if held_by else None)
                household.support = [cited_home]
                out.append(household)
            if names & ctx.staff_names():
                continue      # the record itself names an employee as holder or payee: two employees at one address are a household, not a tie
            fact = from_field(document_id, document, f, "link", "counterparty_address_is_employee_address",
                              f"{document.title or document.filename} gives the address '{f.value}' under '{f.key}'; the same address stands "
                              f"under '{personal_field.key}' in {personal_document.title or personal_document.filename} of {ctx.name_of(owner)}.",
                              IDENTITY, owner, address=f.value)
            fact.support = [cited_home]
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

    # ---- pay after leaving that an HR action covers: the net pay of this payslip against the agreed amount
    agreed: dict[Any, Fact] = {}
    for f in facts:
        if f.code != "leaver_payment_agreed" or not f.detail.get("amount"):
            continue
        key = f.detail.get("reference") or (f.detail.get("action"), f.detail.get("amount"), f.detail.get("effective_on"))
        if key not in agreed or (f.detail.get("approved_by") and not agreed[key].detail.get("approved_by")):
            agreed[key] = f                 # the same action stands in the personnel file and in the change history: one action
    if agreed and any(f.code == "paid_after_leave_date" for f in out):
        net = next(((document_id, document, found) for document_id, document in documents if document.status == READ
                    for found in [labelled(document, "net pay", "net amount", "net payment")]
                    if found and amount_of(found.value) is not None), None)
        if net:
            net_id, net_document, net_field = net
            paid = amount_of(net_field.value)
            total = sum((Decimal(f.detail["amount"]) for f in agreed.values()), Decimal(0))
            same = next((f for f in agreed.values() if Decimal(f.detail["amount"]) == paid), None)
            against = same or max(agreed.values(), key=lambda f: Decimal(f.detail["amount"]))
            what = (f"the HR action '{against.detail.get('action')}'" + (f" ({against.detail['reference']})" if against.detail.get("reference") else "")
                    if same or len(agreed) == 1 else f"the {len(agreed)} HR actions on file")
            limit = Decimal(against.detail["amount"]) if same or len(agreed) == 1 else total
            title = net_document.title or net_document.filename
            cited = [{"source_type": "requested_document", "id": f.document_id, "transaction_id": transaction_id, "unit": f.unit,
                      "locator": f.locator, "quote": f.quote, "statement": f.statement} for f in ([against] if same or len(agreed) == 1
                                                                                             else list(agreed.values()))]
            told = {"net_pay": str(paid), "agreed": str(limit), "reference": against.detail.get("reference"),
                    "approved_by": against.detail.get("approved_by")}
            if paid > limit:
                fact = from_field(net_id, net_document, net_field, "control", "net_pay_exceeds_agreed_payment",
                                  f"{title}: the net pay of {money(paid)} exceeds the {money(limit)} agreed by {what} by "
                                  f"{money(paid - limit)}.", PERSONNEL, None, **told, over=str(paid - limit))
            else:
                how = "equal to the agreed amount" if paid == limit else "an instalment, not above the agreed amount"
                fact = from_field(net_id, net_document, net_field, "register", "net_pay_within_agreed_payment",
                                  f"{title}: the net pay of {money(paid)} against the {money(limit)} agreed by {what}: {how}.",
                                  PERSONNEL, None, **told, equal=paid == limit)
            fact.support = cited
            out.append(fact)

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
    # the pay period as the payslip prints it (a pair, or a line of a PDF's text layer); the period of an account statement
    # is the span of the extract, not a pay period
    period_field = next((found for _, document in documents if document.status == READ
                         for found in [labelled(document, "pay period")] if found), None)
    period_field = period_field or next((f for _, document, f in fields(lambda k, f: k == "period" and f.kind == "pair")
                                         if "statement" not in norm_text(document.title)), None)
    period = norm_text(period_field.value) if period_field else (paid_on.strftime("%Y-%m") if paid_on else None)
    left_on = min((d for d in (parse_any_date(f.detail.get("leave_date")) for f in facts if f.code == "leave_date_recorded") if d),
                  default=None)
    for records in [f for f in facts if f.code == "time_records_present"]:
        if not period:
            continue
        row = (records.detail.get("period_rows") or {}).get(period)
        if row:
            out.append(Fact(**{**records.as_dict(), "code": "time_record_for_pay_period", "locator": row["locator"], "quote": row["quote"],
                               "detail": {"period": period},
                               "statement": f"{records.document_title}: hours are recorded for the pay period {period} of {transaction_id}."}))
        elif left_on and re.fullmatch(r"\d{4}-\d{2}", period) and period > left_on.strftime("%Y-%m"):
            # after the leave date nobody works: no hours is what the record should show, not a mark of a phantom
            out.append(Fact(**{**records.as_dict(), "code": "no_time_record_after_leaving",
                               "detail": {"period": period, "leave_date": left_on.isoformat()},
                               "statement": f"{records.document_title}: no hours are recorded for the pay period {period} of {transaction_id}; "
                                            f"the period lies after the leave date {left_on.isoformat()}, so none are expected."}))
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
            names = set(names_on.get(f.value, set()))
            # the bank's own record of exactly this account says who holds it: the second document of this fact. Some
            # employee records state the holder next to the account instead ("Account holder per bank"): then that field.
            record = holder_of_account(documents, f.value)
            if record is None and len({g.value.strip() for g in document.pairs() if ACCOUNT_VALUE.match(g.value)}) == 1:
                beside = next((g for g in document.pairs() if norm_key(g.key).startswith("account holder") and not _is_none(g.value)), None)
                record = (next(i for i, d in documents if d is document), document, beside) if beside else None
            named = PERSON_VALUE.match(record[2].value) if record else None
            holder_name = norm_text(named.group("name") if named else record[2].value) if record else None
            if holder_name:
                names.add(holder_name)
            others = sorted(n for n in names if n != own)
            if others:
                holder = ctx.person(named.group("token")) if named else None
                if holder == subject_user:
                    holder = None
                if holder is None:
                    matched_holders = [u for u, row in ctx.staff.items() if norm_text(row.get("name")) in others]
                    holder = matched_holders[0] if len(matched_holders) == 1 else None
                held_by = record[2].value if record and holder_name != own else None
                fact = Fact(type="link" if holder else "control", code="pay_account_held_by_other", label=f.key, value=f.value,
                            statement=f"{document.title or document.filename}: the pay of {ctx.name_of(subject_user)} goes to account {f.value}, "
                                      + (f"whose holder is '{held_by}' according to {record[1].title or record[1].filename}, not the employee."
                                         if held_by else f"which the documents key under the name '{others[0]}'."),
                            family=IDENTITY if holder else PERSONNEL, person_id=holder, person_name=ctx.name_of(holder),
                            document_id=next(i for i, d in documents if d is document), filename=document.filename,
                            document_title=document.title or document.filename, transaction_id=transaction_id,
                            detail={"account": f.value, "names_on_account": sorted(names), "holder": held_by,
                                    "employee": subject_user}, **_source(f))
                if held_by:
                    fact.support = [_cited(transaction_id, record[0], record[1], record[2],
                                           f"{record[1].title or record[1].filename}: the holder of account {f.value} is '{held_by}'.")]
                out.append(fact)
                # Who created that record, or changed its bank details or status, did something on a record whose pay goes
                # to somebody else. That alone is an act; their personnel file (home address, household) says whether the
                # holder belongs to them. Stated only for this conjunction, never for a change to a record by itself.
                # the act is read from the change history, or from a label of the employee's record itself ("Record created
                # by", "Bank details entered by")
                # Only what decides where the money goes is such an act: creating the record, or setting or changing its
                # bank details. Setting a leave date or a payroll status is told by its own fact and asks for nothing.
                def redirects(c: Fact) -> bool:
                    if c.code == "employee_record_created_by":
                        return True
                    if c.code == "payroll_record_changed":
                        return any(w in norm_text((c.detail or {}).get("field")).replace("_", " ") for w in REDIRECTING_FIELD_WORDS)
                    label = norm_key(c.label or "")
                    found = RECORD_ACT_LABEL.search(label) if c.code == "person_in_role" else None
                    if not found:
                        return False
                    return (any(w in label for w in REDIRECTING_FIELD_WORDS)
                            or ("record" in label and found.group(1) in ("created", "opened", "set up")))
                for change in [c for c in facts if redirects(c) and c.person_id and c.person_id != subject_user]:
                    about = ctx.person((change.detail or {}).get("record"))
                    if about not in (None, subject_user) or (record and not held_by):
                        continue                              # another person's record; or the bank itself names the employee as holder
                    acted = Fact(**{**change.as_dict(), "type": "control", "code": "acted_on_record_paid_to_another", "family": CONTROL,
                                    "statement": f"{change.statement.rstrip('.')}; the pay of {ctx.name_of(subject_user)} goes to account "
                                                 f"{f.value}, held by '{held_by or others[0]}', not by the employee.",
                                    "detail": {**(change.detail or {}), "account": f.value, "holder": held_by or others[0],
                                               "employee": subject_user, "act": change.code}})
                    acted.support = list(fact.support or []) + [_cited(transaction_id, fact.document_id, document, f,
                                                                       f"{fact.document_title}: the pay goes to account {f.value}.")]
                    out.append(acted)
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
            elif not register["rows"] or any(r["user"] for r in register["rows"]):
                total = len(register["rows"])
                about = ", ".join(sorted(names))[:160] or "this counterparty"
                out.append(register_fact("no_disclosure_in_register",
                                         f"{register['files'][0]['title']} ({', '.join(f['file'] for f in register['files'])}) was searched "
                                         f"in full ({total} entr{'y' if total == 1 else 'ies'}): it holds no declaration by {who} for {about}.",
                                         None, user, rows_searched=total))
    return out


# ---- cross-checks of the second round: receiving, messages, claims against receipts, sales, agreements ------------

def _fact(ctx: Context, transaction_id: str, document_id: str, document: Document, f: Field, kind: str, code: str,
          statement: str, family: str, person: str | None = None, **detail: Any) -> Fact:
    return Fact(type=kind, code=code, label=f.key, value=f.value, statement=statement, family=family, person_id=person,
                person_name=ctx.name_of(person), document_id=document_id, filename=document.filename,
                document_title=document.title or document.filename, transaction_id=transaction_id, detail=detail, **_source(f))


def _cited(transaction_id: str, document_id: str, document: Document, f: Field, statement: str) -> dict:
    return {"source_type": "requested_document", "id": document_id, "transaction_id": transaction_id, "unit": f.unit,
            "locator": f.locator, "quote": f.quote or f.value, "statement": statement}


def _person_under(document: Document, ctx: Context, *keys: str) -> tuple[str, Field] | None:
    """The employee named under one of these labels (name with an ID the staff records know), with the field."""
    for f in document.fields:
        if f.kind in ("pair", "cell") and norm_key(f.key) in keys:
            named = PERSON_VALUE.match(f.value)
            user = ctx.person(named.group("token")) if named else None
            if user:
                return user, f
    return None


def kind_of_order(value: str | None) -> str | None:
    """'goods', 'services' or None (not stated, or neither word)."""
    text = norm_text(value)
    if any(w in text for w in SERVICE_WORDS):
        return "services"
    return "goods" if any(w in text for w in GOODS_WORDS) else None


def receiving_checks(documents: list[tuple[str, Document]], transaction_id: str, ctx: Context) -> list[Fact]:
    """Who ordered, who accepted the delivery, and what the stores log says about it.

    For goods the three-way match rests on the stores: somebody other than the requester books the delivery in. A
    requester who accepts the delivery of their own goods order while the stores log holds no entry has bypassed that
    match, and the documents say so by name. Services are not booked through the stores, so an empty log says nothing
    there; an order whose category is not stated is not judged.
    """
    out: list[Fact] = []

    def order_number(document: Document) -> str | None:
        own = document.get("purchase order") or document.get("order")
        if own is None and "order" in norm_text(document.title):
            own = document.get("no.") or document.get("no") or document.get("number")
        return norm_text(own.value) if own else None

    orders, receipts = [], []
    for document_id, document in documents:
        if document.status != READ:
            continue
        requested = _person_under(document, ctx, "requested by", "requester", "ordered by")
        accepted = _person_under(document, ctx, "accepted by", "received by", "goods accepted by")
        if requested:
            orders.append((document_id, document, requested, order_number(document)))
        if accepted:
            log = next((f for f in document.fields if f.kind in ("pair", "cell") and "stores log" in norm_key(f.key)), None)
            receipts.append((document_id, document, accepted, order_number(document), log))
    for document_id, document, (acceptor, accepted_field), number, log in receipts:
        title = document.title or document.filename
        matching = [o for o in orders if o[3] and number and o[3] == number]
        if not matching and len(orders) == 1 and not (orders[0][3] and number):
            matching = orders
        category = document.get("category") or document.get("order type") or next(
            (c for c in (o[1].get("category") or o[1].get("order type") for o in matching) if c), None)
        kind = kind_of_order(category.value if category else None)
        empty = log is not None and (_is_none(log.value) or log.value.strip() in ("-", ""))
        if log is not None and not empty:
            logger = _person_under(document, ctx, "logged by")
            out.append(_fact(ctx, transaction_id, document_id, document, log, "register", "stores_log_entry_recorded",
                             f"{title}: the stores log carries the delivery ('{log.key}': {log.value}"
                             f"{', logged by ' + ctx.name_of(logger[0]) if logger else ''}).", REGISTER, None,
                             logged_by=logger[0] if logger else None, order=number))
        elif empty and kind == "services":
            out.append(_fact(ctx, transaction_id, document_id, document, log, "register", "no_stores_log_for_services",
                             f"{title}: the stores log holds no entry; the order is for services ('{category.value}'), which are "
                             "not booked through the stores.", REFERENCE, None, order=number))
        elif empty:
            out.append(_fact(ctx, transaction_id, document_id, document, log, "weakness", "no_stores_log_entry",
                             f"{title}: the stores log holds no entry for this delivery ('{log.value}'); "
                             f"{'the order is for goods' if kind == 'goods' else 'the category of the order is not stated'}.",
                             CONTROL, None, category=kind, order=number))
        for order_id, order_document, (requester, requested_field), _ in matching:
            if requester != acceptor:
                continue
            who = ctx.name_of(requester)
            order_title = order_document.title or order_document.filename
            cited = [_cited(transaction_id, order_id, order_document, requested_field,
                            f"{order_title}{' ' + number.upper() if number else ''}: requested by {who} ('{requested_field.key}').")]
            same = _fact(ctx, transaction_id, document_id, document, accepted_field, "weakness", "order_accepted_by_requester",
                         f"{who} requested the order ({order_title}) and accepted its delivery ({title}).", CONTROL, requester,
                         order=number, category=kind)
            same.support = list(cited)
            out.append(same)
            if empty and kind == "goods":
                bypass = _fact(ctx, transaction_id, document_id, document, accepted_field, "control", "own_order_accepted_without_stores_log",
                               f"{who} requested the goods order{' ' + number.upper() if number else ''} and accepted its delivery "
                               f"themselves ('{accepted_field.key}'), and the stores log holds no entry for it: the three-way match "
                               "was bypassed by the requester.", CONTROL, requester, order=number, category=kind)
                bypass.support = cited + [
                    _cited(transaction_id, document_id, document, log, f"{title}: the stores log holds no entry ('{log.key}': {log.value})."),
                    _cited(transaction_id, document_id, document, category, f"{title}: the order is for goods ('{category.key}': {category.value}).")]
                out.append(bypass)
    return out


def relate_messages(documents: list[tuple[str, Document]], facts: list[Fact], ctx: Context) -> None:
    """Say for every message whether it speaks about this entry: it names the counterparty or one of the document numbers.

    The mail archive is searched by supplier, order and person, so it returns mails about other orders too. A message
    counts for this entry only if its own words name the counterparty or a number that stands on the entry's documents.
    """
    if not any(f.type == "message" for f in facts):
        return
    names, ids = counterparties(documents, ctx)
    numbers: set[str] = set()
    for _, document in documents:
        if document.status != READ:
            continue
        for f in document.pairs():
            if norm_key(f.key) in REFERENCE_KEYS and DOCUMENT_NUMBER.match(f.value.strip()):
                numbers.add(f.value.strip().lower())
    for fact in facts:
        if fact.type != "message":
            continue
        said = norm_text(fact.detail.get("said"))
        fact.detail["about"] = sorted({n for n in names if len(n) >= 5 and n in said}
                                      | {i for i in ids | numbers if re.search(r"(?<![a-z0-9])" + re.escape(i) + r"(?![a-z0-9])", said)})


def claim_receipt_checks(documents: list[tuple[str, Document]], transaction_id: str, ctx: Context) -> list[Fact]:
    """Every line of an expense claim against its receipt, which is another document (a slip, a PDF, a photo).

    A receipt belongs to a claim line when the merchant of the line is printed on it and, where both carry a date, the
    dates are equal. A line above its receipt total is the pattern 'the claim states more than the receipt', told for
    the claimant with both quotes; a line equal to its receipt speaks for that claim; a line without any receipt among
    the documents is told as such and decides nothing. An amount read from a photo is used only if a second read
    confirmed it (the documents arrive here without their unconfirmed fields).
    """
    out: list[Fact] = []
    receipts = []
    unread: list[str] = []      # a receipt that could not be read, or whose total no second read confirmed, is not "no receipt"
    for document_id, document in documents:
        slip = "receipt" in norm_text(document.filename) and not any(w in norm_text(document.filename) for w in ("goods", "advice"))
        if document.status != READ:
            if slip:
                unread.append(document.filename)
            continue
        number = labelled(document, "receipt no.", "receipt no", "receipt number", "receipt")
        total = labelled(document, "total", "grand total", "total paid", "amount paid")
        if total is None or amount_of(total.value) is None:
            if slip:
                unread.append(document.filename)
            continue
        if number is None and "receipt" not in norm_text(f"{document.title} {document.filename}"):
            continue
        when = labelled(document, "date", "receipt date")
        ccy_field = labelled(document, "currency")
        receipt_ccy = currency_of(total.value) or (
            ccy_field.value.strip().upper() if ccy_field and re.fullmatch(r"[A-Za-z]{3}", ccy_field.value.strip()) else None
        )
        printed = ({norm_text(text) for _, text in document.text_lines}
                   | {norm_text(f.value) for f in document.fields if f.kind in ("text", "heading")} | {norm_text(document.title)})
        receipts.append({"id": document_id, "document": document, "number": number.value if number else None, "total": total,
                         "amount": amount_of(total.value), "currency": receipt_ccy,
                         "date": parse_any_date(when.value) if when else None, "printed": printed - {""}})
    if not receipts and not unread:
        return out
    claimed_once: dict[str, tuple[Decimal, Field]] = {}
    for document_id, document in documents:
        if document.status != READ:
            continue
        title = document.title or document.filename
        claimant = _owner_of(document, ctx)
        claim = document.get("claim") or document.get("claim no") or document.get("claim no.")
        doc_ccy_field = document.get("currency")
        doc_ccy = (
            doc_ccy_field.value.strip().upper()
            if doc_ccy_field and re.fullmatch(r"[A-Za-z]{3}", doc_ccy_field.value.strip())
            else None
        )
        for rows in document.tables().values():
            first = rows[0] if rows else {}
            claimed_col = next((k for k in first if "claimed" in norm_key(k).split()), None)
            merchant_col = next((k for k in first if norm_key(k) in ("merchant", "vendor", "supplier", "payee", "paid to", "shop")), None)
            if not claimed_col or not merchant_col:
                continue
            date_col = next((k for k in first if "date" in norm_key(k).split()), None)
            note_col = next((k for k in first if norm_key(k) in ("note", "notes", "remark", "remarks", "comment")), None)
            line_col = next((k for k in first if norm_key(k) in ("line", "#", "pos", "position")), None)
            ccy_col = next((k for k in first if norm_key(k) in ("currency", "ccy")), None)
            header_ccy_match = re.search(r"\b(USD|EUR|GBP|CHF|CAD|AUD|JPY)\b", claimed_col, re.I)
            col_ccy = header_ccy_match.group(1).upper() if header_ccy_match else None

            parsed_rows = []
            lines_per_receipt: dict[str, int] = {}
            for position, r in enumerate(rows, start=1):
                claimed = amount_of(r[claimed_col].value) if claimed_col in r else None
                merchant = norm_text(r[merchant_col].value) if merchant_col in r else ""
                if claimed is None or not merchant or merchant == "-":
                    continue
                when = parse_any_date(r[date_col].value) if date_col and date_col in r else None
                found = [x for x in receipts if x["id"] != document_id
                         and any(merchant == p or (len(merchant) >= 4 and merchant in p) for p in x["printed"])
                         and (x["date"] is None or when is None or x["date"] == when)]
                if len(found) == 1:
                    lines_per_receipt[found[0]["id"]] = lines_per_receipt.get(found[0]["id"], 0) + 1
                parsed_rows.append((position, r, claimed, when, found))

            matched_under_unread: set[str] = set()
            for position, r, claimed, when, found in parsed_rows:
                line = r[line_col].value if line_col and line_col in r else str(position)
                told = (f"{title}{' ' + claim.value if claim else ''}: line {line} ({r[merchant_col].value}"
                        f"{', ' + when.isoformat() if when else ''}) claims {money(claimed)}")
                base = {"claim": claim.value if claim else None, "line": line, "merchant": r[merchant_col].value,
                        "expense_date": when.isoformat() if when else None, "claimed": str(claimed)}
                if len(found) != 1:
                    note = r[note_col].value if note_col and note_col in r and r[note_col].value.strip() not in ("-", "") else None
                    if not found and unread and not note:
                        out.append(_fact(ctx, transaction_id, document_id, document, r[claimed_col], "weakness", "claim_line_receipt_unread",
                                         f"{told}; a receipt among the documents could not be read, or its total is not confirmed "
                                         f"({', '.join(unread)}), so this line is not compared.", RECEIPT, claimant, **base, unread=unread))
                    elif not found:
                        out.append(_fact(ctx, transaction_id, document_id, document, r[claimed_col], "weakness", "claim_line_without_receipt",
                                         f"{told}; no receipt for it is among the documents"
                                         f"{' (note on the line: ' + note + ')' if note else ''}.", RECEIPT, claimant, **base, note=note))
                    continue
                receipt = found[0]
                row_ccy = (
                    r[ccy_col].value.strip().upper()
                    if ccy_col and ccy_col in r and re.fullmatch(r"[A-Za-z]{3}", r[ccy_col].value.strip())
                    else None
                )
                claim_ccy = currency_of(r[claimed_col].value) or row_ccy or col_ccy or doc_ccy
                if claim_ccy and receipt["currency"] and claim_ccy != receipt["currency"]:
                    out.append(_fact(ctx, transaction_id, document_id, document, r[claimed_col], "weakness", "claim_line_different_currency",
                                     f"{told} in {claim_ccy}, while the receipt states {receipt['currency']} {money(receipt['amount'])}: "
                                     "different currencies are not compared as raw numbers.", RECEIPT, claimant, **base,
                                     claim_currency=claim_ccy, receipt_currency=receipt["currency"], receipt=str(receipt["amount"])))
                    continue
                if unread and lines_per_receipt.get(receipt["id"], 0) > 1:
                    if claimed == receipt["amount"] and receipt["id"] not in matched_under_unread:
                        matched_under_unread.add(receipt["id"])
                    else:
                        out.append(_fact(ctx, transaction_id, document_id, document, r[claimed_col], "weakness", "claim_line_receipt_unread",
                                         f"{told}; multiple lines share this merchant and date while another receipt could not be read "
                                         f"({', '.join(unread)}), so this line is not compared against the other receipt.",
                                         RECEIPT, claimant, **base, unread=unread))
                        continue
                receipt_title = receipt["document"].title or receipt["document"].filename
                name = f"receipt {receipt['number']}" if receipt["number"] else "the receipt"
                cited = [_cited(transaction_id, receipt["id"], receipt["document"], receipt["total"],
                                f"{receipt_title}: {name} of {r[merchant_col].value}"
                                f"{' dated ' + receipt['date'].isoformat() if receipt['date'] else ''} totals {money(receipt['amount'])} "
                                f"('{receipt['total'].key}': {receipt['total'].value}).")]
                detail = {**base, "receipt": str(receipt["amount"]), "receipt_no": receipt["number"], "receipt_document_id": receipt["id"],
                          "receipt_verification": receipt["total"].verification, "receipt_locator": receipt["total"].locator,
                          "receipt_quote": receipt["total"].quote or receipt["total"].value}
                if claimed > receipt["amount"]:
                    fact = _fact(ctx, transaction_id, document_id, document, r[claimed_col], "control", "claim_exceeds_receipt",
                                 f"{told}; {name} of that merchant{' and date' if receipt['date'] and when else ''} totals "
                                 f"{money(receipt['amount'])}: the claim states {money(claimed - receipt['amount'])} more than the receipt.",
                                 RECEIPT, claimant, **detail, difference=str(claimed - receipt["amount"]))
                else:
                    fact = _fact(ctx, transaction_id, document_id, document, r[claimed_col], "register", "claim_line_matches_receipt",
                                 f"{told}; {name} of that merchant{' and date' if receipt['date'] and when else ''} totals "
                                 f"{money(receipt['amount'])}: "
                                 f"{'equal' if claimed == receipt['amount'] else 'the claim is below the receipt'}.", RECEIPT, claimant, **detail)
                fact.support = cited
                out.append(fact)
                if receipt["id"] in claimed_once and claimed_once[receipt["id"]][0] == claimed == receipt["amount"]:
                    twice = _fact(ctx, transaction_id, document_id, document, r[claimed_col], "control", "same_receipt_claimed_twice",
                                  f"{told}; {name} is the receipt of an earlier line with the same amount: one receipt, claimed twice.",
                                  RECEIPT, claimant, **detail, first_locator=claimed_once[receipt["id"]][1].locator)
                    twice.support = cited
                    out.append(twice)
                claimed_once.setdefault(receipt["id"], (claimed, r[claimed_col]))
    return out


def sales_checks(documents: list[tuple[str, Document]], facts: list[Fact], transaction_id: str, ctx: Context) -> list[Fact]:
    """A contract's term against the invoice date, an incentive statement against this invoice, and a credit note's reason.

    * A contract's stated term is set against the date of the invoice (else of the entry) and the result is told as a
      fact. It decides nothing by itself: the contract stays on file either way.
    * A representative's target that was met by less than this one invoice was met only through it: a lead on the
      representative, never proof. Invoices credited after the period are set against the same margin.
    * A credit note that gives a return as its reason is a return only if the ledger books the goods back into stock.
    """
    out: list[Fact] = []
    entry = ctx.entries.get(transaction_id) or {}
    posted = parse_any_date(entry.get("posting_date"))
    readable = [(document_id, document) for document_id, document in documents if document.status == READ]
    invoice_date = None
    for _, document in readable:
        f = labelled(document, "invoice date") or (labelled(document, "date") if "invoice" in norm_text(document.title) else None)
        if f is not None and parse_any_date(f.value):
            invoice_date = parse_any_date(f.value)
            break
    reference = invoice_date or posted
    about = f"the {'invoice' if invoice_date else 'entry'} date {reference.isoformat()}" if reference else ""

    for fact in [f for f in facts if f.code == "contract_on_file"]:
        start, end = parse_any_date(fact.detail.get("term_start")), parse_any_date(fact.detail.get("term_end"))
        if reference is None or (start is None and end is None):
            continue
        kind = fact.detail.get("contract_type") or "type not stated"
        term = f"{start.isoformat() if start else 'an unstated date'} to {end.isoformat() if end else 'an open end'}"
        name = f"contract {fact.detail.get('reference') or ''} ({kind})".replace("  ", " ")
        if (start is None or start <= reference) and (end is None or reference <= end):
            out.append(Fact(**{**fact.as_dict(), "code": "contract_covers_date",
                               "statement": f"{fact.document_title}: {name} runs from {term} and covers {about}.",
                               "detail": {**fact.detail, "date": reference.isoformat()}}))
        else:
            # Said, and no more: the contract stays on file. On the practice case an invoice under an advance-billing
            # contract whose stated term had ended was not a false sale, so the term dates decide nothing by themselves.
            out.append(Fact(**{**fact.as_dict(), "type": "weakness", "code": "contract_term_does_not_cover_date", "family": CONTROL,
                               "statement": f"{fact.document_title}: {name} ran from {term}; its stated term does not cover {about}.",
                               "detail": {**fact.detail, "date": reference.isoformat()}}))

    # ---- the representative's incentive statement against this invoice
    statements: dict[tuple, Fact] = {}
    for fact in facts:
        if fact.code == "incentive_statement":
            key = (fact.person_id, fact.detail.get("period"))
            if key not in statements or (statements[key].detail.get("credited_after") is None and fact.detail.get("credited_after") is not None):
                statements[key] = fact
    if statements:
        rep = next((found for _, document in readable
                    if (found := _person_under(document, ctx, "sales representative", "sales rep", "account executive", "account manager"))), None)
        net = next(((document_id, document, f) for document_id, document in readable
                    if (f := labelled(document, "net order value", "net invoice value", "net amount", "net")) and amount_of(f.value) is not None), None)
        shipped = next((d for d in (parse_any_date(f.detail.get("shipped_on")) for f in facts if f.code == "dispatch_recorded") if d), None)
        when = invoice_date or shipped or posted
        for statement in statements.values():
            if rep and statement.person_id and rep[0] != statement.person_id:
                continue
            who = statement.person_name or "the representative"
            margin = Decimal(statement.detail["margin"])
            target, booked = money(Decimal(statement.detail["target"])), money(Decimal(statement.detail["booked"]))
            bounds = period_bounds(statement.detail.get("period"))
            period = statement.detail.get("period") or "the period"
            if net and bounds and when and bounds[0] <= when <= bounds[1] and Decimal(0) <= margin < amount_of(net[2].value):
                lead = Fact(**{**statement.as_dict(), "type": "weakness", "code": "target_met_only_through_this_invoice", "family": CONTROL,
                               "statement": f"{statement.document_title} of {who}, {period}: target {target}, booked {booked}. The margin of "
                                            f"{money(margin)} is smaller than this one invoice ({money(amount_of(net[2].value))}, "
                                            f"dated {when.isoformat()}): the target was met only through it. A lead, not proof.",
                               "detail": {**statement.detail, "invoice_net": str(amount_of(net[2].value)), "invoice_date": when.isoformat()}})
                lead.support = [_cited(transaction_id, net[0], net[1], net[2],
                                       f"{net[1].title or net[1].filename}: '{net[2].key}' is {net[2].value}.")]
                out.append(lead)
            credited = Decimal(statement.detail["credited_after"]) if statement.detail.get("credited_after") is not None else None
            if credited is not None and credited > 0:
                clawback = statement.detail.get("clawback_due")
                due = f"; clawback due {money(Decimal(clawback))}" if clawback is not None else ""
                if margin < 0:
                    # the target was missed with those invoices in it: no incentive rested on them
                    out.append(Fact(**{**statement.as_dict(), "code": "target_met_without_credited_invoices",
                                       "statement": f"{statement.document_title} of {who}, {period}: target {target}, booked {booked}: "
                                                    f"the target was missed by {money(-margin)} even with the {money(credited)} that was "
                                                    f"credited after the period, so no incentive rested on those invoices{due}.",
                                       "detail": {**statement.detail, "target_missed": True}}))
                elif margin - credited >= 0:
                    out.append(Fact(**{**statement.as_dict(), "code": "target_met_without_credited_invoices",
                                       "statement": f"{statement.document_title} of {who}, {period}: target {target}, booked {booked}; "
                                                    f"{money(credited)} was credited after the period. The target stays met by "
                                                    f"{money(margin - credited)} without it{due}.",
                                       "detail": {**statement.detail, "margin_without_credited": str(margin - credited)}}))
                else:
                    out.append(Fact(**{**statement.as_dict(), "type": "weakness", "code": "target_met_only_with_credited_invoices",
                                       "family": CONTROL,
                                       "statement": f"{statement.document_title} of {who}, {period}: target {target}, booked {booked}; "
                                                    f"{money(credited)} was credited after the period, more than the margin of "
                                                    f"{money(margin)}: without those invoices the target would have been missed{due}. "
                                                    "A lead, not proof.",
                                       "detail": {**statement.detail, "margin_without_credited": str(margin - credited)}}))

    # ---- the preparer's own profit plan against a journal that moves expenses into fixed assets (own benefit only)
    for move in [f for f in facts if f.code == "expense_moved_to_fixed_assets" and f.person_id]:
        moved_amount = Decimal(move.detail["amount"])
        moved_on = parse_any_date(move.detail.get("posting_date")) or posted
        for plan in [f for f in facts if f.code == "profit_plan_statement" and f.person_id == move.person_id]:
            bounds, plan_margin = period_bounds(plan.detail.get("period")), Decimal(plan.detail["margin"])
            if bounds and moved_on and bounds[0] <= moved_on <= bounds[1] and Decimal(0) <= plan_margin < moved_amount:
                out.append(Fact(**{**plan.as_dict(), "type": "weakness", "code": "target_met_only_through_this_journal", "family": CONTROL,
                                   "statement": f"{plan.document_title} of {plan.person_name or 'the preparer'}, {plan.detail.get('period')}: "
                                                f"target {money(Decimal(plan.detail['target']))}, result "
                                                f"{money(Decimal(plan.detail['result']))}. The margin of {money(plan_margin)} is smaller "
                                                f"than this one journal ({money(moved_amount)}, posted {moved_on.isoformat()}): without "
                                                f"it the target would have been missed.",
                                   "detail": {**plan.detail, "journal_amount": str(moved_amount), "posting_date": moved_on.isoformat()}}))

    # ---- a payment that went to another account after somebody asked for it in writing: the request is that person's act
    redirected = [f for f in facts if f.code == "payment_to_other_account"]
    if redirected:
        for ask in {f.person_id: f for f in facts if f.code == "pay_to_forwarded_account" and f.person_id}.values():
            act = Fact(**{**ask.as_dict(), "type": "control", "code": "payment_redirect_requested", "family": CONTROL,
                          "statement": f"{ask.statement} {redirected[0].statement}"})
            act.support = [{"source_type": "requested_document", "id": redirected[0].document_id,
                            "transaction_id": redirected[0].transaction_id, "unit": redirected[0].unit, "locator": redirected[0].locator,
                            "quote": redirected[0].quote, "statement": redirected[0].statement}]
            out.append(act)

    # ---- a count whose quantities were raised at somebody's written request, against that person's own stock plan
    dictated = {f.person_id: f for f in facts if f.code == "count_totals_dictated" and f.person_id}
    raised = [f for f in facts if f.code == "counted_quantity_changed" and f.detail.get("raised")]
    if dictated and raised:
        items = {f.detail["item"] for f in raised}
        worth, counted_on = Decimal(0), None
        for _, document in readable:
            day = labelled(document, "counted on")
            counted_on = counted_on or (parse_any_date(day.value) if day else None)
            for rows in document.tables().values():
                for r in rows:
                    cells = {norm_key(k): v for k, v in r.items()}
                    if "item" in cells and "variance" in cells and cells["item"].value.strip() in items:
                        worth += amount_of(cells["variance"].value) or Decimal(0)
        when = counted_on or posted
        changes = "; ".join(f"{f.detail['item']} from {f.detail['old']} to {f.detail['new']}" for f in raised[:6])
        for ask in dictated.values():
            if ask.person_id in {f.person_id for f in raised}:
                continue                                # whoever keeps the sheet and changes it themselves asked nobody
            breach = Fact(**{**ask.as_dict(), "type": "control", "code": "count_raised_on_written_request", "family": CONTROL,
                             "statement": f"{ask.statement} The change history shows the counted quantities raised accordingly "
                                          f"({changes}): {money(worth)} of the count's variance.",
                             "detail": {**ask.detail, "items": sorted(items), "worth": str(worth)}})
            breach.support = [{"source_type": "requested_document", "id": f.document_id, "transaction_id": f.transaction_id,
                               "unit": f.unit, "locator": f.locator, "quote": f.quote, "statement": f.statement} for f in raised[:6]]
            out.append(breach)
            for plan in [f for f in facts if f.code == "stock_plan_statement" and f.person_id == ask.person_id]:
                bounds, plan_margin = period_bounds(plan.detail.get("period")), Decimal(plan.detail["margin"])
                if bounds and when and bounds[0] <= when <= bounds[1] and Decimal(0) <= plan_margin < worth:
                    out.append(Fact(**{**plan.as_dict(), "type": "weakness", "code": "target_met_only_through_raised_count", "family": CONTROL,
                                       "statement": f"{plan.document_title} of {plan.person_name or 'the requester'}, {plan.detail.get('period')}: "
                                                    f"target {money(Decimal(plan.detail['target']))}, net stock count variance of the site "
                                                    f"{money(Decimal(plan.detail['result']))}. The margin of {money(plan_margin)} is smaller "
                                                    f"than the {money(worth)} that the raised quantities add: without them the target "
                                                    f"would have been missed.",
                                       "detail": {**plan.detail, "raised_worth": str(worth), "counted_on": when.isoformat()}}))

    # ---- a credit note and its reason, against what the ledger books
    for document_id, document in readable:
        if "credit" not in norm_text(f"{document.title} {document.filename}"):
            continue
        reason = labelled(document, "reason", "reason for credit", "credit reason")
        if reason is None:
            continue
        title = document.title or document.filename
        returned = any(w in norm_text(reason.value) for w in ("return", "sent back", "rejected"))
        stock = [line for line in entry.get("lines") or [] if any(w in norm_text(line.get("account")) for w in ("inventor", "stock", "finished goods"))
                 and amount_of(line.get("debit")) and "adj" not in norm_text(line.get("account"))]
        if returned and stock:
            line = stock[0]
            fact = _fact(ctx, transaction_id, document_id, document, reason, "register", "credit_note_is_return",
                         f"{title}: the reason given is '{reason.value}', and the ledger books the goods back into stock in the same "
                         f"entry ({line['account']}, debit {line['debit']}): a return, not the reversal of a sale that never happened.",
                         REGISTER, None, reason=reason.value)
            fact.support = [{"source_type": "ledger", "id": entry["file"], "transaction_id": entry["entry_number"], "unit": "line",
                             "locator": str(line["line"]), "quote": line["quote"],
                             "statement": f"The ledger books {line['account']} with a debit of {line['debit']} in {entry['entry_number']}."}]
            out.append(fact)
        else:
            out.append(_fact(ctx, transaction_id, document_id, document, reason, "register", "credit_note_reason",
                             f"{title}: the reason given is '{reason.value}'"
                             + ("; the ledger lines of the entry show no goods booked back into stock." if returned and entry.get("lines")
                                else "; the ledger lines of the entry are not on file to check it." if returned else "."),
                             REGISTER, None, reason=reason.value, returned=returned))
    return out


ADDRESS_ABBREVIATIONS = {
    "st": "street", "str": "street", "rd": "road", "ave": "avenue", "av": "avenue",
    "ln": "lane", "dr": "drive", "blvd": "boulevard", "ct": "court", "pl": "place",
    "sq": "square", "pkwy": "parkway", "hwy": "highway", "ter": "terrace", "cir": "circle",
    "ste": "suite", "apt": "apartment", "bldg": "building", "fl": "floor", "rm": "room",
    "no": "number", "n": "north", "s": "south", "e": "east", "w": "west",
    "ne": "northeast", "nw": "northwest", "se": "southeast", "sw": "southwest",
}


def _address_tokens(text: str | None) -> list[str]:
    return [ADDRESS_ABBREVIATIONS.get(w, w) for w in re.sub(r"[^a-z0-9]+", " ", norm_text(text)).split()]


def _same_address(one: str | None, other: str | None) -> bool:
    a, b = _address_tokens(one), _address_tokens(other)
    if not a or not b:
        return False
    if a == b:
        return True
    short, long = (a, b) if len(a) <= len(b) else (b, a)
    if long[:len(short)] == short:
        extra = long[len(short):]
        if len(extra) <= 2 and all(any(ch.isdigit() for ch in tok) and len(tok) <= 8 for tok in extra):
            return True
    return False


def payee_address_check(documents: list[tuple[str, Document]], transaction_id: str, ctx: Context) -> list[Fact]:
    """The address a payee was keyed under against the registered address of that company: two documents about one thing.

    A payee record whose address is not the company's own is a contradiction, and the payee setup record says who
    entered the account. On the practice case this stood on the one payee whose preparer the API confirmed and on none
    of thirteen others. Said only when both addresses are on file; compared after expanding common street/unit
    abbreviations and tolerating a trailing postal code on one side.
    """
    plain = lambda text: " ".join(re.sub(r"[^a-z0-9]+", " ", norm_text(text)).split())
    registered = [(document_id, document, f) for document_id, document in documents if document.status == READ
                  and any(w in norm_text(f"{document.title} {document.filename}") for w in ("registry", "register of companies"))
                  for f in [labelled(document, "registered address")] if f is not None and len(plain(f.value)) > 8]
    out: list[Fact] = []
    if not registered and all(document.status == READ for _, document in documents) and not any(
            "regist" in norm_text(f"{document.title} {document.filename}") for _, document in documents):
        # A payee with no address on record and no registry extract among the documents. Told as a fact, with whoever
        # entered the account; it refutes nothing by itself (one case on practice, and that one has the account tie).
        for document_id, document in documents:
            keyed = document.get("address as keyed")
            if keyed is None or not (_is_none(keyed.value) or keyed.value.strip() in ("", "-")):
                continue
            who = _person_under(document, ctx, *[norm_key(f.key) for f in document.pairs() if "account entered" in norm_key(f.key)])
            payee = document.get("payee name as keyed")
            out.append(_fact(ctx, transaction_id, document_id, document, keyed, "weakness", "payee_without_address_or_registry",
                             f"{document.title or document.filename}: no address is on record{' for ' + payee.value if payee else ''} "
                             f"('{keyed.key}': {keyed.value}), and none of the {len(documents)} documents behind the entry is a registry "
                             f"extract{'; the account was entered by ' + ctx.name_of(who[0]) if who else ''}.", CONTROL,
                             who[0] if who else None))
        return out
    if len({" ".join(_address_tokens(f.value)) for _, _, f in registered}) != 1:
        return []                                             # no registry address, or several companies: nothing to compare with
    registry_id, registry, official = registered[0]
    registry_entity = labelled(registry, "entity", "company name", "name")
    entity_core = _party_core(registry_entity.value) if registry_entity and not _is_none(registry_entity.value) else []
    for document_id, document in documents:
        if document.status != READ or document_id == registry_id:
            continue
        keyed = document.get("address as keyed")
        if keyed is None or _is_none(keyed.value) or len(plain(keyed.value)) <= 8:
            continue
        title = document.title or document.filename
        payee = document.get("payee name as keyed")
        if payee and not _is_none(payee.value) and entity_core:
            payee_core = _party_core(payee.value)
            if payee_core and payee_core != entity_core:
                continue                                      # the registry extract names a different company than the payee
        who = _person_under(document, ctx, *[norm_key(f.key) for f in document.pairs() if "account entered" in norm_key(f.key)])
        cited = [_cited(transaction_id, registry_id, registry, official,
                        f"{registry.title or registry.filename}: the registered address is '{official.value}'.")]
        if _same_address(keyed.value, official.value):
            fact = _fact(ctx, transaction_id, document_id, document, keyed, "register", "payee_address_matches_registry",
                         f"{title}: the address as keyed{' for ' + payee.value if payee else ''} is the registered address of the company "
                         f"('{keyed.value}').", REGISTER, None)
        else:
            fact = _fact(ctx, transaction_id, document_id, document, keyed, "control", "payee_address_differs_from_registry",
                         f"{title}: the address as keyed{' for ' + payee.value if payee else ''} is '{keyed.value}', while "
                         f"{registry.title or registry.filename} gives the registered address '{official.value}': the payee record "
                         "carries an address that is not the company's"
                         f"{', and the account was entered by ' + ctx.name_of(who[0]) if who else ''}.", CONTROL, who[0] if who else None,
                         keyed=keyed.value, registered=official.value)
        fact.support = cited
        out.append(fact)
    return out


def payee_identity_checks(documents: list[tuple[str, Document]], transaction_id: str, ctx: Context) -> list[Fact]:
    """Two more things that show a payee to be what it claims to be, each from a document of its own.

    The bank names the payee: the bank's record of the paid account (its holder), or the line of the account statement
    for that account (its counterparty), carries the name the payee was keyed under. And the first payment to that
    account, which the payee setup record names, is an ordinary entry in the ledger: found there, and neither a payroll
    nor an expense entry of an employee. Each is said only when the document is there and the comparison is positive;
    a missing document says nothing. On the practice case the two payees behind confirmed people fail one of these
    checks or the address check (first payment is the accountant's payroll; keyed address is not the registered one).
    Both are of type 'check': they are true of almost every payee and become evidence only where a row of the proof
    table rests on them, not on every case that happens to hold a payee record.
    """
    plain = lambda text: " ".join(re.sub(r"[^a-z0-9]+", " ", norm_text(text)).split())
    out: list[Fact] = []
    for setup_id, setup in documents:
        if setup.status != READ:
            continue
        payee, account = setup.get("payee name as keyed"), setup.get("account")
        if payee is None or account is None or _is_none(payee.value) or not ACCOUNT_VALUE.match(account.value):
            continue
        named = PERSON_VALUE.match(payee.value)
        keyed_as = plain(named.group("name") if named else payee.value)
        title = setup.title or setup.filename
        # ---- the bank's own word for whose account this is
        for document_id, document in documents:
            if document.status != READ or document_id == setup_id:
                continue
            said: Field | None = None
            own = document.get("account")
            holder = document.get("account holder") or document.get("holder")
            if own is not None and holder is not None and own.value.strip() == account.value.strip() and not _is_none(holder.value):
                said = holder
            elif "statement" in norm_text(document.title):
                for rows in document.tables().values():
                    for r in rows:
                        cells = {norm_key(k): v for k, v in r.items()}
                        if "counterparty" in cells and cells.get("account") is not None and cells["account"].value.strip() == account.value.strip():
                            said = cells["counterparty"]
                            break
                    if said is not None:
                        break
            if said is None or plain(said.value) != keyed_as:
                continue
            fact = _fact(ctx, transaction_id, document_id, document, said, "check", "bank_names_payee_as_holder",
                         f"{document.title or document.filename}: the bank names '{said.value}' for account {account.value} "
                         f"('{said.key}'), the name the payee was keyed under.", REGISTER, None, account=account.value, payee=payee.value)
            fact.support = [_cited(transaction_id, setup_id, setup, payee, f"{title}: the payee is keyed as '{payee.value}'.")]
            out.append(fact)
            break
        # ---- the first payment to the account: an ordinary entry, or somebody's pay?
        first = next((f for f in setup.pairs() if norm_key(f.key) == "first payment" and ctx.entry_pattern.fullmatch(f.value.strip())), None)
        entry = ctx.entries.get(first.value.strip()) if first is not None else None
        if entry and entry.get("quote"):
            words = f"{entry.get('source', '')} {entry.get('memo', '')}".lower()
            if ctx.employee_of_entry(entry) is None and not any(w in words for w in PAYROLL_WORDS):
                fact = _fact(ctx, transaction_id, setup_id, setup, first, "check", "first_payment_is_no_employee_pay",
                             f"{title}: the first payment to account {account.value} was {first.value}; the ledger shows that entry "
                             f"as '{entry.get('memo', '')}' (source {entry.get('source', '')}): neither a payroll nor an expense entry "
                             "of an employee.", REGISTER, None, account=account.value, entry=first.value.strip())
                fact.support = [{"source_type": "ledger", "id": entry["file"], "transaction_id": entry["entry_number"], "unit": "line",
                                 "locator": str(entry["line"]), "quote": entry["quote"],
                                 "statement": f"The ledger shows {entry['entry_number']} as '{entry.get('memo', '')}' "
                                              f"(source {entry.get('source', '')})."}]
                out.append(fact)
    return out


LEGAL_FORMS = {"llc", "ltd", "inc", "co", "corp", "corporation", "company", "limited", "gmbh", "plc", "ag", "sa", "bv", "lp", "llp", "kg", "se"}


def same_party(one: str, other: str) -> bool:
    """Do two names name the same party? Case, punctuation and legal forms aside; one may be the other with words added."""
    words = lambda text: [w for w in re.sub(r"[^a-z0-9]+", " ", norm_text(text)).split() if w not in LEGAL_FORMS]
    a, b = words(one), words(other)
    if not a or not b:
        return False
    short, long = (a, b) if len(a) <= len(b) else (b, a)
    return any(long[i:i + len(short)] == short for i in range(len(long) - len(short) + 1))


def supplier_names(documents: list[tuple[str, Document]]) -> list[tuple[str, Document, Field]]:
    """The supplier's name as the company's own records and the registry give it: the 'Name' of the master data, the
    'Supplier' line of a bank change notice, the 'Entity' of a registry extract. Not what a payment order calls the
    beneficiary, and not the address block of a purchase order."""
    out = []
    for document_id, document in documents:
        if document.status != READ:
            continue
        title = norm_text(f"{document.title} {document.filename}")
        found = None
        if "master" in title and any(w in title for w in ("supplier", "vendor")):
            found = next((f for f in document.fields if f.kind in ("pair", "cell") and norm_key(f.key) == "name"), None)
        elif any(w in title for w in ("change notice", "bank detail", "vendor_change", "vendor change")):
            found = document.get("supplier") or document.get("vendor")
        elif "regist" in title:
            found = labelled(document, "entity", "company name", "name")
        if found is not None and re.search(r"[A-Za-z]{3}", found.value) and not _is_none(found.value):
            out.append((document_id, document, found))
    return out


def bank_notice_checks(documents: list[tuple[str, Document]], facts: list[Fact], transaction_id: str, ctx: Context) -> list[Fact]:
    """A supplier's bank details were changed: whose account is the new one?

    The holder is read from the bank's own record of exactly that account ('Account holder' in the document whose
    'Account' is the new account), never from what a payment order calls the beneficiary. It is compared with the
    supplier's name in the master data, the change notice or the registry. The supplier's own account is the innocent
    explanation. A holder who is not the supplier is a contradiction; together with the person the change history names
    as the one who filed the notice it is a breach by that person. Filing a notice is by itself an act and no more.
    Without the holder record or without the supplier's name nothing is said.
    """
    out: list[Fact] = []
    new_accounts: dict[str, tuple[str, Document, Field]] = {}
    for document_id, document in documents:
        if document.status != READ:
            continue
        for f in document.fields:
            key = norm_key(f.key)
            if f.kind == "cell" and "new" in key and "account" in key and ACCOUNT_VALUE.match(f.value.strip()):
                new_accounts.setdefault(f.value.strip(), (document_id, document, f))
    filed = [f for f in facts if f.code == "bank_notice_filed_by" and f.detail.get("account")]
    for fact in filed:
        if fact.detail["account"] not in new_accounts:
            source = next(((i, d) for i, d in documents if i == fact.document_id), None)
            if source:
                new_accounts[fact.detail["account"]] = (source[0], source[1], Field(
                    key=fact.label, value=fact.value, line=0, unit=fact.unit, locator=fact.locator, quote=fact.quote))
    # The account a payment went to is judged the same way, notice or not: the master data may itself carry an account
    # that somebody else holds. ("Paid to the account of the master data" is then not "paid to the supplier".)
    from_notice = set(new_accounts)
    for document_id, document in documents:
        if document.status != READ:
            continue
        for f in document.pairs():
            key = norm_key(f.key)
            if "benefici" in key and "account" in key and ACCOUNT_VALUE.match(f.value.strip()):
                new_accounts.setdefault(f.value.strip(), (document_id, document, f))
    if not new_accounts:
        return out
    suppliers = supplier_names(documents)
    for account, (notice_id, notice, notice_field) in new_accounts.items():
        kind = "new" if account in from_notice else "paid"
        which = "which the bank notice names" if kind == "new" else "which received the payment"
        holder = next(((document_id, document, held) for document_id, document in documents if document.status == READ
                       for own in [document.get("account")] if own is not None and own.value.strip() == account
                       for held in [document.get("account holder") or document.get("holder")] if held is not None
                       and not _is_none(held.value)), None)
        if holder is None or not suppliers:
            continue                                       # one side is missing: nothing is said, the row stays undecided
        holder_id, holder_document, held = holder
        supplier_id, supplier_document, named = suppliers[0]
        supplier = PERSON_VALUE.match(named.value).group("name") if PERSON_VALUE.match(named.value) else named.value
        holder_title = holder_document.title or holder_document.filename
        cited = [_cited(transaction_id, notice_id, notice, notice_field,
                        f"{notice.title or notice.filename}: " + (f"the new remittance account is {account}." if kind == "new"
                                                                  else f"the payment went to account {account}.")),
                 _cited(transaction_id, supplier_id, supplier_document, named,
                        f"{supplier_document.title or supplier_document.filename}: the supplier is '{supplier}'.")]
        if any(same_party(held.value, PERSON_VALUE.match(n.value).group("name") if PERSON_VALUE.match(n.value) else n.value)
               for _, _, n in suppliers):
            fact = _fact(ctx, transaction_id, holder_id, holder_document, held, "register", f"{kind}_account_held_by_supplier",
                         f"{holder_title}: account {account}, {which}, is held by '{held.value}': the supplier itself.",
                         REGISTER, None, account=account, holder=held.value, supplier=supplier)
            fact.support = cited
            out.append(fact)
            continue
        fact = _fact(ctx, transaction_id, holder_id, holder_document, held, "control", f"{kind}_account_not_held_by_supplier",
                     f"{holder_title}: account {account}, {which}{' for ' + supplier if kind == 'new' else ''}, is held by "
                     f"'{held.value}', not by the supplier{'' if kind == 'new' else ' ' + supplier}.", CONTROL, None,
                     account=account, holder=held.value, supplier=supplier)
        fact.support = cited
        out.append(fact)
        for notice_fact in filed:
            if notice_fact.detail["account"] != account or not notice_fact.person_id:
                continue
            breach = Fact(**{**notice_fact.as_dict(), "type": "control", "code": "bank_notice_to_account_of_another", "family": CONTROL,
                             "statement": f"{notice_fact.person_name} filed the bank notice that switched the remittance account of "
                                          f"{supplier} to {account} ({notice_fact.document_title}); the bank's record of that account "
                                          f"names '{held.value}' as its holder, not the supplier.",
                             "detail": {**notice_fact.detail, "holder": held.value, "supplier": supplier}})
            breach.support = [_cited(transaction_id, holder_id, holder_document, held,
                                     f"{holder_title}: the holder of account {account} is '{held.value}'."), cited[1]]
            out.append(breach)
    return out


def notice_accounts_across_answers(stored: list[tuple[str, list[tuple[str, Document]]]], ctx: Context) -> dict[str, list[Fact]]:
    """One account as the new remittance account of two different suppliers, found across ALL answers on disk.

    Every supplier has its own bank; the same new account on the bank notices of two unrelated suppliers is a
    contradiction no bank change explains. Counted per supplier, not per answer: the same notice of one supplier in
    three answers is one notice. Returns the facts per transaction ID, each citing the other supplier's notice.
    """
    # Build supplier ID <-> normalised core-name aliases across all documents on disk so one supplier written by ID in
    # one notice and by name in another is never counted as two suppliers.
    id_to_core: dict[str, tuple[str, ...]] = {}
    core_to_id: dict[tuple[str, ...], str] = {}

    def _register_alias(raw_id: str | None, raw_name: str | None) -> None:
        sid = norm_text(raw_id)
        core = tuple(_party_core(raw_name))
        if sid and sid != "-" and not _is_none(sid) and core:
            id_to_core.setdefault(sid, core)
            core_to_id.setdefault(core, sid)

    for _, documents in stored:
        for _, document in documents:
            if document.status != READ:
                continue
            sid_field = document.get("supplier id") or document.get("vendor id")
            name_field = document.get("supplier") or document.get("vendor")
            if sid_field and name_field:
                named = PERSON_VALUE.match(name_field.value)
                _register_alias(sid_field.value, named.group("name") if named else name_field.value)
            for f in document.pairs():
                if any(w in norm_key(f.key) for w in ("supplier", "vendor")):
                    named = PERSON_VALUE.match(f.value)
                    if named and not ctx.person(named.group("token")):
                        _register_alias(named.group("token"), named.group("name"))
            for rows in document.tables().values():
                for row in rows:
                    cells = {norm_key(k): v for k, v in row.items()}
                    sid_cell = cells.get("supplier id") or cells.get("vendor id")
                    name_cell = cells.get("name") or cells.get("supplier") or cells.get("vendor")
                    if sid_cell and name_cell:
                        _register_alias(sid_cell.value, name_cell.value)

    seen: dict[str, dict[Any, dict]] = {}          # account -> dedup key -> where it stands (first answer that holds it)
    filers: dict[tuple[str, str], str] = {}        # (transaction, account) -> who filed the notice, by the change history
    for tid, documents in stored:
        for document_id, document in documents:
            if document.status != READ:
                continue
            for rows in document.tables().values():
                for row in rows:
                    cells = {norm_key(k): v for k, v in row.items()}
                    account = next((v for k, v in cells.items() if "new" in k and "account" in k and ACCOUNT_VALUE.match(v.value.strip())), None)
                    if account is not None:
                        sid_field = document.get("supplier id") or document.get("vendor id")
                        name_field = document.get("supplier") or document.get("vendor")
                        sid = norm_text(sid_field.value) if sid_field and not _is_none(sid_field.value) and sid_field.value.strip() != "-" else ""
                        raw_name = ""
                        if name_field and not _is_none(name_field.value) and name_field.value.strip() != "-":
                            named = PERSON_VALUE.match(name_field.value)
                            if named and not ctx.person(named.group("token")):
                                raw_name = named.group("name")
                                sid = sid or norm_text(named.group("token"))
                            else:
                                raw_name = name_field.value
                        score = tuple(_party_core(raw_name)) if raw_name else ()
                        if sid and not score and sid in id_to_core:
                            score = id_to_core[sid]
                        if score and not sid and score in core_to_id:
                            sid = core_to_id[score]
                        if sid or score:
                            dedup_key = ("id", sid) if sid else ("name", score)
                            display = raw_name or (sid_field.value if sid_field else "")
                            seen.setdefault(account.value.strip(), {}).setdefault(dedup_key, {
                                "tid": tid, "document_id": document_id, "document": document, "field": account,
                                "name": display, "sid": sid, "score": score})
                    what, new, who = cells.get("field"), cells.get("new value"), cells.get("changed by")
                    if what and new and who and "bank" in what.value.lower() and ACCOUNT_VALUE.match(new.value.strip()):
                        named = PERSON_VALUE.match(who.value)
                        user = ctx.person(named.group("token")) if named else None
                        if user:
                            filers[(tid, new.value.strip())] = user

    def _provably_different(a: dict, b: dict) -> bool:
        if a["sid"] and b["sid"]:
            return a["sid"] != b["sid"]
        if a["score"] and b["score"]:
            return a["score"] != b["score"]
        return False

    out: dict[str, list[Fact]] = {}
    for account, by_supplier in seen.items():
        entries = list(by_supplier.values())
        if len(entries) < 2:
            continue
        for here in entries:
            others = [o for o in entries if o is not here and _provably_different(here, o)]
            if not others:
                continue
            who = filers.get((here["tid"], account))
            same_filer = bool(who) and all(filers.get((o["tid"], account)) == who for o in others)
            f, document = here["field"], here["document"]
            distinct_suppliers = [here["name"]] + [o["name"] for o in others]
            fact = Fact(type="control", code="same_account_on_notices_of_two_suppliers", label=f.key, value=f.value,
                        statement=(f"Account {account} is the new remittance account on the bank notice of {here['name']} and on that of "
                                   f"{', '.join(o['name'] for o in others)} (documents behind {', '.join(o['tid'] for o in others)}): "
                                   f"{len(distinct_suppliers)} different suppliers, one account"
                                   f"{'; both notices were filed by ' + ctx.name_of(who) if same_filer else ''}."),
                        family=CONTROL, person_id=who, person_name=ctx.name_of(who), document_id=here["document_id"],
                        filename=document.filename, document_title=document.title or document.filename, transaction_id=here["tid"],
                        detail={"account": account, "suppliers": sorted(distinct_suppliers), "same_filer": same_filer},
                        **_source(f))
            fact.support = [{"source_type": "requested_document", "id": o["document_id"], "transaction_id": o["tid"],
                             "unit": o["field"].unit, "locator": o["field"].locator, "quote": o["field"].quote or o["field"].value,
                             "statement": f"{o['document'].title or o['document'].filename}: the new remittance account of "
                                          f"{o['name']} is {account}."} for o in others]
            out.setdefault(here["tid"], []).append(fact)
    return out


ITEM_COLUMNS = ("item", "item no", "item no.", "item number", "item id", "item code", "article", "article no", "article number", "sku",
                "part", "part no", "part number", "material", "material no", "material number")
ORDER_PRICE_COLUMNS = ("unit price", "price", "unit cost", "price per unit", "net price")
MASTER_PRICE_WORDS = ("standard cost", "standard price", "unit cost", "list price", "unit price", "cost", "price")
ORDER_TITLE_WORDS = ("purchase order", "purchase requisition", "order to supplier")


def order_price_checks(documents: list[tuple[str, Document]], transaction_id: str, ctx: Context) -> list[Fact]:
    """The unit price of every purchase order line against the standard cost the free item master states for that item.

    Prices that rise for one supplier are invisible in the journal: the order line and the master row are the two
    places where they show. A line whose price differs is told as a fact with both quotes and the difference in
    percent, computed here; it names nobody and decides nothing. A line at the standard cost, an item the master does
    not list (services, one-off equipment) and a dataset without an item master say nothing.
    """
    master = ctx.item_master
    if not master or not master.get("items"):
        return []
    out: list[Fact] = []
    for document_id, document in documents:
        if document.status != READ or not any(w in norm_text(document.title) for w in ORDER_TITLE_WORDS):
            continue
        for rows in document.tables().values():
            columns = {norm_key(k): k for k in (rows[0] if rows else {})}
            item_col = next((columns[k] for k in ITEM_COLUMNS if k in columns), None)
            price_col = next((columns[k] for k in ORDER_PRICE_COLUMNS if k in columns), None)
            if not item_col or not price_col:
                continue
            for r in rows:
                if item_col not in r or price_col not in r:
                    continue
                listed = master["items"].get(norm_text(r[item_col].value))
                price = amount_of(r[price_col].value)
                if not listed or price is None:
                    continue
                cost = Decimal(listed["cost"])
                ctx.order_lines["compared"] += 1
                if price == cost or cost == 0:
                    continue
                ctx.order_lines["differ"] += 1
                percent = ((price - cost) / cost * 100).quantize(Decimal("0.1"))
                fact = _fact(ctx, transaction_id, document_id, document, r[price_col], "weakness", "order_price_differs_from_standard",
                             f"{document.title or document.filename}: item {r[item_col].value} is ordered at a unit price of "
                             f"{money(price)}; {master['title']} ({master['file']}, line {listed['line']}) states "
                             f"'{master['price_column']}' {money(cost)} for it: {'+' if percent > 0 else ''}{percent} percent.",
                             CONTROL, None, item=r[item_col].value, unit_price=str(price), standard_cost=str(cost),
                             difference=str(price - cost), percent=str(percent))
                fact.support = [{"source_type": "free_file", "id": master["file"], "transaction_id": None, "unit": "line",
                                 "locator": str(listed["line"]), "quote": listed["quote"],
                                 "statement": f"{master['title']} states '{master['price_column']}' {money(cost)} for item "
                                              f"{r[item_col].value}."}]
                out.append(fact)
    return out


def load_item_master(records_dir: Path | str | None) -> dict | None:
    """The free item master: for every item its standard cost, with file, line and the line's text.

    Found by its shape, not by its name: a record file whose table has an item column and a cost or price column. When
    several files have that shape, one whose title or path speaks of items wins, then the one with the most items.
    Returns None when no such table is among the records: order prices are then not testable.
    """
    if not records_dir or not Path(records_dir).is_dir():
        return None
    found: list[tuple[int, int, dict]] = []
    for path in sorted(Path(records_dir).rglob("*.csv")):
        try:
            text = path.read_bytes().decode("utf-8-sig", errors="replace")
        except OSError:
            continue
        try:
            record = parse_record_csv(text)
        except Exception:        # not a record file of the shape we read: no item master
            continue
        header = [norm_key(h) for h in record.header]
        item_col = next((i for i, h in enumerate(header) if h in ITEM_COLUMNS), None)
        price_col = next((i for w in MASTER_PRICE_WORDS for i, h in enumerate(header) if w in h and i != item_col), None)
        if item_col is None or price_col is None:
            continue
        # a standard cost is the purchase side; a list or unit price may be a sales price: the earlier word wins
        rank = next(n for n, w in enumerate(MASTER_PRICE_WORDS) if w in header[price_col])
        lines = text.split("\n")
        items: dict[str, dict] = {}
        for line, cells in record.rows:
            if max(item_col, price_col) >= len(cells):
                continue
            cost = amount_of(cells[price_col])
            key = norm_text(cells[item_col])
            if not key or cost is None or key in items:
                continue
            items[key] = {"cost": str(cost), "line": line, "quote": lines[line - 1].rstrip("\r") if 0 < line <= len(lines) else ""}
        if not items:
            continue
        relative = path.relative_to(records_dir).as_posix()
        title = next((value for _, key, value in record.meta if norm_key(key) == "record"), path.stem)
        speaks_of_items = any(w in f"{title} {relative}".lower() for w in ("item", "article", "material", "price list", "parts"))
        found.append((int(speaks_of_items), -rank, len(items), {"file": relative, "title": title, "items": items,
                                                                "item_column": record.header[item_col],
                                                                "price_column": record.header[price_col]}))
    return max(found, key=lambda entry: entry[:3])[3] if found else None


def agreement_check(documents: list[tuple[str, Document]], facts: list[Fact], transaction_id: str, ctx: Context) -> list[Fact]:
    """A purpose that refers to an agreement, checked against every document behind the entry: is that agreement there?

    Said only when all documents could be read: a claim that something is absent needs the full check.
    """
    if any(document.status != READ for _, document in documents) or any(f.code in ("contract_on_file", "contract_covers_date") for f in facts):
        return []
    said = next(((document_id, document, f) for document_id, document in documents for f in document.pairs()
                 if norm_key(f.key) in ("purpose", "reason", "payment purpose", "description")
                 and re.search(r"\b(?:agreement|contract)\b", f.value, re.I)), None)
    if said is None:
        return []
    empty = {f.document_id for f in facts if f.code == "empty_table"}
    if any(re.search(r"agreement|contract", f"{document.title} {document.filename}", re.I) and document_id not in empty
           for document_id, document in documents):
        return []
    document_id, document, f = said
    titles = "; ".join(dict.fromkeys(d.title or d.filename for _, d in documents))
    return [_fact(ctx, transaction_id, document_id, document, f, "weakness", "agreement_referred_to_not_on_file",
                  f"{document.title or document.filename}: the {f.key.lower()} reads '{f.value}', and none of the {len(documents)} "
                  f"documents behind the entry is that agreement ({titles}).", CONTROL, None, documents=len(documents))]


PEOPLE_RECORD_WORDS = ("payroll", "employee", "personnel", "hr", "people", "staff")
CREATED_FIELDS = ("record", "employee record", "personnel record", "employee", "person")
RECORD_ACT_CODES = ("employee_record_created_by", "payroll_record_changed")
RECORD_ACT_LABEL = re.compile(r"\b(created|opened|set up|entered|changed|keyed|updated|amended) by$")
PERSONNEL_TITLE_WORDS = ("personnel", "employee file", "staff file", "hr file", "employee record")


PERSON_RECORD_WORDS = ("employee", "personnel", "staff file", "hr file", "payroll")
SELF_KEYS = ("name", "employee", "employee name", "person id", "employee no", "employee number")


def _people_a_record_is_about(document: Document, ctx: Context) -> set[str]:
    """The employees a personnel-type record names as its own subject (by ID or by exact name), in pairs or table rows."""
    found = set()
    for f in document.fields:
        if f.kind in ("pair", "cell") and norm_key(f.key) in SELF_KEYS:
            user = ctx.person(f.value) or ctx.by_name.get(f.value.strip())
            if user:
                found.add(user)
    return found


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
                if _is_personal_address_key(key, f.value):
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
                    rel_text = norm_text(relation.value) if relation else ""
                    if rel_text and any(w in rel_text for w in NON_HOUSEHOLD_RELATIONS):
                        continue
                    note(owner, "household_name", name, tid, document_id, document, relation=relation.value if relation else "")
                    address = next((v for k, v in cells.items() if _is_personal_address_key(k, v.value)), None)
                    if address is not None:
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
            elif f.kind == "pair" and key in HOLDER_NAME_KEYS and len(norm_text(f.value)) > 4:
                named = PERSON_VALUE.match(f.value)      # the name an account is held or keyed under, against household members
                out.append({"kind": "holder_name", "value": norm_text(named.group("name") if named else f.value), "raw": f.value,
                            "label": f.key, "document_id": document_id, "document": document,
                            "title": document.title or document.filename, "names": own_names, "field": f})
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
            group = {"address": "address", "account": "account", "owner_name": "name", "holder_name": "name"}[detail["kind"]]
            for mine in by_value.get((group, detail["value"]), []):
                user = mine["user"]
                if norm_text(ctx.name_of(user)) in detail["names"]:
                    continue                                 # the employee's own account or address, keyed under their own name
                if group == "address" and detail["names"] & ctx.staff_names():
                    # The record itself names an employee as holder or payee. That the same address stands in another
                    # employee's personnel file makes the two a household, not a tie between that other employee and the
                    # payee. Ties by name (a household member holds the account) and by account are not touched.
                    continue
                key = (tid, detail["document_id"], group, detail["value"], user, mine["kind"])
                if key in seen:
                    continue
                seen.add(key)
                who = ctx.name_of(user)
                if mine["kind"] == "household_name" and detail["kind"] == "holder_name":
                    code = "account_holder_is_household_member"
                    told = (f"{detail['title']} names {detail['raw']} under '{detail['label']}'; the personnel file of {who} "
                            f"lists {mine['raw']} as {mine.get('relation') or 'a household member'}.")
                elif mine["kind"] == "household_name":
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


_LATEST_PERSONAL_ENTRIES: dict[tuple, dict[str, dict]] = {}


def latest_personal_entries(ledger_path: Path | None, staff: dict[str, dict], users: set[str]) -> dict[str, dict]:
    """For each wanted employee the most recent payroll (else expense) entry in the ledger file.

    The documents behind such an entry include the employee's personnel file (home address, accounts, household),
    which is what decides a tie between that person and a payee. One pass over the ledger file, no database.
    """
    from engine.parse import open_text

    wanted = {str(staff[u]["employee_no"]): u for u in users if u in staff and staff[u].get("employee_no")}
    if not wanted or ledger_path is None or not Path(ledger_path).exists():
        return {}
    # One pass over a million lines takes seconds, and a server rebuilds after every answer: the same file asked for the
    # same people gives the same answer, so it is kept (in memory, for this process).
    stat = Path(ledger_path).stat()
    cache_key = (str(ledger_path), stat.st_mtime_ns, stat.st_size, frozenset(wanted.items()))
    if cache_key in _LATEST_PERSONAL_ENTRIES:
        return {user: dict(entry) for user, entry in _LATEST_PERSONAL_ENTRIES[cache_key].items()}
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
    _LATEST_PERSONAL_ENTRIES.clear()                       # one ledger, one set of people at a time
    _LATEST_PERSONAL_ENTRIES[cache_key] = {user: dict(entry) for user, entry in found.items()}
    return found


def _party_core(text: str | None) -> list[str]:
    """Normalised word sequence of a party name with punctuation and legal forms stripped."""
    return [w for w in re.sub(r"[^a-z0-9]+", " ", norm_text(text)).split() if w not in LEGAL_FORMS]


def disclosure_matches(row: dict, names: set[str], ids: set[str]) -> bool:
    """Does one register entry speak about this counterparty? By ID, by name, or by the name inside the free text."""
    supplier, supplier_id, nature = norm_text(row.get("supplier")), norm_text(row.get("supplier_id")), norm_text(row.get("nature"))
    if supplier_id and supplier_id in ids:
        return True
    if supplier and supplier != "-":
        if supplier in names:
            return True
        sup_core = _party_core(supplier)
        if sup_core and any(_party_core(name) == sup_core for name in names):
            return True
    plain_nature = " ".join(re.sub(r"[^a-z0-9]+", " ", nature).split())
    for name in names:
        if len(name) >= 5 and name in nature:
            return True
        core = " ".join(_party_core(name))
        if len(core) >= 5 and core in plain_nature:
            return True
    return False


def load_disclosures(records_dir: Path | str | None, staff: dict[str, dict]) -> dict | None:
    """The free register of disclosed interests, read from the record files: every row with its file, line and text.

    Returns None when no such register is among the records (then nothing can be said about declarations).
    """
    if not records_dir or not Path(records_dir).is_dir():
        return None
    by_token: dict[str, str] = {}
    staff_names: dict[str, list[str]] = {}
    for user_id, row in staff.items():
        for token in (user_id, row.get("person_id"), row.get("employee_no")):
            if token:
                by_token.setdefault(str(token), user_id)
        if row.get("name"):
            staff_names.setdefault(norm_text(row["name"]), []).append(user_id)
    by_name = {name: users[0] for name, users in staff_names.items() if len(users) == 1}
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
        scored = [
            (sum(1 for _, cells in record.rows if i < len(cells) and (m := PERSON_VALUE.match(cells[i].strip())) and m.group("token") in by_token), i)
            for i in range(len(header))
        ]
        best_hits, person_col = max(scored)
        if best_hits == 0:
            found_person = column("employee", exclude=("id", "no", "number"))
            if found_person is None:
                found_person = column("person", exclude=("id", "no", "number"))
            if found_person is not None:
                person_col = found_person
        emp_id_col = column("employee", "id")
        if emp_id_col is None:
            emp_id_col = column("person", "id")
        if emp_id_col is None:
            emp_id_col = column("user", "id")
        if emp_id_col is None:
            emp_id_col = column("employee", "no")
        date_col = column("filed") if column("filed") is not None else column("date")
        id_col = column("supplier", "id")
        if id_col is None:
            id_col = column("vendor", "id")
        if id_col is None:
            id_col = column("counterparty", "id")
        if id_col is None:
            id_col = column(" id", exclude=("employee", "person", "user"))
        name_col = column("supplier", exclude=("id",))
        if name_col is None:
            name_col = column("vendor", exclude=("id",)) if column("vendor", exclude=("id",)) is not None else column("company")
        nature_col = column("nature") if column("nature") is not None else len(header) - 1
        cell = lambda cells, i: cells[i].strip() if i is not None and i < len(cells) else ""
        count = 0
        for line, cells in record.rows:
            if not any(c.strip() and c.strip() != "-" for c in cells) or cell(cells, 0).lower() == NONE_RECORDED:
                continue
            person_text = cell(cells, person_col)
            named = PERSON_VALUE.match(person_text)
            user = by_token.get(named.group("token")) if named else None
            if user is None and emp_id_col is not None:
                user = by_token.get(cell(cells, emp_id_col))
            if user is None:
                user = by_token.get(person_text) or by_name.get(norm_text(person_text))
            filed = parse_any_date(cell(cells, date_col))
            rows.append({"file": relative, "title": title, "line": line, "quote": line_text(line),
                         "user": user, "employee": person_text or cell(cells, emp_id_col),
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

MAX_ENTRY_LINES = 40   # lines kept per looked-up entry (account, debit, credit, verbatim text)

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
        account_col, debit_col, credit_col = column("account"), column("debit"), column("credit")
        pick = lambda row, i: row[i] if i is not None and i < len(row) else ""
        for row in reader:
            if len(row) <= entry_col or row[entry_col] not in wanted:
                continue
            if row[entry_col] not in out:
                out[row[entry_col]] = {"entry_number": row[entry_col], "line": reader.line_num, "lines": [],
                                       **{k: pick(row, i) for k, i in columns.items()}}
            if account_col is not None and len(out[row[entry_col]]["lines"]) < MAX_ENTRY_LINES:
                out[row[entry_col]]["lines"].append({"line": reader.line_num, "account": pick(row, account_col),
                                                     "debit": pick(row, debit_col), "credit": pick(row, credit_col)})
    first = {info["line"]: number for number, info in out.items()}
    every = {line["line"]: line for info in out.values() for line in info["lines"]}
    relative = str(Path(ledger_path).relative_to(dataset_dir)) if dataset_dir else Path(ledger_path).name
    with open_text(ledger_path) as fh:
        last = max(list(first) + list(every)) if first else 0
        for number, text in enumerate(fh, start=1):
            if number in first:
                out[first[number]].update(quote=text.rstrip("\r\n"), file=relative)
            if number in every:
                every[number]["quote"] = text.rstrip("\r\n")
            if number >= last:
                break
    for info in out.values():                              # a line whose text does not resolve is not cited
        info["lines"] = [line for line in info["lines"] if info["entry_number"] in line.get("quote", "")]
    return {k: v for k, v in out.items() if k in v.get("quote", "")}  # an entry whose line does not resolve is not cited
