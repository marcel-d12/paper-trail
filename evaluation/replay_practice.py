"""Replay the practice case from an empty request ledger over the answers already on disk. Nothing is sent.

What it measures: the engine starts with the free data only, picks every request itself, reads the answer, re-ranks
and repeats until its own stop line. The answers come from the documents we received on Saturday
(``cache/documents/live/practice``), through a mock transport. The result is how many requests the engine's own
choices would have needed to draft each person the organisers' practice API confirmed, and whether it drafts
anybody else.

Two things make this an approximation, and both are counted and printed:

* The engine names one entry of a case. If we hold that entry, its documents are used. If we hold ANOTHER entry of
  the same case (we asked a different invoice of the same supplier, a different pay run of the same employee), that
  held entry is requested in its place and counts as one request ("entry of the same case").
* If we hold nothing for the case, the request is counted as spent and teaches the engine nothing ("nothing on
  disk"). In reality it would have returned documents, so what the replay finds is a lower bound and the count of
  requests after the last finding is an upper bound of what the stop line costs.

The people the practice API confirmed are read from the request ledger (answers with ``correct: true``), not typed
here.

    PYTHONPATH=. uv run python evaluation/replay_practice.py [work folder]
"""

from __future__ import annotations

import json
import re
import sys
import tempfile
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from engine import simulate  # noqa: E402

DATASET = "practice"
CASE_AT_START = re.compile(r"(C-\d+)")


def confirmed_people(ledger_path: Path) -> dict[str, str]:
    """Employee number -> name of everybody an answered accusation confirmed."""
    names: dict[str, str] = {}
    found: dict[str, str] = {}
    for line in ledger_path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        if row.get("event") == "accusation_sent":
            names[str(row.get("employee_id"))] = row.get("name", "")
        elif row.get("event") == "accusation_answer" and (row.get("answer") or {}).get("correct") is True:
            employee = str(row.get("employee_id"))
            found[employee] = names.get(employee, employee)
    return found


def personnel_files(payload: dict) -> set[str]:
    """Person IDs whose personnel file is among the documents of one answer."""
    out = set()
    for document in payload.get("documents", []):
        name = document.get("filename", "")
        match = re.search(r"p-\d{5}", name)
        if match and "personnel_file" in name:
            out.add(match.group(0))
    return out


def main(argv: list[str]) -> int:
    work = Path(argv[0]) if argv else Path(tempfile.mkdtemp(prefix="replay-practice-"))
    cache = REPO_ROOT / "cache" / "documents" / "live" / DATASET
    documents = {p.stem: json.loads(p.read_text(encoding="utf-8"))["payload"] for p in sorted(cache.glob("*.json"))}
    if not documents:
        print(f"No answers on disk under {cache}: nothing to replay.")
        return 1
    truth = confirmed_people(REPO_ROOT / "ledger" / "requests-live.jsonl")
    file_entries: dict[str, list[str]] = {}
    for entry, payload in documents.items():
        for person in personnel_files(payload):
            file_entries.setdefault(person, []).append(entry)
    log: list[tuple[str, str, str, str]] = []      # (entry the engine chose, entry requested, how, family)
    replaced: set[str] = set()

    def chooser(state: dict, client) -> dict | None:
        counted = set(client.counted_ids())
        run = state["run"]
        entries_of_case: dict[str, list[str]] = {}
        for signal in run["signals"]:
            for source in signal.get("sources", []):
                if source.get("transaction_id"):
                    entries_of_case.setdefault(signal["case_id"], []).append(source["transaction_id"])
        for item in run["next_requests"]:
            entry = item["transaction_id"]
            if entry in counted or entry in replaced:
                continue
            if item.get("below_stop_line"):
                return {"stop": "stop line reached"}
            family = str(item.get("family"))
            if entry in documents:
                log.append((entry, entry, "held", family))
                return item
            case = CASE_AT_START.match(item.get("reason", ""))
            held = [e for e in entries_of_case.get(case.group(1), []) if e in documents and e not in counted] if case else []
            if not held and item.get("follow_up"):     # the personnel file of a person: any answer that carries it
                held = [e for person in item.get("moves_person_ids", []) for e in file_entries.get(person, []) if e not in counted]
            if held:
                replaced.add(entry)
                log.append((entry, held[0], "entry of the same case", family))
                return {**item, "transaction_id": held[0]}
            log.append((entry, entry, "nothing on disk", family))
            return item
        return None

    started = time.time()
    result = simulate.run(REPO_ROOT / "data" / DATASET, documents, label="replay", chooser=chooser, work_dir=work)
    how = [kind for _, _, kind, _ in log]
    print(f"Replay of the practice case from an empty ledger ({len(documents)} answers on disk, {round(time.time() - started)} s).")
    print(f"Stopped because: {result['stopped_because']}. Requests: {len(result['steps'])} "
          f"(held as chosen {how.count('held')}, entry of the same case {how.count('entry of the same case')}, "
          f"nothing on disk {how.count('nothing on disk')}).")
    drafted_at: dict[str, int] = {}
    for accusation in result["accusations"]:
        request_no = next((i for i, step in enumerate(result["steps"], start=1)
                           if step["metered_so_far"] >= accusation["after_requests"]), len(result["steps"]))
        employee = accusation["employee_id"]
        if employee in drafted_at:
            continue
        drafted_at[employee] = request_no
        verdict = "confirmed by the practice API" if employee in truth else "NOT confirmed by the practice API"
        print(f"  request {request_no:3d}: draft for {accusation['name']} ({employee}), {verdict}; "
              f"{len(accusation['transaction_ids'])} entries, {len(accusation['document_ids'])} documents")
    right = [e for e in drafted_at if e in truth]
    wrong = [e for e in drafted_at if e not in truth]
    last = max((drafted_at[e] for e in right), default=0)
    print(f"Confirmed people drafted: {len(right)} of {len(truth)} (the last one at request {last}); "
          f"people drafted without confirmation: {len(wrong)}; requests after the last finding: {len(result['steps']) - last}.")
    missed = sorted(name for employee, name in truth.items() if employee not in drafted_at)
    if missed:
        print("Not drafted: " + ", ".join(missed))
    for number, (chosen, requested, kind, family) in enumerate(log, start=1):
        note = "" if chosen == requested else f"  (the engine chose {chosen})"
        print(f"  {number:3d}  {requested}  {kind:22s}  {family[:46]}{note}")
    print("Stop line:", (result.get("stop") or {}).get("sentence", ""))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
