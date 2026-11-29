"""Does an answer look like the documents this tool was built on?

The reader, the facts and the proof table were written from the practice company's documents. A dataset whose
documents carry another label for the same thing raises no error anywhere: the fact is simply never found. This
module compares the documents of every answer on disk with a profile of the documents read so far (per kind of
document: the labels and table columns that were there) and says where they differ. It also says when a person
token does not resolve to the staff records and when no document of an answer shows the amount of the entry.

It warns; it decides nothing. Nothing in the export, the proof table or the cockpit imports it.

    uv run python -m engine.doc_check profile cache/documents/live/practice   # write config/document_profile.json
    uv run python -m engine.doc_check control cache/documents/live/practice   # leave one answer out: how noisy is it?
    uv run python -m engine.doc_check check data/final                        # the answers of a dataset on disk
    uv run python -m engine.doc_check files data/synth-1/pbc/files            # loose files, document checks only
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from decimal import Decimal
from pathlib import Path
from typing import Any, Iterable

from engine.documents import READ, Document, norm_key, read_document

REPO_ROOT = Path(__file__).resolve().parent.parent
PROFILE_FILE = REPO_ROOT / "config" / "document_profile.json"
MIN_DOCUMENTS = 3          # a kind seen less often says nothing about what is "always" there
PERSON = re.compile(r"^(?P<name>[^()]+?)\s*\((?P<token>[^()\s]+)\)$")
AMOUNT = re.compile(r"^\s*(?:[A-Za-z]{3}\s*|[$€£]\s*)?\(?-?\d[\d.,' ]*\)?-?\s*(?:[A-Za-z]{3})?\s*$")


FORMATS = {"htm": "html", "html": "html", "csv": "csv", "pdf": "pdf", "jpg": "image", "jpeg": "image", "png": "image"}


def kind_of(filename: str) -> str:
    """The kind of a stored document, from its file name: ``doc-<hash>__purchase_order-23917.html`` ->
    ``purchase_order.html``. The format belongs to the kind: the same record as a PDF is read as running text and
    carries no labelled fields, which is no drift."""
    name = Path(filename).name.split("__", 1)[-1]
    base, _, ext = name.rpartition(".") if "." in name else (name, "", "")
    return f"{base.split('-', 1)[0].strip().lower() or 'unnamed'}.{FORMATS.get(ext.lower(), ext.lower() or 'file')}"


def label(text: str) -> str:
    """A label without what changes from sheet to sheet: words that carry a digit are dropped, the rest is lower case."""
    return " ".join(w for w in norm_key(text or "").split() if not any(ch.isdigit() for ch in w))[:60]


def stem(text: str) -> str:
    """The first two words of a label with a star: 'signed for <a party's name>' -> 'signed for *'."""
    return " ".join(text.split()[:2]) + " *"


def collapse(counts: Counter) -> Counter:
    """Labels that carry a value in themselves ('Signed for <party>') differ from sheet to sheet. Where three or more
    labels of a kind share their first two words and have more words after them, they are kept once, as that stem
    with a star. So no name of a party ends up in the profile, and the next party is not reported as a new label."""
    groups: dict[str, list[str]] = {}
    for text in counts:
        if len(text.split()) > 2:
            groups.setdefault(stem(text), []).append(text)
    out = Counter(counts)
    for star, members in groups.items():
        if len(members) >= 3:
            out[star] = max(out.pop(m) for m in members)
    return out


def knows(known: dict, text: str) -> bool:
    return text in known or (len(text.split()) > 2 and stem(text) in known)


def shape(document: Document) -> dict:
    return {"title": label(document.title),
            "pairs": sorted({label(f.key) for f in document.fields if f.kind == "pair"} - {""}),
            "columns": sorted({label(f.key) for f in document.fields if f.kind == "cell"} - {""})}


def build_profile(documents: Iterable[tuple[str, Document]]) -> dict:
    """Per kind of document: how many were read, their titles, and how often each label and each column stood there."""
    kinds: dict[str, dict] = {}
    for filename, document in documents:
        if document.status != READ:
            continue
        entry = kinds.setdefault(kind_of(filename), {"documents": 0, "titles": Counter(), "pairs": Counter(), "columns": Counter()})
        seen = shape(document)
        entry["documents"] += 1
        if seen["title"]:
            entry["titles"][seen["title"]] += 1
        entry["pairs"].update(seen["pairs"])
        entry["columns"].update(seen["columns"])
    return {"kinds": {kind: {"documents": e["documents"], "titles": sorted(e["titles"]),
                             "pairs": dict(sorted(collapse(e["pairs"]).items())),
                             "columns": dict(sorted(collapse(e["columns"]).items()))}
                      for kind, e in sorted(kinds.items())}}


