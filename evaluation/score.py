"""Score a run of the pipeline against the hidden truth of one or more synthetic companies.

    python evaluation/score.py data/synth-1=run1.json data/synth-2=run2.json
    python evaluation/score.py --request-ledger ledger/requests-mock.jsonl data/synth-1 data/synth-2

A submission is a JSON file in the API's own field names:

    {"requests": ["GJ-2025-0000123", ...],            every transaction ID sent, in order, repeats included
     "accusations": [{"name": "...", "employee_id": "...", "transaction_ids": [...], "document_ids": [...],
                      "reasoning": "..."}]}

With ``--request-ledger`` the requests and accusations are read from the sample client's ledger
(``sent``, ``voided`` and ``accusation_sent`` lines); the case name must be the dataset folder name, or
is given as ``data/synth-1=case-name``.

Rules, following the organisers:

* An accusation is **right** when the person is responsible and at least one cited entry is part of what
  they did. Everything else is a false accusation, whether the person is innocent or only the entries are off.
* An accusation is **rejected** (not counted, as with the API's 422) when it cites a document that no
  requested entry returned, an entry that is not in the ledger, or breaks the field limits.
* An accusation is **unsupported** when none of the cited documents names the accused person. This is
  flagged on right and wrong accusations alike.
* A request is **metered** when the entry has paperwork; asking twice is charged twice; an entry without
  paperwork costs nothing.
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import sys
from pathlib import Path
from typing import Any

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from evaluation.pbc import ledger_entry_numbers, load_index  # noqa: E402


def read_staff(dataset_dir: Path) -> list[dict[str, str]]:
    text = (dataset_dir / "records" / "company" / "staff-directory.csv").read_text(encoding="utf-8-sig")
    rows = list(csv.reader(io.StringIO(text, newline="")))
    start = next(i for i, row in enumerate(rows) if row and row[0] == "Person ID")
    return [dict(zip(rows[start], row)) for row in rows[start + 1:] if row]


class Company:
    """Everything needed to judge accusations for one dataset."""

    def __init__(self, dataset_dir: str | Path) -> None:
        self.dir = Path(dataset_dir)
        self.truth = json.loads((self.dir / "truth.json").read_text(encoding="utf-8"))
        self.name = self.truth["dataset"]
        index = load_index(self.dir)
        self.entry_docs = {number: [d["document_id"] for d in ready["documents"]] for number, ready in index["entries"].items()}
        self.ledger = set(ledger_entry_numbers(self.dir))
        self.people: dict[str, str] = {}  # employee number, person ID and name -> person ID
        self.names: dict[str, str] = {}
        for row in read_staff(self.dir):
            self.people[row["Employee no"]] = row["Person ID"]
            self.people[row["Person ID"]] = row["Person ID"]
            self.names[row["Name"]] = row["Person ID"]
        for record in self._all_people():
            self.people[record["employee_no"]] = record["person_id"]
            self.people[record["person_id"]] = record["person_id"]
            self.names[record["name"]] = record["person_id"]
        self.guilty = {g["person_id"]: g for g in self.truth["guilty"]}
        self.proof_sets: dict[str, list[set[str]]] = {}
        for scheme in self.truth["schemes"]:
            for part in scheme["guilty"]:
                self.proof_sets.setdefault(part["person"]["person_id"], []).extend(set(s) for s in part["proof_sets"])
        self.roles: dict[str, str] = {}  # what an innocent person is in the story, for the explanation
        for kind, label in (("traps", "trap: named on the postings because it is the job"),
                            ("lookalikes", "innocent look-alike"), ("honest_mistakes", "honest mistake")):
            for item in self.truth[kind]:
                people = [item["person"]] if "person" in item else item.get("persons", [])
                for person in people:
                    self.roles.setdefault(person["person_id"], label)

    def _all_people(self) -> list[dict[str, str]]:
        found = []

        def walk(value: Any) -> None:
            if isinstance(value, dict):
                if {"person_id", "employee_no", "name"} <= set(value):
                    found.append(value)
                for item in value.values():
                    walk(item)
            elif isinstance(value, list):
                for item in value:
                    walk(item)

        walk({k: self.truth[k] for k in ("guilty", "schemes", "lookalikes", "traps", "honest_mistakes")})
        return found

    def who(self, accusation: dict[str, Any]) -> str | None:
        """Resolve the accused: the employee number or person ID first, the full name otherwise."""
        by_id = self.people.get(str(accusation.get("employee_id") or "").strip())
        return by_id or self.names.get(str(accusation.get("name") or "").strip())


def judge(company: Company, requests: list[str], accusations: list[dict[str, Any]]) -> dict[str, Any]:
    metered = [r for r in requests if company.entry_docs.get(r)]
    free = [r for r in requests if r in company.ledger and not company.entry_docs.get(r)]
    unknown = [r for r in requests if r not in company.ledger]
    received = {doc for r in metered for doc in company.entry_docs[r]}
    names = company.truth["document_names"]
    seen: set[str] = set()
    judged, found = [], set()
    for accusation in accusations:
        entries = [str(e) for e in accusation.get("transaction_ids") or []]
        documents = [str(d) for d in accusation.get("document_ids") or []]
        reasoning = str(accusation.get("reasoning") or "")
        person = company.who(accusation)
        key = json.dumps([person or accusation.get("name"), sorted(entries), sorted(documents)])
        if key in seen:  # sending the same accusation again changes nothing
            continue
        seen.add(key)
        result: dict[str, Any] = {"name": accusation.get("name"), "employee_id": accusation.get("employee_id"),
                                  "person_id": person, "entries_cited": len(entries), "documents_cited": len(documents)}
        problems = []
        if not 1 <= len(entries) <= 100 or not 1 <= len(documents) <= 20:
            problems.append("needs 1 to 100 entries and 1 to 20 documents")
        if not 50 <= len(reasoning) <= 4000:
            problems.append("reasoning must have 50 to 4000 characters")
        if not str(accusation.get("name") or "").strip():
            problems.append("name missing")
        if [e for e in entries if e not in company.ledger]:
            problems.append("cites an entry that is not in the ledger")
        if [d for d in documents if d not in received]:
            problems.append("cites a document that no requested entry returned")
        if problems:
            result.update(verdict="rejected", problems=problems)
            judged.append(result)
            continue
        record = company.guilty.get(person or "")
        matched = [e for e in entries if record and e in record["entries"]]
        result["unsupported"] = not any(person in names.get(d, []) for d in documents) if person else True
        result["entries_matched"] = len(matched)
        if record and matched:
            result["verdict"] = "right"
            result["proof_complete"] = any(s <= set(documents) for s in company.proof_sets.get(person, []))
            found.add(person)
        else:
            result["verdict"] = "wrong"
            result["why"] = ("person not in the staff records" if person is None
                             else "responsible, but none of the cited entries is part of what they did" if record
                             else company.roles.get(person, "not involved"))
        judged.append(result)
    right = [j for j in judged if j["verdict"] == "right"]
    wrong = [j for j in judged if j["verdict"] == "wrong"]
    counted = right + wrong
    return {
        "dataset": company.name,
        "guilty": len(company.guilty), "found": len(found), "missed": len(company.guilty) - len(found),
        "accusations": len(counted), "right": len(right), "false_accusations": len(wrong),
        "false_innocent_person": sum(1 for j in wrong if j["person_id"] not in company.guilty),
        "false_wrong_entries": sum(1 for j in wrong if j["person_id"] in company.guilty),
        "unsupported": sum(1 for j in counted if j["unsupported"]),
        "proof_complete": sum(1 for j in right if j.get("proof_complete")),
        "rejected": sum(1 for j in judged if j["verdict"] == "rejected"),
        "requests_sent": len(requests), "requests_metered": len(metered), "requests_free": len(free),
        "requests_unknown": len(unknown), "requests_repeated": len(metered) - len(set(metered)),
        "requests_per_person_found": round(len(metered) / len(found), 2) if found else None,
        "details": judged,
    }


def total(results: list[dict[str, Any]]) -> dict[str, Any]:
    keys = ["guilty", "found", "missed", "accusations", "right", "false_accusations", "false_innocent_person",
            "false_wrong_entries", "unsupported", "proof_complete", "rejected", "requests_sent", "requests_metered",
            "requests_free", "requests_unknown", "requests_repeated"]
    out: dict[str, Any] = {"dataset": "overall", **{k: sum(r[k] for r in results) for k in keys}}
    out["requests_per_person_found"] = round(out["requests_metered"] / out["found"], 2) if out["found"] else None
    out["recall"] = round(out["found"] / out["guilty"], 3) if out["guilty"] else None
    out["precision"] = round(out["right"] / out["accusations"], 3) if out["accusations"] else None
    return out


def from_request_ledger(path: Path, case: str) -> tuple[list[str], list[dict[str, Any]]]:
    """Requests and accusations of one case from the sample client's append-only ledger."""
    requests: list[str] = []
    accusations: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        event = json.loads(line)
        if event.get("case") != case:
            continue
        if event["event"] == "sent":
            requests.append(event["transaction_id"])
        elif event["event"] == "voided" and event["transaction_id"] in requests:
            requests.remove(event["transaction_id"])
        elif event["event"] == "accusation_sent":
            accusations.append({k: event.get(k) for k in ("name", "employee_id", "transaction_ids", "document_ids",
                                                           "reasoning")})
    return requests, accusations


