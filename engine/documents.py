"""Read one stored document into fields.

The documents behind a ledger entry are mostly machine-written HTML and CSV
with labelled values. Code reads those exactly, so no language model is
involved: every field keeps its file, its physical line and the verbatim text
(``verification`` = ``copied_from_text``).

What code cannot read (an image, a PDF without a text layer) goes to the vision
reader, and comes back in the same field structure. A vision field is only as
good as its confirmation, and says so:

* ``second_independent_read``: value and label stand the same way in a second,
  differently worded read;
* ``matches_ledger``: the value is an amount equal to a ledger amount;
* ``unverified``: the model read it, nothing confirms it. Such a field is kept
  visible, but ``Document.trusted()`` leaves it out, so no fact and no proof
  step can rest on it.

A document the vision reader calls illegible stays unreadable; nothing is ever
guessed. This module sends nothing: by default it only picks up vision reads
that are already on disk (made earlier, after Marcel's go for that send).
"""

from __future__ import annotations

import html as html_lib
import io
import re
from dataclasses import asdict, dataclass, field
from functools import lru_cache
from html.parser import HTMLParser
from pathlib import Path

from typing import Any, Callable, Iterable

from engine.parse import html_text_lines, parse_record_csv

READ = "read"
UNREADABLE = "unreadable by code, needs a vision read"
UNREADABLE_BY_VISION = "unreadable: not legible enough for a vision read"
MISSING = "file missing"

# how a field was verified (the contract's verification methods)
COPIED, SECOND_READ, LEDGER_MATCH, UNVERIFIED = "copied_from_text", "second_independent_read", "matches_ledger", "unverified"
BY_CODE, BY_VISION = "code", "vision"
STORED = "stored"   # read_document(vision=STORED): use a vision read only if it is already on disk


@dataclass
class Field:
    """One labelled value of a document, with where it stands."""

    key: str                 # the label, verbatim
    value: str               # the value, verbatim (whitespace collapsed)
    line: int                # physical line in the file (HTML source line, CSV line, or line within a PDF page)
    kind: str = "pair"       # pair | cell | heading | text
    unit: str = "line"       # line | page  (the contract's locator unit)
    locator: str = ""        # the contract's locator value
    quote: str = ""          # the text to cite: the raw CSV line, or the value as it stands in the HTML
    section: str = ""        # the heading the field stands under
    table: int = 0           # running number of the table inside the document (cells only)
    row: int = 0             # row inside that table, 1-based (cells only)
    parts: list[str] = field(default_factory=list)  # the separate text pieces of a multi-line value
    verification: str = COPIED   # copied_from_text | second_independent_read | matches_ledger | unverified
    note: str = ""               # why a field is unverified


@dataclass
class Document:
    path: str
    filename: str
    content_type: str
    status: str
    title: str = ""
    fields: list[Field] = field(default_factory=list)
    text_lines: list[tuple[int, str]] = field(default_factory=list)
    reader: str = BY_CODE        # code | vision
    note: str = ""

    def trusted(self) -> "Document":
        """The same document without the fields nothing confirms. Facts and proof are built from this view only."""
        if all(f.verification != UNVERIFIED for f in self.fields):
            return self
        return Document(path=self.path, filename=self.filename, content_type=self.content_type, status=self.status,
                        title=self.title, fields=[f for f in self.fields if f.verification != UNVERIFIED],
                        text_lines=self.text_lines, reader=self.reader, note=self.note)

    def unconfirmed(self) -> list[Field]:
        return [f for f in self.fields if f.verification == UNVERIFIED]

    def pairs(self) -> list[Field]:
        return [f for f in self.fields if f.kind == "pair"]

    def get(self, key: str) -> Field | None:
        """First pair whose label equals ``key`` (case and trailing colon ignored)."""
        want = norm_key(key)
        return next((f for f in self.fields if f.kind == "pair" and norm_key(f.key) == want), None)

    def tables(self) -> dict[int, list[dict[str, Field]]]:
        """Cells grouped as table -> rows -> {column label: field}."""
        out: dict[int, dict[int, dict[str, Field]]] = {}
        for f in self.fields:
            if f.kind == "cell":
                out.setdefault(f.table, {}).setdefault(f.row, {})[f.key] = f
        return {t: [rows[r] for r in sorted(rows)] for t, rows in out.items()}

    def summary(self) -> dict:
        return {"filename": self.filename, "content_type": self.content_type, "status": self.status,
                "title": self.title, "fields": len(self.fields), "reader": self.reader,
                "unconfirmed_fields": len(self.unconfirmed())}

    def as_dict(self) -> dict:
        return {**self.summary(), "path": self.path, "field_list": [asdict(f) for f in self.fields]}


