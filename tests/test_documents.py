"""The deterministic document reader, the facts and the proof levels. Every name, ID and amount is invented."""

import io

from engine import proof
from engine.documents import READ, read_bytes, read_document
from engine.facts import Context, answer_facts, document_facts, entry_pattern_from, lookup_entries, referenced_entries
from tests.synthetic import staff

HTML = """<!doctype html>
<html><head><title>ignored</title><style>.lb{color:red}</style></head>
<body>
<div class="tb"><h1>Payee setup record</h1><div class="ref"><div class="lb">Account</div><div class="vl">ACCT-000111222</div></div></div>
<div class="fx"><div class="cell"><div class="lb">Address as keyed</div><div class="vl">None recorded</div></div>
<div class="cell"><div class="lb">First payment</div><div class="vl">TX-2026-0000007</div></div></div>
<div class="under">Wire reference <b>W-1</b> &nbsp;·&nbsp; Value date <b>2026-01-05</b></div>
<table class="kv"><tr><th>Prepared by:</th><td><div>Example Person One (U1)</div></td></tr>
<tr><th>Approved by</th><td>Example Person One (U1)</td></tr></table>
<h3>Members</h3>
<table><thead><tr><th>Name</th><th>Holding</th></tr></thead><tbody>
<tr><td>Example Person Two</td><td>100 percent</td></tr></tbody></table>
<p>Free text line.</p>
</body></html>
"""

VOUCHER = """Record,Journal voucher
Journal entry,TX-2026-0000001
Prepared by,Example Person One (U1)
Approved by,Example Person One (U1)
Approval route,override
Approval recorded by,Example Person One (U1)
Reason,None recorded

Account,Debit,Credit
Fees,10.00,
Cash,,10.00
"""

WIRE = """Record,Wire instruction
Journal entry,TX-2026-0000001
Beneficiary account,ACCT-000111222
Beneficiary name,Vendor Nine
"""

HISTORY = """Record,Change history

Changed at,Changed by,Field,Old value,New value
2026-01-05 10:00,Example Person One (U1),approval,pending,approved as U1
"""

REGISTRY = """<html><body><h1>Company registry extract</h1>
<table class="kv"><tr><th>Entity</th><td>Vendor Nine</td></tr></table>
<h3>Members</h3>
<table><thead><tr><th>Name</th><th>Holding</th></tr></thead><tbody><tr><td>Example Person Two</td><td>100 percent</td></tr></tbody></table>
</body></html>
"""

EMPTY_REGISTER = """Record,Register of disclosed outside interests
Filter,U2

Filed on,Employee,Supplier
None recorded,-,-
"""

FILLED_REGISTER = """Record,Register of disclosed outside interests
Filter,U2

Filed on,Employee,Supplier
2026-01-02,Example Person Two (U2),Vendor Nine
"""

MAIL = """<html><body><table class="kv"><tr><th>Messages found</th><td>1</td></tr></table>
<div class="msg"><table class="h"><tr><th>From:</th><td>Example Person Two (U2)</td></tr>
<tr><th>To:</th><td>Example Person One (U1)</td></tr><tr><th>Sent:</th><td>2026-01-03 09:00</td></tr></table>
<div class="b"><p>Please pay this one first.</p></div></div></body></html>
"""

ENTRIES = {
    "TX-2026-0000001": {"entry_number": "TX-2026-0000001", "source": "General", "memo": "Wire payment - Vendor Nine", "document_number": "W-1",
                        "preparer_id": "U1", "line": 3, "quote": "TX-2026-0000001,General,Wire payment - Vendor Nine", "file": "raw/ledger.csv"},
    "TX-2026-0000007": {"entry_number": "TX-2026-0000007", "source": "Payroll", "memo": "Payroll 2026-01 employee 1001", "document_number": "",
                        "preparer_id": "", "line": 9, "quote": "TX-2026-0000007,Payroll,Payroll 2026-01 employee 1001", "file": "raw/ledger.csv"},
}


def ctx(entries=ENTRIES):
    return Context(staff(), entries, entry_pattern_from("TX-2026-0000001"))


