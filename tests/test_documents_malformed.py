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


CARD_LAYOUT = """<html><body class="g-hr v-card t-personnel_file">
<div class="rh">Example Co · Personnel file · 1001</div>
<header class="hd"><div class="t">Personnel file<b>Employee number 1001</b></div></header>
<div class="card"><div class="lb plb">Employee</div><div class="person">Example Person One</div>
<div class="cells"><div class="cell"><div class="lb">Person ID</div><div class="vl">U1</div></div>
<div class="cell"><div class="lb">Home address</div><div class="vl">4 Quiet Road; Southville</div></div></div></div>
<h3>Emergency contacts and household</h3>
<table><thead><tr><th>Contact</th><th>Relationship</th><th>Address</th></tr></thead>
<tbody><tr><td>Pat Sample</td><td>spouse</td><td>4 Quiet Road; Southville</td></tr></tbody></table>
</body></html>"""


def test_a_layout_without_a_first_level_heading_still_gets_its_title():
    """Seen on the first answers of the final: every personnel file came in a layout that states the document's
    name in a title block. The first sub-heading was taken for the title, so no check recognised a personnel file
    and no household tie was made."""
    doc = documents.read_bytes(CARD_LAYOUT.encode("utf-8"), "personnel_file-U1.html", "text/html")
    assert doc.title == "Personnel file"
    assert doc.get("Person ID").value == "U1" and doc.get("Home address").value == "4 Quiet Road; Southville"
    with_heading = CARD_LAYOUT.replace('<div class="t">Personnel file<b>Employee number 1001</b></div>', "<h1>Staff sheet</h1>")
    assert documents.read_bytes(with_heading.encode("utf-8"), "x.html", "text/html").title == "Staff sheet"     # a real heading wins
