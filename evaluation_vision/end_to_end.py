"""One real case, read from photos instead of from the original files. Sends nothing.

The decisive documents of one answered request are replaced by their photo variants in a temporary copy of the
document cache; reader, facts, proof and exporter then run on that copy (offline, from the stored vision reads)
and the result is compared with the run on the original files.

Usage: uv run python -m evaluation_vision.end_to_end ENTRY_NUMBER VARIANT [VARIANT ...]   (after make_photos and run_reads)
"""

from __future__ import annotations

import json
import re
import shutil
import sys
from pathlib import Path

from engine.export import REPO_ROOT, export
from evaluation_vision.make_photos import WORK

DATASET = REPO_ROOT / "data" / "practice"
LIVE_CACHE = REPO_ROOT / "cache" / "documents" / "live" / "practice"
LEDGER = REPO_ROOT / "ledger" / "requests-live.jsonl"


def stored_name(document: dict) -> str:
    return re.sub(r"[^A-Za-z0-9._-]", "_", f"{document['document_id']}__{document.get('filename', '')}")


def run(entry: str, variant: str | None) -> dict:
    """Export with the photos of ``variant`` in place of the originals (``None``: the originals)."""
    folder = WORK / "e2e" / (variant or "original")
    shutil.rmtree(folder, ignore_errors=True)
    (folder / "cache" / "files").mkdir(parents=True)
    answer_file = next(p for p in LIVE_CACHE.glob("*.json") if json.loads(p.read_text(encoding="utf-8")).get("transaction_id") == entry)
    answer = json.loads(answer_file.read_text(encoding="utf-8"))
    swapped = []
    for document in answer["payload"]["documents"]:
        original = LIVE_CACHE / "files" / stored_name(document)
        photos = WORK / re.sub(r"[^A-Za-z0-9._-]", "_", document["filename"])
        truth = photos / "truth.json"
        if variant and truth.exists():
            picture = Path(json.loads(truth.read_text(encoding="utf-8"))["files"][variant])
            document["filename"] = Path(document["filename"]).stem + picture.suffix
            document["content_type"] = "image/png" if picture.suffix == ".png" else "image/jpeg"
            target = folder / "cache" / "files" / stored_name(document)
            shutil.copyfile(picture, target)
            swapped.append(document["filename"])
        else:
            target = folder / "cache" / "files" / stored_name(document)
            shutil.copyfile(original, target)
        document["local_path"] = str(target)
    (folder / "cache" / answer_file.name).write_text(json.dumps(answer, ensure_ascii=False), encoding="utf-8")
    ledger = folder / "ledger.jsonl"
    ledger.write_text("".join(line + "\n" for line in LEDGER.read_text(encoding="utf-8").splitlines()
                              if json.loads(line).get("transaction_id") == entry), encoding="utf-8")
    result = export(DATASET, ledger_path=ledger, cache_dir=folder / "cache", offline=True, out_dir=folder / "out")
    run_file = result["run"]
    persons = {p["person_id"]: p["name"] for p in run_file["persons"]}
    links = [l for l in run_file["person_case_links"] if l["proof_level"] > 0]
    answer_read = result["answers"][0]
    methods: dict[str, int] = {}
    for item in run_file["evidence"]:
        if item["kind"] == "requested_document":
            methods[item["verification"]["method"]] = methods.get(item["verification"]["method"], 0) + 1
    return {"variant": variant or "original", "photos": swapped,
            "documents": [(d["filename"], d["read_status"], d["fields"]) for d in answer_read["documents"]],
            "facts": len(answer_read["facts"]), "unconfirmed_facts": sum(f["type"] == "unconfirmed" for f in answer_read["facts"]),
            "evidence_by_method": methods,
            "links": [{"person": persons[l["person_id"]], "level": l["proof_level"], "status": l["status"],
                       "suspicion": round(l["suspicion"]["posterior_probability"], 4),
                       "steps": [(s["level"], s["statement"][:150]) for s in l.get("proof_steps", [])], "note": l.get("proof_note")}
                      for l in links],
            "drafts": [(d["name"], len(d["document_ids"])) for d in result["drafts"]]}


if __name__ == "__main__":
    entry, variants = sys.argv[1], sys.argv[2:]
    for variant in [None] + variants:
        out = run(entry, variant)
        print(f"\n=== {out['variant']}: photos {len(out['photos'])}, facts {out['facts']} ({out['unconfirmed_facts']} unconfirmed), "
              f"evidence by method {out['evidence_by_method']}")
        for name, status, fields in out["documents"]:
            print(f"   {name:<52} {status[:60]:<60} fields {fields}")
        for link in out["links"]:
            print(f"   {link['person']}: level {link['level']}, {link['status']}, suspicion {link['suspicion']:.1%}  {link['note'] or ''}")
            for level, statement in link["steps"]:
                print(f"      step {level}: {statement}")
        print("   drafts:", out["drafts"])