def _warning(code: str, text: str, **more: Any) -> dict:
    return {"code": code, "text": text, **more}


def check_document(filename: str, document: Document, profile: dict, min_documents: int = MIN_DOCUMENTS) -> list[dict]:
    """What is different about one document, set against the documents of its kind read so far."""
    kind = kind_of(filename)
    if document.status != READ:
        return [_warning("not_read", f"{filename}: {document.status}", kind=kind)]
    known = (profile.get("kinds") or {}).get(kind)
    seen = shape(document)
    if known is None:
        kinds = profile.get("kinds") or {}
        other_format = sorted(k for k in kinds if k.rsplit(".", 1)[0] == kind.rsplit(".", 1)[0])
        same_title = sorted(k for k, v in kinds.items() if seen["title"] and seen["title"] in v["titles"])
        hint = (f"; known so far only as {', '.join(other_format)}" if other_format else
                f"; the title is that of '{same_title[0]}'" if same_title else "")
        return [_warning("unknown_kind", f"{filename}: a kind of document never read before ('{kind}', title '{document.title}'){hint}",
                         kind=kind, labels=(seen["pairs"] + seen["columns"])[:40])]
    out: list[dict] = []
    if not seen["pairs"] and not seen["columns"] and (known["pairs"] or known["columns"]):
        return [_warning("no_labels", f"{filename}: read as running text only; no labelled field was found, so no fact that rests on a "
                         f"label can come from this '{kind}'", kind=kind)]
    here = {"pairs": set(seen["pairs"]) | {stem(l) for l in seen["pairs"] if len(l.split()) > 2},
            "columns": set(seen["columns"]) | {stem(l) for l in seen["columns"] if len(l.split()) > 2}}
    if known["documents"] >= min_documents:
        missing = sorted([l for l, n in known["pairs"].items() if n == known["documents"] and l not in here["pairs"]]
                         + [l for l, n in known["columns"].items() if n == known["documents"] and l not in here["columns"]])
        if missing:
            out.append(_warning("missing_label", f"{filename}: on every '{kind}' so far, absent here: " + ", ".join(f"'{l}'" for l in missing),
                                kind=kind, labels=missing))
    new = sorted([l for l in seen["pairs"] if not knows(known["pairs"], l)] + [l for l in seen["columns"] if not knows(known["columns"], l)])
    if new:
        out.append(_warning("new_label", f"{filename}: never seen on a '{kind}': " + ", ".join(f"'{l}'" for l in new[:12]), kind=kind, labels=new))
    return out


def _digits_as_hash(token: str) -> str:
    return re.sub(r"\d", "#", token)


def check_answer(transaction_id: str, documents: list[tuple[str, Document]], profile: dict, *,
                 staff_tokens: Iterable[str] = (), entry_amounts: Iterable[Decimal] = ()) -> list[dict]:
    """All warnings for one answer: per document, plus person tokens that do not resolve and the entry's amount."""
    out = [w for filename, document in documents for w in check_document(filename, document, profile)]
    staff = set(staff_tokens)
    shapes = {_digits_as_hash(t) for t in staff}
    unresolved: Counter = Counter()
    shown: set[Decimal] = set()
    for _, document in documents:
        for f in document.fields:
            found = PERSON.match(f.value or "")
            if found and staff and _digits_as_hash(found["token"]) in shapes and found["token"] not in staff:
                unresolved[found["token"]] += 1
            if AMOUNT.match(f.value or ""):
                digits = re.sub(r"[^\d.,-]", "", f.value)
                for text in {digits.replace(",", ""), digits.replace(".", "").replace(",", ".")}:
                    try:
                        shown.add(abs(Decimal(text)))
                    except Exception:
                        pass
    if unresolved:
        out.append(_warning("unresolved_person", f"{transaction_id}: tokens of the staff's shape that the staff records do not hold: "
                            + ", ".join(sorted(unresolved)[:8]), tokens=sorted(unresolved)))
    amounts = {abs(a) for a in entry_amounts if a}
    if amounts and any(d.status == READ for _, d in documents) and not (amounts & shown):
        out.append(_warning("amount_not_shown", f"{transaction_id}: no document shows an amount of the entry "
                            f"({', '.join(str(a) for a in sorted(amounts)[:3])})"))
    return out


