"""Read every received document that code cannot read (photos, scans) with the vision reader, in one batch.

Sending a document to a model provider is a send: nothing leaves the machine without ``--approved-by-marcel``, and
Marcel's go is per dataset (the documents of the practice company are released; the final needs his go on Sunday).
Without the flag this lists what would be read and what is already stored.

    uv run python -m engine.vision_batch data/practice                        # dry run
    uv run python -m engine.vision_batch data/final --approved-by-marcel      # after Marcel's go for this dataset

The reads are cached by content, so the exporter picks them up at its next run (``engine.export --offline``) and
a second batch asks only for what is new. A picture below the sharpness gate is reported unreadable, never guessed.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Callable

from engine import documents

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_MAX = 30


def pending(cache_dir: Path, stored: Callable[[Path], dict | None] | None = None) -> list[dict]:
    """Documents of the stored answers that code cannot read, each with whether a vision read is already on disk."""
    stored = stored or (lambda path: documents.stored_vision_read(path))
    seen: dict[str, dict] = {}
    for answer in sorted(Path(cache_dir).glob("*.json")):
        payload = json.loads(answer.read_text(encoding="utf-8")).get("payload")
        if not isinstance(payload, dict):
            continue
        for doc in payload.get("documents") or []:
            path = doc.get("local_path") if isinstance(doc, dict) else None
            if not path or doc.get("document_id") in seen or not Path(path).is_file():
                continue
            by_code = documents.read_document(path, doc.get("filename"), doc.get("content_type") or "", vision=None)
            if by_code.status != documents.UNREADABLE:
                continue
            have = stored(Path(path))
            seen[doc["document_id"]] = {"document_id": doc["document_id"], "filename": doc.get("filename") or Path(path).name,
                                        "path": path, "transaction_id": answer.stem,
                                        "stored": have.get("status") if have else None}
    return list(seen.values())


def run(cache_dir: Path, *, approved_by_marcel: bool = False, limit: int = DEFAULT_MAX,
        read: Callable[..., dict] | None = None, stored: Callable[[Path], dict | None] | None = None,
        out=print) -> dict:
    """List the unreadable documents; with approval, read those that have no stored read (at most ``limit``)."""
    items = pending(cache_dir, stored)
    todo = [item for item in items if item["stored"] is None]
    out(f"{len(items)} document(s) code cannot read; {len(items) - len(todo)} already have a stored vision read, {len(todo)} do not.")
    results = {"unreadable_by_code": len(items), "stored": len(items) - len(todo), "read": 0, "refused_as_unreadable": 0, "failed": 0,
               "left": 0}
    if not approved_by_marcel:
        for item in todo:
            out(f"  would be read: {item['filename']} (entry {item['transaction_id']})")
        out("Dry run: nothing was sent. Sending documents to the model provider needs Marcel's go for this dataset (--approved-by-marcel).")
        results["left"] = len(todo)
        return results
    if read is None:
        from partners import gemini_reader

        read = gemini_reader.read_document
    for item in todo[:limit]:
        try:
            answer = read(item["path"], approved_by_marcel=True)
        except Exception as error:      # one failed document must not stop the batch
            answer = {"status": "failed", "reason": f"{type(error).__name__}: {str(error)[:200]}"}
        status = answer.get("status")
        if status == "ok":
            results["read"] += 1
            confirmed = sum(1 for f in answer.get("fields") or [] if isinstance(f, dict))
            out(f"  read: {item['filename']}: {confirmed} confirmed field(s)")
        elif status == "unreadable":
            results["refused_as_unreadable"] += 1
            out(f"  unreadable: {item['filename']}: {str(answer.get('reason') or '')[:160]}")
        else:
            results["failed"] += 1
            out(f"  FAILED: {item['filename']}: {str(answer.get('reason') or status)[:200]}")
    results["left"] = max(0, len(todo) - limit)
    if results["left"]:
        out(f"{results['left']} more document(s) are left for the next batch (limit {limit}).")
    out("Rebuild the run file to use the new reads: uv run python -m engine.export <dataset folder> --offline")
    return results


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("dataset_dir", type=Path)
    parser.add_argument("--approved-by-marcel", action="store_true",
                        help="really send the documents to the model provider (Marcel's go for this dataset)")
    parser.add_argument("--max", type=int, default=DEFAULT_MAX, help="documents per batch")
    args = parser.parse_args(argv)
    cache_dir = REPO_ROOT / "cache" / "documents" / "live" / args.dataset_dir.name
    if not cache_dir.is_dir():
        print(f"No stored answers for '{args.dataset_dir.name}' yet ({cache_dir}).")
        return 0
    results = run(cache_dir, approved_by_marcel=args.approved_by_marcel, limit=args.max)
    return 1 if results["failed"] else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
