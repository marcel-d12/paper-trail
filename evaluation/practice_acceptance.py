"""Acceptance check on the practice case, offline: nothing but files, no database, no network.

It rebuilds the run file from the cached inputs, the request ledger and the documents on disk (into a temporary
folder, so nothing in data/ changes) and prints who stands at proof level 3 or higher. The practice API confirmed
exactly five people; any change of the engine must leave exactly these five, with and without the API's verdicts:

    uv run python agy_tools/practice_acceptance.py

Exit code 0 means unchanged, 1 means the set of people changed (the change that caused it must be taken back).
"""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from engine import export as exporter  # noqa: E402

EXPECTED = {"p-00293", "p-00339", "p-00326", "p-00019", "p-00343"}   # confirmed by the practice API on 28 Nov
DATASET = ROOT / "data" / "practice"
CACHE = ROOT / "cache" / "documents" / "live" / "practice"
LEDGER = ROOT / "ledger" / "requests-live.jsonl"


def people_at_level_three(ledger_path: Path) -> dict[str, list[str]]:
    with tempfile.TemporaryDirectory() as out:
        exporter.export(DATASET, ledger_path=ledger_path, cache_dir=CACHE, offline=True, out_dir=Path(out))
        run = json.loads((Path(out) / "run.json").read_text(encoding="utf-8"))
    names = {p["person_id"]: p["name"] for p in run["persons"]}
    found: dict[str, list[str]] = {}
    for link in run["person_case_links"]:
        if link["proof_level"] >= 3 or link["status"] in ("ready_to_accuse", "accused"):
            found.setdefault(link["person_id"], []).append(f"{names.get(link['person_id'])}: {link['case_id']} level {link['proof_level']} {link['status']}")
    return found


def main() -> int:
    ok = True
    with tempfile.TemporaryDirectory() as tmp:
        without = Path(tmp) / "ledger-without-verdicts.jsonl"       # the same requests, the API's answers to accusations left out
        without.write_text("".join(line + "\n" for line in LEDGER.read_text(encoding="utf-8").splitlines()
                                   if '"accusation_' not in line), encoding="utf-8")
        for label, ledger in (("with the practice API's verdicts", LEDGER), ("without the verdicts", without)):
            found = people_at_level_three(ledger)
            same = set(found) == EXPECTED
            ok = ok and same
            print(f"{'OK     ' if same else 'CHANGED'} {label}: {len(found)} person(s) at proof level 3 or higher")
            for person_id in sorted(found):
                print(f"    {'  ' if person_id in EXPECTED else '+ '}{person_id}  " + " | ".join(found[person_id]))
            for person_id in sorted(EXPECTED - set(found)):
                print(f"    - {person_id}  MISSING")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