LEADERS = re.compile(r"\s*[.\u2026\u00b7_]{2,}\s*$")   # dot leaders after a label: "Accepted by ......."


@lru_cache(maxsize=65536)      # pure and called for every field at every rebuild
def norm_key(key: str) -> str:
    """A label for comparison: lower case, without a trailing colon and without dot leaders ('No.' keeps its dot)."""
    return " ".join(LEADERS.sub("", key.strip()).rstrip(":").lower().split())


def squash(text: str) -> str:
    return " ".join(text.replace("\xa0", " ").split())


# ---- HTML ---------------------------------------------------------------------------------

VOID = {"br", "img", "hr", "meta", "link", "input", "col", "area", "base", "source", "wbr", "embed", "track", "param"}
SKIP = {"script", "style", "head", "svg", "title", "template"}
HEADINGS = {"h1", "h2", "h3", "h4"}
LABEL_CLASSES = {"lb", "label", "key"}
LABEL_VALUE_TAGS = {"span", "b", "strong", "em", "i", "label"}
INLINE_SEPARATORS = "·|•:;,–-"
TO_LINE = re.compile(r"^to\s*:\s*(?P<to>\S.*)$", re.I)
FROM_PREFIX = re.compile(r"^from\s*:\s*", re.I)
STAMP = re.compile(r"^(?:\d{4}-\d{2}-\d{2}|\d{1,2}[./]\d{1,2}[./]\d{2,4})(?:[ T,]+\d{1,2}:\d{2}(?::\d{2})?)?$")


class _Node:
    __slots__ = ("tag", "classes", "children", "line")

    def __init__(self, tag: str, classes: set[str], line: int) -> None:
        self.tag, self.classes, self.line = tag, classes, line
        self.children: list["_Node | tuple[int, str]"] = []

    def elements(self) -> list["_Node"]:
        return [c for c in self.children if isinstance(c, _Node)]

    def pieces(self) -> list[tuple[int, str]]:
        """Every text piece below this node as (line, text), in document order."""
        out: list[tuple[int, str]] = []
        for child in self.children:
            if isinstance(child, _Node):
                if child.tag not in SKIP:
                    out.extend(child.pieces())
            else:
                text = squash(child[1])
                if text:
                    out.append((child[0], text))
        return out

    def text(self) -> str:
        return " ".join(t for _, t in self.pieces())

    def first_line(self) -> int:
        pieces = self.pieces()
        return pieces[0][0] if pieces else self.line


