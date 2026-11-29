"""The original behind a citation, with the cited passage marked.

Every statement in the run file carries a source: a requested document, a free file of the company records or a
ledger line, with a locator (a line, or a page and line) and the verbatim quote. This module shows that source as
it is and marks the passage:

* an HTML document itself, the quoted text highlighted where it stands;
* a CSV record or the ledger as a table, the cited row highlighted;
* the text lines of a PDF next to the PDF;
* a photographed receipt next to the fields the vision reader read from it.

It reads files only and changes nothing. Documents are untrusted input: scripts are removed, the document is
served with a sandboxing content security policy and shown in a sandboxed frame.
"""

from __future__ import annotations

import csv
import gzip
import html
import io
import json
import re
from pathlib import Path
from typing import Any, Iterable
from urllib.parse import parse_qs, urlencode

TYPES = ("requested_document", "free_file", "ledger")
LEDGER_FILES = (".csv", ".csv.gz", ".tsv", ".tsv.gz", ".txt", ".txt.gz")
KIND_LABEL = {"requested_document": "Requested document", "free_file": "Company record (free)", "ledger": "Ledger"}
MARK_STYLE = ("<style>mark.pt-evidence{background:#bff3cf;outline:2px solid #1f6b4a;outline-offset:1px;"
              "border-radius:2px;padding:0 2px;color:inherit}</style>")
RAW_CSP = "sandbox; default-src 'none'; style-src 'unsafe-inline'; img-src data:"
MEDIA = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif", ".webp": "image/webp",
         ".pdf": "application/pdf"}
LEDGER_CONTEXT = 3


class NotFound(Exception):
    """The source does not resolve to a file we hold; the message says why."""


# ---- where a source lives ---------------------------------------------------------------------------------------------

def _inside(root: Path, relative: str) -> Path:
    target = (root / relative).resolve()
    if root.resolve() != target and root.resolve() not in target.parents:
        raise NotFound("the source path leaves the dataset folder")
    if not target.is_file():
        raise NotFound(f"no such file in the dataset: {relative}")
    return target


