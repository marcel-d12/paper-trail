"""Clues the proof table does not know yet: the rare sentences of the correspondence, and private details that recur.

Every answer carries the mails around its entry. Nine in ten are routine ("which run is it in?"). Laid side by side
with names, numbers and dates masked, the sentences that occur once or twice are the ones worth an auditor's eyes: on
the final they named who had asked for a payment to be redirected, who had asked for count totals to be raised and
who had been asked for a capital request that did not exist, before any row of the proof table could see it.

The second list is a cross-check that does not go through the reader's labels: every household member and every home
address of the personnel files on disk, searched as plain text in every other stored document (PDFs included).

Files only: nothing is requested, nothing is sent, nothing is decided. It is a reading aid for the auditor and for
whoever extends the proof table; a clue is never evidence by itself.

    uv run python -m engine.clues data/final              # rare sentences (at most 3 times) and recurring details
    uv run python -m engine.clues data/final --max 6      # be more generous with "rare"
"""

from __future__ import annotations

import argparse
import html
import io
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

from engine.documents import READ, norm_key, read_document

REPO_ROOT = Path(__file__).resolve().parent.parent
MASKS = [(re.compile(r"\b[A-Z]{1,6}-?\d[\w-]*\b"), "#"),                       # document and entry numbers
         (re.compile(r"\b\d{4}-\d{2}-\d{2}\b"), "#"),
         (re.compile(r"\b\d[\d,.]*\b"), "#"),
         (re.compile(r"\b(?:[A-Z][\w&'-]+ ){1,5}(?:Inc|Ltd|LLC|Co|Corp|GmbH|AG|SE|plc|Society|Group)\b\.?"), "<company>"),
         (re.compile(r"\b[A-Z][a-z]+ [A-Z]\. [A-Z][a-z]+\b"), "<person>")]


def template_of(text: str) -> str:
    """A sentence with what varies taken out: two mails of one template become the same string."""
    for pattern, mark in MASKS:
        text = pattern.sub(mark, text)
    return " ".join(text.split())


