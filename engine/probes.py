"""Calibration questions for the practice API: one person, one hypothesis, the ledger entries behind it.

The practice API answers an accusation at once: right or wrong, and for a right one how many of the cited
entries are part of what the person did (``entries_matched`` of ``entries_cited``). That is the only labelled
data of this generator: it tells which kinds of evidence mean guilt before the final, where nothing is answered.

A question is NOT a proven accusation and says so in its first sentence. Questions exist for the practice case
only (``engine.accuse`` refuses to send one anywhere else), and nothing in this module sends anything.

Each question is one (person, hypothesis) pair, so that the answer is about one thing:

* the entries are selected by code: the signals of named rules for a subject or a user, the ledger entries of a
  named party, or entries listed in the spec;
* the documents are documents we received in which a field copied by the reader holds the person's name or
  person ID; a person whom no received document names gets no question;
* the reasoning is assembled here from the spec's hypothesis and those quotes.

    uv run python -m engine.probes data/practice evaluation/practice_probes.json
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Callable, Iterable

REPO_ROOT = Path(__file__).resolve().parent.parent
INPUTS_FILE = "export_inputs.json"     # written by the exporter; holds the staff list with file and line
OUTPUT = "calibration_probes.json"
VERDICTS = "calibration_verdicts.json"
MAX_ENTRIES, MAX_DOCUMENTS, MAX_REASONING, MAX_QUOTE = 100, 20, 4000, 140
OPENING = "Calibration probe on the practice case, not a proven accusation. "

EntriesOfParty = Callable[[str, list[str]], list[dict]]


class SpecError(ValueError):
    """The spec asks for something that cannot be built; the message says which question and why."""


# ---- entries ---------------------------------------------------------------------------------------------------------

def _rule_matches(rule: str, wanted: Iterable[str]) -> bool:
    bare = rule.split("_", 1)[1] if rule[:2].isdigit() and "_" in rule else rule
    return any(w in (rule, bare) for w in wanted)


def select_signals(signals: list[dict], clause: dict) -> list[dict]:
    """The signals one clause selects, largest amount first. Every key of the clause narrows the selection."""
    rows = []
    for s in signals:
        if clause.get("rules") and not _rule_matches(str(s.get("rule", "")), clause["rules"]):
            continue
        if clause.get("subject") and s.get("subject") != clause["subject"]:
            continue
        if clause.get("subjects") and s.get("subject") not in clause["subjects"]:
            continue
        if clause.get("user_id") and s.get("user_id") != clause["user_id"]:
            continue
        if clause.get("open_only") and s.get("exonerated"):
            continue
        rows.append(s)
    rows.sort(key=lambda s: (-abs(float(s.get("amount") or 0)), str(s.get("entry_number"))))
    per_subject = clause.get("top_per_subject")
    if per_subject:
        taken: dict[str, int] = {}
        kept = []
        for s in rows:
            subject = str(s.get("subject"))
            if taken.get(subject, 0) < int(per_subject):
                taken[subject] = taken.get(subject, 0) + 1
                kept.append(s)
        rows = kept
    return rows


def describe_clause(clause: dict) -> str:
    parts = []
    if clause.get("party"):
        roles = clause.get("roles") or []
        parts.append(f"the ledger entries of the party '{clause['party']}'" + (f" in the roles {', '.join(roles)}" if roles else ""))
    else:
        parts.append("the signals" + (f" of the rule(s) {', '.join(clause['rules'])}" if clause.get("rules") else ""))
        if clause.get("subject"):
            parts.append(f"for the subject '{clause['subject']}'")
        if clause.get("subjects"):
            parts.append("for the subjects " + ", ".join(f"'{s}'" for s in clause["subjects"]))
        if clause.get("user_id"):
            parts.append(f"on entries of user {clause['user_id']}")
        if clause.get("open_only"):
            parts.append("not exonerated from the free data")
        if clause.get("top_per_subject"):
            parts.append(f"the {clause['top_per_subject']} largest per subject")
    return " ".join(parts)


def select_entries(signals: list[dict], probe: dict, entries_of_party: EntriesOfParty | None = None) -> tuple[list[str], int]:
    """Entry numbers for one question, at most ``MAX_ENTRIES``, and how many the selection held before the cut.

    Entries listed in the spec come first, then the clauses in their order, each largest amount first.
    """
    chosen: dict[str, None] = {}
    for entry in probe.get("entries") or []:
        chosen.setdefault(str(entry))
    for clause in probe.get("select") or []:
        if clause.get("party"):
            if entries_of_party is None:
                raise SpecError(f"{probe.get('id')}: a 'party' clause needs the ledger (no lookup was given)")
            rows = entries_of_party(clause["party"], list(clause.get("roles") or []))
            rows = sorted(rows, key=lambda r: (-abs(float(r.get("amount") or 0)), str(r.get("entry_number"))))
        else:
            rows = select_signals(signals, clause)
        for row in rows:
            chosen.setdefault(str(row["entry_number"]))
    entries = list(chosen)
    return entries[:MAX_ENTRIES], len(entries)


def ledger_entries_of_party(dataset: str) -> EntriesOfParty:
    """Look a party's entries up in ClickHouse (the ``entries`` table the rules run on)."""
    from engine.db import database_name, query

    database = database_name(dataset)

    def lookup(party: str, roles: list[str]) -> list[dict]:
        where = "party = {party:String}" + (" AND role IN {roles:Array(String)}" if roles else "")
        return query(f"SELECT entry_number, toFloat64(amt) AS amount FROM {database}.entries WHERE {where}",
                     {"party": party, "roles": roles})

    return lookup


