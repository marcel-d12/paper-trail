"""Scans and photos: routing to the vision reader, verification statuses, and no weight for what nothing confirms.

No network and no model: the vision reader is a scripted function. Every name, ID and amount is invented.
"""

import io

import pytest

from engine import proof
from engine.documents import (BY_VISION, LEDGER_MATCH, READ, SECOND_READ, UNREADABLE, UNREADABLE_BY_VISION, UNVERIFIED,
                              from_vision_read, read_document)
from engine.facts import UNCONFIRMED, Context, answer_facts
from tests.synthetic import staff

PNG = b"\x89PNG\r\n\x1a\n" + bytes(range(256))


def layout(line, header=None, columns=1, table=None, row=None):
    return {"line": line, "lines": 1, "header_line": header, "columns": columns, "table": table, "row": row}


def kept(key, value, label="before_value", method="second_independent_read", where=None, quote=None):
    return {"key": key, "value": value, "quote": quote or f"{key} {value}", "page": 1, "amount": None,
            "label_before_value": label == "before_value", "label_confirmed_by": label, "layout": where or layout(1),
            "confirmed_by": [method], "verification": {"method": method, "usable": True}}


def loose(key, value, reason="no ledger amount matches and the value does not stand in the second read"):
    return {"key": key, "value": value, "quote": f"{key} {value}", "page": 1, "reason": reason,
            "verification": {"method": "unverified", "usable": False}}


def voucher_read(path="voucher.png", **changes):
    """A photographed journal voucher as the vision reader returns it."""
    result = {"status": "ok", "document": {"path": str(path), "mime_type": "image/png"}, "title": "Journal voucher",
              "transcript": ["Journal voucher", "Prepared by Example Person One (U1)"],
              "fields": [kept("Journal entry", "TX-2026-0000001"), kept("Prepared by", "Example Person One (U1)"),
                         kept("Approved by", "Example Person One (U1)"), kept("Total", "10.00", method="matches_ledger"),
                         kept("Approval recorded by", "Example Person One (U1)", label=None)],          # label not confirmed
              "dropped": [loose("Approval route", "override")], "reads": []}
    result.update(changes)
    return result


def textless_pdf() -> bytes:
    from pypdf import PdfWriter

    writer, out = PdfWriter(), io.BytesIO()
    writer.add_blank_page(width=200, height=200)
    writer.write(out)
    return out.getvalue()


def test_only_what_code_cannot_read_goes_to_the_vision_reader(tmp_path):
    asked = []

    def vision(path, ledger_amounts):
        asked.append((path.name, list(ledger_amounts)))
        return voucher_read(path)

    files = {"photo.jpg": b"\xff\xd8\xff" + bytes(64), "scan.png": PNG, "scan.pdf": textless_pdf(),
             "page.html": b"<html><body><table><tr><th>Prepared by</th><td>Example Person One (U1)</td></tr></table></body></html>",
             "voucher.csv": b"Record,Journal voucher\nPrepared by,Example Person One (U1)\n"}
    for name, content in files.items():
        (tmp_path / name).write_bytes(content)
    read = {name: read_document(tmp_path / name, vision=vision, ledger_amounts=[10]) for name in files}
    assert sorted(name for name, _ in asked) == ["photo.jpg", "scan.pdf", "scan.png"] and asked[0][1] == [10]
    assert {name: d.reader for name, d in read.items()} == {
        "photo.jpg": "vision", "scan.png": "vision", "scan.pdf": "vision", "page.html": "code", "voucher.csv": "code"}
    assert all(d.status == READ for d in read.values())
    assert read_document(tmp_path / "scan.png", vision=None).status == UNREADABLE            # no reader: stays unreadable
    assert read_document(tmp_path / "scan.png", vision=lambda p, a: None).status == UNREADABLE   # no answer: the same


def test_every_vision_field_says_how_it_was_verified():
    document = from_vision_read(voucher_read())
    assert document.reader == BY_VISION and document.status == READ and document.title == "Journal voucher"
    how = {f.key: f.verification for f in document.fields}
    assert how == {"Journal entry": SECOND_READ, "Prepared by": SECOND_READ, "Approved by": SECOND_READ, "Total": LEDGER_MATCH,
                   "Approval recorded by": UNVERIFIED, "Approval route": UNVERIFIED}
    notes = {f.key: f.note for f in document.unconfirmed()}
    assert "label is only the model's reading" in notes["Approval recorded by"] and "second read" in notes["Approval route"]
    assert [f.key for f in document.trusted().fields] == ["Journal entry", "Prepared by", "Approved by", "Total"]
    assert document.summary()["unconfirmed_fields"] == 2 and document.fields[0].unit == "page"


def test_an_illegible_scan_stays_unreadable_and_nothing_is_made_up():
    blurred = {"status": "unreadable", "document": {"path": "x.jpg"}, "fields": [], "dropped": [],
               "reason": "the picture is too blurred for a reliable read (edge strength 50, needed 80); nothing was sent"}
    document = from_vision_read(blurred)
    assert document.status == UNREADABLE_BY_VISION and document.fields == [] and "too blurred" in document.note
    assert from_vision_read({"status": "not_available", "reason": "GEMINI_API_KEY is not set", "document": {}}).status == UNREADABLE
    nothing_usable = voucher_read(fields=[], dropped=[])
    assert from_vision_read(nothing_usable).status == UNREADABLE_BY_VISION


