"""Send the photo variants to the vision reader and keep the answers. This is the only script here that sends.

Marcel approved on 28 Nov 2026 that documents of the fictional practice company may be read by Google Gemini.
Every answer is cached by the reader (content hash plus prompt hash), so a second run sends nothing.

Usage: uv run python -m evaluation_vision.run_reads --approved-by-marcel [--only NAME ...] [--variants clean hard]
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

from evaluation_vision.make_photos import VARIANTS, WORK
from partners.gemini_reader import GeminiReader


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--approved-by-marcel", action="store_true")
    parser.add_argument("--only", nargs="*", default=None, help="document folder names (substring match)")
    parser.add_argument("--variants", nargs="*", default=list(VARIANTS))
    parser.add_argument("--tier", default=None)
    parser.add_argument("--model", default=None, help="read with this one model instead of the tier's chain")
    parser.add_argument("--no-second-read", action="store_true")
    parser.add_argument("--suffix", default="", help="suffix for the result files, e.g. the model name")
    parser.add_argument("--cache-dir", default=None, help="a separate answer cache (the cache key does not hold the model)")
    args = parser.parse_args(argv)
    if not args.approved_by_marcel:
        print("Dry run: nothing is sent without --approved-by-marcel.")
    chains = {"read": [args.model]} if args.model else None
    gemini = GeminiReader(tier=args.tier, chains=chains, cache_dir=args.cache_dir)
    before = dict(gemini.throttle.used_today())
    for folder in sorted(p for p in WORK.iterdir() if (p / "truth.json").exists()):
        if args.only and not any(o in folder.name for o in args.only):
            continue
        truth = json.loads((folder / "truth.json").read_text(encoding="utf-8"))
        for variant in args.variants:
            path = Path(truth["files"][variant])
            if not args.approved_by_marcel:
                print("would read", path.relative_to(WORK))
                continue
            started = time.time()
            result = gemini.read_document(path, approved_by_marcel=True, second_read=not args.no_second_read)
            (folder / f"{variant}{args.suffix}.result.json").write_text(json.dumps(result, indent=1, ensure_ascii=False), encoding="utf-8")
            print(f"{folder.name:<44} {variant:<7} {result['status']:<13} fields {len(result.get('fields', [])):>3} dropped {len(result.get('dropped', [])):>3} "
                  f"{time.time() - started:5.1f}s {result.get('reason', '')}", flush=True)
    after = gemini.throttle.used_today()
    print("calls counted today:", after, "| made in this run:", {m: after.get(m, 0) - before.get(m, 0) for m in after})
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
