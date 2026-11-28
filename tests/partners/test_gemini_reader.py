import json
import threading
import time
from datetime import datetime, timezone
from decimal import Decimal

import pytest

from partners import _common as common
from partners import gemini_reader as gemini
from partners._common import ApprovalRequired, NetworkError
from partners.gemini_reader import FIELDS_PROMPT, TRANSCRIPT_PROMPT, GeminiReader
from tests.partners.fakes import FakeHttp, files_under, reply

SECRET = "not-a-real-gemini-key"
LITE, PREVIEW = "gemini-3.5-flash-lite", "gemini-3-flash-preview"
SCAN = b"\x89PNG\r\n\x1a\n" + bytes(range(256)) * 4   # stands in for a scanned page; no model ever sees it

FIELDS = {"readable": True, "title": "INVOICE", "fields": [
    {"key": "Approved by", "value": "Jane Doe (U-17)", "quote": "Approved by:  Jane Doe (U-17)", "page": 1},
    {"key": "Total", "value": "EUR 1.190,00", "quote": "Total EUR 1.190,00", "page": 7},
    {"key": "Invoice no.", "value": "INV-2026-0042", "quote": "Invoice no. INV-2026-0042", "page": 1},
    {"key": "Bank", "value": "DE00 0000", "quote": "IBAN: DE99 9999", "page": 1},
    {"key": "[stamp]", "value": "PAID", "quote": "PAID 12.11.2026", "page": 1},
    {"key": "Supplier", "value": "Acme Ltd", "quote": "Supplier: Acme Ltd", "page": 1},
]}
TRANSCRIPT = {"readable": True, "lines": [
    "INVOICE", "Invoice no. INV-2026-0042", "Supplier: Acne Ltd", "Total   EUR 1.190,00",
    "APPROVED BY: Jane Doe (U-17)", "PAID 12.11.2026"]}


def said(data, **more) -> tuple:
    """A 200 answer of the API whose text is the given JSON."""
    return reply(200, {"candidates": [{"content": {"parts": [{"text": json.dumps(data)}]}, "finishReason": "STOP"}], **more})


def failed(status: int, state: str, message: str = "nope", **headers) -> tuple:
    return reply(status, {"error": {"code": status, "message": message, "status": state}}, **headers)


class Clock:
    """A clock that only moves when somebody sleeps."""

    def __init__(self, now: float = datetime(2026, 11, 28, 20, 0, tzinfo=timezone.utc).timestamp()) -> None:
        self.now = now
        self.slept: list[float] = []

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.now += seconds


