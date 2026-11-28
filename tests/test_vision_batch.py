"""The batch that sends unreadable documents to the vision reader: nothing leaves without the approval flag."""

import json

from engine import vision_batch

PNG = bytes.fromhex("89504e470d0a1a0a") + b"\x00" * 64      # an image by its first bytes; code cannot read it


def cache(tmp_path, names=("receipt-1.png", "receipt-2.png")):
    folder = tmp_path / "cache"
    (folder / "files").mkdir(parents=True)
    docs = []
    for n, name in enumerate(names, start=1):
        path = folder / "files" / name
        path.write_bytes(PNG + bytes([n]))
        docs.append({"document_id": f"d-{n}", "filename": name, "content_type": "image/png", "local_path": str(path)})
    text = folder / "files" / "voucher.csv"
    text.write_text("Record,Journal voucher\nPrepared by,Example Person Alpha (U1)\n", encoding="utf-8")
    docs.append({"document_id": "d-9", "filename": "voucher.csv", "content_type": "text/csv", "local_path": str(text)})
    (folder / "TX-1.json").write_text(json.dumps({"transaction_id": "TX-1", "payload": {"documents": docs}}), encoding="utf-8")
    (folder / "TX-2.json").write_text(json.dumps({"transaction_id": "TX-2", "payload": {"documents": docs[:1]}}), encoding="utf-8")
    return folder


def test_only_documents_code_cannot_read_are_listed_once(tmp_path):
    items = vision_batch.pending(cache(tmp_path), stored=lambda path: None)
    assert [i["document_id"] for i in items] == ["d-1", "d-2"]            # the CSV is read by code; d-1 came with two answers
    assert all(i["stored"] is None for i in items)


def test_a_dry_run_sends_nothing(tmp_path):
    def explode(*args, **kwargs):
        raise AssertionError("a dry run must not call the reader")

    lines = []
    results = vision_batch.run(cache(tmp_path), read=explode, stored=lambda path: None, out=lines.append)
    assert results["read"] == 0 and results["left"] == 2
    assert any("Dry run: nothing was sent" in line for line in lines) and sum("would be read" in line for line in lines) == 2


def test_with_approval_it_reads_what_has_no_stored_read_and_respects_the_limit(tmp_path):
    calls = []

    def read(path, approved_by_marcel=False):
        calls.append((path, approved_by_marcel))
        if path.endswith("receipt-2.png"):
            raise RuntimeError("service unavailable")
        return {"status": "ok", "fields": [{"key": "Total", "value": "10.00"}]}

    folder = cache(tmp_path, names=("receipt-1.png", "receipt-2.png", "receipt-3.png"))
    stored = lambda path: {"status": "ok"} if path.name == "receipt-1.png" else None      # the first is already on disk
    lines = []
    results = vision_batch.run(folder, approved_by_marcel=True, limit=1, read=read, stored=stored, out=lines.append)
    assert [c[0].rsplit("/", 1)[1] for c in calls] == ["receipt-2.png"] and calls[0][1] is True
    assert results == {"unreadable_by_code": 3, "stored": 1, "read": 0, "refused_as_unreadable": 0, "failed": 1, "left": 1}
    results = vision_batch.run(folder, approved_by_marcel=True, limit=5, read=lambda path, approved_by_marcel=False: {"status": "unreadable", "reason": "too blurred"},
                               stored=stored, out=lines.append)
    assert results["refused_as_unreadable"] == 2 and results["failed"] == 0 and results["left"] == 0


def test_a_pdf_with_only_a_footer_line_is_a_scan_and_goes_to_the_vision_reader(monkeypatch):
    from engine import documents
    from engine.documents import Field

    footer = [Field(key="text", value="Synthetic challenge record Page 1 of 1", line=1, kind="text", unit="page", locator="1 line 1")]
    monkeypatch.setattr(documents, "read_pdf", lambda raw: footer)
    scan = documents.read_bytes(b"%PDF-1.7 scan", "receipt.pdf", "application/pdf")
    assert scan.status == documents.UNREADABLE and scan.fields == [] and "a scan" in scan.note

    body = footer + [Field(key="text", value="Registered address 214 Example Street; Example Town", line=2, kind="text", unit="page", locator="1 line 2")]
    monkeypatch.setattr(documents, "read_pdf", lambda raw: body)
    text = documents.read_bytes(b"%PDF-1.7 text", "extract.pdf", "application/pdf")
    assert text.status == documents.READ and len(text.fields) == 2

    monkeypatch.setattr(documents, "read_pdf", lambda raw: [])
    assert documents.read_bytes(b"%PDF-1.7 empty", "empty.pdf", "application/pdf").status == documents.UNREADABLE