def doc(text, name):
    return read_bytes(text.encode(), name)


def test_html_reader_finds_labelled_values_key_rows_tables_and_keeps_the_source_line():
    d = doc(HTML, "payee.html")
    assert d.status == READ and d.title == "Payee setup record"
    pairs = {f.key: f for f in d.pairs()}
    assert pairs["Account"].value == "ACCT-000111222" and pairs["Account"].line == 4
    assert pairs["Address as keyed"].value == "None recorded" and pairs["First payment"].line == 6
    assert pairs["Wire reference"].value == "W-1" and pairs["Value date"].value == "2026-01-05"
    assert pairs["Prepared by"].value == "Example Person One (U1)" and pairs["Prepared by"].line == 8   # the colon is dropped
    cells = [f for f in d.fields if f.kind == "cell"]
    assert [(f.key, f.value, f.section, f.row) for f in cells] == [("Name", "Example Person Two", "Members", 1), ("Holding", "100 percent", "Members", 1)]
    assert [f.value for f in d.fields if f.kind == "text"] == ["Free text line."]
    assert all(f.quote == f.value and f.unit == "line" and f.locator == str(f.line) for f in d.fields)
    assert "color:red" not in " ".join(f.value for f in d.fields)


def test_csv_of_label_value_lines_without_a_table_is_read_as_pairs():
    d = doc(WIRE, "wire.csv")
    assert [(f.kind, f.key, f.value, f.line) for f in d.fields] == [
        ("pair", "Record", "Wire instruction", 1), ("pair", "Journal entry", "TX-2026-0000001", 2), ("pair", "Beneficiary account", "ACCT-000111222", 3),
        ("pair", "Beneficiary name", "Vendor Nine", 4)]
    assert d.title == "Wire instruction"


def test_csv_reader_quotes_the_raw_physical_line():
    d = doc(VOUCHER, "voucher.csv")
    assert d.title == "Journal voucher"
    route = d.get("approval route")
    assert route.value == "override" and route.line == 5 and route.quote == "Approval route,override"
    cells = [f for f in d.fields if f.kind == "cell"]
    assert [(f.key, f.value, f.row, f.line) for f in cells] == [("Account", "Fees", 1, 10), ("Debit", "10.00", 1, 10), ("Account", "Cash", 2, 11), ("Credit", "10.00", 2, 11)]
    assert cells[0].quote == "Fees,10.00,"


def test_what_code_cannot_read_is_reported_and_never_invented(tmp_path):
    scan = read_bytes(b"\xff\xd8\xff\xe0" + b"\x00" * 64, "receipt.jpg", "image/jpeg")
    assert scan.status.startswith("unreadable by code") and scan.fields == []
    from pypdf import PdfWriter
    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    buffer = io.BytesIO()
    writer.write(buffer)
    blank = read_bytes(buffer.getvalue(), "scan.pdf", "application/pdf")
    assert blank.status.startswith("unreadable by code") and blank.fields == []
    assert read_document(tmp_path / "gone.html").status == "file missing"
    assert document_facts(scan, "d-1", "TX-2026-0000001", ctx()) == []


def test_facts_are_read_literally_with_their_quotes():
    facts = document_facts(doc(VOUCHER, "voucher.csv"), "d-1", "TX-2026-0000001", ctx())
    by_code = {}
    for f in facts:
        by_code.setdefault(f.code, []).append(f)
    roles = {f.label for f in by_code["person_in_role"]}
    assert roles == {"Prepared by", "Approved by", "Approval recorded by"} and all(f.person_id == "U1" for f in by_code["person_in_role"])
    override = by_code["approval_route_override"][0]
    assert override.quote == "Approval route,override" and override.person_id == "U1" and override.locator == "5"
    assert {"prepared_and_approved_by_same_person", "approval_recorded_by_preparer", "no_reason_recorded"} <= set(by_code)
    assert by_code["entry_ref"][0].detail["entry"] == "TX-2026-0000001"
    assert all(f.document_id == "d-1" and f.transaction_id == "TX-2026-0000001" for f in facts)
    unknown = document_facts(doc("Record,Voucher\nPrepared by,Somebody Else (U404)\n\nA,B\n1,2\n", "v.csv"), "d-2", "TX-2026-0000001", ctx())
    assert not [f for f in unknown if f.person_id]          # an ID the staff records do not know points at nobody


