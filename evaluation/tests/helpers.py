"""Read a generated dataset back from disk, the way a consumer would."""

from __future__ import annotations

import csv
import gzip
import io
import json
import os
import re
from collections import OrderedDict
from datetime import date, datetime
from functools import cached_property
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]


def practice_dir() -> Path | None:
    """The organisers' practice dataset, if it is on this machine (it is never committed)."""
    override = os.environ.get("PAPER_TRAIL_PRACTICE")
    candidates = [Path(override)] if override else [parent / "data" / "practice" for parent in (REPO, *REPO.parents)]
    for candidate in candidates:
        if (candidate / "records" / "company" / "staff-directory.csv").is_file():
            return candidate
    return None


def read_record(path: Path) -> tuple[list[list[str]], list[str], list[list[str]], list[list[str]]]:
    """A record CSV as (preamble, header, rows, footer rows that are narrower than the header)."""
    rows = list(csv.reader(io.StringIO(path.read_text(encoding="utf-8-sig"), newline="")))
    blank = next(i for i, row in enumerate(rows) if not any(cell.strip() for cell in row))
    header = rows[blank + 1]
    body = [row for row in rows[blank + 2:] if any(cell.strip() for cell in row)]
    return rows[:blank], header, [r for r in body if len(r) == len(header)], [r for r in body if len(r) != len(header)]


def cents(text: str) -> int:
    if not text:
        return 0
    sign = -1 if text.startswith("-") else 1
    whole, _, fraction = text.lstrip("-").partition(".")
    return sign * (int(whole) * 100 + int(fraction.ljust(2, "0")[:2]))


def visible_text(path: Path) -> str:
    """Text of an HTML or CSV document without the page furniture (title, style)."""
    text = path.read_text(encoding="utf-8")
    if path.suffix == ".html":
        text = text[text.index("<body>"):]
    return text


class Dataset:
    def __init__(self, folder: Path) -> None:
        self.dir = Path(folder)

    @cached_property
    def ledger_text(self) -> str:
        return gzip.open(self.dir / "raw" / "ledger.csv.gz", "rt", encoding="utf-8", newline="").read()

    @cached_property
    def header(self) -> list[str]:
        return next(csv.reader(io.StringIO(self.ledger_text, newline="")))

    @cached_property
    def rows(self) -> list[dict[str, str]]:
        return list(csv.DictReader(io.StringIO(self.ledger_text, newline="")))

    @cached_property
    def entries(self) -> "OrderedDict[str, list[dict[str, str]]]":
        out: OrderedDict[str, list[dict[str, str]]] = OrderedDict()
        for row in self.rows:
            out.setdefault(row["Entry number"], []).append(row)
        return out

    @cached_property
    def truth(self) -> dict:
        return json.loads((self.dir / "truth.json").read_text(encoding="utf-8"))

    @cached_property
    def index(self) -> dict:
        return json.loads((self.dir / "pbc" / "index.json").read_text(encoding="utf-8"))

    @cached_property
    def staff(self) -> list[dict[str, str]]:
        _, header, rows, _ = read_record(self.dir / "records" / "company" / "staff-directory.csv")
        return [dict(zip(header, row)) for row in rows]

    @cached_property
    def suppliers(self) -> list[dict[str, str]]:
        _, header, rows, _ = read_record(self.dir / "records" / "company" / "supplier-list.csv")
        return [dict(zip(header, row)) for row in rows]

    @cached_property
    def customers(self) -> list[dict[str, str]]:
        _, header, rows, _ = read_record(self.dir / "records" / "company" / "customer-list.csv")
        return [dict(zip(header, row)) for row in rows]

    @cached_property
    def truth_entries(self) -> set[str]:
        return {e for kind in ("schemes", "lookalikes", "honest_mistakes") for item in self.truth[kind] for e in item["entries"]}

    def doc_path(self, document_id: str) -> Path:
        return self.dir / "pbc" / self.index["files"][document_id]

    def documents(self, entry: str) -> list[dict]:
        return self.index["entries"].get(entry, {}).get("documents", [])

    def posting_date(self, entry: str) -> date:
        return datetime.strptime(self.entries[entry][0]["Posting date"], "%m/%d/%Y").date()

    def amount(self, entry: str) -> int:
        return sum(cents(line["Debit"]) for line in self.entries[entry])

    def title_of(self, person_id: str) -> str:
        return next((p["Title"] for p in self.staff if p["Person ID"] == person_id), "")

    def signature(self, entry: str, parties: list[str]) -> tuple:
        """What a rule sees of an entry: source, accounts, memo shape and the roles of the people on it."""
        lines = self.entries[entry]
        memo = lines[0]["Memo"]
        for party in sorted(parties, key=len, reverse=True):
            memo = memo.replace(party, "<party>")
        memo = re.sub(r"GJ-\d{4}-\d{7}", "<entry>", memo)
        memo = re.sub(r"\b[A-Z]*[-/]?\d[\w/-]*", "<n>", memo)
        shape = tuple(("D " if line["Debit"] else "C ") + line["Account"] for line in lines)
        preparer = "SYSTEM" if lines[0]["Preparer"] == "SYSTEM" else self.title_of(lines[0]["Preparer ID"])
        approver = self.title_of(lines[0]["Approver ID"]) if lines[0]["Approver ID"] else ""
        return lines[0]["Source"], shape, memo, preparer, approver


def kind_of(filename: str) -> str:
    """Document kind from its file name: the leading lower-case words."""
    words = []
    for word in filename.rsplit(".", 1)[0].split("-"):
        if not word.isalpha() or not word.islower():
            break
        words.append(word)
    return "-".join(words)
