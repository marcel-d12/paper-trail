"""The source viewer: the original behind a citation with the passage marked. Every name and number is invented."""

import gzip
import json

import pytest

from server import sources

DOC = """<!doctype html>
<html><head><title>Voucher</title><script>alert('never run')</script></head>
<body>
<div class="lb">Prepared by</div><div class="vl">Example Person Alpha (U1)</div>
<table><tr><th>Approved by</th><td>Example Person Beta (U2)</td></tr><tr><th>Recorded by</th><td>Example Person Alpha (U1)</td></tr></table>
<p>Fish &amp; Chips Ltd</p>
</body></html>
"""
CSV = "Record,Journal voucher\nPrepared by,Example Person Alpha (U1)\nApproval route,override\n\nAccount,Debit,Credit\nFees,10.00,\n"
LEDGER = "Entry number,Line,Memo,Amount,Preparer\n" + "".join(f"TX-{n:04d},1,Wire payment {n},{n}.50,U1\n" for n in range(1, 30))


def dataset(tmp_path):
    folder = tmp_path / "practice"
    cache = tmp_path / "cache"
    (folder / "records" / "company").mkdir(parents=True)
    (folder / "raw").mkdir()
    (cache / "files").mkdir(parents=True)
    (folder / "records" / "company" / "staff.csv").write_text("id,name\nU1,Example Person Alpha\nU2,Example Person Beta\n", encoding="utf-8")
    with gzip.open(folder / "raw" / "ledger.csv.gz", "wt", encoding="utf-8") as handle:
        handle.write(LEDGER)
    (tmp_path / "secret.txt").write_text("outside", encoding="utf-8")
    docs = []
    for doc_id, name, kind, body in (("d-html", "voucher.html", "text/html", DOC), ("d-csv", "voucher.csv", "text/csv", CSV)):
        path = cache / "files" / name
        path.write_text(body, encoding="utf-8")
        docs.append({"document_id": doc_id, "filename": name, "content_type": kind, "local_path": str(path)})
    picture = cache / "files" / "receipt.png"
    picture.write_bytes(bytes.fromhex("89504e470d0a1a0a") + b"\x00" * 32)
    docs.append({"document_id": "d-img", "filename": "receipt.png", "content_type": "image/png", "local_path": str(picture)})
    (cache / "TX-0007.json").write_text(json.dumps({"transaction_id": "TX-0007", "payload": {"documents": docs}}), encoding="utf-8")
    return {"dataset_dir": folder, "cache_dir": cache}


def query(**values):
    return {k: (v if isinstance(v, list) else [v]) for k, v in values.items()}


def test_the_quote_is_marked_on_the_cited_line_and_scripts_are_removed():
    marked, placed = sources.mark_html(DOC, [4], ["Example Person Alpha (U1)"])
    assert placed == 1 and "<script" not in marked
    assert '<div class="vl"><mark class="pt-evidence" id="pt-mark-1">Example Person Alpha (U1)</mark></div>' in marked
    assert marked.count("<mark") == 1                      # the same name on line 5 is not the cited passage
    both, placed = sources.mark_html(DOC, [5], ["Example Person Alpha (U1)"])
    assert placed == 1 and "<td><mark" in both


def test_a_quote_with_an_escaped_character_and_a_quote_on_another_line_are_still_found():
    marked, placed = sources.mark_html(DOC, [6], ["Fish & Chips Ltd"])
    assert placed == 1 and "<mark class=\"pt-evidence\" id=\"pt-mark-1\">Fish &amp; Chips Ltd</mark>" in marked
    moved, placed = sources.mark_html(DOC, [99], ["Example Person Beta (U2)"])
    assert placed == 1 and "<mark" in moved                # not on the cited line: the first place in the document
    none, placed = sources.mark_html(DOC, [4], ["Nobody Here"])
    assert placed == 0 and "<mark class" not in none.replace("mark.pt-evidence", "")


def test_a_source_must_resolve_inside_the_dataset(tmp_path):
    where = dataset(tmp_path)
    assert sources.resolve("requested_document", "d-html", **where)["transaction_id"] == "TX-0007"
    assert sources.resolve("free_file", "company/staff.csv", **where)["path"].name == "staff.csv"
    for kind, bad in (("free_file", "../../secret.txt"), ("ledger", "../secret.txt"), ("requested_document", "d-none"),
                      ("free_file", "company/missing.csv"), ("other", "x"), ("ledger", "")):
        with pytest.raises(sources.NotFound):
            sources.resolve(kind, bad, **where)


