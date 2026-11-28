"""Same seed, same bytes; different seed, different company; nothing borrowed from the practice dataset."""

from __future__ import annotations

import gzip
import hashlib
import html
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from evaluation.tests.helpers import REPO, practice_dir, read_record


def tree(folder: Path) -> dict[str, str]:
    return {p.relative_to(folder).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(folder.rglob("*")) if p.is_file()}


def test_same_seed_gives_identical_bytes(tmp_path):
    """Two separate processes with different hash seeds, writing to different folders."""
    trees = []
    for run, hash_seed in enumerate(("1", "4242")):
        out = tmp_path / f"run-{run}" / "company"
        subprocess.run([sys.executable, str(REPO / "evaluation" / "generate.py"), "--seed", "7", "--out", str(out)],
                       check=True, cwd=tmp_path, env={**os.environ, "PYTHONHASHSEED": hash_seed}, capture_output=True)
        trees.append(tree(out))
    assert trees[0] == trees[1]
    assert {"raw/ledger.csv.gz", "records/index.csv", "pbc/index.json", "truth.json"} <= set(trees[0])
    assert len(trees[0]) > 3000


def test_seeds_give_different_companies(datasets):
    if len(datasets) < 2:
        pytest.skip("needs more than one dataset")
    companies = [ds.truth["company"] for ds in datasets]
    assert len(set(companies)) == len(companies)
    staff = [{p["Name"] for p in ds.staff} for ds in datasets]
    suppliers = [{s["Name"] for s in ds.suppliers} for ds in datasets]
    for i in range(len(datasets)):
        for j in range(i + 1, len(datasets)):
            # names are drawn from a large invented pool, so a chance repeat is possible but must stay a rarity
            assert len(staff[i] & staff[j]) <= 1 and len(suppliers[i] & suppliers[j]) <= 1


def test_nothing_is_copied_from_the_practice_dataset(ds):
    """No staff, supplier or customer name of the practice company occurs anywhere in the output."""
    practice = practice_dir()
    if practice is None:
        pytest.skip("practice dataset not on this machine (set PAPER_TRAIL_PRACTICE to check)")
    names: set[str] = set()
    for file, column in (("staff-directory.csv", "Name"), ("supplier-list.csv", "Name"), ("customer-list.csv", "Name")):
        _, header, rows, _ = read_record(practice / "records" / "company" / file)
        names |= {row[header.index(column)] for row in rows}
    source = dict(read_record(practice / "records" / "company" / "staff-directory.csv")[0])["Source"]
    names.add(source)
    assert len(names) > 1000
    surnames = {n.split()[-1] for n in names if re.fullmatch(r"[A-Z][a-z]+ [A-Z]\. [A-Z][a-z]+", n)}
    stems = {n.split()[0] for n in names} - {n.split()[0] for n in names if re.fullmatch(r"[A-Z][a-z]+ [A-Z]\. [A-Z][a-z]+", n)}
    # sentences of the practice company's own records: policy wording, declared interests, delegation scopes
    phrases: set[str] = set()
    for path in sorted((practice / "records" / "policy").glob("*.html")):
        text = path.read_text(encoding="utf-8")
        text = re.sub(r"<(style|title|svg)\b.*?</\1>", " ", text, flags=re.S)
        phrases |= {" ".join(part.split()) for part in re.sub(r"<[^>]+>", "\n", text).split("\n")}
    for file, column in (("disclosures/all.csv", "Nature"), ("delegations/all.csv", "Scope")):
        _, header, rows, _ = read_record(practice / "records" / file)
        phrases |= {row[header.index(column)] for row in rows}
    # field labels and policy titles are layout and stay; the checked phrases are the longer value sentences
    phrases = {html.unescape(p) for p in phrases if len(p) >= 25 and not p.endswith(" policy") and source not in p}
    assert len(phrases) > 15
    pattern = re.compile("|".join(re.escape(n) for n in sorted(names, key=len, reverse=True)).encode())
    everything = []
    for path in sorted(ds.dir.rglob("*")):
        if not path.is_file() or path.suffix == ".pdf":
            continue
        data = gzip.decompress(path.read_bytes()) if path.suffix == ".gz" else path.read_bytes()
        hit = pattern.search(data)
        assert hit is None, (path, hit.group(0))
        everything.append(data)
    blob = html.unescape(b"\n".join(everything).decode("utf-8"))
    assert not sorted(p for p in phrases if p in blob)
    # stricter than asked: not even a surname or a company stem is shared
    ours = {p["Name"].split()[-1] for p in ds.staff} | {s["Name"].split()[0] for s in ds.suppliers} \
        | {c["Name"].split()[0] for c in ds.customers}
    assert not ours & (surnames | stems), sorted(ours & (surnames | stems))
