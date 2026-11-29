import gzip
import zipfile

import pytest

from engine import pipeline


def test_records_archive_is_unpacked_once_and_cannot_leave_the_folder(tmp_path):
    raw = tmp_path / "raw"
    raw.mkdir()
    with zipfile.ZipFile(raw / "records.zip", "w") as archive:
        archive.writestr("index.csv", "path,kind\n")
        archive.writestr("company/staff.csv", "a,b\n")
        archive.writestr("../outside.txt", "must not be written")
    message = pipeline.unpack_records(tmp_path)
    assert "2 files unpacked" in message
    assert (tmp_path / "records" / "company" / "staff.csv").read_text() == "a,b\n"
    assert not (tmp_path / "outside.txt").exists()
    assert pipeline.unpack_records(tmp_path) == "records/ already unpacked"


def test_missing_archive_is_reported_not_raised(tmp_path):
    (tmp_path / "raw").mkdir()
    assert "not testable" in pipeline.unpack_records(tmp_path)


def test_dataset_argument_is_a_name_or_a_folder(tmp_path):
    assert pipeline.dataset_folder("final") == pipeline.REPO_ROOT / "data" / "final"
    assert pipeline.dataset_folder(str(tmp_path)) == tmp_path


def fake_fetch(contents, packed_at=0):
    """Stands in for the sample client's free download: writes the two files the way the organisers pack them."""
    def fetch(dataset, file_id, dest_dir):
        dest_dir.mkdir(parents=True, exist_ok=True)
        if file_id == "ledger":
            target = dest_dir / "ledger__ledger.csv.gz"
            with target.open("wb") as raw, gzip.GzipFile(fileobj=raw, mode="wb", mtime=packed_at) as packed:
                packed.write(contents["ledger"])
        else:
            target = dest_dir / "records__records.zip"
            with zipfile.ZipFile(target, "w") as archive:
                archive.writestr(zipfile.ZipInfo("index.csv", date_time=(2026, 1, 1 + packed_at, 0, 0, 0)), contents["records"])
        return target
    return fetch


def test_a_fresh_download_with_the_same_content_changes_nothing_even_if_it_was_packed_again(tmp_path):
    folder = tmp_path / "final"
    content = {"ledger": b"entry;amount\n1;10\n", "records": b"path,kind\n"}
    changed, told = pipeline.refresh_free_files(folder, "final", fetch=fake_fetch(content))
    assert changed and (folder / "raw" / "ledger__ledger.csv.gz").exists()          # first contact: the files start the folder
    (folder / "run.json").write_text("{}", encoding="utf-8")                          # what a run built from them
    before = (folder / "raw" / "ledger__ledger.csv.gz").read_bytes()
    changed, told = pipeline.refresh_free_files(folder, "final", fetch=fake_fetch(content, packed_at=5))
    assert not changed and "identical" in told
    assert (folder / "raw" / "ledger__ledger.csv.gz").read_bytes() == before         # the stored copy is not replaced
    assert (folder / "run.json").exists() and sorted(p.name for p in tmp_path.iterdir()) == ["final"]


def test_a_fresh_download_with_other_content_starts_the_dataset_anew_and_keeps_the_old_folder(tmp_path):
    folder = tmp_path / "final"
    pipeline.refresh_free_files(folder, "final", fetch=fake_fetch({"ledger": b"1;10\n", "records": b"a\n"}))
    (folder / "run.json").write_text("{}", encoding="utf-8")
    (folder / "records").mkdir()
    (folder / "records" / "old.csv").write_text("old", encoding="utf-8")
    (folder / "assistant").mkdir()
    (folder / "assistant" / "questions.jsonl").write_text("{}\n", encoding="utf-8")
    changed, told = pipeline.refresh_free_files(folder, "final", fetch=fake_fetch({"ledger": b"1;11\n", "records": b"a\n"}),
                                                stamp="090000")
    assert changed and "ledger" in told and "records" not in told.split(":")[0]
    with gzip.open(folder / "raw" / "ledger__ledger.csv.gz") as fh:
        assert fh.read() == b"1;11\n"
    assert not (folder / "run.json").exists() and not (folder / "records").exists()   # nothing built from the old files is left
    assert (folder / "assistant" / "questions.jsonl").exists()                         # the question box keeps its thread
    old = tmp_path / "final.previous-090000"
    assert (old / "run.json").exists() and (old / "records" / "old.csv").read_text(encoding="utf-8") == "old"
    assert not (tmp_path / "final.incoming").exists()


def test_a_fresh_download_that_fails_leaves_the_folder_as_it_was(tmp_path):
    folder = tmp_path / "final"
    pipeline.refresh_free_files(folder, "final", fetch=fake_fetch({"ledger": b"1;10\n", "records": b"a\n"}))
    (folder / "run.json").write_text("{}", encoding="utf-8")

    def broken(dataset, file_id, dest_dir):
        raise OSError("the network is down")

    with pytest.raises(OSError):
        pipeline.refresh_free_files(folder, "final", fetch=broken)
    assert (folder / "run.json").exists() and (folder / "raw" / "ledger__ledger.csv.gz").exists()
    assert not any(p.name.startswith("final.previous") for p in tmp_path.iterdir())
