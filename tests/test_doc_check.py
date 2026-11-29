"""The drift check: an answer whose documents differ from the ones the tool was built on must say so."""

import json
from decimal import Decimal

from engine import doc_check
from engine.documents import read_bytes

ORDER = """Record,Purchase order
No.,PO-{n}
Supplier,Vendor Nine (V-9)
Requested by,Example Person One (U1)
Payment terms,30 days

Item,Quantity,Amount
Widget,2,{amount}
"""


def order(n=1, amount="250.00", **changes):
    text = ORDER.format(n=n, amount=amount)
    for old, new in changes.items():
        text = text.replace(old.replace("_", " "), new)
    return f"doc-abc__purchase_order-{n}.csv", read_bytes(text.encode("utf-8"), f"purchase_order-{n}.csv", "text/csv")


def profile_of(*documents):
    return doc_check.build_profile(documents)


def test_the_kind_is_read_from_the_file_name_and_keeps_its_format():
    assert doc_check.kind_of("doc-3b2b__registry_extract-REG-185.html") == "registry_extract.html"
    assert doc_check.kind_of("purchase_order-31994.pdf") == "purchase_order.pdf"
    assert doc_check.kind_of("expense_receipt-9495.2.jpg") == "expense_receipt.image"
    assert doc_check.label("Line 3 total:") == "line total" and doc_check.label("Requested by ....") == "requested by"


def test_a_document_like_the_ones_before_raises_nothing():
    profile = profile_of(order(1), order(2), order(3))
    assert profile["kinds"]["purchase_order.csv"]["documents"] == 3
    assert doc_check.check_document(*order(4, "99.10"), profile) == []


def test_a_label_that_was_always_there_and_is_gone_is_reported():
    profile = profile_of(order(1), order(2), order(3))
    renamed = order(4, Requested_by="Ordered by")
    codes = {w["code"]: w for w in doc_check.check_document(*renamed, profile)}
    assert codes["missing_label"]["labels"] == ["requested by"] and codes["new_label"]["labels"] == ["ordered by"]


def test_two_documents_are_too_few_to_call_a_label_missing():
    profile = profile_of(order(1), order(2))
    assert [w["code"] for w in doc_check.check_document(*order(4, Requested_by="Ordered by"), profile)] == ["new_label"]


def test_an_unknown_kind_says_so_and_names_a_known_format_of_it():
    profile = profile_of(order(1), order(2), order(3))
    stock = ("doc-x__stock_count_sheet-7.csv", read_bytes(b"Record,Stock count sheet\nCounted by,Example Person One (U1)\n", "stock_count_sheet-7.csv", "text/csv"))
    (warning,) = doc_check.check_document(*stock, profile)
    assert warning["code"] == "unknown_kind" and "counted by" in warning["labels"]
    as_html = ("purchase_order-9.html", read_bytes(b"<html><body><h1>Purchase order</h1><table><tr><th>No.</th><td>PO-9</td></tr></table></body></html>",
                                                   "purchase_order-9.html", "text/html"))
    (other,) = doc_check.check_document(*as_html, profile)
    assert other["code"] == "unknown_kind" and "known so far only as purchase_order.csv" in other["text"]


def test_labels_that_carry_a_partys_name_are_kept_as_one_stem():
    contracts = []
    for n, party in enumerate(("Vendor Nine", "Vendor Ten", "Vendor Eleven"), start=1):
        text = f"Record,Supplier contract file\nSigned for {party}\nPricing,fixed\n".replace(f"Signed for {party}", f"Signed for {party},Example Person One")
        contracts.append((f"supplier_contract_file-{n}.csv", read_bytes(text.encode("utf-8"), f"supplier_contract_file-{n}.csv", "text/csv")))
    profile = profile_of(*contracts)
    pairs = profile["kinds"]["supplier_contract_file.csv"]["pairs"]
    assert "signed for *" in pairs and not any("vendor" in key for key in pairs)             # no party's name in the profile
    new = ("supplier_contract_file-4.csv", read_bytes(b"Record,Supplier contract file\nSigned for Vendor Twelve,Example Person Two\nPricing,fixed\n",
                                                      "supplier_contract_file-4.csv", "text/csv"))
    assert doc_check.check_document(*new, profile) == []


def test_an_answer_reports_tokens_the_staff_records_do_not_hold_and_a_missing_amount():
    profile = profile_of(order(1), order(2), order(3))
    stranger = order(5, "250.00", **{"Example_Person_One_(U1)": "Example Person Nine (U9)"})
    warnings = doc_check.check_answer("TX-1", [stranger], profile, staff_tokens={"U1", "U2"}, entry_amounts={Decimal("250.00")})
    assert [w["code"] for w in warnings] == ["unresolved_person"] and warnings[0]["tokens"] == ["U9"]
    assert doc_check.check_answer("TX-1", [order(6, "250.00")], profile, staff_tokens={"U1"}, entry_amounts={Decimal("250.00")}) == []
    other_amount = doc_check.check_answer("TX-1", [order(7, "99.10")], profile, staff_tokens={"U1"}, entry_amounts={Decimal("250.00")})
    assert [w["code"] for w in other_amount] == ["amount_not_shown"]
    # a supplier's ID has another shape than the staff's: it is not a person token
    assert doc_check.check_answer("TX-1", [order(8)], profile, staff_tokens={"U1"}, entry_amounts=()) == []


def test_a_file_that_code_cannot_read_is_named_and_nothing_else_is_said_about_it():
    profile = profile_of(order(1), order(2), order(3))
    scan = ("purchase_order-9.jpg", read_bytes(b"\xff\xd8\xff\xe0 not really a picture", "purchase_order-9.jpg", "image/jpeg"))
    (warning,) = doc_check.check_document(*scan, profile)
    assert warning["code"] == "not_read"


def test_the_committed_profile_holds_labels_only():
    profile = json.loads(doc_check.PROFILE_FILE.read_text(encoding="utf-8"))
    assert len(profile["kinds"]) >= 30
    for kind, entry in profile["kinds"].items():
        assert set(entry) == {"documents", "titles", "pairs", "columns"}
        for text in list(entry["pairs"]) + list(entry["columns"]) + entry["titles"]:
            assert not any(ch.isdigit() for ch in text), (kind, text)        # no number, so no ID, amount or date of any dataset
            assert len(text) <= 60 and text == text.lower()