def score(pairs: list[tuple[Path, list[str], list[dict[str, Any]]]]) -> dict[str, Any]:
    results = [judge(Company(dataset), requests, accusations) for dataset, requests, accusations in pairs]
    return {"companies": results, "overall": total(results)}


def table(report: dict[str, Any]) -> str:
    columns = [("dataset", "dataset"), ("guilty", "guilty"), ("found", "found"), ("false_accusations", "false"),
               ("unsupported", "unsupported"), ("rejected", "rejected"), ("requests_metered", "requests"),
               ("requests_per_person_found", "req/found")]
    rows = [[str(r[key] if r[key] is not None else "-") for key, _ in columns] for r in report["companies"] + [report["overall"]]]
    widths = [max(len(title), *(len(row[i]) for row in rows)) for i, (_, title) in enumerate(columns)]
    lines = ["  ".join(title.ljust(widths[i]) for i, (_, title) in enumerate(columns))]
    lines += ["  ".join(cell.ljust(widths[i]) for i, cell in enumerate(row)) for row in rows]
    overall = report["overall"]
    lines.append(f"recall {overall['recall']}, precision {overall['precision']}, "
                 f"proof complete on {overall['proof_complete']} of {overall['right']} right accusations")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Score accusations and requests against the hidden truth.")
    parser.add_argument("datasets", nargs="+", help="DATASET_DIR=SUBMISSION.json, or with --request-ledger: DATASET_DIR[=case]")
    parser.add_argument("--request-ledger", type=Path, help="the sample client's ledger (JSON lines)")
    parser.add_argument("--json", type=Path, help="write the full report here")
    parser.add_argument("--explain", action="store_true", help="print every accusation with its verdict")
    args = parser.parse_args(argv)
    pairs = []
    for item in args.datasets:
        dataset, _, extra = item.partition("=")
        if args.request_ledger:
            requests, accusations = from_request_ledger(args.request_ledger, extra or Path(dataset).resolve().name)
        elif extra:
            submission = json.loads(Path(extra).read_text(encoding="utf-8"))
            requests, accusations = submission.get("requests", []), submission.get("accusations", [])
        else:
            parser.error(f"{item}: give DATASET_DIR=SUBMISSION.json or use --request-ledger")
        pairs.append((Path(dataset), requests, accusations))
    report = score(pairs)
    print(table(report))
    if args.explain:
        for company in report["companies"]:
            for detail in company["details"]:
                extra = detail.get("why") or "; ".join(detail.get("problems", [])) or \
                    f"{detail['entries_matched']} of {detail['entries_cited']} entries on target"
                flag = " [unsupported]" if detail.get("unsupported") else ""
                print(f"{company['dataset']}: {detail['verdict']:<8} {detail['name']} ({detail['employee_id']}): {extra}{flag}")
    if args.json:
        args.json.write_text(json.dumps(report, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
