"""Google Gemini: read scans and photos, and argue the innocent explanation.

**``read_document(path)``** is for what code cannot read: an image, or a PDF
without a text layer (``engine.documents`` reports those as "unreadable by
code, needs a vision read"). The model copies, code decides:

* Read 1 lists labelled values, each with the printed line it stands on (the
  quote). The model may answer "not readable"; then nothing is returned.
* Code keeps a field only if its value stands in its own quote, and if the
  field is confirmed from outside that read: either the value is an amount
  equal to a ledger amount passed in (``matches_ledger``; these amounts are
  never sent to the model), or the whole quote stands on one line of read 2
  (``second_independent_read``): a second, differently worded request for a
  plain transcription, answered by another model when the chain has one.
* Everything else is dropped and listed with the reason. Amounts are parsed
  by code from the printed value; no number the model typed is used.

A ledger match confirms an amount, not the words around it. Evidence that names
a person should therefore rest on ``second_independent_read``. A field's key is
the model's label for the value; code vouches for it only where both reads show
the label next to the value (``label_confirmed_by``):

* ``before_value``: the label is printed directly before the value in the quote;
* ``above_value``: in the second read the line above the value's line consists of
  labels the first read named, one for every value on the value's line, in the
  same order. A row that leaves a column empty confirms no label, because the
  order no longer tells the columns apart.

Everything else keeps its value but not its label: such a field, and every
dropped one, is shown as unconfirmed and carries no weight (``engine.documents``).

**``defend(case_facts)``** is the defender pass: the model argues the strongest
innocent explanation for an accusation and names the document that would
refute it. It returns text and references to the fact IDs it was given, never
a number: code drops unknown IDs and cuts every figure out of the text.

**The client** keeps to what was measured on 26 Nov: per model a sliding
minute window and a daily counter on disk (counted before the call, because
failed calls count too; the quota day is the Pacific date), at most two calls
at a time, ``Retry-After`` honoured once, a model that answers 503 or does not
answer within 20 s is skipped for the rest of the run, and the thinking level
is never the default. Answers are cached under ``cache/gemini/`` by content
hash plus prompt hash; the model is not part of the key, so a replay works
whichever model answered.

API: ``POST https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent``
with the header ``x-goog-api-key`` (aistudio.google.com/api-reference, read 28 Nov 2026).
Not settled by the documentation and therefore each in one place below:
``structured_output`` (``responseMimeType`` + ``responseJsonSchema`` here; the
guide's REST examples use ``responseFormat.text``) and the casing of
``thinkingLevel`` (lower case in the guide, upper case in the reference).

Usage:
    uv run python -m partners.gemini_reader probe                         # dry run of the smallest call (text only)
    uv run python -m partners.gemini_reader read SCAN.pdf --ledger-amount 1190.00
    uv run python -m partners.gemini_reader defend FACTS.json            # {"accusation": "...", "facts": [{"id": "F1", "text": "..."}]}
    uv run python -m partners.gemini_reader read SCAN.pdf --approved-by-marcel
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import io
import json
import re
import sys
import threading
import time
import unicodedata
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Callable, Iterable

from engine.env import env
from partners._common import (Cache, Http, NetworkError, body_text, json_body, mode_flags, not_available, require_approval,
                              retry_after, scrub, send, show, switched_on, timestamp)

try:
    from zoneinfo import ZoneInfo

    PACIFIC: Any = ZoneInfo("America/Los_Angeles")
except Exception:  # no time zone data on this machine: Pacific standard time
    PACIFIC = timezone(timedelta(hours=-8))

PARTNER = "gemini"
KEY = "GEMINI_API_KEY"
NO_KEY = f"{KEY} is not set or GEMINI_ENABLED is off"
URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
TIMEOUT = 20.0                           # seconds per call
MAX_CONCURRENT = 2                       # more calls in parallel came back as 503
MAX_ATTEMPTS = 2                         # per model and request; the second only after a Retry-After
MAX_WAIT = 60.0                          # a longer Retry-After means: use the next model
MAX_INLINE_BYTES = 50 * 1024 * 1024      # documented limit for an inline PDF
COUNTER = "calls-today"
FIGURE_REMOVED = "[figure removed]"

# Never the default level (twice as slow, no gain). "minimal" where the model supports it, else "low".
THINKING = {"gemini-3-flash-preview": "minimal", "gemini-3.5-flash-lite": "minimal",
            "gemini-3.8-flash": "low", "gemini-4-hydrogen": "low"}
WITH_CREDITS = ["gemini-3-flash-preview", "gemini-3.5-flash-lite", "gemini-3.8-flash", "gemini-4-hydrogen"]
TIERS: dict[str, dict] = {
    # Measured on the free tier: (requests per minute, requests per day). The 20 daily calls of
    # gemini-3-flash-preview are kept for the defender; documents are read with flash-lite.
    "free": {"read": ["gemini-3.5-flash-lite"], "defend": ["gemini-3-flash-preview", "gemini-3.5-flash-lite"],
             "limits": {"gemini-3.5-flash-lite": (15, 500), "*": (5, 20)}},
    # With credits (GEMINI_TIER=paid). These limits are an assumption, not a measurement: set them when known.
    "paid": {"read": WITH_CREDITS, "defend": WITH_CREDITS, "limits": {"*": (30, 1500)}},
}
MIME_TYPES = {".pdf": "application/pdf", ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
              ".webp": "image/webp", ".bmp": "image/bmp"}

FIELDS_PROMPT = """You read one scanned or photographed business document for an auditor. Copy, never interpret.

If the document is blurred, cut off, too dark or otherwise not legible, answer {"readable": false, "title": "", "fields": []}. Never guess a character and never complete a document from what such documents usually contain.