def test_change_history_empty_tables_registers_and_messages():
    history = answer_facts([("d-1", doc(VOUCHER, "voucher.csv")), ("d-2", doc(HISTORY, "history.csv"))], "TX-2026-0000001", ctx())
    assert {"approval_set_by", "approval_set_by_preparer"} <= {f.code for f in history}
    empty = document_facts(doc(EMPTY_REGISTER, "register.csv"), "d-3", "TX-2026-0000001", ctx())
    assert {f.code for f in empty} >= {"empty_table", "no_disclosure_on_file"}
    assert next(f for f in empty if f.code == "no_disclosure_on_file").person_id == "U2"
    filled = document_facts(doc(FILLED_REGISTER, "register.csv"), "d-4", "TX-2026-0000001", ctx())
    assert [f.person_id for f in filled if f.code == "interest_disclosed"] == ["U2"]
    mail = document_facts(doc(MAIL, "mail.html"), "d-5", "TX-2026-0000001", ctx())
    message = next(f for f in mail if f.type == "message")
    assert message.person_id == "U2" and message.quote == "Please pay this one first." and message.detail["to"] == "Example Person One (U1)"
    assert not [f for f in mail if f.type == "person_in_role"]   # sender and addressee are not acting roles


def test_owner_named_only_by_name_is_matched_against_the_staff_records():
    facts = document_facts(doc(HTML, "registry.html"), "d-1", "TX-2026-0000001", ctx())
    owner = next(f for f in facts if f.code == "person_named_as_owner")
    assert owner.person_id == "U2" and owner.family == "identity" and owner.detail["section"] == "Members"


def test_account_first_paid_by_a_payroll_entry_belongs_to_that_employee():
    documents = [("d-1", doc(WIRE, "wire.csv")), ("d-2", doc(HTML, "payee.html"))]
    assert referenced_entries([d for _, d in documents], entry_pattern_from("TX-2026-0000001")) == {"TX-2026-0000001", "TX-2026-0000007"}
    link = next(f for f in answer_facts(documents, "TX-2026-0000001", ctx()) if f.type == "link")
    assert link.code == "counterparty_account_is_employee_account" and link.person_id == "U1" and link.quote == "TX-2026-0000007"
    kinds = [s["source_type"] for s in link.support]
    assert kinds == ["requested_document", "ledger", "free_file"] and link.support[1]["locator"] == "9" and "1001" in link.support[2]["quote"]
    # not a payroll entry of an employee: no link
    other = {**ENTRIES, "TX-2026-0000007": {**ENTRIES["TX-2026-0000007"], "source": "Accounts Payable", "memo": "Vendor Nine inv 1001"}}
    assert not [f for f in answer_facts(documents, "TX-2026-0000001", ctx(other)) if f.type == "link"]
    # the account did not receive the requested payment: no link
    assert not [f for f in answer_facts([("d-2", doc(HTML, "payee.html"))], "TX-2026-0000001", ctx()) if f.type == "link"]


def test_ledger_lookup_reads_line_and_text_from_the_file(tmp_path):
    path = tmp_path / "raw" / "ledger.csv"
    path.parent.mkdir()
    path.write_text("Entry number,Source,Memo,Preparer ID\nTX-2026-0000001,General,Wire,U1\nTX-2026-0000007,Payroll,Payroll employee 1001,\n", encoding="utf-8")
    found = lookup_entries(path, {"TX-2026-0000007", "TX-2026-0009999"}, tmp_path)
    assert set(found) == {"TX-2026-0000007"}
    entry = found["TX-2026-0000007"]
    assert entry["line"] == 3 and entry["quote"].startswith("TX-2026-0000007,Payroll") and entry["file"] == "raw/ledger.csv" and entry["source"] == "Payroll"
    assert Context(staff(), found).employee_of_entry(entry) == "U1"


