"""Serve a generated document store offline, in the shapes the sample client already knows.

    from evaluation.pbc import mock_documents
    from sampling.client import MockTransport, SampleClient

    transport = MockTransport(documents=mock_documents("data/synth-1"))
    client = SampleClient(transport, case="synth-1", cap=40, cache_dir=..., ledger_path=...)
    answer = client.request(["GJ-2025-0000123"], reason="...")

Each answer is what ``LiveTransport.fetch_documents`` stores per transaction ID:
the API's ``Ready`` body plus ``status``/``charged``, and every document with a
``local_path`` to the file on disk. Entries without paperwork answer like the
API's free ``no_evidence`` rejection.
"""

from __future__ import annotations

import csv
import gzip
import json
from pathlib import Path
from typing import Any

NO_EVIDENCE = {
    "code": "CLARIFICATION_REQUIRED", "reason": "no_evidence", "retryable": False,
    "message": "No documents are held for these entries.",
}


def load_index(dataset_dir: str | Path) -> dict[str, Any]:
    return json.loads((Path(dataset_dir) / "pbc" / "index.json").read_text(encoding="utf-8"))


def ledger_entry_numbers(dataset_dir: str | Path) -> list[str]:
    """Every entry number of the ledger, in file order."""
    path = next(iter(sorted((Path(dataset_dir) / "raw").glob("*.csv.gz"))))
    with gzip.open(path, "rt", encoding="utf-8-sig", newline="") as fh:
        reader = csv.reader(fh)
        column = next(reader).index("Entry number")
        return list(dict.fromkeys(row[column] for row in reader if row))


def mock_documents(dataset_dir: str | Path) -> dict[str, Any]:
    """The ``documents`` argument for ``sampling.client.MockTransport``: one stored answer per ledger entry."""
    dataset_dir = Path(dataset_dir).resolve()
    index = load_index(dataset_dir)
    out: dict[str, Any] = {}
    for number, ready in index["entries"].items():
        documents = [{**doc, "local_path": str(dataset_dir / "pbc" / index["files"][doc["document_id"]]),
                      "local_sha256": doc["sha256"]} for doc in ready["documents"]]
        out[number] = {"status": "ready", "charged": True, **ready, "documents": documents}
    for number in ledger_entry_numbers(dataset_dir):
        out.setdefault(number, {"status": "no_evidence", "charged": False, "documents": [], "error": dict(NO_EVIDENCE)})
    return out