@pytest.fixture
def key(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", SECRET)
    monkeypatch.setattr(gemini, "_default", None)


@pytest.fixture
def scan(tmp_path):
    path = tmp_path / "scan.png"
    path.write_bytes(SCAN)
    return path


def make(tmp_path, *answers, **options):
    http, clock = FakeHttp(*answers), options.pop("clock", None) or Clock()
    reader = GeminiReader(http=http, cache_dir=tmp_path / "gemini", clock=clock, sleep=clock.sleep, **options)
    return reader, http, clock


def models_asked(http) -> list[str]:
    return [call["url"].split("/models/")[1].split(":")[0] for call in http.calls]


def answers_on_disk(tmp_path) -> list[dict]:
    """The cached model answers (everything in the cache folder except the daily counter)."""
    return [json.loads(p.read_text()) for p in sorted((tmp_path / "gemini").glob("*.json")) if p.name != "calls-today.json"]


def by_key(items) -> dict:
    return {item["key"]: item for item in items}


# ---- the request ------------------------------------------------------------------------------

def test_request_shape_and_thinking_level_per_model():
    parts = gemini.document_parts(b"abc", "application/pdf", "Read it.")
    request = gemini.generate_request(LITE, parts, {"type": "object"})
    assert request["url"] == "https://generativelanguage.googleapis.com/v1beta/models/gemini-3.5-flash-lite:generateContent"
    assert request["headers"] == {"x-goog-api-key": "<GEMINI_API_KEY>", "Content-Type": "application/json"}
    assert request["body"] == {
        "contents": [{"parts": [{"inline_data": {"mime_type": "application/pdf", "data": "YWJj"}}, {"text": "Read it."}]}],
        "generationConfig": {"responseMimeType": "application/json", "responseJsonSchema": {"type": "object"},
                             "thinkingConfig": {"thinkingLevel": "minimal"}}}
    levels = {m: gemini.generate_request(m, parts, {})["body"]["generationConfig"]["thinkingConfig"]["thinkingLevel"]
              for m in gemini.WITH_CREDITS}
    assert levels == {PREVIEW: "minimal", LITE: "minimal", "gemini-3.8-flash": "low", "gemini-4-hydrogen": "low"}
    shown = gemini.document_parts(b"abc", "application/pdf", "Read it.", for_display=True)[0]["inline_data"]["data"]
    assert shown.startswith("<base64 of 3 bytes, sha256 ba7816bf") and "YWJj" not in shown


def test_two_reads_of_one_file_never_share_a_cache_entry():
    first = gemini.cache_key(SCAN, FIELDS_PROMPT, gemini.FIELDS_SCHEMA)
    assert first == gemini.cache_key(SCAN, FIELDS_PROMPT, gemini.FIELDS_SCHEMA)
    assert first != gemini.cache_key(SCAN, TRANSCRIPT_PROMPT, gemini.TRANSCRIPT_SCHEMA)
    assert first != gemini.cache_key(SCAN + b"x", FIELDS_PROMPT, gemini.FIELDS_SCHEMA)
    assert first.split("-")[0] == gemini.cache_key(SCAN, TRANSCRIPT_PROMPT, gemini.TRANSCRIPT_SCHEMA).split("-")[0]  # content hash


# ---- what code decides ------------------------------------------------------------------------

@pytest.mark.parametrize("value, readings", [
    ("1.234,56", ["1234.56"]), ("1,234.56", ["1234.56"]), ("EUR 1.234,56", ["1234.56"]), ("1.234,56 €", ["1234.56"]),
    ("$1,234.56", ["1234.56"]), ("(1,234.56)", ["1234.56"]), ("-12,50", ["12.50"]), ("12,50-", ["12.50"]),
    ("12'345.60", ["12345.60"]), ("12 345,60", ["12345.60"]), ("1,234,567.89", ["1234567.89"]), ("4750", ["4750"]),
    ("1.234", ["1234", "1.234"]), ("1,234", ["1234", "1.234"]), ("1.000,-", ["1000", "1.000"]),   # two readings
    ("0042", []), ("2026-0042", []), ("28.11.2026", []), ("2 x 50,00", []), ("12 2026", []), ("1.2.3", []),
    ("Jane Doe (U123)", []), ("INV-1000", []), ("1e5", []), ("", []),
])
def test_amounts_are_parsed_by_code(value, readings):
    assert [str(a) for a in gemini.amounts_of(value)] == readings


def test_ledger_match_is_to_the_cent_and_ignores_short_numbers():
    ledger = {Decimal("1190.00"), Decimal("12.00"), Decimal("5.00"), Decimal("1.23"), Decimal("1234.00")}
    assert gemini.ledger_match("EUR 1.190,00", ledger) == Decimal("1190.00")
    assert gemini.ledger_match("-1,190.00", ledger) == Decimal("1190.00")
    assert gemini.ledger_match("5,00", ledger) == Decimal("5.00")
    assert gemini.ledger_match("1.234", ledger) == Decimal("1234.00")   # the reading that the ledger bears out
    assert gemini.ledger_match("12", ledger) is None                    # two digits: could be anything
    assert gemini.ledger_match("1.190,01", ledger) is None
    assert gemini.ledger_match("Invoice 1190", ledger) is None          # not just an amount


def test_two_reads_agree_on_letters_digits_and_number_marks():
    assert gemini._compact("Total due: 4,750.00") == gemini._compact("TOTAL  DUE 4,750.00.") == "totaldue4,750.00"
    assert gemini._compact("4,750.00") != gemini._compact("47,500.0")
    assert gemini._compact("12.11.2026") != gemini._compact("1.211.2026")


# ---- (a) reading a scan -----------------------------------------------------------------------

def test_read_keeps_only_what_the_ledger_or_a_second_read_confirms(tmp_path, key, scan):
    reader, http, _ = make(tmp_path, said(FIELDS), said(TRANSCRIPT))
    result = reader.read_document(scan, ledger_amounts=[1190.00, "200.5", "not a number"], approved_by_marcel=True)

    assert result["status"] == "ok" and result["title"] == "INVOICE"
    assert result["document"]["sha256"] and result["document"]["mime_type"] == "image/png" and result["document"]["bytes"] == len(SCAN)
    kept, dropped = by_key(result["fields"]), by_key(result["dropped"])
    assert list(kept) == ["Approved by", "Total", "Invoice no.", "[stamp]"] and list(dropped) == ["Bank", "Supplier"]

    assert kept["Approved by"] == {   # the quote is the line of the second read on which label and value stand
        "key": "Approved by", "value": "Jane Doe (U-17)", "quote": "APPROVED BY: Jane Doe (U-17)", "page": 1, "amount": None,
        "label_before_value": True, "label_confirmed_by": "before_value",
        "layout": {"line": 5, "lines": 1, "header_line": None, "columns": 1, "table": None, "row": None},
        "confirmed_by": ["second_independent_read"],
        "verification": {"method": "second_independent_read", "usable": True}}
    assert kept["Total"]["confirmed_by"] == ["matches_ledger", "second_independent_read"]
    assert kept["Total"]["verification"] == {"method": "matches_ledger", "usable": True}
    assert kept["Total"]["amount"] == "1190.00" and kept["Total"]["page"] == 1   # an image has one page, whatever the model says
    assert kept["Invoice no."]["amount"] is None
    assert kept["[stamp]"]["label_before_value"] is False and kept["[stamp]"]["confirmed_by"] == ["second_independent_read"]
    assert kept["Total"]["label_before_value"] and kept["Invoice no."]["label_before_value"]

    assert dropped["Bank"]["reason"] == "the value does not stand in its own quote"
    assert dropped["Supplier"]["reason"] == "no ledger amount matches and the value does not stand in the second read"
    assert all(d["verification"] == {"method": "unverified", "usable": False} for d in result["dropped"])
    assert result["reads"] == [{"read": "fields", "model": LITE, "cached": False}, {"read": "transcript", "model": LITE, "cached": False}]

    # what left the machine: the scan and the two instructions, nothing from the ledger
    first, second = http.sent_json(0), http.sent_json(1)
    assert [p.get("text") for p in first["contents"][0]["parts"]] == [None, FIELDS_PROMPT]
    assert [p.get("text") for p in second["contents"][0]["parts"]] == [None, TRANSCRIPT_PROMPT]
    assert first["contents"][0]["parts"][0]["inline_data"]["mime_type"] == "image/png"
    assert http.calls[0]["headers"]["x-goog-api-key"] == SECRET and http.calls[0]["timeout"] == 20.0
    assert models_asked(http) == [LITE, LITE]
    assert SECRET not in files_under(tmp_path / "gemini") and SECRET not in json.dumps(result)


def test_second_call_is_served_from_disk(tmp_path, key, scan, monkeypatch):
    reader, http, _ = make(tmp_path, said(FIELDS), said(TRANSCRIPT))
    first = reader.read_document(scan, ledger_amounts=[1190], approved_by_marcel=True)
    monkeypatch.delenv("GEMINI_API_KEY")
    offline, none, _ = make(tmp_path)   # a new object, no key, no approval, no scripted answer
    again = offline.read_document(scan, ledger_amounts=[1190])
    assert again["fields"] == first["fields"] and again["dropped"] == first["dropped"]
    assert [r["cached"] for r in again["reads"]] == [True, True] and none.calls == [] and len(http.calls) == 2
    assert offline.throttle.used_today() == {LITE: 2}   # cache hits are not counted


def test_a_cached_first_read_never_answers_the_second(tmp_path, key, scan):
    reader, http, _ = make(tmp_path, said(FIELDS), said(TRANSCRIPT))
    alone = reader.read_document(scan, second_read=False, approved_by_marcel=True)
    assert alone["fields"] == [] and len(http.calls) == 1
    assert {d["reason"] for d in alone["dropped"]} >= {"no ledger amount matches and no second read was made"}
    both = reader.read_document(scan, approved_by_marcel=True)
    assert len(http.calls) == 2 and http.sent_json(1)["contents"][0]["parts"][1]["text"] == TRANSCRIPT_PROMPT
    assert [r["cached"] for r in both["reads"]] == [True, False] and len(both["fields"]) == 4


def test_no_second_read_when_the_ledger_confirms_every_field(tmp_path, key, scan):
    only_total = {"readable": True, "title": "INVOICE", "fields": [FIELDS["fields"][1]]}
    reader, http, _ = make(tmp_path, said(only_total))
    result = reader.read_document(scan, ledger_amounts=[Decimal("-1190.00")], approved_by_marcel=True)
    assert [f["confirmed_by"] for f in result["fields"]] == [["matches_ledger"]] and len(http.calls) == 1
    assert result["title"] == ""   # no second read, so the heading is not confirmed either


def test_the_model_may_answer_unreadable(tmp_path, key, scan):
    reader, http, _ = make(tmp_path, said({"readable": False, "title": "", "fields": []}))
    result = reader.read_document(scan, ledger_amounts=[1190], approved_by_marcel=True)
    assert result["status"] == "unreadable" and result["fields"] == [] and result["dropped"] == []
    assert result["verification"] == {"method": "unreadable", "usable": False}
    assert len(http.calls) == 1   # no second read of a page that cannot be read
    assert reader.read_document(scan)["status"] == "unreadable" and len(http.calls) == 1


def test_an_unreadable_second_read_leaves_only_ledger_matches(tmp_path, key, scan):
    reader, _, _ = make(tmp_path, said(FIELDS), said({"readable": False, "lines": []}))
    result = reader.read_document(scan, ledger_amounts=[1190], approved_by_marcel=True)
    assert [f["key"] for f in result["fields"]] == ["Total"] and result["fields"][0]["confirmed_by"] == ["matches_ledger"]
    assert by_key(result["dropped"])["Approved by"]["reason"].endswith("the second read calls the document not readable")


def test_a_missing_second_read_leaves_only_ledger_matches(tmp_path, key, scan):
    reader, _, _ = make(tmp_path, said(FIELDS), failed(503, "UNAVAILABLE", "overloaded"))
    result = reader.read_document(scan, ledger_amounts=[1190], approved_by_marcel=True)
    assert result["status"] == "ok" and [f["key"] for f in result["fields"]] == ["Total"]
    assert "the second read is not available (gemini-3.5-flash-lite: HTTP 503 UNAVAILABLE overloaded" in by_key(result["dropped"])["Supplier"]["reason"]


def test_malformed_fields_and_short_quotes_are_dropped(tmp_path, key, scan):
    odd = {"readable": True, "title": "", "fields": [
        "not an object", {"key": "", "value": "x", "quote": "x"}, {"key": "Qty", "value": "1", "quote": "1", "page": 1},
        {"key": "No quote", "value": "abc", "page": 1}, {"key": "Ok", "value": "Net 30", "quote": "Terms: Net 30", "page": True}]}
    reader, _, _ = make(tmp_path, said(odd), said({"readable": True, "lines": ["Qty 1", "Terms: Net 30"]}))
    result = reader.read_document(scan, approved_by_marcel=True)
    # "1" stands in any transcript, so a short value counts only with its label directly before it ("Qty 1")
    assert [(f["key"], f["label_confirmed_by"]) for f in result["fields"]] == [("Qty", "before_value"), ("Ok", None)]
    assert [d["reason"] for d in result["dropped"]] == ["a field needs a key, a value and a quote"] * 3
    lone = {"readable": True, "title": "", "fields": [{"key": "Pieces", "value": "1", "quote": "1", "page": 1}]}
    reader, _, _ = make(tmp_path / "lone", said(lone), said({"readable": True, "lines": ["Qty 1", "Terms: Net 30"]}))
    assert [d["reason"] for d in reader.read_document(scan, approved_by_marcel=True)["dropped"]] == [
        "no ledger amount matches and the value is too short for a second read to confirm without its label"]


def test_two_pairs_on_one_line_are_not_mixed_up(tmp_path, key, scan):
    """ "Prepared by: A  Approved by: B": only the label printed directly before a value belongs to it."""
    line = "Prepared by: John Roe (U-3) Approved by: Jane Doe (U-17)"
    fields = {"readable": True, "title": "", "fields": [
        {"key": "Approved by", "value": "John Roe (U-3)", "quote": line, "page": 1},     # the model paired them wrongly
        {"key": "Prepared by", "value": "John Roe (U-3)", "quote": line, "page": 1},
        {"key": "Approved by", "value": "Jane Doe (U-17)", "quote": line, "page": 1}]}
    reader, _, _ = make(tmp_path, said(fields), said({"readable": True, "lines": [line]}))
    result = reader.read_document(scan, approved_by_marcel=True)
    assert [(f["key"], f["value"], f["label_before_value"]) for f in result["fields"]] == [
        ("Approved by", "John Roe (U-3)", False), ("Prepared by", "John Roe (U-3)", True), ("Approved by", "Jane Doe (U-17)", True)]
    passed_on = [(f.key, f.value) for f in gemini.as_document(result).fields]
    assert passed_on == [("Prepared by", "John Roe (U-3)"), ("Approved by", "Jane Doe (U-17)")]


def test_a_row_of_labels_above_a_row_of_values_confirms_no_pair(tmp_path, key, scan):
    """The second read is compared line by line: a quote must not be pieced together from two lines."""
    fields = {"readable": True, "title": "Approved by Jane", "fields": [
        {"key": "Approved by", "value": "Jane Doe (U-17)", "quote": "Approved by: Jane Doe (U-17)", "page": 1},
        {"key": "Prepared by", "value": "Jane Doe (U-17)", "quote": "Jane Doe (U-17) John Roe (U-3)", "page": 1}]}
    table = {"readable": True, "lines": ["Prepared by   Approved by", "Jane Doe (U-17)   John Roe (U-3)"]}
    reader, _, _ = make(tmp_path, said(fields), said(table))
    result = reader.read_document(scan, approved_by_marcel=True)
    # the name does stand in the second read, so the values are kept; but the row under the labels does not fit
    # what the first read paired (the second label would get the second name), so no label is confirmed
    assert [(f["key"], f["label_confirmed_by"]) for f in result["fields"]] == [("Approved by", None), ("Prepared by", None)]
    assert result["dropped"] == [] and result["title"] == ""   # the heading spans two lines too
    assert gemini.as_document(result).fields == []             # nothing with a confirmed label is passed on


def test_pdf_pages_are_checked_against_the_file(tmp_path, key):
    from pypdf import PdfWriter

    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    writer.add_blank_page(width=200, height=200)
    path = tmp_path / "scan.pdf"
    with path.open("wb") as handle:
        writer.write(handle)
    fields = {"readable": True, "title": "", "fields": [
        {"key": "Name", "value": "Jane Doe", "quote": "Name: Jane Doe", "page": 2},
        {"key": "Role", "value": "Buyer", "quote": "Role: Buyer", "page": 5},
        {"key": "Site", "value": "Berlin", "quote": "Site: Berlin", "page": "1"}]}
    reader, http, _ = make(tmp_path, said(fields), said({"readable": True, "lines": ["Name: Jane Doe", "Role: Buyer", "Site: Berlin"]}))
    result = reader.read_document(path, approved_by_marcel=True)
    assert [(f["key"], f["page"]) for f in result["fields"]] == [("Name", 2), ("Role", None), ("Site", None)]
    assert http.sent_json(0)["contents"][0]["parts"][0]["inline_data"]["mime_type"] == "application/pdf"


def test_files_gemini_cannot_take_are_refused_before_any_request(tmp_path, key):
    reader, http, _ = make(tmp_path)
    (tmp_path / "scan.tiff").write_bytes(b"II*\x00")
    (tmp_path / "empty.png").write_bytes(b"")
    for name in ("scan.tiff", "empty.png", "missing.png", "notes"):
        assert reader.read_document(tmp_path / name, approved_by_marcel=True)["status"] == "not_available"
    assert http.calls == [] and reader.throttle.used_today() == {}


def test_disabled_without_key_or_when_switched_off(tmp_path, scan, monkeypatch):
    reader, http, _ = make(tmp_path)
    assert not gemini.enabled()
    for answer in (reader.read_document(scan, approved_by_marcel=True), reader.defend([{"id": "F1", "text": "x"}], approved_by_marcel=True),
                   reader.probe(approved_by_marcel=True)):
        assert answer["status"] == "not_available" and "GEMINI_API_KEY" in answer["reason"]
    monkeypatch.setenv("GEMINI_API_KEY", SECRET)
    assert gemini.enabled()
    monkeypatch.setenv("GEMINI_ENABLED", "off")
    assert not gemini.enabled() and reader.read_document(scan, approved_by_marcel=True)["status"] == "not_available"
    assert http.calls == []


def test_no_document_leaves_without_approval(tmp_path, key, scan):
    reader, http, _ = make(tmp_path)
    with pytest.raises(ApprovalRequired, match="scan.png"):
        reader.read_document(scan)
    with pytest.raises(ApprovalRequired, match="1 fact"):
        reader.defend([{"id": "F1", "text": "x"}])
    assert http.calls == [] and reader.throttle.used_today() == {}


def test_a_read_becomes_a_document_the_engine_can_use(tmp_path, key, scan):
    from engine.documents import READ, UNREADABLE

    reader, _, _ = make(tmp_path, said(FIELDS), said(TRANSCRIPT))
    result = reader.read_document(scan, ledger_amounts=[1190], approved_by_marcel=True)
    document = gemini.as_document(result, content_type="image/png")
    assert document.status == READ and document.title == "INVOICE" and document.filename == "scan.png"
    assert [f.key for f in document.fields] == ["Approved by", "Total", "Invoice no."]   # the stamp has no printed label
    assert "verification.method" in gemini.as_document.__doc__   # the caller must carry the provenance over
    approved = document.get("approved by")
    assert (approved.value, approved.quote, approved.unit, approved.locator, approved.kind, approved.verification) == (
        "Jane Doe (U-17)", "APPROVED BY: Jane Doe (U-17)", "page", "1 line 5", "pair", "second_independent_read")
    assert document.get("total").verification == "matches_ledger" and document.reader == "vision"
    everything = gemini.as_document(result, content_type="image/png", confirmed_only=False)
    loose = {f.key: f for f in everything.unconfirmed()}
    assert set(loose) == {"[stamp]", "Bank", "Supplier"} and "label is only the model's reading" in loose["[stamp]"].note
    assert everything.trusted().fields == document.fields
    assert gemini.as_document({"status": "unreadable", "document": {"path": str(scan)}, "fields": []}).status == UNREADABLE


# ---- the throttle -----------------------------------------------------------------------------

FACTS = {"accusation": "Jane Doe approved her own payment.", "facts": [
    {"id": "F1", "text": "Entry 4711 over 1,190.00 was prepared and approved by U-17."},
    {"id": "F2", "text": "No delegation covers the posting date."}]}
DEFENCE = {"explanation": "A deputy arrangement may have applied, see [F1].", "fact_ids": ["F1"], "refuting_document": "The delegation register."}


def case(number: int) -> dict:
    return {"accusation": f"case {number}", "facts": [{"id": "F1", "text": f"fact {number}"}]}


def test_calls_are_counted_per_day_before_they_are_sent(tmp_path, key):
    reader, http, clock = make(tmp_path, failed(500, "INTERNAL"), said(DEFENCE), limits={"*": (10, 3)})
    assert reader.defend(case(1), approved_by_marcel=True)["status"] == "ok"   # preview failed, flash-lite answered
    assert reader.throttle.used_today() == {PREVIEW: 1, LITE: 1}                # the failed call counts too
    stored = json.loads((tmp_path / "gemini" / "calls-today.json").read_text())
    assert stored == {"day": "2026-11-28", "calls": {PREVIEW: 1, LITE: 1}}

    again, http2, _ = make(tmp_path, said(DEFENCE), said(DEFENCE), said(DEFENCE), limits={"*": (10, 3)}, clock=clock)
    assert again.throttle.used_today() == {PREVIEW: 1, LITE: 1}                # the counter outlives the object
    assert again.defend(case(2), approved_by_marcel=True)["model"] == PREVIEW
    assert again.defend(case(3), approved_by_marcel=True)["model"] == PREVIEW   # third call of the day on this model
    assert again.defend(case(4), approved_by_marcel=True)["model"] == LITE      # preview is used up: next in the chain
    assert models_asked(http2) == [PREVIEW, PREVIEW, LITE]


def test_no_call_once_the_daily_limit_is_reached(tmp_path, key):
    reader, http, _ = make(tmp_path, said(DEFENCE), limits={"*": (10, 1)}, chains={"defend": [PREVIEW]})
    assert reader.defend(case(1), approved_by_marcel=True)["status"] == "ok"
    refused = reader.defend(case(2), approved_by_marcel=True)
    assert refused == {"status": "not_available", "partner": "gemini", "reason": f"{PREVIEW}: daily limit of 1 calls reached"}
    assert len(http.calls) == 1


def test_the_quota_day_is_the_pacific_date(tmp_path, key):
    before_midnight = datetime(2026, 11, 29, 7, 59, tzinfo=timezone.utc).timestamp()   # 23:59 on 28 Nov in California
    clock = Clock(before_midnight)
    reader, _, _ = make(tmp_path, said(DEFENCE), said(DEFENCE), limits={"*": (10, 1)}, chains={"defend": [PREVIEW]}, clock=clock)
    assert reader.throttle.day() == "2026-11-28"
    assert reader.defend(case(1), approved_by_marcel=True)["status"] == "ok"
    assert reader.defend(case(2), approved_by_marcel=True)["status"] == "not_available"
    clock.now += 120
    assert reader.throttle.day() == "2026-11-29" and reader.throttle.used_today() == {}
    assert reader.defend(case(2), approved_by_marcel=True)["status"] == "ok"


def test_the_minute_window_makes_the_next_call_wait(tmp_path, key):
    reader, http, clock = make(tmp_path, said(DEFENCE), said(DEFENCE), said(DEFENCE), limits={"*": (2, 100)}, chains={"defend": [PREVIEW]})
    reader.defend(case(1), approved_by_marcel=True)
    clock.now += 10
    reader.defend(case(2), approved_by_marcel=True)
    assert clock.slept == []
    clock.now += 5
    reader.defend(case(3), approved_by_marcel=True)   # the first call leaves the window 45 s from now
    assert clock.slept == [45.0] and len(http.calls) == 3


def test_free_tier_limits_are_the_measured_ones(tmp_path, key):
    reader, _, _ = make(tmp_path)
    assert reader.throttle.limits == {LITE: (15, 500), "*": (5, 20)}
    assert reader.chains == {"read": [LITE], "defend": [PREVIEW, LITE]}
    paid, _, _ = make(tmp_path, tier="paid")
    assert paid.chains["read"] == [PREVIEW, LITE, "gemini-3.8-flash", "gemini-4-hydrogen"] == paid.chains["defend"]


def test_tier_comes_from_the_environment(tmp_path, key, monkeypatch):
    monkeypatch.setenv("GEMINI_TIER", "paid")
    assert make(tmp_path)[0].chains["read"][0] == PREVIEW
    monkeypatch.setenv("GEMINI_TIER", "something else")
    assert make(tmp_path)[0].chains["read"] == [LITE]


def test_at_most_two_calls_at_a_time(tmp_path, key):
    running, peak, lock = 0, 0, threading.Lock()

    def slow(method, url, headers, body):
        nonlocal running, peak
        with lock:
            running += 1
            peak = max(peak, running)
        time.sleep(0.05)
        with lock:
            running -= 1
        return said(DEFENCE)

    http = FakeHttp(*[slow] * 6)
    reader = GeminiReader(http=http, cache_dir=tmp_path / "gemini", limits={"*": (100, 100)}, chains={"defend": [PREVIEW]})
    threads = [threading.Thread(target=reader.defend, args=(case(n),), kwargs={"approved_by_marcel": True}) for n in range(6)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert peak == 2 and len(http.calls) == 6 and reader.throttle.used_today() == {PREVIEW: 6}


def test_a_model_that_answers_503_is_skipped_for_the_rest_of_the_run(tmp_path, key):
    reader, http, _ = make(tmp_path, failed(503, "UNAVAILABLE", "The model is overloaded."), said(DEFENCE), said(DEFENCE))
    first = reader.defend(case(1), approved_by_marcel=True)
    assert first["status"] == "ok" and first["model"] == LITE
    assert reader.throttle.skipped == {PREVIEW: "answered 503"}
    assert reader.defend(case(2), approved_by_marcel=True)["model"] == LITE
    assert models_asked(http) == [PREVIEW, LITE, LITE]   # the overloaded model was asked exactly once


def test_a_model_that_does_not_answer_in_time_is_skipped_too(tmp_path, key):
    reader, http, _ = make(tmp_path, NetworkError("TimeoutError: timed out", timed_out=True), said(DEFENCE), said(DEFENCE))
    assert reader.defend(case(1), approved_by_marcel=True)["model"] == LITE
    assert reader.throttle.skipped == {PREVIEW: "no answer within 20 s"}
    assert reader.defend(case(2), approved_by_marcel=True)["model"] == LITE and models_asked(http) == [PREVIEW, LITE, LITE]


def test_without_a_connection_no_further_model_is_tried(tmp_path, key):
    reader, http, _ = make(tmp_path, NetworkError("gaierror: name resolution failed"))
    answer = reader.defend(case(1), approved_by_marcel=True)
    assert answer["status"] == "not_available" and answer["reason"].startswith("no connection to Gemini")
    assert len(http.calls) == 1 and reader.throttle.skipped == {} and answers_on_disk(tmp_path) == []


def test_retry_after_is_honoured_once(tmp_path, key):
    reader, http, clock = make(tmp_path, failed(429, "RESOURCE_EXHAUSTED", "slow down", Retry_After="7"), said(DEFENCE))
    answer = reader.defend(case(1), approved_by_marcel=True)
    assert answer["status"] == "ok" and answer["model"] == PREVIEW
    assert clock.slept == [7.0] and models_asked(http) == [PREVIEW, PREVIEW]
    assert reader.throttle.used_today() == {PREVIEW: 2}   # both attempts count


def test_retry_delay_in_the_error_body_is_honoured(tmp_path, key):
    busy = reply(429, {"error": {"code": 429, "status": "RESOURCE_EXHAUSTED", "message": "quota", "details": [
        {"@type": "type.googleapis.com/google.rpc.ErrorInfo"}, {"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": "3.5s"}]}})
    reader, _, clock = make(tmp_path, busy, said(DEFENCE))
    assert reader.defend(case(1), approved_by_marcel=True)["model"] == PREVIEW and clock.slept == [3.5]


def test_a_long_or_repeated_429_moves_on_to_the_next_model(tmp_path, key):
    reader, http, clock = make(tmp_path, failed(429, "RESOURCE_EXHAUSTED", "daily quota", Retry_After="3600"), said(DEFENCE))
    assert reader.defend(case(1), approved_by_marcel=True)["model"] == LITE and clock.slept == []
    busy = failed(429, "RESOURCE_EXHAUSTED", "slow down", Retry_After="1")
    reader, http, clock = make(tmp_path / "b", busy, busy, said(DEFENCE))
    assert reader.defend(case(2), approved_by_marcel=True)["model"] == LITE
    assert clock.slept == [1.0] and models_asked(http) == [PREVIEW, PREVIEW, LITE]
    assert reader.throttle.skipped == {}   # a rate limit is not an outage


@pytest.mark.parametrize("status, state", [(400, "INVALID_ARGUMENT"), (401, "UNAUTHENTICATED"), (403, "PERMISSION_DENIED")])
def test_a_wrong_request_or_key_stops_the_chain(tmp_path, key, status, state):
    reader, http, _ = make(tmp_path, failed(status, state, f"API key {SECRET} not valid"))
    answer = reader.defend(case(1), approved_by_marcel=True)
    assert answer == {"status": "not_available", "partner": "gemini", "reason": f"HTTP {status} {state} API key <redacted> not valid"}
    assert len(http.calls) == 1


@pytest.mark.parametrize("answer", [
    failed(404, "NOT_FOUND", "model not found"), failed(500, "INTERNAL"), reply(200, {"candidates": []}),
    reply(200, {"candidates": [{"content": {"parts": [{"text": "I cannot help with that."}]}}]}),
    said({"explanation": "   "}), said(["a list"]), reply(200, b"<html>"), reply(200, {"promptFeedback": {"blockReason": "OTHER"}}),
])
def test_a_useless_answer_moves_on_and_is_not_cached(tmp_path, key, answer):
    reader, http, _ = make(tmp_path, answer, said(DEFENCE))
    result = reader.defend(case(1), approved_by_marcel=True)
    assert result["status"] == "ok" and result["model"] == LITE and models_asked(http) == [PREVIEW, LITE]
    stored = answers_on_disk(tmp_path)
    assert [s["model"] for s in stored] == [LITE] and stored[0]["purpose"] == "defence"


def test_answers_wrapped_in_a_code_fence_or_thoughts_are_read(tmp_path, key):
    fenced = reply(200, {"candidates": [{"content": {"parts": [
        {"text": "thinking about 42...", "thought": True}, {"text": "```json\n" + json.dumps(DEFENCE) + "\n```"}]}}]})
    reader, _, _ = make(tmp_path, fenced)
    assert reader.defend(case(1), approved_by_marcel=True)["fact_ids"] == ["F1"]


# ---- (b) the defender -------------------------------------------------------------------------

def no_number_anywhere(value) -> bool:
    if isinstance(value, bool) or value is None or isinstance(value, str):
        return True
    if isinstance(value, (int, float)):
        return False
    return all(no_number_anywhere(v) for v in (value.values() if isinstance(value, dict) else value))


def test_defender_returns_text_and_given_fact_ids_never_a_number(tmp_path, key):
    wordy = {"explanation": "Per [F1] the 1,190.00 EUR were approved on 12.11.2026, in 3 of 4 cases (75%); [F2] may be an oversight. See F9.",
             "fact_ids": ["F1", "[F2]", "F9", "F1", 7],
             "refuting_document": "The signed delegation dated 01.11.2026 would refute this."}
    reader, http, _ = make(tmp_path, said(wordy))
    result = reader.defend(FACTS, approved_by_marcel=True)

    assert result["status"] == "ok" and result["model"] == PREVIEW and result["cached"] is False
    assert result["explanation"] == ("Per [F1] the [figure removed] EUR were approved on [figure removed], in [figure removed] of "
                                     "[figure removed] cases ([figure removed]); [F2] may be an oversight. See F[figure removed].")   # F9 was not given
    assert result["refuting_document"] == "The signed delegation dated [figure removed] would refute this."
    assert result["fact_ids"] == ["F1", "F2"] and result["unknown_fact_ids"] == ["F9"] and result["figures_removed"] is True
    assert no_number_anywhere(result)
    assert set(result) == {"status", "explanation", "refuting_document", "fact_ids", "unknown_fact_ids", "figures_removed", "model", "cached"}

    sent = http.sent_json()
    text = sent["contents"][0]["parts"][0]["text"]
    assert text.startswith(gemini.DEFENDER_PROMPT) and "Accusation: Jane Doe approved her own payment." in text
    assert "[F1] Entry 4711 over 1,190.00 was prepared and approved by U-17.\n[F2] No delegation covers the posting date." in text
    assert sent["generationConfig"]["thinkingConfig"] == {"thinkingLevel": "minimal"}
    assert sent["generationConfig"]["responseJsonSchema"] == gemini.DEFENCE_SCHEMA
    assert all(p["type"] != "number" for p in gemini.DEFENCE_SCHEMA["properties"].values())

    again = reader.defend(FACTS)   # from disk
    assert again["cached"] is True and again["explanation"] == result["explanation"] and len(http.calls) == 1


def test_defender_accepts_a_plain_list_of_facts(tmp_path, key):
    reader, http, _ = make(tmp_path, said(DEFENCE))
    result = reader.defend(FACTS["facts"], approved_by_marcel=True)
    assert result["fact_ids"] == ["F1"] and result["figures_removed"] is False
    assert "Accusation: (not stated)" in http.sent_json()["contents"][0]["parts"][0]["text"]


@pytest.mark.parametrize("facts", [
    [], {"accusation": "x", "facts": []}, [{"id": "", "text": "x"}], [{"id": "F1", "text": " "}], [{"text": "x"}],
    [{"id": "F1", "text": "a"}, {"id": "F1", "text": "b"}], None,
])
def test_defender_needs_facts_with_unique_ids(tmp_path, key, facts):
    reader, http, _ = make(tmp_path)
    assert reader.defend(facts, approved_by_marcel=True)["status"] == "not_available" and http.calls == []


def test_module_level_functions_share_one_reader(tmp_path, key, scan, monkeypatch):
    http = FakeHttp(said({"readable": False, "title": "", "fields": []}), said(DEFENCE))
    monkeypatch.setattr(common, "urllib_http", http)
    assert gemini.read_document(scan, approved_by_marcel=True)["status"] == "unreadable"
    assert gemini.defend(FACTS, approved_by_marcel=True)["status"] == "ok"
    assert gemini.reader() is gemini.reader() and gemini.reader().cache.dir == tmp_path / "cache" / "gemini"


# ---- the command line -------------------------------------------------------------------------

def test_cli_is_a_dry_run_by_default(tmp_path, key, scan, capsys):
    facts = tmp_path / "facts.json"
    facts.write_text(json.dumps(FACTS), encoding="utf-8")
    assert gemini.main(["probe"]) == 0   # the sandbox would fail the test if any of these opened a connection
    assert gemini.main(["read", str(scan), "--ledger-amount", "1190.00"]) == 0
    assert gemini.main(["defend", str(facts), "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert out.count("Dry run: nothing was sent.") == 3 and out.count("would be sent") == 4
    assert '"x-goog-api-key": "<GEMINI_API_KEY>"' in out and SECRET not in out
    assert f"<base64 of {len(SCAN)} bytes, sha256 " in out and "iVBORw0KGgo" not in out   # the scan is described, not dumped
    assert '"thinkingLevel": "minimal"' in out and "Accusation: Jane Doe approved her own payment." in out
    assert "1190.00" not in out.split("--- defence")[0]   # ledger amounts are for code, not for the model
    assert not (tmp_path / "cache" / "gemini" / "calls-today.json").exists()


def test_cli_refuses_what_it_cannot_read(tmp_path, key, capsys):
    with pytest.raises(SystemExit):
        gemini.main(["read", str(tmp_path / "missing.png")])
    assert "not a file of a supported type" in capsys.readouterr().err


def test_cli_sends_only_with_the_flag(tmp_path, key, scan, monkeypatch, capsys):
    http = FakeHttp(said({"readable": False, "title": "", "fields": []}), said(FIELDS), said(TRANSCRIPT))
    monkeypatch.setattr(common, "urllib_http", http)
    assert gemini.main(["probe", "--approved-by-marcel"]) == 0
    assert '"request_shape": "accepted"' in capsys.readouterr().out
    assert [p.get("text") for p in http.sent_json(0)["contents"][0]["parts"]] == [gemini.PROBE_PROMPT]   # no document in the probe
    assert gemini.main(["read", str(scan), "--ledger-amount", "1190.00", "--approved-by-marcel"]) == 0
    out = capsys.readouterr().out
    assert '"method": "matches_ledger"' in out and SECRET not in out and len(http.calls) == 3
    assert gemini.main(["read", str(scan), "--ledger-amount", "1190.00"]) == 0
    assert capsys.readouterr().out.count("already cached, nothing would be sent") == 2


# ---- the layout rules: which label the second read confirms -------------------------------------

def supported(fields, lines):
    return {(fields[n]["key"], fields[n]["value"]): s["label"] for n, s in gemini.confirm_against_second_read(fields, lines).items()}


def pair(key, value):
    return {"key": key, "value": value, "quote": value}


def test_a_label_on_the_line_above_confirms_its_value_and_no_other():
    fields = [pair("ADDRESS AS KEYED", "None recorded"), pair("ENTERED BY", "None recorded"), pair("FIRST PAYMENT", "TX-2026-0000007"),
              pair("ENTERED BY", "TX-2026-0000007")]                      # the last one is a wrong pairing of the first read
    lines = ["PAYEE RECORD", "ADDRESS AS KEYED", "None recorded", "FIRST PAYMENT", "TX-2026-0000007", "ENTERED BY", "None recorded"]
    assert supported(fields, lines) == {
        ("ADDRESS AS KEYED", "None recorded"): "above_value", ("ENTERED BY", "None recorded"): "above_value",
        ("FIRST PAYMENT", "TX-2026-0000007"): "above_value", ("ENTERED BY", "TX-2026-0000007"): None}   # value seen, label not


def test_a_row_of_labels_confirms_a_full_row_of_values_in_the_same_order():
    lines = ["Prepared by   Approved by", "Jane Doe (U-17)   John Roe (U-3)"]
    right = [pair("Prepared by", "Jane Doe (U-17)"), pair("Approved by", "John Roe (U-3)")]
    assert set(supported(right, lines).values()) == {"above_value"}
    swapped = [pair("Approved by", "Jane Doe (U-17)"), pair("Prepared by", "John Roe (U-3)")]
    assert set(supported(swapped, lines).values()) == {None}


def test_a_block_of_labels_confirms_full_rows_only():
    """Labels one per line, then the cells one per line. A row with an empty cell tells nothing about its columns."""
    lines = ["Account", "Debit", "Credit", "Total", "10.00", "10.00", "Fees", "10.00", "Cash", "20.00", "Old value", "New value",
             "pending", "approved"]
    fields = [pair("Account", "Total"), pair("Debit", "10.00"), pair("Credit", "10.00"),     # a full row
              pair("Account", "Fees"), pair("Account", "Cash"), pair("Credit", "20.00"),     # rows with an empty cell
              pair("Old value", "pending"), pair("New value", "approved"),
              pair("New value", "pending")]                                                 # wrong: "pending" stands under the last label
    seen = supported(fields, lines)
    assert [seen[(f["key"], f["value"])] for f in fields] == ["above_value"] * 3 + [None, None, None] + ["above_value"] * 2 + [None]


def test_a_value_wrapped_onto_the_next_line_is_found():
    fields = [pair("Requested by", "Emil Example (p-00339)")]
    assert supported(fields, ["Requested by", "Emil Example (p-", "00339)"]) == {("Requested by", "Emil Example (p-00339)"): "above_value"}
    assert supported(fields, ["Requested by Emil Example (p-", "00339)"]) == {("Requested by", "Emil Example (p-00339)"): "before_value"}
    assert supported(fields, ["Emil Example", "p-00339 and more"]) == {}        # never pieced together otherwise


def picture(tmp_path, blur: float):
    from PIL import Image, ImageDraw, ImageFilter

    image = Image.new("RGB", (900, 500), "white")
    draw = ImageDraw.Draw(image)
    for row in range(14):
        draw.text((40, 30 + row * 30), f"Approved by   Example Person {row}   amount {row * 113 + 7}.00", fill="black")
    if blur:
        image = image.resize((300, 167)).filter(ImageFilter.GaussianBlur(blur))
    path = tmp_path / f"page-{blur}.png"
    image.save(path)
    return path


def test_a_blurred_picture_is_unreadable_without_any_request(tmp_path, key):
    reader, http, _ = make(tmp_path)                                        # no answer is scripted: any request would fail the test
    result = reader.read_document(picture(tmp_path, 2.0), approved_by_marcel=True)
    assert result["status"] == "unreadable" and result["fields"] == [] and http.calls == []
    assert result["quality"]["legible"] is False and "too blurred" in result["reason"]
    assert gemini.picture_quality(picture(tmp_path, 0).read_bytes(), "image/png")["legible"] is True
    assert gemini.picture_quality(b"%PDF-1.4", "application/pdf")["edge_strength"] is None   # a PDF is not measured


def test_a_file_without_a_useful_suffix_is_recognised_by_its_content(tmp_path, key):
    path = tmp_path / "document-without-suffix"
    path.write_bytes(SCAN)
    reader, http, _ = make(tmp_path, said({"readable": False, "title": "", "fields": []}))
    assert reader.read_document(path, approved_by_marcel=True)["document"]["mime_type"] == "image/png"