def test_the_page_of_an_html_document_frames_the_marked_original(tmp_path):
    where = dataset(tmp_path)
    params = query(type="requested_document", id="d-html", unit="line", value="4", q="Example Person Alpha (U1)")
    run = {"evidence": [{"statement": "The voucher names Example Person Alpha under 'Prepared by'.",
                         "source": {"id": "d-html", "locator": {"unit": "line", "value": "4"}}}], "signals": []}
    page = sources.page(params, run=run, **where)
    assert "<iframe class='doc' sandbox src='/source/raw?" in page and "#pt-mark-1" in page
    assert "The voucher names Example Person Alpha" in page and "TX-0007" in page and "voucher.html" in page
    raw = sources.raw_document(params, **where)
    assert raw.count("<mark") == 1 and "<script" not in raw


def test_a_csv_record_and_a_free_file_are_tables_with_the_cited_line_highlighted(tmp_path):
    where = dataset(tmp_path)
    page = sources.page(query(type="requested_document", id="d-csv", unit="line", value="2", q="Prepared by,Example Person Alpha (U1)"), **where)
    assert "<tr id=\"pt-mark-1\" class='hit'><td class='n'>2</td>" in page
    assert "<mark class=\"pt-evidence\">Example Person Alpha (U1)</mark>" in page and page.count("class='hit'") == 1
    free = sources.page(query(type="free_file", id="company/staff.csv", unit="line", value="3", q="U2,Example Person Beta"), **where)
    assert "<td class='n'>3</td>" in free and "Company record (free)" in free and free.count("class='hit'") == 1


def test_a_ledger_line_is_shown_with_its_neighbours_and_the_column_names(tmp_path):
    where = dataset(tmp_path)
    header, rows = sources.ledger_lines(where["dataset_dir"] / "raw" / "ledger.csv.gz", 12)
    assert header[0] == "Entry number" and [n for n, _ in rows] == [9, 10, 11, 12, 13, 14, 15]
    page = sources.page(query(type="ledger", id="raw/ledger.csv.gz", unit="line", value="12", q="TX-0011,1,Wire payment 11,11.50,U1"), **where)
    assert "<th>Entry number</th>" in page and "<tr id=\"pt-mark-1\" class='hit'><td class='n'>12</td>" in page
    with pytest.raises(sources.NotFound):
        sources.page(query(type="ledger", id="raw/ledger.csv.gz", unit="line", value=""), **where)


def test_a_picture_is_shown_next_to_what_was_read_and_only_media_are_served_raw(tmp_path):
    where = dataset(tmp_path)
    page = sources.page(query(type="requested_document", id="d-img", unit="page", value="1 line 16", q="USD 10.00"), **where)
    assert "<img class='doc' src='/source/file?" in page and "No stored vision read" in page
    raw, media = sources.media_file(query(type="requested_document", id="d-img"), **where)
    assert media == "image/png" and raw.startswith(bytes.fromhex("89504e47"))
    with pytest.raises(sources.NotFound):
        sources.media_file(query(type="requested_document", id="d-html"), **where)
    with pytest.raises(sources.NotFound):
        sources.raw_document(query(type="requested_document", id="d-csv"), **where)


def test_the_cockpit_serves_the_viewer_read_only(tmp_path, monkeypatch):
    import threading
    import urllib.error
    import urllib.request
    from types import SimpleNamespace

    from server import app as cockpit

    where = dataset(tmp_path)
    fake = SimpleNamespace(dataset_dir=where["dataset_dir"], client=SimpleNamespace(cache_dir=where["cache_dir"]),
                           run_file=lambda: None, session_token="t", state=lambda: {})
    server = cockpit.ThreadingHTTPServer(("127.0.0.1", 0), cockpit.make_handler(fake))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        with urllib.request.urlopen(base + "/source?type=requested_document&id=d-html&unit=line&value=4&q=Example+Person+Alpha+%28U1%29") as answer:
            assert answer.status == 200 and b"<iframe class='doc' sandbox" in answer.read()
        with urllib.request.urlopen(base + "/source/raw?type=requested_document&id=d-html&value=4&q=Example+Person+Alpha+%28U1%29") as answer:
            assert "sandbox" in answer.headers["Content-Security-Policy"] and b"<mark" in answer.read()
        with urllib.request.urlopen(base + "/source/file?type=requested_document&id=d-img") as answer:
            assert answer.headers["Content-Type"] == "image/png"
        with pytest.raises(urllib.error.HTTPError) as refused:
            urllib.request.urlopen(base + "/source?type=free_file&id=..%2F..%2Fsecret.txt&value=1")
        assert refused.value.code == 404
    finally:
        server.shutdown()
        server.server_close()
