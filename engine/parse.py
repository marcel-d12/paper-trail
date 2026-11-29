"""Pure parsing helpers for the free data. No network, no database."""

from __future__ import annotations

import csv
import gzip
import io
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from html.parser import HTMLParser
from pathlib import Path
from typing import Iterable


def open_text(path: Path) -> io.TextIOBase:
    """A ledger or record file as text; a .gz file is read transparently."""
    if path.name.endswith(".gz"):
        return gzip.open(path, "rt", encoding="utf-8-sig", newline="")
    return path.open("r", encoding="utf-8-sig", newline="")


def snake(name: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "_", name.strip().lower()).strip("_")
    if not s:
        s = "col"
    return "c_" + s if s[0].isdigit() else s


def unique_names(names: Iterable[str]) -> list[str]:
    seen: dict[str, int] = {}
    out = []
    for n in map(snake, names):
        seen[n] = seen.get(n, 0) + 1
        out.append(n if seen[n] == 1 else f"{n}_{seen[n]}")
    return out


@dataclass
class RecordCsv:
    """A client record: ``key,value`` preamble, blank line, header, rows, optional footer rows."""

    meta: list[tuple[int, str, str]] = field(default_factory=list)  # (physical line, key, value)
    header: list[str] = field(default_factory=list)
    header_line: int = 0
    rows: list[tuple[int, list[str]]] = field(default_factory=list)  # (physical line, cells)
    footer: list[tuple[int, list[str]]] = field(default_factory=list)  # rows that do not fit the header


def parse_record_csv(text: str) -> RecordCsv:
    """Parse one record CSV and keep the physical line number of every row.

    The physical line is the line on which the CSV record *ends* (multi-line
    fields are possible). A preamble is recognised only when every row before
    the first blank line has at most two cells; otherwise the first row is the
    header and blank lines are skipped.
    """
    reader = csv.reader(io.StringIO(text, newline=""))
    records: list[tuple[int, list[str]]] = [(reader.line_num, row) for row in reader]
    out = RecordCsv()
    is_blank = lambda row: not any(cell.strip() for cell in row)
    first_blank = next((i for i, (_, row) in enumerate(records) if is_blank(row)), None)
    body = records
    if first_blank is not None and first_blank > 0 and all(len(r) <= 2 for _, r in records[:first_blank]):
        after = [r for r in records[first_blank + 1:] if not is_blank(r[1])]
        if after:
            for line, row in records[:first_blank]:
                out.meta.append((line, row[0], row[1] if len(row) > 1 else ""))
            body = after
    body = [r for r in body if not is_blank(r[1])]
    if not body:
        return out
    out.header_line, out.header = body[0]
    for line, row in body[1:]:
        (out.rows if len(row) == len(out.header) else out.footer).append((line, row))
    return out


def split_account(value: str, chart: dict[str, str]) -> tuple[str, str, str]:
    """Split a ledger account label into (prefix, code, name) using the chart of accounts.

    Matches the longest chart code that appears as a whole token run in the
    label; the text before it is the prefix, the text after it the name. A
    label that matches no code is returned as ("", label, "").
    """
    best: tuple[int, int, str] | None = None
    for code in chart:
        for m in re.finditer(r"(?<!\S)" + re.escape(code) + r"(?!\S)", value):
            cand = (len(code), -m.start(), code)
            if best is None or cand > best:
                best = cand
    if best is None:
        return "", value.strip(), ""
    code = best[2]
    start = -best[1]
    return value[:start].strip(), code, value[start + len(code):].strip()


def parse_decimal(text: str) -> Decimal | None:
    """Parse an amount. Empty is None. Handles 1,234.56 and 1.234,56 and a trailing minus."""
    s = text.strip().replace(" ", "").replace(" ", "")
    if not s or s == "-":
        return None
    negative = s.startswith("(") and s.endswith(")")
    s = s.strip("()")
    if s.endswith("-"):
        negative, s = True, s[:-1]
    if "," in s and "." in s:
        s = s.replace(".", "").replace(",", ".") if s.rfind(",") > s.rfind(".") else s.replace(",", "")
    elif "," in s:
        s = s.replace(",", ".") if re.fullmatch(r"-?\d+,\d{1,2}", s) else s.replace(",", "")
    try:
        d = Decimal(s)
    except InvalidOperation:
        return None
    if not d.is_finite():      # "NaN", "Inf", "Infinity" are words in a cell, not amounts: comparing them would raise
        return None
    return -d if negative else d


DATE_FORMATS = ("%m/%d/%Y", "%Y-%m-%d", "%d.%m.%Y", "%d/%m/%Y")


def pick_date_format(values: Iterable[str]) -> tuple[str | None, float]:
    """Choose the date format by measured parse rate over the column, not by assumption."""
    sample = [v for v in values if v.strip()]
    best: tuple[float, str | None] = (0.0, None)
    for fmt in DATE_FORMATS:
        ok = 0
        for v in sample:
            try:
                datetime.strptime(v.strip(), fmt)
                ok += 1
            except ValueError:
                pass
        rate = ok / len(sample) if sample else 0.0
        if rate > best[0]:
            best = (rate, fmt)
    return best[1], best[0]


def parse_date(text: str, fmt: str | None) -> date | None:
    if not fmt or not text.strip():
        return None
    try:
        return datetime.strptime(text.strip(), fmt).date()
    except ValueError:
        return None


class _TextLines(HTMLParser):
    SKIP = {"script", "style", "head", "title"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.out: list[tuple[int, str]] = []
        self.depth = 0

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self.depth += 1

    def handle_endtag(self, tag):
        if tag in self.SKIP and self.depth:
            self.depth -= 1

    def handle_data(self, data):
        if self.depth:
            return
        line = self.getpos()[0]
        for offset, part in enumerate(data.split("\n")):
            text = " ".join(part.split())
            if text:
                self.out.append((line + offset, text))


def html_text_lines(html: str) -> list[tuple[int, str]]:
    """Visible text of an HTML file as (physical source line, text) pairs."""
    parser = _TextLines()
    parser.feed(html)
    parser.close()
    return parser.out
