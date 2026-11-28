import zipfile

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