# ---- files on disk ----------------------------------------------------------------------------------------------------

def stored_answers(cache_dir: Path) -> list[tuple[str, list[tuple[str, Document]]]]:
    """The answers of a document cache, each as (entry, [(file name, document as the tool reads it)])."""
    answers = []
    for path in sorted(Path(cache_dir).glob("*.json")):
        try:
            stored = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        documents = [(d.get("filename") or Path(d["local_path"]).name, read_document(d["local_path"], d.get("filename"), d.get("content_type") or ""))
                     for d in ((stored.get("payload") or {}).get("documents") or []) if isinstance(d, dict) and d.get("local_path")]
        answers.append((str(stored.get("transaction_id") or path.stem), documents))
    return answers


def load_profile(path: Path = PROFILE_FILE) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8")) if Path(path).is_file() else {"kinds": {}}


def staff_tokens_of(dataset_dir: Path) -> set[str]:
    inputs = Path(dataset_dir) / "export_inputs.json"
    if not inputs.is_file():
        return set()
    staff = json.loads(inputs.read_text(encoding="utf-8")).get("staff") or {}
    return {str(t) for user, row in staff.items() for t in (user, row.get("person_id"), row.get("employee_no")) if t}


def entry_amounts_of(dataset_dir: Path, entries: set[str]) -> dict[str, set[Decimal]]:
    from engine.export import cached_lookup          # reads the ledger file only; imported here, never the other way round
    out: dict[str, set[Decimal]] = {}
    for entry, found in cached_lookup(Path(dataset_dir), set(entries)).items():
        out[entry] = {Decimal(str(line[side])) for line in found.get("lines", []) for side in ("debit", "credit") if line.get(side)}
    return out


def summary(results: dict[str, list[dict]]) -> str:
    codes = Counter(w["code"] for ws in results.values() for w in ws)
    quiet = sum(1 for ws in results.values() if not ws)
    lines = [f"{len(results)} answer(s): {quiet} without a warning; " + (", ".join(f"{n} {c}" for c, n in sorted(codes.items())) or "no warnings")]
    for entry, warnings in results.items():
        for w in warnings:
            lines.append(f"  {entry}  {w['code']:17s} {w['text'][:230]}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("command", choices=("profile", "control", "check", "files"))
    parser.add_argument("target", type=Path, help="a document cache (profile, control), a dataset folder (check) or a folder of files (files)")
    parser.add_argument("--profile", type=Path, default=PROFILE_FILE)
    parser.add_argument("--cache", type=Path, help="check: the document cache (default: cache/documents/live/<dataset>)")
    args = parser.parse_args(argv)

    if args.command == "profile":
        answers = stored_answers(args.target)
        profile = build_profile(d for _, documents in answers for d in documents)
        profile["built_from"] = {"answers": len(answers), "documents": sum(k["documents"] for k in profile["kinds"].values())}
        args.profile.write_text(json.dumps(profile, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
        print(f"{len(profile['kinds'])} kinds of document from {len(answers)} answers written to {args.profile}")
        return 0
    if args.command == "control":           # each answer against a profile of all the others
        answers = stored_answers(args.target)
        results = {entry: check_answer(entry, documents, build_profile(d for e, ds in answers if e != entry for d in ds))
                   for entry, documents in answers}
        print(summary(results))
        return 0
    profile = load_profile(args.profile)
    if args.command == "files":
        results = {path.name: check_document(path.name, read_document(path), profile) for path in sorted(args.target.iterdir()) if path.is_file()}
        print(summary(results))
        return 0
    cache = args.cache or REPO_ROOT / "cache" / "documents" / "live" / args.target.name
    answers = stored_answers(cache)
    amounts = entry_amounts_of(args.target, {entry for entry, _ in answers}) if answers else {}
    staff = staff_tokens_of(args.target)
    results = {entry: check_answer(entry, documents, profile, staff_tokens=staff, entry_amounts=amounts.get(entry, ()))
               for entry, documents in answers}
    (args.target / "doc_check.json").write_text(json.dumps(results, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(summary(results))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
