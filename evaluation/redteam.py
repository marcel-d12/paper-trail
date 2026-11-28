"""Run the pipeline offline on a counter-case company that ships its documents as an "audit-clue-pbc-v1" index.

A second, independently built test company (not our own generator's) comes as a folder with the ledger under
``raw/``, the free records under ``records/`` and the requested-document store under ``mock/``:
``mock/pbc_index.json`` maps every entry number to the documents a request for it returns, the files are under
``mock/docs/``. This module turns that index into the answers ``sampling.client.MockTransport`` serves, runs the
investigation with the engine's own queue and stop line, and writes the accusations as a submission file.

Nothing leaves the machine: no API, no model, no accusation. One unit is counted per requested entry that returned
documents, as the organisers meter it. Only documents of requested entries are ever read.

    uv run python -m engine.pipeline data/<folder> --no-download     # load, roles, rules, first export
    uv run python -m evaluation.redteam data/<folder> [--budget 60]  # the request loop and the submission
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from evaluation.pbc import NO_EVIDENCE, ledger_entry_numbers

INDEX = "pbc_index.json"


def mock_documents(dataset_dir: str | Path) -> dict[str, Any]:
    """The ``documents`` argument for ``MockTransport``: one stored answer per ledger entry of the index."""
    dataset_dir = Path(dataset_dir).resolve()
    store = dataset_dir / "mock"
    index = json.loads((store / INDEX).read_text(encoding="utf-8"))
    out: dict[str, Any] = {}
    for number, answer in (index.get("by_transaction_id") or {}).items():
        documents = []
        for doc in answer.get("documents") or []:
            local = (store / str(doc.get("download_path") or "")).resolve()
            if store not in local.parents or not local.is_file():      # a path that leaves the store, or a missing file
                continue
            documents.append({"document_id": doc["document_id"], "filename": doc.get("filename") or local.name,
                              "content_type": doc.get("content_type") or "", "bytes": doc.get("size_bytes"),
                              "sha256": doc.get("sha256"), "download_path": doc.get("download_path"),
                              "local_path": str(local), "local_sha256": doc.get("sha256")})
        if documents:
            out[number] = {"status": "ready", "charged": True, "dataset": dataset_dir.name, "documents": documents,
                           "unavailable": []}
    for number in ledger_entry_numbers(dataset_dir):
        out.setdefault(number, {"status": "no_evidence", "charged": False, "documents": [], "error": dict(NO_EVIDENCE)})
    return out


def run(dataset_dir: Path, *, budget: int | None = None, label: str = "ours") -> dict:
    """The investigation with our own queue and stop line; writes ``submission.json`` into the dataset folder."""
    from engine import simulate

    dataset_dir = Path(dataset_dir)
    result = simulate.run(dataset_dir, mock_documents(dataset_dir), label=label, budget=budget)
    submission = {"metered_units": result["metered"], "accusations": result["submission"]["accusations"]}
    (dataset_dir / "submission.json").write_text(json.dumps(submission, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    return result


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("dataset_dir", type=Path)
    parser.add_argument("--budget", type=int, help="metered units at most (default: the request cap of the config)")
    args = parser.parse_args(argv)
    result = run(args.dataset_dir, budget=args.budget)
    print(f"{result['requests']} request(s), {result['metered']} metered; stopped because: {result['stopped_because']}; "
          f"{len(result['accusations'])} accusation(s) in {args.dataset_dir / 'submission.json'}")
    for step in result["steps"]:
        print(f"  {step['n']:>3}. {step['transaction_id']}  family {step['family']}  score {step['score']}")
    for accusation in result["accusations"]:
        print(f"  accused: {accusation['name']} ({accusation['employee_id']}) on {len(accusation['transaction_ids'])} entries, "
              f"{len(accusation['document_ids'])} documents, after {accusation['after_requests']} unit(s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
