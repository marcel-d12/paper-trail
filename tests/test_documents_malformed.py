"""The document reader must give a status for anything it is handed, never an exception (taken over from the second
assistant's sanity audit of the night before the final)."""

import pytest

from engine import documents


@pytest.mark.parametrize(
    ("filename", "raw", "content_type"),
    [
        ("empty.html", b"", "text/html"),
        ("empty.csv", b"", "text/csv"),
        ("bom_only.csv", b"\xef\xbb\xbf", "text/csv"),
        ("latin1.csv", "Record,Supplier\nName,M\xfcller GmbH\n".encode("latin-1"), "text/csv"),
        ("unclosed.html", b"<html><body><h1>Broken<table class='kv'><tr><th>Key<td>Val", "text/html"),
        ("nested.html", b"<html><body><table><tr><th>A</th><th>B</th></tr><tr><td><table><tr><th>In</th><td>1</td></tr></table></td><td>2</td></tr></table></body></html>", "text/html"),
        ("colspan.html", b"<html><body><table><thead><tr><th>A</th><th>B</th><th>C</th></tr></thead><tbody><tr><td colspan='2'>Total</td><td>100.00</td></tr></tbody></table></body></html>", "text/html"),
        ("ragged.csv", b"Record,Test\n\nA,B,C\n1,2\n3,4,5,6\n7,8,9\n", "text/csv"),
        ("cr_only.csv", b"Record,Test\rKey,Val\r\rA,B\r1,2\r", "text/csv"),
        ("null_byte.csv", b"Record,Test\nKey,Val\x00ue\n", "text/csv"),
        ("corrupt.pdf", b"%PDF-1.4\nnot really a pdf\x00\xff", "application/pdf"),
        ("deep.html", b"<div>" * 1500 + b"<p>deep</p>" + b"</div>" * 1500, "text/html"),
        ("truncated.jpg", b"\xff\xd8\xff\xe0\x00\x10JFIF", "image/jpeg"),
        ("unknown.bin", b"\x00\x01\x02\x03", "application/octet-stream"),
    ],
)
def test_document_reader_never_crashes_on_malformed_inputs(filename, raw, content_type):
    doc = documents.read_bytes(raw, filename, content_type)
    assert isinstance(doc.status, str) and doc.status
    assert isinstance(doc.tables(), dict)