def received_documents(cache_dir: Path) -> dict[str, dict]:
    """Document ID -> what the stored answers say about it (file name, type, local path, the entry it came with)."""
    index: dict[str, dict] = {}
    for answer in sorted(Path(cache_dir).glob("*.json")):
        try:
            stored = json.loads(answer.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        payload = stored.get("payload")
        for doc in (payload.get("documents") or []) if isinstance(payload, dict) else []:
            if isinstance(doc, dict) and doc.get("document_id") and doc.get("local_path"):
                index.setdefault(doc["document_id"], {**doc, "transaction_id": stored.get("transaction_id") or answer.stem})
    return index


def resolve(source_type: str, source_id: str, *, dataset_dir: Path, cache_dir: Path) -> dict:
    """The file behind a source, with a display name. Raises ``NotFound`` for anything that does not resolve."""
    if source_type not in TYPES or not source_id:
        raise NotFound("unknown kind of source")
    if source_type == "requested_document":
        doc = received_documents(cache_dir).get(source_id)
        if not doc or not Path(doc["local_path"]).is_file():
            raise NotFound(f"the document {source_id} is not among the stored answers")
        # a stored answer names its file; only files of the document stores are shown, whatever a cache file says
        target = Path(doc["local_path"]).resolve()
        stores = [Path(cache_dir).resolve(), (Path(__file__).resolve().parent.parent / "cache").resolve()]
        if not any(store == target or store in target.parents for store in stores):
            raise NotFound(f"the document {source_id} lies outside the document store")
        return {"path": Path(doc["local_path"]), "name": doc.get("filename") or source_id,
                "content_type": doc.get("content_type") or "", "transaction_id": doc.get("transaction_id")}
    if source_type == "free_file":
        return {"path": _inside(Path(dataset_dir) / "records", source_id), "name": source_id, "content_type": "",
                "transaction_id": None}
    if not source_id.lower().endswith(LEDGER_FILES):          # the ledger is a table file, nothing else in the dataset folder
        raise NotFound("not a ledger file")
    return {"path": _inside(Path(dataset_dir), source_id), "name": source_id, "content_type": "", "transaction_id": None}


def kind_of(path: Path, content_type: str = "") -> str:
    from engine.documents import sniff

    name = path.name[:-3] if path.name.endswith(".gz") else path.name
    return sniff(b"" if path.name.endswith(".gz") else path.read_bytes()[:2048], name, content_type)


# ---- marking ----------------------------------------------------------------------------------------------------------

def _spellings(quote: str) -> list[str]:
    seen: dict[str, None] = {}
    for text in (html.escape(quote, quote=False), html.escape(quote), quote):
        if text.strip():
            seen.setdefault(text)
    return list(seen)


def mark_html(text: str, lines: Iterable[int], quotes: Iterable[str]) -> tuple[str, int]:
    """The HTML source with the quoted text wrapped in ``<mark>`` on the cited source lines.

    The quote is looked for on the cited physical line first, then on its neighbours, then anywhere in the document
    (first occurrence). Returns the new source and the number of marks placed; 0 means the passage was not found.
    """
    text = re.sub(r"(?is)<script\b.*?</script\s*>", "", text)
    source = text.splitlines(keepends=True)
    quotes = [q for q in quotes if q and q.strip()]
    placed = 0

    def mark_line(index: int) -> bool:
        nonlocal placed
        if not 0 <= index < len(source):
            return False
        line, hit = source[index], False
        for quote in quotes:
            for spelling in _spellings(quote):
                if spelling in line:
                    def wrap(match: re.Match) -> str:
                        nonlocal placed
                        placed += 1
                        return f'<mark class="pt-evidence" id="pt-mark-{placed}">{match.group(0)}</mark>'
                    line = re.sub(re.escape(spelling), wrap, line)
                    hit = True
                    break
        source[index] = line
        return hit

    for number in dict.fromkeys(int(n) for n in lines if str(n).isdigit() or isinstance(n, int)):
        if not (mark_line(number - 1) or mark_line(number - 2) or mark_line(number)):
            for index in range(len(source)):          # not on the cited line: the first place in the document
                if mark_line(index):
                    break
    if not placed and quotes:
        for index in range(len(source)):
            if mark_line(index):
                break
    out = "".join(source)
    out = out.replace("</head>", MARK_STYLE + "</head>", 1) if "</head>" in out else MARK_STYLE + out
    return out, placed


def _cells(line: str) -> list[str]:
    try:
        return next(csv.reader(io.StringIO(line)), [])
    except csv.Error:
        return [line]


def table_of_lines(numbered: list[tuple[int, str]], hits: set[int], quotes: Iterable[str], header: list[str] | None = None) -> str:
    """Physical lines as a table: line number, then the cells; the cited rows are highlighted."""
    quotes = [q for q in quotes if q]
    rows = []
    if header:
        rows.append("<tr><th class='n'>line</th>" + "".join(f"<th>{html.escape(c)}</th>" for c in header) + "</tr>")
    for number, line in numbered:
        hit = number in hits
        cells = _cells(line) if line.strip() else [""]
        tds = []
        for cell in cells:
            inner = html.escape(cell)
            if hit and cell.strip() and any(cell.strip() in q for q in quotes):
                inner = f'<mark class="pt-evidence">{inner}</mark>'
            tds.append(f"<td>{inner}</td>")
        anchor = ' id="pt-mark-1"' if hit and not any('id="pt-mark-1"' in r for r in rows) else ""
        rows.append(f"<tr{anchor} class='{'hit' if hit else ''}'><td class='n'>{number}</td>{''.join(tds)}</tr>")
    return "<table class='lines'>" + "".join(rows) + "</table>"


def ledger_lines(path: Path, line: int, context: int = LEDGER_CONTEXT) -> tuple[list[str], list[tuple[int, str]]]:
    """The header cells and the physical lines around the cited one (the ledger may be gzip-compressed)."""
    opener = gzip.open if path.name.endswith(".gz") else open
    first, last = max(2, line - context), line + context
    header: list[str] = []
    found: list[tuple[int, str]] = []
    with opener(path, "rt", encoding="utf-8-sig", errors="replace", newline="") as handle:
        for number, text in enumerate(handle, start=1):
            if number == 1:
                header = _cells(text.rstrip("\r\n"))
            if first <= number <= last:
                found.append((number, text.rstrip("\r\n")))
            if number > last:
                break
    return header, found


# ---- the page ---------------------------------------------------------------------------------------------------------

PAGE_STYLE = """
:root{--bg:#fbf8f1;--surface:#fffdf8;--fg:#14213d;--muted:#566175;--line:#e2dccb;--accent:#1f6b4a;--soft:#e2f1e8}
@media (prefers-color-scheme: dark){:root{--bg:#0c1326;--surface:#14213d;--fg:#e9edf5;--muted:#a9b4c8;--line:#2a3a5e;--accent:#8fd6ae;--soft:#173326}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);font:15px/1.5 system-ui,-apple-system,"Segoe UI",sans-serif}
header{padding:14px 20px;border-bottom:2px solid var(--fg);display:flex;gap:16px;align-items:baseline;flex-wrap:wrap}
header b{font-size:17px}header span{color:var(--muted)}
main{padding:16px 20px 40px;display:flex;flex-direction:column;gap:14px;max-width:1500px;margin:0 auto}
.meta{display:grid;grid-template-columns:max-content 1fr;gap:4px 16px}.meta dt{color:var(--muted)}.meta dd{margin:0;overflow-wrap:anywhere}
.quote{background:var(--soft);border-left:4px solid var(--accent);padding:8px 12px;border-radius:0 6px 6px 0;font-family:ui-monospace,Menlo,Consolas,monospace;font-size:13px;overflow-wrap:anywhere}
.rests{margin:0;padding-left:18px}.rests li{margin:2px 0}
.note{color:var(--muted);font-size:13px}
.split{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:16px;align-items:start}
@media (max-width:900px){.split{grid-template-columns:1fr}}
iframe.doc{width:100%;height:78vh;border:1px solid var(--line);border-radius:6px;background:#fff}
img.doc{max-width:100%;border:1px solid var(--line);border-radius:6px}
.scroll{overflow:auto;max-height:78vh;border:1px solid var(--line);border-radius:6px;background:var(--surface)}
table.lines{border-collapse:collapse;font:12.5px/1.45 ui-monospace,Menlo,Consolas,monospace;width:100%}
table.lines td,table.lines th{padding:3px 8px;border-bottom:1px solid var(--line);text-align:left;vertical-align:top;white-space:pre-wrap;overflow-wrap:anywhere}
table.lines th{position:sticky;top:0;background:var(--surface);color:var(--muted);font-weight:600}
table.lines td.n,table.lines th.n{color:var(--muted);text-align:right;white-space:nowrap;user-select:none}
table.lines tr.hit td{background:var(--soft)}table.lines tr.hit td.n{color:var(--accent);font-weight:700}
mark.pt-evidence{background:#bff3cf;outline:2px solid #1f6b4a;outline-offset:1px;border-radius:2px;padding:0 2px;color:#14213d}
"""


def _query(params: dict[str, list[str]], **override: str) -> str:
    flat = [(k, v) for k, values in params.items() for v in values if k not in override]
    return urlencode(flat + list(override.items()))


def statements_for(run: dict | None, source_id: str, value: str) -> list[str]:
    """What the run file says on the strength of this passage (evidence statements and signals), without repeats."""
    found: dict[str, None] = {}

    def same(source: Any) -> bool:
        return (isinstance(source, dict) and source.get("id") == source_id
                and str((source.get("locator") or {}).get("value")) == str(value))

    for item in (run or {}).get("evidence", []):
        if same(item.get("source")) and item.get("statement"):
            found.setdefault(str(item["statement"]))
    for signal in (run or {}).get("signals", []):
        if any(same(s) for s in signal.get("sources", [])) and signal.get("statement"):
            found.setdefault(str(signal["statement"]))
    return list(found)[:8]


def page(params: dict[str, list[str]], *, dataset_dir: Path, cache_dir: Path, run: dict | None = None) -> str:
    """The viewer page for one source. Raises ``NotFound`` if the source does not resolve."""
    get = lambda key: (params.get(key) or [""])[0]
    source_type, source_id, unit, value = get("type"), get("id"), get("unit") or "line", get("value")
    quotes = [q for q in params.get("q", []) if q]
    found = resolve(source_type, source_id, dataset_dir=dataset_dir, cache_dir=cache_dir)
    path, kind = found["path"], kind_of(found["path"], found["content_type"])
    line = int(value) if value.isdigit() else None
    notes: list[str] = []

    if source_type == "ledger":
        if line is None:
            raise NotFound("a ledger source needs a line number")
        header, rows = ledger_lines(path, line)
        body = "<div class='scroll'>" + table_of_lines(rows, {line}, quotes, header) + "</div>"
        notes.append(f"The cited ledger line with the {LEDGER_CONTEXT} lines before and after it, as they stand in the file.")
    elif kind == "html":
        raw = "/source/raw?" + _query(params)
        body = f"<iframe class='doc' sandbox src='{html.escape(raw)}#pt-mark-1' title='the document'></iframe>"
        notes.append("The document as received; the cited text is marked where it stands. Scripts are removed.")
    elif kind == "csv":
        text = path.read_text(encoding="utf-8-sig", errors="replace")
        numbered = [(n, t) for n, t in enumerate(text.splitlines(), start=1)]
        body = "<div class='scroll'>" + table_of_lines(numbered, {line} if line else set(), quotes) + "</div>"
        notes.append("The record as received, line by line; the cited line is highlighted.")
    elif kind == "pdf":
        from engine.documents import read_document

        document = read_document(path, found["name"], found["content_type"])
        rows = "".join(
            f"<tr{' id=\"pt-mark-1\"' if f.locator == value else ''} class='{'hit' if f.locator == value else ''}'>"
            f"<td class='n'>{html.escape(f.locator)}</td><td>"
            + (f"<mark class='pt-evidence'>{html.escape(f.value)}</mark>" if f.locator == value else html.escape(f.value))
            + (f" <span class='note'>({html.escape(f.key)}, {html.escape(f.verification)})</span>" if document.reader == "vision" else "")
            + "</td></tr>" for f in document.fields)
        file_url = "/source/file?" + _query({k: v for k, v in params.items() if k in ("type", "id")})
        body = ("<div class='split'><div class='scroll'><table class='lines'><tr><th class='n'>page, line</th><th>text read by "
                + ("the vision reader" if document.reader == "vision" else "code") + f"</th></tr>{rows}</table></div>"
                f"<iframe class='doc' src='{html.escape(file_url)}' title='the PDF'></iframe></div>")
        notes.append("Left: the text lines as read, the cited one highlighted. Right: the PDF itself.")
    elif kind == "image":
        from engine.documents import read_document

        document = read_document(path, found["name"], found["content_type"])
        rows = "".join(
            (lambda hit: f"<tr{' id=\"pt-mark-1\"' if hit else ''} class='{'hit' if hit else ''}'><td class='n'>{html.escape(f.key)}</td><td>"
                         + (f"<mark class='pt-evidence'>{html.escape(f.value)}</mark>" if hit else html.escape(f.value))
                         + f"</td><td class='note'>{html.escape(f.verification.replace('_', ' '))}</td></tr>")(
                any(f.value and (f.value in q or q in f.value) for q in quotes) or (bool(value) and f.locator == value))
            for f in document.fields)
        file_url = "/source/file?" + _query({k: v for k, v in params.items() if k in ("type", "id")})
        body = (f"<div class='split'><div><img class='doc' src='{html.escape(file_url)}' alt='the photographed document'></div>"
                "<div class='scroll'><table class='lines'><tr><th class='n'>label</th><th>value read</th><th>confirmed by</th></tr>"
                f"{rows or '<tr><td colspan=3>No stored vision read for this picture.</td></tr>'}</table></div></div>")
        notes.append("Left: the picture as received. Right: what the vision reader read from it; a value counts only if a second "
                     "read or the ledger confirms it. A picture carries no positions, so the mark is in the list, not in the image.")
    else:
        raise NotFound(f"this kind of file cannot be shown ({kind or path.suffix})")

    rests = statements_for(run, source_id, value)
    meta = [("Source", KIND_LABEL[source_type]), ("File", found["name"]),
            ("ID" if source_type == "requested_document" else "Path", source_id)]
    if found.get("transaction_id") or get("tx"):
        meta.append(("Ledger entry", found.get("transaction_id") or get("tx")))
    meta.append(("Cited at", f"{unit} {value}" if value else "the whole document"))
    return (
        "<!doctype html><html lang='en'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width, initial-scale=1'>"
        f"<title>Source · {html.escape(found['name'])}</title><style>{PAGE_STYLE}</style></head><body>"
        "<header><b>Paper Trail</b><span>from the conclusion back to the source</span></header><main>"
        "<dl class='meta'>" + "".join(f"<dt>{html.escape(k)}</dt><dd>{html.escape(str(v))}</dd>" for k, v in meta) + "</dl>"
        + "".join(f"<div class='quote'>{html.escape(q)}</div>" for q in quotes[:3])
        + ("<div><div class='note'>What the tool states on the strength of this passage:</div><ul class='rests'>"
           + "".join(f"<li>{html.escape(s)}</li>" for s in rests) + "</ul></div>" if rests else "")
        + "".join(f"<div class='note'>{html.escape(n)}</div>" for n in notes)
        + body + "</main></body></html>")


def raw_document(params: dict[str, list[str]], *, dataset_dir: Path, cache_dir: Path) -> str:
    """An HTML document with the cited passage marked, for the sandboxed frame."""
    get = lambda key: (params.get(key) or [""])[0]
    found = resolve(get("type"), get("id"), dataset_dir=dataset_dir, cache_dir=cache_dir)
    if kind_of(found["path"], found["content_type"]) != "html":
        raise NotFound("not an HTML document")
    text = found["path"].read_text(encoding="utf-8-sig", errors="replace")
    value = get("value")
    marked, _ = mark_html(text, [int(value)] if value.isdigit() else [], [q for q in params.get("q", []) if q])
    return marked


def media_file(params: dict[str, list[str]], *, dataset_dir: Path, cache_dir: Path) -> tuple[bytes, str]:
    """The bytes of a picture or a PDF and its media type; nothing else is served raw."""
    get = lambda key: (params.get(key) or [""])[0]
    found = resolve(get("type"), get("id"), dataset_dir=dataset_dir, cache_dir=cache_dir)
    kind = kind_of(found["path"], found["content_type"])
    if kind not in ("image", "pdf"):
        raise NotFound("only pictures and PDFs are served as files")
    media = MEDIA.get(found["path"].suffix.lower()) or ("application/pdf" if kind == "pdf" else "image/jpeg")
    return found["path"].read_bytes(), media


def parse(query: str) -> dict[str, list[str]]:
    return parse_qs(query, keep_blank_values=False, max_num_fields=40)