def test_proof_levels_follow_the_facts():
    voucher, history, wire, payee = doc(VOUCHER, "voucher.csv"), doc(HISTORY, "history.csv"), doc(WIRE, "wire.csv"), doc(HTML, "payee.html")
    both = answer_facts([("d-1", voucher), ("d-2", history)], "TX-2026-0000001", ctx())
    no_delegation = {"rules": ["self_approval"], "free_checks": {"self_approval": proof.REFUTED}}
    # approving one's own entry outside the workflow, without a delegation, is an act: a breach by that person, level 2.
    # Nothing is refuted until a document ties the money to them.
    two = proof.assess("U1", both, person_name="Example Person One", **no_delegation)
    assert two["level"] == 2 and [s["level"] for s in two["steps"]] == [1, 2]
    assert [r["name"] for r in two["ratios"]] == [proof.RATIO_BREACH] and "an act, not a benefit" in two["note"]
    assert all(0 <= i < len(both) for s in two["steps"] for i in s["fact_indexes"])
    full = answer_facts([("d-1", voucher), ("d-2", history), ("d-3", wire), ("d-4", payee)], "TX-2026-0000001", ctx())
    four = proof.assess("U1", full, **no_delegation)
    assert four["level"] == 4 and {r["name"] for r in four["ratios"]} == {proof.RATIO_BREACH, proof.RATIO_IDENTITY, proof.RATIO_REFUTED}
    # somebody the documents do not name: the breach is documented, nothing points at them
    bystander = proof.assess("U2", both, rules=["self_approval"])
    assert bystander["level"] == 1 and [r["name"] for r in bystander["ratios"]] == [proof.RATIO_NOT_NAMED]


def test_a_person_in_a_routine_role_stays_on_the_lines():
    routine = doc("Record,Journal voucher\nEntered by,Example Person One (U1)\nApproved by,Example Person Two (U2)\n\nA,B\n1,2\n", "voucher.csv")
    facts = document_facts(routine, "d-1", "TX-2026-0000001", ctx())
    clerk = proof.assess("U1", facts, rules=["self_approval"], free_checks={"self_approval": proof.REFUTED}, person_name="Example Person One")
    assert clerk["level"] == 2 and "Capped at level 2" in clerk["note"] and [r["name"] for r in clerk["ratios"]] == [proof.RATIO_ROUTINE]


def test_a_declared_interest_blocks_level_three_and_an_undeclared_one_reaches_it():
    registry = doc(REGISTRY, "registry.html")
    declared = answer_facts([("d-1", registry), ("d-2", doc(FILLED_REGISTER, "register.csv"))], "TX-2026-0000001", ctx())
    innocent = proof.assess("U2", declared)
    assert innocent["level"] == 2 and proof.RATIO_INNOCENT in [r["name"] for r in innocent["ratios"]]
    # A tie without an act: the registry carries the employee's name, nothing is declared, and the employee appears on no
    # document of the entry. The practice API did not establish such a person: level 2 at most, nothing refuted.
    undeclared = answer_facts([("d-1", registry), ("d-2", doc(EMPTY_REGISTER, "register.csv"))], "TX-2026-0000001", ctx())
    bystander = proof.assess("U2", undeclared)
    assert bystander["level"] == 2 and bystander["explanation"]["outcome"] == proof.UNDECIDED and bystander["ratios"] == []
    assert "appears on no document of the entry" in bystander["note"]
    # The organisers' worked example has both on one person: tied to the counterparty AND acting on its entries.
    order = doc("Record,Purchase order\nRequested by,Example Person Two (U2)\n", "order.csv")
    acting = answer_facts([("d-1", registry), ("d-2", doc(EMPTY_REGISTER, "register.csv")), ("d-3", order)], "TX-2026-0000001", ctx())
    owner = proof.assess("U2", acting)
    assert owner["level"] == 4 and [s["level"] for s in owner["steps"]] == [2, 3, 4]   # no breach is documented, so no step 1