class _Tree(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.root = _Node("#root", set(), 1)
        self.stack = [self.root]

    def handle_starttag(self, tag, attrs):
        classes = set((dict(attrs).get("class") or "").split())
        node = _Node(tag, classes, self.getpos()[0])
        self.stack[-1].children.append(node)
        if tag not in VOID:
            self.stack.append(node)

    def handle_startendtag(self, tag, attrs):
        classes = set((dict(attrs).get("class") or "").split())
        self.stack[-1].children.append(_Node(tag, classes, self.getpos()[0]))

    def handle_endtag(self, tag):
        for depth in range(len(self.stack) - 1, 0, -1):
            if self.stack[depth].tag == tag:
                del self.stack[depth:]
                return

    def handle_data(self, data):
        if not data.strip():
            return
        line = self.getpos()[0]
        lead = len(data) - len(data.lstrip())
        self.stack[-1].children.append((line + data[:lead].count("\n"), data))


class _HtmlFields:
    """Walks the tree and turns labelled values, key-value rows and header tables into fields."""

    def __init__(self) -> None:
        self.fields: list[Field] = []
        self.section = ""
        self.title = ""
        self.tables = 0

    def add(self, key: str, node: _Node | None, kind: str = "pair", value: str | None = None, line: int | None = None,
            table: int = 0, row: int = 0) -> None:
        key = squash(key)
        if kind == "pair":
            key = LEADERS.sub("", key).rstrip(":").strip()
        text = squash(value if value is not None else (node.text() if node else ""))
        if kind in ("pair", "cell") and (not key or not text):
            return
        where = line if line is not None else (node.first_line() if node else 0)
        parts = [t for _, t in node.pieces()] if node is not None and value is None else [text]
        self.fields.append(Field(key=key, value=text, line=where, kind=kind, unit="line", locator=str(where), quote=text,
                                 section=self.section, table=table, row=row, parts=parts))

    def walk(self, node: _Node) -> None:
        children = node.elements()
        index = 0
        while index < len(children):
            child = children[index]
            index += 1
            if child.tag in SKIP:
                continue
            if child.tag in HEADINGS:
                text = child.text()
                if text:
                    self.section = text
                    self.title = self.title or text
                    self.add("heading", child, kind="heading")
                continue
            if child.tag == "table":
                self.table(child)
                continue
            if self.message(child):
                continue
            if child.classes & LABEL_CLASSES or child.tag == "dt":
                if index < len(children):
                    self.add(child.text(), children[index])
                    index += 1
                continue
            if self.inline_pairs(child):
                continue
            if child.tag == "p":
                self.add("text", child, kind="text")
                continue
            if self.label_value(child):
                continue
            self.walk(child)

    def message(self, node: _Node) -> bool:
        """One mail of a mail archive: sender and time, a line 'To: ...', a subject, then the text.

        Recognised by its shape, not by class names: one direct child of the block reads 'To: <addressee>'; what stands
        before it is the sender (and a time stamp, if one is printed); the elements after it are the subject and the
        paragraphs of the text. Emitted as the pairs From, Sent, To and Subject and one text field per paragraph, so
        that sender, addressee, date and sentence stay together.
        """
        if node.tag in ("table", "tr", "td", "th", "thead", "tbody", "tfoot", "p", "ul", "ol"):
            return False
        children = node.elements()
        at = next((i for i, c in enumerate(children) if TO_LINE.match(c.text())), None)
        if at is None or at == 0 or at == len(children) - 1:
            return False
        head = [piece for c in children[:at] for piece in c.pieces()]
        sender = next(((line, FROM_PREFIX.sub("", text)) for line, text in head if not STAMP.match(text)), None)
        if sender is None or not sender[1]:
            return False

        def paragraphs(below: _Node) -> list[_Node]:
            if below.tag == "p":
                return [below]
            return [p for c in below.elements() for p in paragraphs(c)]

        after = children[at + 1:]
        with_text = [c for c in after if paragraphs(c)]
        if with_text:
            subject = [c for c in after[: after.index(with_text[0])] if c.text()]
            body = [p for c in with_text for p in paragraphs(c) if p.text()]
        else:
            subject, body = ([c for c in after[:1] if c.text()], after[1:]) if len(after) > 1 else ([], after)
        if not body:
            return False
        sent = next(((line, text) for line, text in head if STAMP.match(text)), None)
        self.add("From", None, value=sender[1], line=sender[0])
        if sent:
            self.add("Sent", None, value=sent[1], line=sent[0])
        self.add("To", None, value=TO_LINE.match(children[at].text()).group("to"), line=children[at].first_line())
        if subject:
            self.add("Subject", None, value=" ".join(c.text() for c in subject), line=subject[0].first_line())
        for paragraph in body:
            self.add("text", paragraph, kind="text")
        return True

    def label_value(self, node: _Node) -> bool:
        """``<div><span>Net pay</span><span>USD 3,290.41</span></div>``: a label and its value as the only two children.

        Recognised by its shape, not by class names: exactly two inline elements of the same kind with text, nothing
        nested in them and no loose text beside them; the first reads like a label (short, letters, no digits). A bold
        company name followed by a reference in a page header is not such a pair.
        """
        if node.tag in ("table", "tr", "td", "th", "thead", "tbody", "tfoot", "ul", "ol", "p"):
            return False
        if any(not isinstance(c, _Node) and squash(c[1]) for c in node.children):
            return False
        children = node.elements()
        if len(children) != 2 or children[0].tag != children[1].tag or any(c.tag not in LABEL_VALUE_TAGS or c.elements() for c in children):
            return False
        label, value = children[0].text(), children[1].text()
        if not label or not value or len(label) > 40 or not any(ch.isalpha() for ch in label) or any(ch.isdigit() for ch in label):
            return False
        self.add(label, children[1])
        return True

    def inline_pairs(self, node: _Node) -> bool:
        """``Label <b>value</b> · Label <b>value</b>`` inside one element."""
        if node.tag in ("table", "tr", "td", "th", "thead", "tbody") or not any(
                isinstance(c, _Node) and c.tag in ("b", "strong") for c in node.children):
            return False
        if any(isinstance(c, _Node) and c.tag not in ("b", "strong", "br", "span") for c in node.children):
            return False
        pending, found = "", False
        for child in node.children:
            if isinstance(child, _Node):
                if child.tag in ("b", "strong") and pending:
                    self.add(pending, child)
                    found, pending = True, ""
                elif child.tag == "span":
                    pending = squash(child.text()).strip(INLINE_SEPARATORS + " ")
            else:
                pending = squash(child[1]).strip(INLINE_SEPARATORS + " ")
        return found

    def table(self, table: _Node) -> None:
        rows: list[tuple[_Node, bool]] = []  # (row, stands in thead)

        def collect(node: _Node, in_head: bool) -> None:
            for child in node.elements():
                if child.tag == "tr":
                    rows.append((child, in_head))
                elif child.tag in ("thead", "tbody", "tfoot"):
                    collect(child, child.tag == "thead")

        collect(table, False)
        header: list[str] | None = None
        number = 0
        row_number = 0
        for row, in_head in rows:
            cells = [c for c in row.elements() if c.tag in ("th", "td")]
            if not cells:
                continue
            tags = [c.tag for c in cells]
            if tags == ["th", "td"]:                       # a key-value row
                self.add(cells[0].text(), cells[1])
                continue
            if header is None and len(cells) >= 2 and (in_head or all(t == "th" for t in tags)):
                header = [squash(c.text()) for c in cells]
                self.tables += 1
                number = self.tables
                continue
            if header is not None and len(cells) == len(header):
                row_number += 1
                for label, cell in zip(header, cells):
                    self.add(label or "column", cell, kind="cell", table=number, row=row_number)
                continue
            if len(cells) == 2:                            # a label and a value without a header, e.g. a total line
                self.add(cells[0].text(), cells[1])


TITLE_BLOCK = re.compile(r'<div class="t">\s*([^<]+?)\s*<', re.I)


def title_without_heading(text: str) -> str:
    """The document's name where a layout has no first-level heading and states it in a title block instead:
    ``<div class="t">Personnel file<b>Employee number …</b></div>``. Without this the first sub-heading of the page
    ("Emergency contacts and household") was taken for the title, and every check that asks "is this a personnel
    file?" answered no: seen on the first answers of the final, where all personnel files came in this layout."""
    if re.search(r"<h1[\s>]", text, re.I):
        return ""
    found = TITLE_BLOCK.search(text)
    return squash(html_lib.unescape(found.group(1))) if found else ""


def read_html(text: str) -> tuple[str, list[Field], list[tuple[int, str]]]:
    tree = _Tree()
    tree.feed(text)
    tree.close()
    walker = _HtmlFields()
    walker.walk(tree.root)
    return title_without_heading(text) or walker.title, walker.fields, html_text_lines(text)


# ---- CSV ----------------------------------------------------------------------------------

def read_csv(text: str) -> tuple[str, list[Field]]:
    record = parse_record_csv(text)
    raw = text.split("\n")
    line_text = lambda n: raw[n - 1].rstrip("\r") if 0 < n <= len(raw) else ""
    fields: list[Field] = []
    title = ""
    if not record.meta and record.header and len(record.header) <= 2 and all(len(cells) <= 2 for _, cells in record.rows):
        # a file of label,value lines without a table below it
        record.meta = [(line, cells[0], cells[1] if len(cells) > 1 else "")
                       for line, cells in [(record.header_line, record.header)] + record.rows]
        record.header, record.rows = [], []
    for line, key, value in record.meta:
        if not key.strip():
            continue
        if norm_key(key) == "record" and not title:
            title = squash(value)
        if value.strip():
            fields.append(Field(key=squash(key), value=squash(value), line=line, kind="pair", unit="line",
                                locator=str(line), quote=line_text(line), parts=[squash(value)]))
    header = [squash(h) for h in record.header]
    for number, (line, cells) in enumerate(record.rows, start=1):
        for label, cell in zip(header, cells):
            if cell.strip():
                fields.append(Field(key=label or "column", value=squash(cell), line=line, kind="cell", unit="line",
                                    locator=str(line), quote=line_text(line), table=1, row=number, parts=[squash(cell)]))
    # A record may carry further tables below the first: a line of its own as heading, then a header row and rows.
    # (The change history has "HR actions on the employee record" this way.) Rows that do not fit the first header
    # arrive here in file order; a row that fits the header above it is a row of that table.
    table, row_number, section, further = 1, 0, "", None
    for position, (line, cells) in enumerate(record.footer):
        filled = [c for c in cells if c.strip()]
        following = record.footer[position + 1][1] if position + 1 < len(record.footer) else None
        if len(filled) == 1 and not (further and len(cells) == len(further)):
            section, further = squash(filled[0]), None
            fields.append(Field(key="heading", value=section, line=line, kind="heading", unit="line", locator=str(line),
                                quote=line_text(line), section=section, parts=[section]))
        elif further is not None and len(cells) == len(further):
            row_number += 1
            for label, cell in zip(further, cells):
                if cell.strip():
                    fields.append(Field(key=label or "column", value=squash(cell), line=line, kind="cell", unit="line",
                                        locator=str(line), quote=line_text(line), section=section, table=table, row=row_number,
                                        parts=[squash(cell)]))
        elif following is not None and len(following) == len(cells) and len(cells) >= 2:
            further, table, row_number = [squash(c) for c in cells], table + 1, 0        # the header row of a further table
        elif len(cells) == 2 and all(c.strip() for c in cells):
            fields.append(Field(key=squash(cells[0]), value=squash(cells[1]), line=line, kind="pair", unit="line",
                                locator=str(line), quote=line_text(line), section=section, parts=[squash(cells[1])]))
    return title, fields


# ---- PDF ----------------------------------------------------------------------------------

PDF_MIN_TEXT = 60   # characters; below this a PDF is a scan (the practice PDFs with text hold several hundred)
PDF_COLUMNS = re.compile(r"\s{2,}")   # the layout text of a page sets columns apart by two or more spaces
PDF_LABEL_MARKS = " .()/&'-"
PDF_PAIR_LABEL_MAX = 60   # characters; a longer left part is a sentence, not a label


def _is_pdf_label(part: str) -> bool:
    """A printed column label: capital letters (at least two), spaces and a few marks, no digit ('PAID TO ACCOUNT', 'NO.')."""
    letters = [c for c in part if c.isalpha()]
    return len(letters) >= 2 and all(c.isupper() for c in letters) and all(c.isalpha() or c in PDF_LABEL_MARKS for c in part)


def pdf_structure(layout_text: str, lines: list[Field], first_table: int = 1) -> list[Field]:
    """Pairs and cells of ONE PDF page, derived from its layout text (the page as printed, columns kept apart).

    The plain text of a PDF gives lines only, so a table row or a label with its value further right was never a
    cell or a pair, and every fact that needs one was silently missed for PDFs. Here a layout line is cut at runs
    of two or more spaces: a row of capital labels is a table header, the lines below it with as many parts are
    its rows, and a line of two parts is a label with its value. A line of one part ends a table and names the
    table whose header follows directly.

    A layout line counts only if it is, word for word, one of the page's plain text ``lines`` (each of them used
    once, in order, when a text repeats): the derived field takes line, unit and locator from that line and quotes
    it whole, so it is cited like the text field it repeats. Where boxes stand side by side the layout line is no
    plain line; nothing is derived from it, and it ends the table above it.
    """
    unused: dict[str, list[Field]] = {}
    for plain in lines:
        unused.setdefault(plain.value, []).append(plain)
    derived: list[Field] = []
    table, row, header, section, heading = first_table - 1, 0, None, "", ""
    for layout_line in layout_text.splitlines():
        printed = squash(layout_line)
        if not printed:
            continue
        before, heading = heading, ""       # a heading names only the table whose header follows it directly
        same = unused.get(printed)
        if not same:
            header = None
            continue
        source = same.pop(0)
        parts = [part for part in (squash(p) for p in PDF_COLUMNS.split(layout_line.strip())) if part]
        if len(parts) == 1:
            header, heading = None, parts[0]
        elif all(_is_pdf_label(part) for part in parts):
            header, table, row, section = parts, table + 1, 0, before
        elif header is not None and len(parts) == len(header):
            row += 1
            derived.extend(Field(key=label, value=value, line=source.line, kind="cell", unit=source.unit,
                                 locator=source.locator, quote=source.value, section=section, table=table, row=row,
                                 parts=[value], verification=source.verification) for label, value in zip(header, parts))
        else:
            header = None
            key = re.sub(r"\s*:$", "", parts[0])
            if len(parts) == 2 and key and len(parts[0]) <= PDF_PAIR_LABEL_MAX and not any(c.isdigit() for c in parts[0]):
                derived.append(Field(key=key, value=parts[1], line=source.line, kind="pair", unit=source.unit,
                                     locator=source.locator, quote=source.value, parts=[parts[1]],
                                     verification=source.verification))
    return derived


def read_pdf(raw: bytes) -> list[Field]:
    from pypdf import PdfReader

    fields: list[Field] = []
    reader = PdfReader(io.BytesIO(raw))
    tables = 0      # tables are numbered through the document, not per page
    for page_number, page in enumerate(reader.pages, start=1):
        try:
            text = page.extract_text() or ""
        except Exception:
            text = ""
        lines: list[Field] = []
        for line_number, line in enumerate((l for l in text.splitlines() if l.strip()), start=1):
            value = squash(line)
            lines.append(Field(key="text", value=value, line=line_number, kind="text", unit="page",
                               locator=f"{page_number} line {line_number}", quote=value, parts=[value]))
        fields.extend(lines)
        if not lines:
            continue
        try:        # the layout text is an addition: if it cannot be had, the page keeps its text lines and nothing else
            derived = pdf_structure(page.extract_text(extraction_mode="layout") or "", lines, first_table=tables + 1)
        except Exception:
            derived = []
        tables = max([tables] + [f.table for f in derived])
        fields.extend(derived)
    return fields


# ---- one entry point ----------------------------------------------------------------------

def sniff(raw: bytes, filename: str, content_type: str) -> str:
    kind = (content_type or "").split(";")[0].strip().lower()
    name = filename.lower()
    if raw[:4] == b"%PDF" or kind == "application/pdf" or name.endswith(".pdf"):
        return "pdf"
    if kind.startswith("image/") or raw[:3] == b"\xff\xd8\xff" or raw[:8] == b"\x89PNG\r\n\x1a\n" or name.endswith(
            (".jpg", ".jpeg", ".png", ".gif", ".tif", ".tiff", ".webp", ".bmp")):
        return "image"
    head = raw[:400].lstrip().lower()
    if kind == "text/html" or name.endswith((".html", ".htm")) or head.startswith((b"<!doctype html", b"<html")):
        return "html"
    if kind in ("text/csv", "text/plain") or name.endswith((".csv", ".txt")):
        return "csv"
    return "unknown"


def read_bytes(raw: bytes, filename: str, content_type: str = "", path: str = "") -> Document:
    kind = sniff(raw, filename, content_type)
    document = Document(path=path, filename=filename, content_type=content_type or kind, status=READ)
    try:
        if kind == "html":
            document.title, document.fields, document.text_lines = read_html(raw.decode("utf-8-sig", errors="replace"))
        elif kind == "csv":
            document.title, document.fields = read_csv(raw.decode("utf-8-sig", errors="replace"))
        elif kind == "pdf":
            document.fields = read_pdf(raw)
            text = [f.value for f in document.fields if f.kind == "text"]   # pairs and cells repeat text lines: they never make a scan look like text
            text_length = sum(len(value) for value in text)
            if text_length < PDF_MIN_TEXT:      # a scan: no text layer, or only a printed footer or page number
                if document.fields:
                    document.note = (f"the PDF holds only {text_length} characters of text "
                                     f"({'; '.join(text)[:80]}): a scan, it needs a vision read")
                document.fields = []
                document.status = UNREADABLE
        else:
            document.status = UNREADABLE
    except Exception as error:  # a broken file is reported, never patched up
        document.fields = []
        document.status = f"{UNREADABLE} ({type(error).__name__})"
    return document


# ---- vision ---------------------------------------------------------------------------------

VisionReader = Callable[[Path, Iterable[Any]], "dict | None"]


def from_vision_read(result: dict, filename: str | None = None, content_type: str = "") -> Document:
    """A vision read (``partners.gemini_reader.read_document``) as a document with the usual fields.

    A confirmed field whose label both reads show next to its value keeps the method that confirmed it. A field
    whose label is only the model's reading, and every field the reader dropped, is kept as ``unverified`` with
    the reason. Labels in a row above several lines of values make a table: those fields are cells.
    """
    info = result.get("document") or {}
    path = str(info.get("path") or "")
    document = Document(path=path, filename=filename or Path(path).name, status=READ, reader=BY_VISION,
                        content_type=content_type or str(info.get("mime_type") or ""))
    status = result.get("status")
    if status == "unreadable":
        document.status = UNREADABLE_BY_VISION
        document.note = str(result.get("reason") or "")
        return document
    if status != "ok":
        document.status = UNREADABLE
        document.note = str(result.get("reason") or "no vision read is available")
        return document
    document.title = str(result.get("title") or "")
    document.text_lines = [(n, line) for n, line in enumerate(result.get("transcript") or [], start=1)]

    confirmed = [f for f in result.get("fields") or [] if isinstance(f, dict)]
    # labels above two or more rows of values make a table; a single row of labelled values stays plain pairs
    rows_of: dict[int, set[int]] = {}
    for f in confirmed:
        layout = f.get("layout") or {}
        if f.get("label_confirmed_by") == "above_value" and layout.get("table") is not None:
            rows_of.setdefault(layout["table"], set()).add(layout["row"])
    tables = {key: number for number, key in enumerate(sorted(k for k, rows in rows_of.items() if len(rows) >= 2), start=1)}

    for f in confirmed:
        label_by = f.get("label_confirmed_by", "before_value" if f.get("label_before_value") else None)
        method = str((f.get("verification") or {}).get("method") or UNVERIFIED)
        layout = f.get("layout") or {}
        line = int(layout.get("line") or 0)
        page = f.get("page") or 1
        table = tables.get(layout.get("table"), 0) if label_by == "above_value" else 0
        row = sorted(rows_of[layout["table"]]).index(layout["row"]) + 1 if table else 0
        note = "" if label_by else f"the value is confirmed ({method}), but its label is only the model's reading"
        document.fields.append(Field(
            key=str(f.get("key") or ""), value=str(f.get("value") or ""), line=line, kind="cell" if table else "pair",
            unit="page", locator=f"{page} line {line}" if line else str(page), quote=str(f.get("quote") or f.get("value") or ""),
            table=table, row=row, parts=[str(f.get("value") or "")], verification=method if label_by else UNVERIFIED, note=note))
    for f in result.get("dropped") or []:
        if not isinstance(f, dict) or not str(f.get("value") or "").strip():
            continue
        document.fields.append(Field(
            key=str(f.get("key") or ""), value=str(f.get("value") or ""), line=0, kind="pair", unit="page",
            locator=str(f.get("page") or 1), quote=str(f.get("quote") or f.get("value") or ""),
            parts=[str(f.get("value") or "")], verification=UNVERIFIED, note=str(f.get("reason") or "not confirmed")))
    if not document.fields:
        document.status = UNREADABLE_BY_VISION
    return document


def stored_vision_read(path: Path, ledger_amounts: Iterable[Any] = ()) -> dict | None:
    """The vision read of a file as far as it is already on disk. Sends nothing.

    The answers of the vision reader are cached by content. If both reads of this file are there, the result is
    rebuilt from them (the confirmation is recomputed by code each time); if a request would be needed, None.
    """
    try:
        from partners import gemini_reader
        from partners._common import ApprovalRequired
    except Exception:   # the partner module is switched off or not installed
        return None
    try:
        result = gemini_reader.reader().read_document(path, ledger_amounts=ledger_amounts, approved_by_marcel=False)
    except ApprovalRequired:
        return None
    return result if result.get("status") in ("ok", "unreadable") else None


def read_document(path: Path | str | None, filename: str | None = None, content_type: str = "", *,
                  vision: "VisionReader | str | None" = STORED, ledger_amounts: Iterable[Any] = ()) -> Document:
    """Read one stored document. A missing file is a status, not an error.

    ``vision`` decides what happens to a file code cannot read: ``"stored"`` (the default) uses a vision read only
    if it is already on disk, a callable ``(path, ledger_amounts) -> result`` is asked for one, ``None`` leaves the
    file unreadable. ``ledger_amounts`` are the amounts of the ledger entry; they confirm amounts and are never sent.
    """
    if not path or not Path(path).is_file():
        return Document(path=str(path or ""), filename=filename or (Path(path).name if path else ""),
                        content_type=content_type, status=MISSING)
    path = Path(path)
    raw = path.read_bytes()
    document = read_bytes(raw, filename or path.name, content_type, str(path))
    if vision is None or document.status != UNREADABLE or sniff(raw, filename or path.name, content_type) not in ("image", "pdf"):
        return document
    amounts = list(ledger_amounts)
    result = stored_vision_read(path, amounts) if vision == STORED else vision(path, amounts)
    if not result:
        return document
    seen = from_vision_read(result, filename or path.name, content_type)
    seen.path = str(path)
    return seen
