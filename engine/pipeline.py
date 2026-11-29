"""One command on new data: fetch the free files, load, profile, run the rules, write the run file.

    uv run python -m engine.pipeline practice
    uv run python -m engine.pipeline final                 # first contact with a dataset
    uv run python -m engine.pipeline final --fresh         # fetch again and compare: has the dataset changed?
    uv run python -m engine.pipeline data/some-folder --no-download

Nothing here costs a unit and nothing is accused: the two downloads are free and need
no token, and no document is requested. A step that fails says so and the run goes on
where that still makes sense; a missing file makes a check "not testable", not a crash.
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import shutil
import sys
import time
import urllib.error
import zipfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
FREE_FILES = ("ledger", "records")


def dataset_folder(argument: str) -> Path:
    path = Path(argument)
    return path if path.is_dir() or "/" in argument else REPO_ROOT / "data" / argument


def unpack_records(folder: Path) -> str:
    """Unpack the records zip into ``records/`` (once), refusing any path that would leave the folder."""
    target = folder / "records"
    if target.is_dir() and any(target.iterdir()):
        return "records/ already unpacked"
    archives = sorted((folder / "raw").glob("*.zip"))
    if not archives:
        return "no records archive in raw/ (checks on the records will be 'not testable')"
    target.mkdir(parents=True, exist_ok=True)
    root = target.resolve()
    count = 0
    with zipfile.ZipFile(archives[0]) as archive:
        for member in archive.infolist():
            destination = (target / member.filename).resolve()
            if member.is_dir() or (root != destination and root not in destination.parents):
                continue
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(archive.read(member))
            count += 1
    return f"{count} files unpacked from {archives[0].name}"


def content_sum(path: Path) -> str:
    """A checksum of what a download holds, not of how it was packed: a server may pack the same ledger again for
    every request (another timestamp in the archive), and that is no change of the dataset."""
    digest = hashlib.sha256()
    name = path.name.lower()
    if name.endswith(".zip"):
        with zipfile.ZipFile(path) as archive:
            for member in sorted(archive.infolist(), key=lambda m: m.filename):
                if not member.is_dir():
                    digest.update(f"{member.filename}\0{member.file_size}\0{member.CRC}\n".encode("utf-8"))
        return digest.hexdigest()
    opener = gzip.open if name.endswith(".gz") else open
    with opener(path, "rb") as fh:
        while chunk := fh.read(1 << 20):
            digest.update(chunk)
    return digest.hexdigest()


def free_file(raw: Path, file_id: str) -> Path | None:
    """The stored copy of one free download, under the name the sample client gave it."""
    found = sorted(raw.glob(f"{file_id}.*")) + sorted(raw.glob(f"{file_id}__*"))
    return found[0] if found else None


def refresh_free_files(folder: Path, name: str, fetch=None, stamp: str | None = None) -> tuple[bool, str]:
    """Fetch the free files again and compare their content with the files the dataset folder was built from.

    Returns (changed, what happened). Identical content leaves the folder exactly as it is. Changed content, or no
    files on disk before, means a new dataset: the old folder is set aside as ``<name>.previous-<time>`` and the new
    files start an empty folder, so that nothing derived from the old files (unpacked records, signals, cached
    inputs, the run file) can leak into the new run. Nothing is deleted, and a download that fails changes nothing.
    """
    if fetch is None:
        from sampling.client import download_free as fetch
    incoming = folder.parent / f"{folder.name}.incoming"
    if incoming.exists():
        shutil.rmtree(incoming)
    new = {file_id: Path(fetch(name, file_id, incoming / "raw")) for file_id in FREE_FILES}
    sums = {file_id: content_sum(path) for file_id, path in new.items()}
    old = {file_id: free_file(folder / "raw", file_id) for file_id in FREE_FILES}
    differing = [f for f in FREE_FILES if old[f] is None or content_sum(old[f]) != sums[f]]
    if not differing:
        shutil.rmtree(incoming)
        return False, "identical in content to the files on disk (" + ", ".join(f"{f} {sums[f][:12]}" for f in FREE_FILES) + ")"
    aside = None
    if folder.exists():
        aside = folder.parent / f"{folder.name}.previous-{stamp or time.strftime('%H%M%S')}"
        folder.rename(aside)
    incoming.rename(folder)
    if aside is not None and (aside / "assistant").is_dir():      # the question box keeps its thread
        shutil.copytree(aside / "assistant", folder / "assistant")
    return True, (f"the content differs from the files on disk ({', '.join(differing)}): "
                  + (f"the old folder is kept as {aside.name}; " if aside else "")
                  + "everything is built anew from the new files")


def step(title: str, action) -> tuple[bool, object]:
    started = time.time()
    print(f"\n== {title}", flush=True)
    try:
        result = action()
    except Exception as error:  # a failed step is reported; later steps decide whether they can still run
        print(f"   FAILED after {time.time() - started:.1f} s: {type(error).__name__}: {str(error)[:400]}", flush=True)
        return False, error
    print(f"   done in {time.time() - started:.1f} s", flush=True)
    return True, result


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("dataset", help="'practice', 'final', or a dataset folder")
    parser.add_argument("--no-download", action="store_true", help="use the files already in <folder>/raw")
    parser.add_argument("--skip-load", action="store_true", help="the data is already in ClickHouse")
    parser.add_argument("--fresh", action="store_true",
                        help="fetch the free files again and compare them with the ones on disk: identical content changes "
                             "nothing; changed content starts the dataset anew, loads it, and keeps the old folder aside")
    args = parser.parse_args(argv)
    if args.fresh and args.no_download:
        parser.error("--fresh fetches the files again; it cannot be combined with --no-download")

    folder = dataset_folder(args.dataset)
    name = folder.name
    started = time.time()
    print(f"Dataset {name} in {folder}")

    if args.fresh and name in ("practice", "final"):
        ok, result = step("Free downloads again, compared with the files on disk (no token, no units)",
                          lambda: refresh_free_files(folder, name))
        if not ok:
            if isinstance(result, urllib.error.HTTPError) and result.code in (400, 403, 404):
                print(f"   The dataset '{name}' does not seem to be released (HTTP {result.code}). Try again later.")
            print("   The dataset folder was left as it is. Without this comparison nobody knows whether the files on disk "
                  "are still the organisers' files.")
            return 3
        changed, told = result
        print(f"   {told}")
        if changed and args.skip_load:
            print("   --skip-load is ignored: new files have to be loaded.")
            args.skip_load = False
    elif not args.no_download and name in ("practice", "final"):
        from sampling.client import download_free

        def fetch():
            return [str(download_free(name, file_id, folder / "raw").name) for file_id in FREE_FILES]

        ok, result = step("Free downloads (no token, no units)", fetch)
        if ok:
            print("   " + ", ".join(result))
        elif isinstance(result, urllib.error.HTTPError) and result.code in (400, 403, 404):
            print(f"   The dataset '{name}' does not seem to be released yet (HTTP {result.code}). Try again later.")
            return 3
    ok, result = step("Unpack the company records", lambda: unpack_records(folder))
    if ok:
        print(f"   {result}")

    from engine import load, rules

    if not args.skip_load:
        ok, report = step("Load into ClickHouse and check (row counts, balance, trial balances, references)",
                          lambda: load.run(folder))
        if not ok:
            print("   Without the load nothing else can run.")
            return 2
        for line in (report.get("not_testable") or [])[:12]:
            print(f"   not testable: {line}")

    ok, text = step("What this dataset calls things (roles)", lambda: rules.profile(folder))
    if ok:
        print("\n".join("   " + line for line in str(text).splitlines()[:60]))

    ok, result = step("Rules (free data only)", lambda: rules.run(folder))
    if ok:
        print("\n".join("   " + line for line in rules.summary(result).splitlines()[:40]))

    from engine import export

    ok, _ = step("Cases, ranking and run file", lambda: export.export(folder))
    run_file = folder / "run.json"
    if run_file.exists():
        run = json.loads(run_file.read_text(encoding="utf-8"))
        print(f"   {len(run.get('cases', []))} cases, {len(run.get('next_requests', []))} proposals in the queue")
        for rank, item in enumerate(run.get("next_requests", [])[:10], start=1):
            print(f"   {rank:>2}. {item.get('expected_gain', 0):.2f}  {item['transaction_id']}  {item.get('reason', '')[:110]}")

    print(f"\nAll steps took {time.time() - started:.0f} s. Nothing was requested and nothing was sent.")
    print(f"Look at it:   uv run python -m server --dataset {name} --readonly")
    print(f"Real requests (Marcel only, own terminal):   uv run python -m server --dataset {name} --live")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