# ---- documents -------------------------------------------------------------------------------------------------------

def received_answers(cache_dir: Path) -> list[dict]:
    """Every stored answer of the case: the requested entry and its documents (ID, file name, local path)."""
    answers = []
    for path in sorted(Path(cache_dir).glob("*.json")):
        stored = json.loads(path.read_text(encoding="utf-8"))
        payload = stored.get("payload")
        if not isinstance(payload, dict):
            continue
        documents = [d for d in payload.get("documents") or [] if isinstance(d, dict) and d.get("document_id")]
        answers.append({"transaction_id": stored.get("transaction_id") or path.stem, "documents": documents})
    return answers


def naming_fields(document: Any, name: str, person_id: str) -> list[Any]:
    """Fields of a read document whose copied value holds the person's full name or person ID."""
    return [f for f in document.trusted().fields if name in f.value or (person_id and person_id in f.value)]


def documents_naming(person: dict, answers: list[dict], reader: Callable[..., Any] | None = None) -> list[dict]:
    """Received documents that name the person, each with the field that does (label, line, verbatim text)."""
    if reader is None:
        from engine.documents import read_document

        def reader(path, filename, content_type):   # code only: a name must stand in text the reader copied
            return read_document(path, filename, content_type, vision=None)

    found = []
    for answer in answers:
        for doc in answer["documents"]:
            document = reader(doc.get("local_path"), doc.get("filename"), doc.get("content_type") or "")
            fields = naming_fields(document, person["name"], person.get("person_id", ""))
            if not fields:
                continue
            first = next((f for f in fields if person["name"] in f.value), fields[0])   # the full name before the bare ID
            quote = (first.quote or first.value).strip()
            found.append({"document_id": doc["document_id"], "transaction_id": answer["transaction_id"],
                          "title": document.title or doc.get("filename") or "", "label": first.key,
                          "unit": first.unit, "line": first.locator or first.line,
                          "quote": quote if len(quote) <= MAX_QUOTE else quote[:MAX_QUOTE - 3] + "..."})
    return found


def choose_documents(naming: list[dict], entries: list[str]) -> list[dict]:
    """At most ``MAX_DOCUMENTS``: first the documents behind the cited entries, then other documents naming the person."""
    cited = set(entries)
    ordered = [d for d in naming if d["transaction_id"] in cited] + [d for d in naming if d["transaction_id"] not in cited]
    once: dict[str, dict] = {}
    for d in ordered:                      # the same document can come with several answers: cite it once
        once.setdefault(d["document_id"], d)
    return list(once.values())[:MAX_DOCUMENTS]


# ---- questions -------------------------------------------------------------------------------------------------------

def find_person(staff: dict[str, dict], probe: dict) -> dict:
    person = staff.get(str(probe.get("person_id")))
    if not person:
        raise SpecError(f"{probe.get('id')}: person {probe.get('person_id')!r} is not in the staff records")
    return person


def reasoning_text(person: dict, probe: dict, entries: list[str], selected: int, documents: list[dict]) -> str:
    selection = "; ".join(filter(None, [
        f"{len(probe.get('entries') or [])} listed in the question" if probe.get("entries") else "",
        *[describe_clause(c) for c in probe.get("select") or []]]))
    cut = f" (the {len(entries)} first of {selected})" if selected > len(entries) else ""
    head = (f"{OPENING}Question: is {person['name']} (employee number {person['employee_no']}, {person['person_id']}) "
            f"responsible for this? {probe['hypothesis'].rstrip('.')}. "
            f"Cited: {len(entries)} ledger entries selected by code{cut}: {selection}. "
            f"The staff record is {person.get('file', 'the staff directory')} line {person.get('line', '?')}. "
            f"Received documents that name this person: ")
    tail = (f" If the practice API answers 'correct': {probe['if_correct'].rstrip('.')}. "
            f"If 'wrong': {probe['if_wrong'].rstrip('.')}.")
    cites = []
    for d in documents:
        cite = f"{d['title']}, '{d['label']}' [{d['document_id']}, {d['unit']} {d['line']}: \"{d['quote']}\"]"
        if len(head) + len("; ".join(cites + [cite])) + len(tail) + 40 > MAX_REASONING:
            cites.append(f"and {len(documents) - len(cites)} more of the cited documents")
            break
        cites.append(cite)
    return head + "; ".join(cites) + "." + tail