Otherwise return every labelled value on the document as one field:
- key: the label exactly as printed, for example "Approved by", "Invoice no." or "Total". For a table cell use the column heading. For a value without a printed label (a signature, a stamp, a handwritten note) describe it in square brackets, for example "[signature]".
- value: the value exactly as printed, character for character: no translation, no reformatted numbers or dates, no corrections.
- quote: the complete printed line that contains the value, exactly as printed.
- page: the number of the page the line is on, starting at 1.
title is the heading of the document exactly as printed, or "" if it has none. Return JSON only."""

TRANSCRIPT_PROMPT = """Transcribe this document for an auditor, line by line, in reading order. Write every line exactly as it is printed or written: the same characters, numbers, punctuation and spelling, mistakes included. Do not summarise, translate, correct, reorder or complete anything. Write [illegible] for a word you cannot read.

If the document as a whole is not legible, answer {"readable": false, "lines": []}. Return JSON only: {"readable": true, "lines": ["first line", "second line"]}."""

DEFENDER_PROMPT = """You are the defender in an audit investigation. An auditor suspects fraud. Argue the strongest innocent explanation that is consistent with ALL the facts below, as a careful defence lawyer would. Use only these facts; do not invent any.

Then name the one document that would refute your explanation if it exists (for example the signed delegation for the posting date, the goods receipt, or the bank's confirmation of the account holder).

Refer to a fact only by its ID in square brackets, exactly as the ID is given below. Do not write any figure: no amounts, dates, counts, percentages or probabilities. Cite the fact ID instead.

Return JSON only: {"explanation": "...", "fact_ids": ["..."], "refuting_document": "..."}. fact_ids lists the facts your explanation relies on."""

PROBE_PROMPT = 'Answer with the JSON object {"readable": false, "title": "", "fields": []} and nothing else.'

_STRING = {"type": "string"}
FIELDS_SCHEMA = {
    "type": "object",
    "properties": {
        "readable": {"type": "boolean"},
        "title": _STRING,
        "fields": {"type": "array", "items": {
            "type": "object",
            "properties": {"key": _STRING, "value": _STRING, "quote": _STRING, "page": {"type": "integer"}},
            "required": ["key", "value", "quote", "page"]}},
    },
    "required": ["readable", "title", "fields"],
}
TRANSCRIPT_SCHEMA = {
    "type": "object",
    "properties": {"readable": {"type": "boolean"}, "lines": {"type": "array", "items": _STRING}},
    "required": ["readable", "lines"],
}
DEFENCE_SCHEMA = {
    "type": "object",
    "properties": {"explanation": _STRING, "fact_ids": {"type": "array", "items": _STRING}, "refuting_document": _STRING},
    "required": ["explanation", "fact_ids", "refuting_document"],
}


def enabled() -> bool:
    return switched_on(PARTNER, KEY)


# ---- the request --------------------------------------------------------------------------

def structured_output(schema: dict) -> dict:
    """How JSON output is asked for. The only place that knows; see the module docstring."""
    return {"responseMimeType": "application/json", "responseJsonSchema": schema}


def generate_request(model: str, parts: list[dict], schema: dict) -> dict:
    """One generateContent request, with a placeholder where the key goes."""
    return {
        "method": "POST",
        "url": URL.format(model=model),
        "headers": {"x-goog-api-key": f"<{KEY}>", "Content-Type": "application/json"},
        "body": {"contents": [{"parts": parts}],
                 "generationConfig": {**structured_output(schema), "thinkingConfig": {"thinkingLevel": THINKING.get(model, "low")}}},
    }


def document_parts(content: bytes, mime: str, prompt: str, *, for_display: bool = False) -> list[dict]:
    """The document first, the instruction after it. For a dry run the bytes are described, not shown."""
    data = (f"<base64 of {len(content)} bytes, sha256 {hashlib.sha256(content).hexdigest()}>" if for_display
            else base64.b64encode(content).decode("ascii"))
    return [{"inline_data": {"mime_type": mime, "data": data}}, {"text": prompt}]


def cache_key(content: bytes, prompt: str, schema: dict) -> str:
    """Content hash plus prompt hash. Two differently worded reads of one file never share an entry."""
    asked = hashlib.sha256((prompt + "\n" + json.dumps(schema, sort_keys=True)).encode("utf-8")).hexdigest()
    return f"{hashlib.sha256(content).hexdigest()[:32]}-{asked[:32]}"


def _answer_text(body: dict) -> str:
    for candidate in body.get("candidates") or []:
        parts = ((candidate if isinstance(candidate, dict) else {}).get("content") or {}).get("parts") or []
        text = "".join(str(p.get("text") or "") for p in parts if isinstance(p, dict) and not p.get("thought"))
        if text.strip():
            return text
    return ""


def _json_object(text: str) -> dict | None:
    """The JSON object in a model's answer; a code fence or stray words around it are tolerated."""
    for candidate in (text, text[text.find("{"): text.rfind("}") + 1]):
        try:
            data = json.loads(candidate)
        except ValueError:
            continue
        if isinstance(data, dict):
            return data
    return None


def _retry_delay(headers: dict[str, str], body: dict) -> float | None:
    """Seconds to wait: the Retry-After header, or the retryDelay ("12s") in the error details."""
    wait = retry_after(headers)
    error = body.get("error")
    for detail in (error.get("details") or []) if wait is None and isinstance(error, dict) else []:
        match = re.fullmatch(r"(\d+(?:\.\d+)?)s", str(detail.get("retryDelay") or "")) if isinstance(detail, dict) else None
        if match:
            return float(match.group(1))
    return wait


# ---- the throttle -------------------------------------------------------------------------

class Throttle:
    """Per model: a sliding minute window, a daily counter on disk, and two calls at a time for all."""

    def __init__(self, limits: dict[str, tuple[int, int]], cache: Cache, *,
                 clock: Callable[[], float] = time.time, sleep: Callable[[float], None] = time.sleep) -> None:
        self.limits = limits
        self.cache = cache
        self.clock = clock
        self.sleep = sleep
        self.slots = threading.BoundedSemaphore(MAX_CONCURRENT)
        self.skipped: dict[str, str] = {}   # model -> why it is out for the rest of this run
        self._lock = threading.Lock()
        self._recent: dict[str, list[float]] = {}

    def day(self) -> str:
        """The quota day: quotas reset at midnight Pacific time."""
        return datetime.fromtimestamp(self.clock(), PACIFIC).date().isoformat()

    def used_today(self) -> dict[str, int]:
        stored = self.cache.get(COUNTER) or {}
        calls = stored.get("calls") if stored.get("day") == self.day() else None
        return dict(calls) if isinstance(calls, dict) else {}

    def skip(self, model: str, reason: str) -> None:
        self.skipped[model] = reason

    def take(self, model: str) -> str | None:
        """Wait for room in the minute window, then count the call as made. Returns the reason if it may not go."""
        per_minute, per_day = self.limits.get(model) or self.limits.get("*") or TIERS["free"]["limits"]["*"]
        while True:
            with self._lock:
                if model in self.skipped:
                    return f"skipped for the rest of this run ({self.skipped[model]})"
                used = self.used_today()
                if used.get(model, 0) >= per_day:
                    return f"daily limit of {per_day} calls reached"
                now = self.clock()
                recent = [t for t in self._recent.get(model, []) if now - t < 60]
                if len(recent) < per_minute:
                    self._recent[model] = recent + [now]
                    used[model] = used.get(model, 0) + 1
                    self.cache.put(COUNTER, {"day": self.day(), "calls": used})  # before the call: failures count too
                    return None
                wait = 60 - (now - recent[0])
            self.sleep(max(wait, 0.01))


# ---- what code decides about a read -------------------------------------------------------

_CURRENCY = re.compile(r"\b(?:EUR|USD|GBP|CHF)\b|[€$£]", re.I)
MIN_QUOTE = 4   # characters two reads must share before the agreement counts
MIN_DIGITS = 3  # digits an amount needs before a ledger match counts


def _grouped(text: str, separator: str) -> bool:
    groups = text.split(separator)
    return 1 <= len(groups[0]) <= 3 and all(len(group) == 3 for group in groups[1:])


def amounts_of(value: str) -> list[Decimal]:
    """Every amount a printed value can mean, the likelier one first; empty if it is not just an amount.

    The value may carry a currency, a sign or brackets and nothing else. "1.234,56" and "1,234.56"
    have one reading. A single mark followed by exactly three digits ("1.234") separates thousands
    or decimals, so both readings are returned. A leading zero ("0042") makes it a code, a second
    kind of text ("2 x 50,00", "28.11.2026") makes it something else: neither is an amount.
    """
    text = _CURRENCY.sub("", value).strip().strip("()").strip()
    text = re.sub(r"[.,]-+$", "", text).strip("+-").strip()             # "1.000,-", "-12,50" and "12,50-"
    token = re.sub(r"['\N{RIGHT SINGLE QUOTATION MARK}]|(?<=\d) (?=\d{3}(?!\d))", "", text)   # 12'345.60 and 12 345,60
    if not re.fullmatch(r"[0-9]+(?:[.,][0-9]+)*", token) or re.match(r"0[0-9]", token):
        return []
    marks = {c for c in token if c in ".,"}
    if not marks:
        return [Decimal(token)]
    if len(marks) == 2:  # the mark that comes last is the decimal mark
        decimal = token[max(token.rfind("."), token.rfind(","))]
        other = "," if decimal == "." else "."
        whole, _, fraction = token.rpartition(decimal)
        if decimal in whole or not _grouped(whole, other):
            return []
        return [Decimal(whole.replace(other, "") + "." + fraction)]
    (mark,) = marks
    groups = token.split(mark)
    out = [Decimal("".join(groups))] if _grouped(token, mark) else []
    if len(groups) == 2:
        out.append(Decimal(groups[0] + "." + groups[1]))
    return out


def _cents(value: Any) -> Decimal | None:
    """An amount to the cent, without its sign; None for anything that is not an amount in whole cents."""
    try:
        amount = abs(Decimal(str(value).strip()))
        cents = amount.quantize(Decimal("0.01"))
    except (InvalidOperation, ValueError):
        return None
    return cents if amount == cents else None


def ledger_match(value: str, ledger: set[Decimal]) -> Decimal | None:
    """The amount a value states, if it equals a ledger amount to the cent. Short numbers do not count."""
    if sum(c.isdigit() for c in value) < MIN_DIGITS:
        return None
    for amount in amounts_of(value):
        if (cents := _cents(amount)) is not None and cents in ledger:
            return cents
    return None


def _compact(text: str) -> str:
    """What two reads must agree on: letters, digits and the marks inside numbers.

    Case, spacing and all other punctuation are ignored, so "Total due: 4,750.00" and
    "TOTAL DUE 4,750.00" agree, while "4,750.00" and "47,500.0" do not.
    """
    text = "".join(unicodedata.normalize("NFKC", text).casefold().split())
    return re.sub(r"(?<!\d)[^\w]|[^\w](?!\d)", "", text)


def _tokens(text: str) -> tuple[str, ...]:
    """A printed label or line as comparable words: case, spacing and punctuation ignored."""
    return tuple(t for t in (_compact(word) for word in unicodedata.normalize("NFKC", text).split()) if t)


def _split_into_labels(line: tuple[str, ...], labels: Iterable[tuple[str, ...]]) -> list[tuple[str, ...]] | None:
    """The line as a row of known labels that covers it exactly (longest label first), or None."""
    ordered = sorted((l for l in set(labels) if l), key=len, reverse=True)

    def walk(position: int) -> list[tuple[str, ...]] | None:
        if position == len(line):
            return []
        for label in ordered:
            if line[position:position + len(label)] == label:
                rest = walk(position + len(label))
                if rest is not None:
                    return [label] + rest
        return None

    return walk(0) if line else None


HEADER_REACH = 60   # lines a table row may stand below its header row


class _Lines:
    """The second read, line by line, in the form the checks compare: words without case, spacing or punctuation."""

    def __init__(self, lines: list[str]) -> None:
        self.raw = lines
        self.tokens = [_tokens(line) for line in lines]
        self.text = ["".join(tokens) for tokens in self.tokens]
        self.bounds = []
        for tokens in self.tokens:
            marks, at = {0}, 0
            for token in tokens:
                at += len(token)
                marks.add(at)
            self.bounds.append(marks)

    def places(self, value: str) -> list[tuple[int, int, int, int]]:
        """Where a value stands: (line, start, end, lines spanned), at word boundaries only.

        A value may run over the end of a line onto the next one if it fills that next line completely
        (a wrapped cell); it is never pieced together in any other way.
        """
        found = []
        if not value:
            return found
        for j, text in enumerate(self.text):
            start = text.find(value)
            while start >= 0:
                if start in self.bounds[j] and start + len(value) in self.bounds[j]:
                    found.append((j, start, start + len(value), 1))
                start = text.find(value, start + 1)
            if j + 1 < len(self.text) and 0 < len(self.text[j + 1]) < len(value) and value.endswith(self.text[j + 1]):
                head = value[: len(value) - len(self.text[j + 1])]
                if text.endswith(head) and len(text) - len(head) in self.bounds[j]:
                    found.append((j, len(text) - len(head), len(text), 2))
        return found

    def quote(self, line: int, spans: int) -> str:
        return " ".join(self.raw[line: line + spans])


def confirm_against_second_read(fields: list[dict], lines: list[str]) -> dict[int, dict]:
    """What the second read confirms about the first read's fields. Pure: no model, no network.

    For each field (by index) that the second read supports: ``{"line", "spans", "quote", "label", "header_line",
    "columns"}``. ``label`` says how the label is confirmed, or is None when only the value is:

    * ``before_value``: on one line of the second read the label stands directly before the value;
    * ``above_value``: the label stands above the value in a way both reads agree on. Three layouts count:
      a label alone on the line directly above a value that fills its line; a row of labels above a row of values
      that fills its line, label for label in the same order; and a block of labels, one per line, followed by
      rows of values, one per line, in the same order. A row that leaves a column empty fits none of them, and so
      confirms no label: the order would no longer tell the columns apart.

    A value shorter than ``MIN_QUOTE`` characters counts only together with its label.
    """
    second = _Lines(lines)
    keys = ["".join(_tokens(f["key"])) for f in fields]
    values = ["".join(_tokens(f["value"])) for f in fields]
    places = [second.places(value) for value in values]
    label_lines = {j: text for j, text in enumerate(second.text) if text and text in set(keys)}   # a line that is exactly one label
    known = {tuple(_tokens(f["key"])) for f in fields}
    header_rows = {j: split for j, tokens in enumerate(second.tokens)
                   if (split := _split_into_labels(tokens, known)) and len(split) >= 2}
    out: dict[int, dict] = {}

    def take(n: int, line: int, spans: int, label: str | None, header: int | None = None, columns: int = 1,
             table: int | None = None, row: int | None = None) -> None:
        if n not in out or (out[n]["label"] is None and label):
            out[n] = {"line": line, "spans": spans, "quote": second.quote(line, spans), "label": label,
                      "header_line": header, "columns": columns, "table": table, "row": row}

    # 1. the label directly before the value on the same line
    for n, spots in enumerate(places):
        for line, start, _end, spans in spots:
            if keys[n] and second.text[line][:start].endswith(keys[n]) and start - len(keys[n]) in second.bounds[line]:
                take(n, line, spans, "before_value")
                break

    # 2. a row of labels above a row of values that fills its line, label for label
    for line, text in enumerate(second.text):
        if not text or line in header_rows or line in label_lines:
            continue
        header = next((i for i in range(line - 1, max(line - 1 - HEADER_REACH, -1), -1) if i in header_rows), None)
        if header is None:
            continue
        position, row = 0, []
        for label in ("".join(tokens) for tokens in header_rows[header]):
            match = [n for n in range(len(fields)) if keys[n] == label and values[n] and text.startswith(values[n], position)
                     and position + len(values[n]) in second.bounds[line]]
            if not match:
                row = []
                break
            row.append(match[0])
            position += len(values[match[0]])
        if row and position == len(text):
            for n in row:
                take(n, line, 1, "above_value", header, len(row), table=header, row=line)

    # 3. a block of labels, one per line, then rows of values, one per line, in the same order
    runs, line = [], 0
    while line < len(second.text):
        if line in label_lines:
            start = line
            while line in label_lines:
                line += 1
            runs.append((start, line - start))
        else:
            line += 1
    in_block = set()
    for start, width in runs:
        if width < 2:
            continue
        in_block.update(range(start, start + width))
        at = start + width
        while at + width <= len(second.text):
            row = []
            for column in range(width):
                label, text = label_lines[start + column], second.text[at + column]
                match = [n for n in range(len(fields)) if keys[n] == label and values[n] == text]
                if not match or at + column in label_lines:
                    row = []
                    break
                row.append((match[0], at + column, start + column))
            if not row:
                break
            for n, value_line, header in row:
                take(n, value_line, 1, "above_value", header, width, table=start, row=at)
            at += width

    # 4. one label alone on the line directly above a value that fills its line (or its two lines)
    for n, spots in enumerate(places):
        for line, start, end, spans in spots:
            fills = start == 0 and end == len(second.text[line])
            above = next((i for i in range(line - 1, -1, -1) if second.text[i]), None)
            if fills and above is not None and above not in in_block and second.text[above] == keys[n] and keys[n]:
                take(n, line, spans, "above_value", above, 1)
                break

    # 5. the value alone: it stands somewhere in the second read, long enough not to be there by chance
    for n, spots in enumerate(places):
        if spots and n not in out and len(values[n]) >= MIN_QUOTE:
            take(n, spots[0][0], spots[0][3], None)
    return out


MIN_EDGE_STRENGTH = 65   # between the blurred test pictures (47 to 58) and the least sharp real photo of the practice case (74, legible by eye); see evaluation_vision/RESULTS.md


def picture_quality(content: bytes, mime: str) -> dict:
    """Is the picture sharp enough to be read at all? Measured by code, without any model.

    ``edge_strength`` is the 99.9th percentile of the absolute Laplacian of the grey picture (0 to 128): printed
    text in focus saturates it, a blurred photo does not. Measured on the test pictures: 100 to 128 for pictures
    the reader read without a wrong field, 47 to 58 for pictures on which both reads agreed on wrong characters.
    Below ``MIN_EDGE_STRENGTH`` the document is reported unreadable and nothing is sent. PDFs are not measured.
    """
    if not mime.startswith("image/"):
        return {"edge_strength": None, "legible": True, "why": "not measured for this file type"}
    try:
        from PIL import Image, ImageFilter

        image = Image.open(io.BytesIO(content)).convert("L")
        width, height = image.size
        if width < 40 or height < 40:
            return {"edge_strength": 0, "legible": False, "why": f"the picture is only {width} x {height} pixels"}
        edges = image.filter(ImageFilter.Kernel((3, 3), [0, 1, 0, 1, -4, 1, 0, 1, 0], scale=1, offset=128))
        histogram = edges.crop((6, 6, width - 6, height - 6)).histogram()
    except Exception as error:   # no Pillow, or not a picture Pillow can open: not measured, the two reads decide
        return {"edge_strength": None, "legible": True, "why": f"not measured ({type(error).__name__})"}
    strength = [0] * 129
    for value, count in enumerate(histogram):
        strength[min(abs(value - 128), 128)] += count
    need, seen, edge = sum(strength) * 0.999, 0, 128
    for level, count in enumerate(strength):
        seen += count
        if seen >= need:
            edge = level
            break
    legible = edge >= MIN_EDGE_STRENGTH
    return {"edge_strength": edge, "legible": legible,
            "why": "sharp enough" if legible else f"too blurred for a reliable read (edge strength {edge}, needed {MIN_EDGE_STRENGTH})"}


def _mime_of(path: Path, content: bytes) -> str | None:
    """The media type by suffix, else by the first bytes (a stored document may carry no useful suffix)."""
    known = MIME_TYPES.get(path.suffix.lower())
    if known:
        return known
    if content[:4] == b"%PDF":
        return "application/pdf"
    if content[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if content[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if content[:4] == b"RIFF" and content[8:12] == b"WEBP":
        return "image/webp"
    if content[:2] == b"BM":
        return "image/bmp"
    return None


def _page_count(content: bytes) -> int | None:
    try:
        from pypdf import PdfReader

        return len(PdfReader(io.BytesIO(content)).pages)
    except Exception:  # a broken PDF has no page count; page numbers are then not trusted
        return None


def _without_figures(text: str, fact_ids: Iterable[str]) -> tuple[str, bool]:
    """The text with every figure cut out, except inside a given fact ID."""
    ids = sorted(set(fact_ids), key=len, reverse=True)
    pattern = re.compile("|".join([rf"(?<!\w){re.escape(i)}(?!\w)" for i in ids] + [r"\d(?:[\d.,:/-]*\d)?%?"]))
    removed = False

    def swap(match: re.Match) -> str:
        nonlocal removed
        if match.group(0) in ids:
            return match.group(0)
        removed = True
        return FIGURE_REMOVED

    return pattern.sub(swap, text), removed


def _is_fields(data: dict) -> bool:
    return isinstance(data.get("readable"), bool) and isinstance(data.get("fields"), list)


def _is_transcript(data: dict) -> bool:
    return isinstance(data.get("readable"), bool) and isinstance(data.get("lines"), list)


def _is_defence(data: dict) -> bool:
    return isinstance(data.get("explanation"), str) and bool(data["explanation"].strip())


# ---- the reader ---------------------------------------------------------------------------

class GeminiReader:
    def __init__(self, *, http: Http | None = None, cache_dir: Path | str | None = None, tier: str | None = None,
                 chains: dict[str, list[str]] | None = None, limits: dict[str, tuple[int, int]] | None = None,
                 clock: Callable[[], float] = time.time, sleep: Callable[[float], None] = time.sleep) -> None:
        profile = TIERS.get(tier or (env("GEMINI_TIER") or "free").strip().lower(), TIERS["free"])
        self.http = http
        self.cache = Cache(PARTNER, cache_dir)
        self.chains = {"read": list(profile["read"]), "defend": list(profile["defend"]), **(chains or {})}
        self.throttle = Throttle(limits or dict(profile["limits"]), self.cache, clock=clock, sleep=sleep)

    # ---- one answer from the first model that gives one --------------------------------

    def _generate(self, purpose: str, key: str, parts: list[dict], schema: dict, chain: list[str],
                  valid: Callable[[dict], bool], approved: bool, what: str) -> dict:
        stored = self.cache.get(key)
        data = _json_object(str(stored.get("text") or "")) if stored else None
        if data is not None and valid(data):
            return {"status": "ok", "data": data, "model": stored.get("model"), "cached": True}
        if not enabled():
            return not_available(PARTNER, NO_KEY)
        require_approval(approved, what)
        notes: list[str] = []
        for model in chain:
            verdict, detail = self._call(model, parts, schema, valid)
            if verdict == "ok":
                self.cache.put(key, {"purpose": purpose, "model": model, "text": detail, "at": timestamp(self.throttle.clock())})
                return {"status": "ok", "data": _json_object(detail), "model": model, "cached": False}
            notes.append(detail)
            if verdict == "stop":
                break
        return not_available(PARTNER, "; ".join(notes) or "no model to ask")

    def _call(self, model: str, parts: list[dict], schema: dict, valid: Callable[[dict], bool]) -> tuple[str, str]:
        """("ok", answer text), ("next", why this model gave nothing) or ("stop", why no model will)."""
        request = generate_request(model, parts, schema)
        secret = env(KEY) or ""
        for attempt in range(MAX_ATTEMPTS):
            refused = self.throttle.take(model)
            if refused:
                return "next", f"{model}: {refused}"
            try:
                with self.throttle.slots:
                    status, headers, raw = send(request, {"x-goog-api-key": secret}, self.http, TIMEOUT)
            except NetworkError as error:
                if not error.timed_out:
                    return "stop", f"no connection to Gemini: {error}"
                self.throttle.skip(model, f"no answer within {TIMEOUT:.0f} s")
                return "next", f"{model}: no answer within {TIMEOUT:.0f} s, skipped for the rest of this run"
            body = json_body(raw)
            if status == 200:
                text = _answer_text(body)
                data = _json_object(text)
                if data is None or not valid(data):
                    return "next", f"{model}: the answer was not the JSON asked for"
                return "ok", text
            error = body.get("error") if isinstance(body.get("error"), dict) else {}
            message = scrub(f"HTTP {status} {error.get('status') or ''} {error.get('message') or body_text(raw)}", secret)
            message = " ".join(message.split())[:300]
            if status == 503:
                self.throttle.skip(model, "answered 503")
                return "next", f"{model}: {message}, skipped for the rest of this run"
            if status == 429:
                wait = _retry_delay(headers, body)
                if wait is not None and wait <= MAX_WAIT and attempt + 1 < MAX_ATTEMPTS:
                    self.throttle.sleep(wait)
                    continue
                return "next", f"{model}: {message}"
            if status in (400, 401, 403):  # the request or the key is wrong: another model will not help
                return "stop", message
            return "next", f"{model}: {message}"
        return "next", f"{model}: still rate limited after waiting"

    # ---- (a) read a scan ----------------------------------------------------------------

    def read_document(self, path: Path | str, *, ledger_amounts: Iterable[Any] = (), second_read: bool = True,
                      approved_by_marcel: bool = False, quality_gate: bool = True) -> dict:
        """Fields of an image or a PDF without text, each checked by code. See the module docstring.

        A picture that is too blurred (``picture_quality``) is reported unreadable without any request, because
        on such pictures the model invents plausible content and two reads agree on it. ``quality_gate=False``
        is for measuring exactly that.
        """
        path = Path(path)
        try:
            content = path.read_bytes()
        except OSError as error:
            if MIME_TYPES.get(path.suffix.lower()) is None:
                return not_available(PARTNER, f"cannot read {path.suffix or 'a file without suffix'}; supported: {', '.join(MIME_TYPES)}")
            return not_available(PARTNER, f"cannot open {path.name}: {type(error).__name__}")
        mime = _mime_of(path, content)
        if mime is None:
            return not_available(PARTNER, f"cannot read {path.suffix or 'a file without suffix'}; supported: {', '.join(MIME_TYPES)}")
        if not content or len(content) > MAX_INLINE_BYTES:
            return not_available(PARTNER, f"{path.name} is empty or larger than {MAX_INLINE_BYTES // 2**20} MB")
        document = {"path": str(path), "sha256": hashlib.sha256(content).hexdigest(), "bytes": len(content), "mime_type": mime}
        what = f"The document {path.name} ({len(content)} bytes) to Google Gemini"
        chain = self.chains["read"]
        quality = picture_quality(content, mime)
        if quality_gate and not quality["legible"]:
            return {"status": "unreadable", "document": document, "title": "", "fields": [], "dropped": [], "reads": [],
                    "quality": quality, "reason": f"the picture is {quality['why']}; nothing was sent",
                    "verification": {"method": "unreadable", "usable": False}}

        first = self._generate("fields", cache_key(content, FIELDS_PROMPT, FIELDS_SCHEMA), document_parts(content, mime, FIELDS_PROMPT),
                               FIELDS_SCHEMA, chain, _is_fields, approved_by_marcel, what)
        if first["status"] != "ok":
            return {**first, "document": document}
        reads = [{"read": "fields", "model": first["model"], "cached": first["cached"]}]
        if not first["data"]["readable"]:
            return {"status": "unreadable", "document": document, "title": "", "fields": [], "dropped": [], "reads": reads,
                    "quality": quality, "reason": "the model calls the document not legible",
                    "verification": {"method": "unreadable", "usable": False}}

        ledger = {cents for amount in ledger_amounts if (cents := _cents(amount)) is not None}
        pages = 1 if mime != "application/pdf" else _page_count(content)
        candidates, dropped = [], []
        for raw in first["data"]["fields"]:
            raw = raw if isinstance(raw, dict) else {}
            key, value, quote = (" ".join(str(raw.get(name) or "").split()) for name in ("key", "value", "quote"))
            page = raw.get("page") if mime == "application/pdf" else 1
            page = page if isinstance(page, int) and not isinstance(page, bool) and pages and 1 <= page <= pages else None
            field = {"key": key, "value": value, "quote": quote, "page": page}
            if not key or not _compact(value) or not _compact(quote):
                dropped.append(_dropped(field, "a field needs a key, a value and a quote"))
            else:
                candidates.append((field, ledger_match(value, ledger)))

        lines: list[str] | None = None        # the lines of read 2 as the model wrote them
        second_note = "no second read was made"
        if second_read and any(matched is None for _, matched in candidates):
            second = self._generate("transcript", cache_key(content, TRANSCRIPT_PROMPT, TRANSCRIPT_SCHEMA),
                                    document_parts(content, mime, TRANSCRIPT_PROMPT), TRANSCRIPT_SCHEMA,
                                    chain[1:] + chain[:1], _is_transcript, approved_by_marcel, what)
            if second["status"] != "ok":
                second_note = f"the second read is not available ({second['reason']})"
            else:
                reads.append({"read": "transcript", "model": second["model"], "cached": second["cached"]})
                if second["data"]["readable"]:
                    lines = [" ".join(str(line).split()) for line in second["data"]["lines"]]
                    second_note = "the value does not stand in the second read"
                else:
                    second_note = "the second read calls the document not readable"

        fields, more_dropped = judge_fields(candidates, lines, second_note)
        title = " ".join(str(first["data"].get("title") or "").split())
        shown = lines is not None and len(_compact(title)) >= MIN_QUOTE and any(_compact(title) in _compact(line) for line in lines)
        return {"status": "ok", "document": document, "title": title if shown else "",
                "fields": fields, "dropped": dropped + more_dropped, "reads": reads, "transcript": lines or [],
                "quality": quality}

    def describe_read(self, path: Path | str) -> list[dict]:
        """The requests a read can cause (the second only if a field needs it), for a dry run. Sends nothing."""
        path = Path(path)
        content, mime = path.read_bytes(), MIME_TYPES.get(path.suffix.lower(), "application/octet-stream")
        chain = self.chains["read"]
        out = []
        for name, prompt, schema, models in (("fields", FIELDS_PROMPT, FIELDS_SCHEMA, chain),
                                             ("transcript", TRANSCRIPT_PROMPT, TRANSCRIPT_SCHEMA, chain[1:] + chain[:1])):
            out.append({"read": name, "cached": self.cache.get(cache_key(content, prompt, schema)) is not None, "models": models,
                        "request": generate_request(models[0], document_parts(content, mime, prompt, for_display=True), schema)})
        return out

    # ---- (b) the defender ---------------------------------------------------------------

    def defence_parts(self, case_facts: dict | list) -> tuple[list[dict], bytes, list[str]] | None:
        """The text that would be sent for a case, its canonical bytes for the cache key, and the fact IDs."""
        case = {"accusation": "", "facts": case_facts} if isinstance(case_facts, list) else dict(case_facts or {})
        facts = [(str(f.get("id") or "").strip(), " ".join(str(f.get("text") or "").split()))
                 for f in case.get("facts") or [] if isinstance(f, dict)]
        ids = [fact_id for fact_id, _ in facts]
        if not facts or not all(fact_id and text for fact_id, text in facts) or len(set(ids)) != len(ids):
            return None
        accusation = " ".join(str(case.get("accusation") or "").split())
        text = (f"{DEFENDER_PROMPT}\n\nAccusation: {accusation or '(not stated)'}\n\nFacts:\n"
                + "\n".join(f"[{fact_id}] {fact}" for fact_id, fact in facts))
        canonical = json.dumps({"accusation": accusation, "facts": facts}, ensure_ascii=False, sort_keys=True).encode("utf-8")
        return [{"text": text}], canonical, ids

    def defend(self, case_facts: dict | list, *, approved_by_marcel: bool = False) -> dict:
        """The innocent explanation for an accusation, and the document that would refute it.

        ``case_facts`` is ``{"accusation": "...", "facts": [{"id": "F1", "text": "..."}, ...]}`` (or
        just the list). The answer holds text and given fact IDs only: no probability, no amount.
        """
        prepared = self.defence_parts(case_facts)
        if prepared is None:
            return not_available(PARTNER, "the defender needs facts, each with a unique id and a text")
        parts, canonical, ids = prepared
        answer = self._generate("defence", cache_key(canonical, DEFENDER_PROMPT, DEFENCE_SCHEMA), parts, DEFENCE_SCHEMA,
                                self.chains["defend"], _is_defence, approved_by_marcel,
                                f"The accusation and {len(ids)} fact(s) of this case to Google Gemini")
        if answer["status"] != "ok":
            return answer
        data = answer["data"]
        explanation, cut_a = _without_figures(" ".join(data["explanation"].split()), ids)
        refuting, cut_b = _without_figures(" ".join(str(data.get("refuting_document") or "").split()), ids)
        cited = list(dict.fromkeys(str(i).strip().strip("[]") for i in data.get("fact_ids") or [] if isinstance(i, str)))
        return {"status": "ok", "explanation": explanation, "refuting_document": refuting,
                "fact_ids": [i for i in cited if i in ids], "unknown_fact_ids": [i for i in cited if i not in ids],
                "figures_removed": cut_a or cut_b, "model": answer["model"], "cached": answer["cached"]}

    # ---- the smallest call --------------------------------------------------------------

    def probe(self, *, approved_by_marcel: bool = False) -> dict:
        """One text-only call with the reader's exact settings: shows whether the request shape is accepted."""
        answer = self._generate("probe", cache_key(b"", PROBE_PROMPT, FIELDS_SCHEMA), [{"text": PROBE_PROMPT}], FIELDS_SCHEMA,
                                self.chains["read"][:1], _is_fields, approved_by_marcel, "One short text-only request to Google Gemini")
        return answer if answer["status"] != "ok" else {**answer, "request_shape": "accepted"}


def judge_fields(candidates: list[tuple[dict, Decimal | None]], lines: list[str] | None,
                 second_note: str = "the value does not stand in the second read") -> tuple[list[dict], list[dict]]:
    """Which fields of a first read are kept, given the second read's lines (or None) and the ledger matches.

    ``candidates`` are (field, ledger amount or None). A field is kept if its amount equals a ledger amount or if
    its value stands in the second read; the quote of a field the second read confirms is the second read's line.
    Returns (kept, dropped).
    """
    support = confirm_against_second_read([field for field, _ in candidates], lines) if lines else {}
    kept, dropped = [], []
    for number, (field, matched) in enumerate(candidates):
        seen = support.get(number)
        own_quote = _compact(field["value"]) in _compact(field["quote"])
        confirmed = [name for name, holds in (("matches_ledger", matched is not None and own_quote),
                                              ("second_independent_read", seen is not None)) if holds]
        if not confirmed:
            if not own_quote:
                reason = "the value does not stand in its own quote"
            elif lines is not None and len("".join(_tokens(field["value"]))) < MIN_QUOTE:
                reason = "no ledger amount matches and the value is too short for a second read to confirm without its label"
            else:
                reason = f"no ledger amount matches and {second_note}"
            dropped.append(_dropped(field, reason))
            continue
        readings = amounts_of(field["value"])
        amount = matched if matched is not None and own_quote else readings[0] if len(readings) == 1 else None
        label = _compact(field["key"])
        quote = seen["quote"] if seen else field["quote"]
        # without a second read the label can only be taken from the model's own quote of the line
        before = seen["label"] == "before_value" if seen else bool(label) and label + _compact(field["value"]) in _compact(quote)
        label_by = "before_value" if before else seen["label"] if seen else None
        layout = None
        if seen:
            layout = {"line": seen["line"] + 1, "lines": seen["spans"],
                      "header_line": None if seen["header_line"] is None else seen["header_line"] + 1, "columns": seen["columns"],
                      "table": seen["table"], "row": seen["row"]}
        kept.append({**field, "quote": quote, "amount": None if amount is None else format(amount, "f"),
                     "label_before_value": before, "label_confirmed_by": label_by, "layout": layout,
                     "confirmed_by": confirmed, "verification": {"method": confirmed[0], "usable": True}})
    return kept, dropped


def _dropped(field: dict, reason: str) -> dict:
    return {**field, "reason": reason, "verification": {"method": "unverified", "usable": False}}


def as_document(result: dict, filename: str | None = None, content_type: str = "", *, confirmed_only: bool = True):
    """A read as an ``engine.documents.Document``, so ``engine.facts`` can work on it like on any other.

    The conversion lives in ``engine.documents.from_vision_read``. Every field carries how it was confirmed
    (its ``verification.method``: ``matches_ledger`` or ``second_independent_read``); a field whose label no
    second read confirms, and every dropped field, is ``unverified``. With ``confirmed_only`` (the default here)
    only the confirmed fields are passed on; the engine itself keeps the unconfirmed ones visible, without weight.
    """
    from engine.documents import UNVERIFIED, from_vision_read

    document = from_vision_read(result, filename=filename, content_type=content_type)
    if confirmed_only:
        document.fields = [f for f in document.fields if f.verification != UNVERIFIED]
        if not document.fields:
            from engine.documents import UNREADABLE

            document.status = UNREADABLE
    return document


_default: GeminiReader | None = None


def reader() -> GeminiReader:
    """The reader of this run: one throttle, one list of skipped models."""
    global _default
    if _default is None:
        _default = GeminiReader()
    return _default


def read_document(path: Path | str, **options: Any) -> dict:
    return reader().read_document(path, **options)


def defend(case_facts: dict | list, **options: Any) -> dict:
    return reader().defend(case_facts, **options)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Gemini: read a scan or argue the defence. Dry run unless approved.")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("probe", parents=[mode_flags()], help="the smallest call: text only, the reader's settings")
    read = commands.add_parser("read", parents=[mode_flags()], help="read an image or a PDF without text")
    read.add_argument("path")
    read.add_argument("--ledger-amount", action="append", default=[], help="an amount of the ledger entry (repeatable); not sent")
    read.add_argument("--no-second-read", action="store_true")
    defence = commands.add_parser("defend", parents=[mode_flags()], help="argue the innocent explanation for a case")
    defence.add_argument("facts_file", help='JSON: {"accusation": "...", "facts": [{"id": "F1", "text": "..."}]}')
    args = parser.parse_args(argv)
    gemini = reader()
    if args.approved_by_marcel:
        if args.command == "probe":
            result = gemini.probe(approved_by_marcel=True)
        elif args.command == "read":
            result = gemini.read_document(args.path, ledger_amounts=args.ledger_amount, second_read=not args.no_second_read,
                                          approved_by_marcel=True)
        else:
            result = gemini.defend(json.loads(Path(args.facts_file).read_text(encoding="utf-8")), approved_by_marcel=True)
        print(json.dumps(result, ensure_ascii=False, indent=1))
        return 0 if result["status"] in ("ok", "unreadable") else 1

    if args.command == "probe":
        planned = [{"read": "probe", "models": gemini.chains["read"][:1], "cached": False,
                    "request": generate_request(gemini.chains["read"][0], [{"text": PROBE_PROMPT}], FIELDS_SCHEMA)}]
    elif args.command == "read":
        if not Path(args.path).is_file() or Path(args.path).suffix.lower() not in MIME_TYPES:
            parser.error(f"{args.path}: not a file of a supported type ({', '.join(MIME_TYPES)})")
        planned = gemini.describe_read(args.path)[: 1 if args.no_second_read else 2]
    else:
        prepared = gemini.defence_parts(json.loads(Path(args.facts_file).read_text(encoding="utf-8")))
        if prepared is None:
            parser.error("the facts file needs facts, each with a unique id and a text")
        chain = gemini.chains["defend"]
        planned = [{"read": "defence", "models": chain, "request": generate_request(chain[0], prepared[0], DEFENCE_SCHEMA),
                    "cached": gemini.cache.get(cache_key(prepared[1], DEFENDER_PROMPT, DEFENCE_SCHEMA)) is not None}]
    for item in planned:
        state = "already cached, nothing would be sent" if item["cached"] else "would be sent"
        print(f"--- {item['read']}: {state}; models in order: {', '.join(item['models'])}")
        print(show(item["request"]))
    print(f"Gemini is {'on' if enabled() else 'off: ' + NO_KEY}. Calls counted today (Pacific date {gemini.throttle.day()}): "
          f"{gemini.throttle.used_today() or 'none'}.\nDry run: nothing was sent.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