def stored_documents(cache_dir: Path):
    """(transaction ID, file name, path) of every document of every stored answer."""
    for answer in sorted(Path(cache_dir).glob("*.json")):
        try:
            item = json.loads(answer.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        payload = item.get("payload")
        if not isinstance(payload, dict):
            continue
        for doc in payload.get("documents") or []:
            path = doc.get("local_path") if isinstance(doc, dict) else None
            if path and Path(path).is_file():
                yield item.get("transaction_id") or answer.stem, doc.get("filename") or Path(path).name, Path(path)


def messages(cache_dir: Path) -> list[dict]:
    """Every message of every stored answer, once (the same mail is filed with several entries)."""
    seen: dict[tuple, dict] = {}
    for transaction_id, filename, path in stored_documents(cache_dir):
        document = read_document(str(path), filename, "")
        if document.status != READ:
            continue
        current: dict = {}

        def close() -> None:
            if current.get("from") and current.get("texts"):
                key = (current["from"], current.get("to"), current.get("sent"), " ".join(current["texts"]))
                seen.setdefault(key, {"from": current["from"], "to": current.get("to", ""), "sent": current.get("sent", ""),
                                      "subject": current.get("subject", ""), "text": " ".join(current["texts"]),
                                      "transaction_id": transaction_id, "filename": filename})
            current.clear()

        for f in document.fields:
            key = norm_key(f.key)
            if f.kind == "pair" and key == "from":
                close()
                current["from"] = f.value
            elif f.kind == "pair" and key in ("to", "sent", "subject") and current:
                current[key] = f.value
            elif f.kind == "text" and current:
                current.setdefault("texts", []).append(f.value)
        close()
    return list(seen.values())


def rare_sentences(found: list[dict], at_most: int = 3) -> tuple[list[dict], list[tuple[str, int]]]:
    """(the messages whose template occurs at most ``at_most`` times, the frequent templates with their counts)."""
    groups: dict[str, list[dict]] = defaultdict(list)
    for message in found:
        groups[template_of(message["text"])].append(message)
    rare = [{**rows[0], "times": len(rows), "template": template} for template, rows in groups.items() if len(rows) <= at_most]
    rare.sort(key=lambda m: (m["times"], m["sent"]))
    frequent = sorted(((template, len(rows)) for template, rows in groups.items() if len(rows) > at_most), key=lambda kv: -kv[1])
    return rare, frequent


def _plain(path: Path) -> str:
    name = path.name.lower()
    raw = path.read_bytes()
    if name.endswith(".pdf"):
        try:
            from pypdf import PdfReader
            return "\n".join((page.extract_text() or "") for page in PdfReader(io.BytesIO(raw)).pages)
        except Exception:
            return ""
    if name.endswith((".jpg", ".jpeg", ".png", ".gif", ".tif", ".tiff", ".webp", ".bmp")):
        return ""
    text = raw.decode("utf-8", errors="replace")
    if name.endswith((".html", ".htm")):
        text = html.unescape(re.sub(r"<[^>]+>", " ", re.sub(r"<style.*?</style>|<svg.*?</svg>", " ", text, flags=re.S)))
    return text


def recurring_details(cache_dir: Path) -> list[dict]:
    """Household members and home addresses of the personnel files on disk that stand in another stored document."""
    flat = lambda text: " ".join(re.sub(r"[;,]", " ", text or "").lower().split())
    files = {path: (transaction_id, filename) for transaction_id, filename, path in stored_documents(cache_dir)}
    texts = {path: flat(_plain(path)) for path in files}
    out: list[dict] = []
    for path, (_, filename) in files.items():
        if "personnel" not in filename.lower():
            continue
        document = read_document(str(path), filename, "")
        pairs = {norm_key(f.key): f.value for f in document.fields if f.kind == "pair"}
        person, token = pairs.get("employee") or filename, pairs.get("person id") or ""
        own_accounts = {v for k, v in pairs.items() if "account" in k and v.upper().startswith("ACCT")}
        rows: dict[tuple, dict] = defaultdict(dict)
        for f in document.fields:
            if f.kind == "cell" and "household" in (f.section or "").lower():
                rows[(f.table, f.row)][norm_key(f.key)] = f.value
        details = [("home address", pairs.get("home address"))]
        for row in rows.values():
            details.append((f"household member ({row.get('relationship', 'household')})", row.get("contact")))
            if row.get("address") and flat(row["address"]) != flat(pairs.get("home address") or ""):
                details.append(("household address", row.get("address")))
        for what, value in details:
            needle = flat(value or "")
            if not needle or needle == "none recorded":
                continue
            hits = sorted({name for other, (_, name) in files.items() if other != path and needle in texts[other]
                           and not (token and f"-{token}." in name) and not any(a in name for a in own_accounts)})
            if hits:
                out.append({"person": person, "detail": what, "value": value, "found_in": hits})
    seen, unique = set(), []
    for row in out:                                   # a personnel file is filed with several entries: say each match once
        key = (row["person"], row["detail"], row["value"])
        if key not in seen:
            seen.add(key)
            unique.append(row)
    return unique


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Rare sentences of the correspondence and recurring private details (files only).")
    parser.add_argument("dataset_dir")
    parser.add_argument("--cache", help="folder of the stored answers (default: cache/documents/live/<dataset>)")
    parser.add_argument("--max", type=int, default=3, help="a template is rare if it occurs at most this often")
    args = parser.parse_args(argv)
    cache = Path(args.cache) if args.cache else REPO_ROOT / "cache" / "documents" / "live" / Path(args.dataset_dir).name
    if not cache.is_dir():
        print(f"No stored answers in {cache}")
        return 2
    found = messages(cache)
    rare, frequent = rare_sentences(found, args.max)
    print(f"{len(found)} message(s) in the stored answers, {len(rare)} with a template that occurs at most {args.max} time(s):\n")
    for m in rare:
        print(f"[{m['times']}x] {m['sent']}  {m['from']} -> {m['to']}  ({m['filename']}, {m['transaction_id']})\n      {m['text']}\n")
    print("Routine templates:")
    for template, times in frequent:
        print(f"  {times:4d}x  {template[:150]}")
    recurring = recurring_details(cache)
    print(f"\nPrivate details of the personnel files on disk that stand in another stored document: {len(recurring)}")
    for row in recurring:
        print(f"  {row['person']}: {row['detail']} '{row['value']}' in {', '.join(row['found_in'][:6])}"
              + (f" and {len(row['found_in']) - 6} more" if len(row["found_in"]) > 6 else ""))
    print("\nA clue is where to read, never evidence by itself. Nothing was requested and nothing was sent.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