def test_rows_under_a_header_become_table_cells():
    cells = [kept("Changed by", "Example Person One (U1)", "above_value", where=layout(4, 3, 2, table=2, row=3)),
             kept("New value", "approved as U1", "above_value", where=layout(4, 3, 2, table=2, row=3)),
             kept("Changed by", "Example Person Two (U2)", "above_value", where=layout(5, 3, 2, table=2, row=4)),
             kept("New value", "rejected", "above_value", where=layout(5, 3, 2, table=2, row=4)),
             kept("Payee", "Vendor Nine", "above_value", where=layout(8, 7, 2, table=6, row=7))]      # one row only: a plain pair
    document = from_vision_read(voucher_read(fields=cells, dropped=[]))
    assert [(f.kind, f.table, f.row) for f in document.fields] == [("cell", 1, 1), ("cell", 1, 1), ("cell", 1, 2), ("cell", 1, 2), ("pair", 0, 0)]
    assert document.tables()[1][1]["Changed by"].value == "Example Person Two (U2)" and document.fields[0].locator == "1 line 4"


def test_an_unconfirmed_field_gives_no_fact_with_weight_and_no_proof_step():
    ctx = Context(staff())
    seen = from_vision_read(voucher_read())
    facts = answer_facts([("d-1", seen)], "TX-2026-0000001", ctx)
    weighty = [f for f in facts if f.type != UNCONFIRMED]
    assert {(f.label, f.verification) for f in weighty if f.type == "person_in_role"} == {
        ("Prepared by", SECOND_READ), ("Approved by", SECOND_READ)}
    shown = [f for f in facts if f.type == UNCONFIRMED]
    assert len(shown) == 2 and all(f.person_id is None and f.family == UNCONFIRMED and f.code == "unconfirmed_read" for f in shown)
    assert {f.detail["would_be"] for f in shown} == {"person_in_role", "approval_route_override"}
    assert all(f.statement.startswith("Unconfirmed vision read, no weight") for f in shown)

    # the override and the "approval recorded by" line are unconfirmed: the proof sees no route outside the workflow
    result = proof.assess("U1", [f.as_dict() for f in facts], rules=["self_approval"], free_checks={"self_approval": "refuted"},
                          person_name="Example Person One")
    assert result["level"] == 2 and result["explanation"]["outcome"] == "undecided"
    codes = {f.code for f in facts}
    assert "approval_route_override" not in codes and "approval_recorded_by_preparer" not in codes

    # the same voucher with both lines confirmed documents the override: a breach by that person (an act: level 2, not capped)
    confirmed = voucher_read(fields=voucher_read()["fields"][:4] + [kept("Approval recorded by", "Example Person One (U1)"),
                                                                     kept("Approval route", "override")], dropped=[])
    facts = answer_facts([("d-1", from_vision_read(confirmed))], "TX-2026-0000001", ctx)
    result = proof.assess("U1", [f.as_dict() for f in facts], rules=["self_approval"], free_checks={"self_approval": "refuted"},
                          person_name="Example Person One")
    assert result["level"] == 2 and proof.RATIO_BREACH in [r["name"] for r in result["ratios"]] and "'override'" in result["note"]


def test_a_misread_name_next_to_a_real_id_names_nobody():
    """Both reads of a blurred photo can agree on a wrong letter. The staff records know the name that belongs to the ID."""
    ctx = Context(staff())
    misread = voucher_read(fields=[kept("Prepared by", "Example Parson One (U1)"), kept("Approved by", "Example Person Two (U2)")], dropped=[])
    facts = answer_facts([("d-1", from_vision_read(misread))], "TX-2026-0000001", ctx)
    assert [(f.label, f.person_id) for f in facts if f.type == "person_in_role"] == [("Approved by", "U2")]
    doubt = [f for f in facts if f.type == UNCONFIRMED]
    assert len(doubt) == 1 and doubt[0].person_id is None and "the staff records list this ID as Example Person One" in doubt[0].statement


def test_by_default_only_a_vision_read_already_on_disk_is_used(tmp_path, monkeypatch):
    """The reader itself sends nothing: without a stored answer the scan stays unreadable."""
    from partners import gemini_reader
    from partners.gemini_reader import FIELDS_PROMPT, FIELDS_SCHEMA, TRANSCRIPT_PROMPT, TRANSCRIPT_SCHEMA, GeminiReader, cache_key

    def no_network(*args, **kwargs):
        raise AssertionError("reading a stored document must not send anything")

    monkeypatch.setenv("GEMINI_API_KEY", "not-a-real-key")
    reader = GeminiReader(http=no_network, cache_dir=tmp_path / "cache")
    monkeypatch.setattr(gemini_reader, "_default", reader)
    scan = tmp_path / "scan.png"
    scan.write_bytes(PNG)
    assert read_document(scan).status == UNREADABLE

    first = {"readable": True, "title": "", "fields": [{"key": "Prepared by", "value": "Example Person One (U1)",
                                                         "quote": "Prepared by Example Person One (U1)", "page": 1}]}
    reader.cache.put(cache_key(PNG, FIELDS_PROMPT, FIELDS_SCHEMA), {"model": "m", "text": __import__("json").dumps(first)})
    assert read_document(scan).status == UNREADABLE          # the second read is not on disk yet: still nothing is sent
    second = {"readable": True, "lines": ["Prepared by Example Person One (U1)"]}
    reader.cache.put(cache_key(PNG, TRANSCRIPT_PROMPT, TRANSCRIPT_SCHEMA), {"model": "m", "text": __import__("json").dumps(second)})
    document = read_document(scan)
    assert document.status == READ and document.reader == BY_VISION
    assert [(f.key, f.verification) for f in document.fields] == [("Prepared by", SECOND_READ)]
