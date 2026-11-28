"""The in-memory company: people, business partners, ledger entries and document specifications.

Everything is built symbolically first. Entry numbers and document numbers
(invoice, order, receipt numbers and so on) are handed out only at the end, in
date order across ordinary and scheme postings alike, so that a number never
tells which postings were added by a fraud scheme.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from datetime import date, timedelta
from random import Random
from typing import Any, Callable, Iterable

COLUMNS = [
    "Entry number", "Line", "Line ID", "Parent line ID", "Posting date", "Source", "Document number", "Memo",
    "Account", "Debit", "Credit", "Preparer", "Approver", "Status", "Company", "Company code", "Preparer ID",
    "Approver ID",
]

# Chart of accounts in the layout the ledger uses ("Source account <code> <name>").
CHART = {
    "ACCRUED 001": "Accrued expenses",
    "ACCRUED INTEREST 001": "Accrued interest payable",
    "ACCUM DEPR 001": "Accumulated depreciation",
    "AP 001": "Accounts payable",
    "AR 001": "Accounts receivable",
    "BANK FEES 001": "Bank charges",
    "CAPITAL 001": "Retained earnings",
    "CASH 001": "Cash",
    "CASH 002": "Payroll bank account",
    "COGS 001": "Cost of goods sold",
    "DEPR EXPENSE 001": "Depreciation expense",
    "FIXED ASSET 001": "Property and equipment",
    "FREIGHT 001": "Freight and logistics",
    "INSURANCE 001": "Insurance",
    "INTEREST 001": "Interest income",
    "INTEREST EXPENSE 001": "Interest expense",
    "INVENTORY 001": "Inventory",
    "INVENTORY ADJ 001": "Stock count variance",
    "LOAN 001": "Term loan payable",
    "MARKETING 001": "Marketing",
    "MEALS 001": "Meals and entertainment",
    "OFFICE 001": "Office and supplies",
    "PAYROLL TAX 001": "Employer payroll taxes",
    "PROF FEES 001": "Professional fees",
    "RENT 001": "Rent and occupancy",
    "REPAIRS 001": "Repairs and maintenance",
    "SALES TAX 001": "Sales tax payable",
    "SERVICE REVENUE 001": "Product sales",
    "SERVICE REVENUE 002": "Installation and service revenue",
    "SHARE CAPITAL 001": "Share capital",
    "TRAVEL 001": "Travel",
    "UTILITIES 001": "Utilities",
    "WAGES 001": "Wages and salaries",
    "WH PAYABLE 001": "Payroll withholdings payable",
}


def money(cents: int) -> str:
    """Ledger and record format: 1234.56"""
    sign = "-" if cents < 0 else ""
    cents = abs(cents)
    return f"{sign}{cents // 100}.{cents % 100:02d}"


def money_doc(cents: int) -> str:
    """Document format: 1,234.56"""
    sign = "-" if cents < 0 else ""
    cents = abs(cents)
    return f"{sign}{cents // 100:,}.{cents % 100:02d}"


MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
          "November", "December"]


def us_date(d: date) -> str:
    return d.strftime("%m/%d/%Y")


def long_date(d: date) -> str:
    return f"{d.day} {MONTHS[d.month - 1]} {d.year}"


def month_date(d: date) -> str:
    return f"{MONTHS[d.month - 1]} {d.day}, {d.year}"


def period(d: date) -> str:
    return f"{d.year}-{d.month:02d}"


class Num:
    """A document number that is assigned later, in date order within its series."""

    __slots__ = ("series", "when", "tie", "fmt", "value")

    def __init__(self, series: str, when: date, tie: float, fmt: str) -> None:
        self.series, self.when, self.tie, self.fmt, self.value = series, when, tie, fmt, None

    def __str__(self) -> str:
        if self.value is None:
            raise RuntimeError(f"number of series {self.series} used before it was assigned")
        return self.value


class Fixed:
    """A number known up front, with the same interface as ``Num``."""

    __slots__ = ("value",)

    def __init__(self, value: str) -> None:
        self.value = value

    def __str__(self) -> str:
        return self.value


@dataclass(eq=False)
class Person:
    uid: int  # creation order; the public person ID is handed out at the end, in shuffled order
    emp_no: str
    name: str
    role: str
    title: str
    department: str
    site: str
    manager: "Person | None"
    account: str
    salary: int
    start: date
    end: date | None = None
    created_by: "Person | None" = None
    hiring_request: str = ""
    manager_shown: bool = True  # False: the directory prints "-" although the person is not the top of the tree
    account_holder: str = ""  # name the bank confirms for the account; empty means the person's own name
    notes: list = field(default_factory=list)  # personnel file notes: (date, author Person, text)
    time_records: str = "regular"  # "regular", "none" or a free text such as an approved leave
    pid: str = ""
    created_on: date | None = None

    def tag(self) -> str:
        return f"{self.name} ({self.pid})"


@dataclass(eq=False)
class Supplier:
    uid: int  # creation order; the public supplier ID follows the onboarding date
    name: str
    category: str  # goods | services | equipment
    trade: str
    account: str  # ledger account its invoices are booked to
    city: str
    address: str
    reg_no: str
    bank_account: str
    terms: int
    onboarded_on: date
    onboarded_by: Person
    inv_fmt: str
    members: list  # (name, holding text, since date)
    officers: list  # (name, role, appointed date)
    incorporated: date
    weight: float = 1.0
    items: list = field(default_factory=list)  # (code, description, unit, unit price in cents)
    mail: list = field(default_factory=list)  # (sent datetime text, from, to, subject, body, [persons])
    delivery_terms: str = "DAP buyer site"
    statement_notes: list = field(default_factory=list)  # extra lines on the supplier's statement of account
    pdf_invoices: bool = False
    registry_status: str = "active"
    sid: str = ""
    listed: bool = True

    @property
    def legal_form(self) -> str:
        return {"LLC": "Limited liability company", "Inc": "Corporation", "Corp": "Corporation", "LP": "Limited partnership",
                "Ltd": "Private limited company", "Co": "Company"}.get(self.name.split()[-1], "Company")


@dataclass(eq=False)
class Customer:
    uid: int
    name: str
    city: str
    address: str
    rep: Person
    weight: float
    delay: int  # typical days from invoice to payment
    file_notes: list = field(default_factory=list)  # (heading, text, [persons]) shown in the customer file extract
    agreements: list = field(default_factory=list)  # text lines; empty prints "None recorded"
    cid: str = ""


class Doc:
    """One document of the store. ``render`` runs after all numbers are assigned."""

    __slots__ = ("key", "kind", "stem", "ext", "render", "names", "readable", "doc_id", "data", "filename", "note")

    def __init__(self, key: str, kind: str, stem: Any, ext: str, render: Callable[[], Any], names: Iterable[Person]):
        self.key, self.kind, self.stem, self.ext, self.render = key, kind, stem, ext, render
        self.names = list(dict.fromkeys(names))
        self.readable = True
        self.doc_id = ""
        self.data = b""
        self.filename = ""
        self.note = ""


CONTENT_TYPES = {"html": "text/html", "csv": "text/csv", "pdf": "application/pdf"}


class Entry:
    """One journal entry. ``memo`` and ``doc_no`` may be ``(format, args...)`` and are resolved at the end."""

    __slots__ = ("date", "source", "doc_no", "memo", "lines", "preparer", "approver", "tie", "number", "docs",
                 "unavailable", "kind", "first_line_id", "obj")

    def __init__(self, when, source, doc_no, memo, lines, preparer, approver, tie, kind, obj=None):
        self.date, self.source, self.doc_no, self.memo, self.lines = when, source, doc_no, memo, lines
        self.preparer, self.approver, self.tie, self.kind, self.obj = preparer, approver, tie, kind, obj
        self.number = ""
        self.docs: list[Doc] = []
        self.unavailable: list[dict] = []
        self.first_line_id = 0

    def amount(self) -> int:
        return sum(debit for _, debit, _ in self.lines)

    def __str__(self) -> str:  # lets an entry be used as a memo argument ("Reversal of GJ-...")
        if not self.number:
            raise RuntimeError("entry number used before it was assigned")
        return self.number


def resolve(value: Any) -> str:
    if isinstance(value, tuple):
        return value[0].format(*[str(a) for a in value[1:]])
    return str(value)


class World:
    def __init__(self, seed: int, year: int = 2025) -> None:
        self.seed = seed
        self.year = year
        self._rngs: dict[str, Random] = {}
        self.start = date(year, 1, 1)
        self.end = date(year + 1, 1, 31)
        self.bdays = [d for d in (self.start + timedelta(days=i) for i in range((self.end - self.start).days + 1))
                      if d.weekday() < 5 and d != self.start]
        self._bday_index = {d: i for i, d in enumerate(self.bdays)}
        self.months = [(year, m) for m in range(1, 13)] + [(year + 1, 1)]
        self.company: dict[str, Any] = {}
        self.people: list[Person] = []
        self.suppliers: list[Supplier] = []
        self.customers: list[Customer] = []
        self.entries: list[Entry] = []
        self.docs: dict[str, Doc] = {}
        self.nums: list[Num] = []
        self.series: dict[str, tuple[int, int, int]] = {}  # series -> (start, smallest step, largest step)
        self.payments: list[Any] = []  # objects with .paid_on, .tie and .payref, numbered by payment run
        self.disclosures: list[dict] = []
        self.delegations: list[dict] = []
        self.opening_items: list[dict] = []
        self.purchases: list[Any] = []
        self.sales: list[Any] = []
        self.claims: list[Any] = []
        self.truth: dict[str, Any] = {"schemes": [], "lookalikes": [], "traps": [], "honest_mistakes": []}
        self.used_accounts: set[str] = set()
        self.used_names: set[str] = set()
        self.used_brands: set[str] = set()
        self.reserved: set[int] = set()  # uid of people already cast in a scheme, a twin or a mistake
        self._uid = 0

    # ---- randomness and calendar ----------------------------------------------------------

    def uid(self) -> int:
        self._uid += 1
        return self._uid

    def rng(self, label: str) -> Random:
        """An independent stream per purpose, so adding a scheme never shifts the ordinary business."""
        if label not in self._rngs:
            self._rngs[label] = Random(f"paper-trail-synth/{self.seed}/{label}")
        return self._rngs[label]

    def bday(self, d: date, direction: int = 1) -> date:
        """The business day on or after (``direction`` 1) or on or before (-1) ``d``, clamped to the ledger period."""
        d = min(max(d, self.bdays[0]), self.bdays[-1])
        while d not in self._bday_index:
            d += timedelta(days=direction)
            d = min(max(d, self.bdays[0]), self.bdays[-1])
        return d

    def shift(self, d: date, business_days: int) -> date | None:
        """``business_days`` after ``d``; None when that falls outside the ledger period."""
        i = self._bday_index[self.bday(d)] + business_days
        return self.bdays[i] if 0 <= i < len(self.bdays) else None

    def month_days(self, year: int, month: int) -> list[date]:
        return [d for d in self.bdays if d.year == year and d.month == month]

    def in_period(self, d: date) -> bool:
        return self.bdays[0] <= d <= self.bdays[-1]

    # ---- people ---------------------------------------------------------------------------

    def role(self, code: str) -> list[Person]:
        return [p for p in self.people if p.role == code]

    def one(self, code: str) -> Person:
        return self.role(code)[0]

    def new_account(self, rng: Random) -> str:
        while True:
            account = "ACCT-" + str(rng.randint(10 ** 11, 10 ** 12 - 1))
            if account not in self.used_accounts:
                self.used_accounts.add(account)
                return account

    # ---- numbers, entries, documents ------------------------------------------------------

    def num(self, series: str, when: date, fmt: str) -> Num:
        n = Num(series, when, self.rng("ties").random(), fmt)
        self.nums.append(n)
        return n

    def post(self, when: date, source: str, doc_no: Any, memo: Any, lines: list[tuple[str, int, int]],
             preparer: Person | None = None, approver: Person | None = None, kind: str = "", obj: Any = None,
             tie: float | None = None) -> Entry:
        lines = [(a, d, c) for a, d, c in lines if d or c]
        if sum(d for _, d, _ in lines) != sum(c for _, _, c in lines) or not lines:
            raise ValueError(f"unbalanced entry: {memo!r} {lines!r}")
        for account, debit, credit in lines:
            if account not in CHART or debit < 0 or credit < 0 or (debit and credit):
                raise ValueError(f"bad line {account!r} {debit} {credit} in {memo!r}")
        if not self.in_period(when) and when != self.start:
            raise ValueError(f"posting date {when} outside the ledger period: {memo!r}")
        entry = Entry(when, source, doc_no, memo, lines, preparer, approver,
                      self.rng("ties").random() if tie is None else tie, kind, obj)
        self.entries.append(entry)
        return entry

    def doc(self, key: str, kind: str, stem: Any, render: Callable[[], Any], names: Iterable[Person] = (),
            ext: str = "html") -> Doc:
        """Register a document once; the same key returns the same document (shared records keep one ID)."""
        if key not in self.docs:
            self.docs[key] = Doc(key, kind, stem, ext, render, names)
        return self.docs[key]

    def doc_id(self, key: str) -> str:
        return "d-" + hashlib.sha256(f"paper-trail-synth/{self.seed}/{key}".encode()).hexdigest()[:20]
