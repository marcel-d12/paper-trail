"""Generate one synthetic company with hidden fraud, innocent look-alikes and honest mistakes.

    python evaluation/generate.py --seed 1 --out data/synth-1

Writes, in the layout of the organisers' practice dataset:

    raw/ledger.csv.gz     the general ledger (18 columns, every entry balanced)
    records/              index.csv and the free company records (CSV with a key,value preamble, HTML policies)
    pbc/index.json        ledger entry number -> the PBC API's ``Ready`` answer for that entry
    pbc/files/            the documents themselves (HTML, CSV, a few PDFs, some of them image-only scans)
    truth.json            who did what, the look-alikes, the traps and the honest mistakes (for scoring only)

The same seed always gives the same bytes. Standard library only; no network.
"""

from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

if __package__ in (None, ""):  # run as a script: make the repository root importable
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from evaluation import baseline, build, company, schemes  # noqa: E402
from evaluation.world import World  # noqa: E402


def select_schemes(seed: int) -> list[str]:
    """Which patterns are fraud in this company (every pattern's innocent twin is planted regardless)."""
    return schemes.select(seed)


def generate(seed: int, out: Path, year: int = 2025, name: str | None = None, only: list[str] | None = None) -> dict:
    out = Path(out)
    name = name or f"synth-{seed}"
    for part in ("raw", "records", "pbc"):
        if (out / part).exists():
            shutil.rmtree(out / part)
    w = World(seed, year)
    selected = only if only is not None else select_schemes(seed)
    company.build(w)
    baseline.run(w)
    schemes.plant(w, selected)
    baseline.collect(w)
    baseline.closing(w)
    build.assign_numbers(w)
    build.render_documents(w)
    protected = schemes.apply_edge_cases(w)
    build.lose_ordinary_paperwork(w, protected)
    build.name_people(w)
    truth = build.write(w, out, name, selected)
    return {"dataset": name, "out": str(out), "entries": len(w.entries), "ledger_lines": sum(len(e.lines) for e in w.entries),
            "staff": len(w.people), "documents": len({id(d) for e in w.entries for d in e.docs}),
            "fraud_patterns": selected, "guilty": len(truth["guilty"])}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--seed", type=int, required=True)
    parser.add_argument("--out", type=Path, required=True, help="dataset folder to write")
    parser.add_argument("--year", type=int, default=2025, help="financial year (the ledger runs 13 months from January)")
    parser.add_argument("--name", help="dataset name used in the document store (default: synth-<seed>)")
    args = parser.parse_args(argv)
    summary = generate(args.seed, args.out, args.year, args.name)
    print(", ".join(f"{key}: {value}" for key, value in summary.items() if key != "fraud_patterns"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