def build_probe(probe: dict, *, staff: dict[str, dict], signals: list[dict], answers: list[dict],
                entries_of_party: EntriesOfParty | None = None, reader: Callable[..., Any] | None = None) -> dict:
    for key in ("id", "person_id", "hypothesis", "if_correct", "if_wrong"):
        if not probe.get(key):
            raise SpecError(f"{probe.get('id', '?')}: the spec lacks '{key}'")
    person = find_person(staff, probe)
    entries, selected = select_entries(signals, probe, entries_of_party)
    if not entries:
        raise SpecError(f"{probe['id']}: the selection holds no ledger entry")
    documents = choose_documents(documents_naming(person, answers, reader), entries)
    if not documents:
        raise SpecError(f"{probe['id']}: no received document names {person['name']}; a question needs one")
    return {
        "calibration_id": probe["id"], "case_id": f"calibration:{probe['id']}", "probe": True,
        "person_id": person["person_id"], "name": person["name"], "employee_id": str(person["employee_no"]),
        "transaction_ids": entries, "entries_selected": selected,
        "document_ids": [d["document_id"] for d in documents],
        "reasoning": reasoning_text(person, probe, entries, selected, documents),
        "kind_of_case": probe.get("kind", "calibration question"), "situation": probe["hypothesis"],
        "proven": [f"{d['title']} names the person under '{d['label']}'" for d in documents[:4]],
        "not_proven": probe.get("not_proven", "whether this person is responsible: that is the question"),
        "teaches": {"if_correct": probe["if_correct"], "if_wrong": probe["if_wrong"]},
        "control": bool(probe.get("control")),
    }


def build(dataset_dir: Path, spec_path: Path, *, cache_dir: Path | None = None,
          entries_of_party: EntriesOfParty | None = None, reader: Callable[..., Any] | None = None) -> dict:
    """Build every question of the spec. A question that cannot be built is listed with the reason, not dropped silently."""
    dataset_dir = Path(dataset_dir)
    spec = json.loads(Path(spec_path).read_text(encoding="utf-8"))
    if spec.get("dataset") != dataset_dir.name:
        raise SpecError(f"The spec is for the dataset {spec.get('dataset')!r}, not for {dataset_dir.name!r}.")
    staff = json.loads((dataset_dir / INPUTS_FILE).read_text(encoding="utf-8"))["staff"]
    signals = json.loads((dataset_dir / "signals.json").read_text(encoding="utf-8"))["signals"]
    answers = received_answers(cache_dir or REPO_ROOT / "cache" / "documents" / "live" / dataset_dir.name)
    needs_ledger = any(c.get("party") for p in spec["probes"] for c in p.get("select") or [])
    if needs_ledger and entries_of_party is None:
        entries_of_party = ledger_entries_of_party(dataset_dir.name)
    drafts, not_built = [], []
    for probe in spec["probes"]:
        try:
            drafts.append(build_probe(probe, staff=staff, signals=signals, answers=answers,
                                      entries_of_party=entries_of_party, reader=reader))
        except SpecError as error:
            not_built.append({"id": probe.get("id"), "reason": str(error)})
    ids = [d["calibration_id"] for d in drafts]
    if len(ids) != len(set(ids)):
        raise SpecError("Two questions share one id.")
    result = {"dataset": dataset_dir.name, "spec": str(spec_path),
              "note": "Calibration questions for the practice API: NOT proven accusations. Only Marcel sends them "
                      "(engine.accuse --calibration); they are refused on every other dataset.",
              "drafts": drafts, "not_built": not_built}
    temporary = dataset_dir / (OUTPUT + ".tmp")      # written whole, then moved: a watcher never reads half a file
    temporary.write_text(json.dumps(result, indent=1, ensure_ascii=False), encoding="utf-8")
    temporary.replace(dataset_dir / OUTPUT)
    return result


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("dataset_dir", type=Path)
    parser.add_argument("spec", type=Path)
    args = parser.parse_args(argv)
    try:
        result = build(args.dataset_dir, args.spec)
    except SpecError as error:
        print(f"Refused: {error}", file=sys.stderr)
        return 2
    for draft in result["drafts"]:
        print(f"{draft['calibration_id']:28} {draft['name']:22} {len(draft['transaction_ids']):3} entries"
              f"{' of ' + str(draft['entries_selected']) if draft['entries_selected'] > len(draft['transaction_ids']) else '':8} "
              f"{len(draft['document_ids']):2} documents  {len(draft['reasoning']):4} characters")
    for item in result["not_built"]:
        print(f"NOT BUILT  {item['id']}: {item['reason']}")
    print(f"\n{len(result['drafts'])} question(s) written to {args.dataset_dir / OUTPUT}. Nothing was sent.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
