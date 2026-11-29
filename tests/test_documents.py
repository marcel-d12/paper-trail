"""The deterministic document reader, the facts and the proof levels. Every name, ID and amount is invented."""

import io
from types import SimpleNamespace

from engine import documents, proof
from engine.documents import READ, Document, Field, pdf_structure, read_bytes, read_document, read_pdf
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


# ---- PDF: pairs and cells from the layout text of a page ---------------------------------------

def page_lines(*texts, page=1):
    """The plain text lines of one PDF page, as the reader keeps them."""
    return [Field(key="text", value=text, line=n, kind="text", unit="page", locator=f"{page} line {n}", quote=text)
            for n, text in enumerate(texts, start=1)]


def as_plain(rows):
    return [" ".join(row) for row in rows]


def as_layout(rows):
    """The same page as its layout text: indented, the parts of a line several spaces apart, blank lines between."""
    return "\n\n".join("   " + "        ".join(row) for row in rows) + "\n"


REGISTRY_PAGE = [
    ("Company registry extract",),
    ("ENTITY", "Vendor Nine"),
    ("STATUS", "active"),
    ("Registered address", "1 Example Street; Example Town"),
    ("SHAREHOLDERS",),
    ("NAME", "HOLDING", "SINCE"),
    ("Example Person Two", "60 percent", "02 Jan 2020"),
    ("Example Person Three", "40 percent", "02 Jan 2020"),
    ("Officers",),
    ("NAME", "ROLE", "APPOINTED ON"),
    ("Example Person Three", "Director", "02 Jan 2020"),
]

CONTRACT_PAGE = [
    ("CUSTOMER CONTRACT FILE",),
    ("Contracts on file",),
    ("REFERENCE", "CONTRACT TYPE", "SIGNED ON", "TERM START", "TERM END", "CONTRACT VALUE"),
    ("CT-0001", "bill_and_hold", "2026-01-05", "2026-02-01", "2026-12-31", "120,000.00"),
    ("CT-0001 - bill and hold",),
    ("Storage", "At the seller's site until called off"),
    ("Reference :", "CT-0001"),
]

PAYSLIP_PAGE = [
    ("PAY TYPE", "PAID TO ACCOUNT"),
    ("regular", "ACCT-1"),
    ("EARNINGS", "DEDUCTIONS"),
    ("Regular pay", "100.00", "Tax 20.00"),
    ("NET PAY", "USD 80.00"),
]


def test_pdf_registry_page_gives_a_section_a_table_and_pairs():
    lines = page_lines(*as_plain(REGISTRY_PAGE))
    fields = pdf_structure(as_layout(REGISTRY_PAGE), lines)
    assert [(f.key, f.value) for f in fields if f.kind == "pair"] == [
        ("ENTITY", "Vendor Nine"), ("STATUS", "active"), ("Registered address", "1 Example Street; Example Town")]
    assert [(f.table, f.row, f.section, f.key, f.value) for f in fields if f.kind == "cell"] == [
        (1, 1, "SHAREHOLDERS", "NAME", "Example Person Two"), (1, 1, "SHAREHOLDERS", "HOLDING", "60 percent"), (1, 1, "SHAREHOLDERS", "SINCE", "02 Jan 2020"),
        (1, 2, "SHAREHOLDERS", "NAME", "Example Person Three"), (1, 2, "SHAREHOLDERS", "HOLDING", "40 percent"), (1, 2, "SHAREHOLDERS", "SINCE", "02 Jan 2020"),
        (2, 1, "Officers", "NAME", "Example Person Three"), (2, 1, "Officers", "ROLE", "Director"), (2, 1, "Officers", "APPOINTED ON", "02 Jan 2020")]
    assert {f.kind for f in fields} == {"pair", "cell"}                       # headings and header rows give no field of their own
    document = Document(path="", filename="extract.pdf", content_type="pdf", status=READ, fields=lines + fields)
    assert document.get("entity").value == "Vendor Nine" and document.get("status").value == "active"
    assert [row["HOLDING"].value for row in document.tables()[1]] == ["60 percent", "40 percent"]


def test_pdf_contract_table_row_is_read_as_cells_that_quote_the_whole_printed_line():
    lines = page_lines(*as_plain(CONTRACT_PAGE))
    fields = pdf_structure(as_layout(CONTRACT_PAGE), lines)
    cells = [f for f in fields if f.kind == "cell"]
    assert [(f.key, f.value) for f in cells] == [
        ("REFERENCE", "CT-0001"), ("CONTRACT TYPE", "bill_and_hold"), ("SIGNED ON", "2026-01-05"), ("TERM START", "2026-02-01"),
        ("TERM END", "2026-12-31"), ("CONTRACT VALUE", "120,000.00")]
    assert all(f.table == 1 and f.row == 1 and f.section == "Contracts on file" and f.parts == [f.value] for f in cells)
    # every derived field is cited like the text line it repeats: that line's number and locator, the whole line as quote
    assert all((f.line, f.unit, f.locator, f.quote) == (4, "page", "1 line 4", "CT-0001 bill_and_hold 2026-01-05 2026-02-01 2026-12-31 120,000.00")
               for f in cells)
    assert [(f.key, f.value, f.locator, f.quote) for f in fields if f.kind == "pair"] == [
        ("Storage", "At the seller's site until called off", "1 line 6", "Storage At the seller's site until called off"),
        ("Reference", "CT-0001", "1 line 7", "Reference : CT-0001")]              # the colon after a label is dropped
    by_plain_line = {line.locator: line.value for line in lines}
    assert all(f.quote == by_plain_line[f.locator] and f.verification == "copied_from_text" for f in fields)
    assert {f.table for f in pdf_structure(as_layout(CONTRACT_PAGE), lines, first_table=4) if f.kind == "cell"} == {4}


def test_pdf_two_column_header_with_a_value_row_and_a_row_that_does_not_fit_its_header():
    fields = pdf_structure(as_layout(PAYSLIP_PAGE), page_lines(*as_plain(PAYSLIP_PAGE)))
    # 'EARNINGS | DEDUCTIONS' is a header too, but the line below it has three parts: no cells, and the table ends
    assert [(f.kind, f.table, f.row, f.key, f.value) for f in fields] == [
        ("cell", 1, 1, "PAY TYPE", "regular"), ("cell", 1, 1, "PAID TO ACCOUNT", "ACCT-1"), ("pair", 0, 0, "NET PAY", "USD 80.00")]
    # a row with fewer parts than its header is no row; the table has ended, so the full row below it is none either
    short = [("ITEM", "QUANTITY", "PRICE"), ("Total", "USD 10.00"), ("Widget", "4", "USD 2.50")]
    assert [(f.kind, f.key, f.value) for f in pdf_structure(as_layout(short), page_lines(*as_plain(short)))] == [("pair", "Total", "USD 10.00")]
    # a left part with a digit or longer than a label is no label, and three parts without a header are nothing
    no_label = [("Line 1", "Widget"), ("x" * 61, "value"), ("Widget", "4", "USD 2.50")]
    assert pdf_structure(as_layout(no_label), page_lines(*as_plain(no_label))) == []


def test_pdf_layout_line_that_is_no_plain_line_is_ignored_and_ends_the_table():
    # two boxes side by side: the layout text prints them on one line, the plain text below each other
    plain = ["Bill to", "Vendor Nine", "Ship to", "Example Town", "ITEM QUANTITY", "Widget 4", "NAME ROLE SINCE",
             "Example Person One Director 02 Jan 2020"]
    layout = as_layout([("Bill to", "Ship to"), ("Vendor Nine", "Example Town"), ("ITEM", "QUANTITY"), ("Widget", "4"),
                        ("NAME", "ROLE", "SINCE"), ("Signed", "Stamped"), ("Example Person One", "Director", "02 Jan 2020")])
    fields = pdf_structure(layout, page_lines(*plain))
    # the header 'NAME | ROLE | SINCE' is followed by a line the plain text does not have: the line after that is no row of it
    assert [(f.kind, f.table, f.row, f.key, f.value, f.locator) for f in fields] == [
        ("cell", 1, 1, "ITEM", "Widget", "1 line 6"), ("cell", 1, 1, "QUANTITY", "4", "1 line 6")]
    assert pdf_structure("", page_lines(*plain)) == [] and pdf_structure(layout, []) == []


def test_pdf_plain_line_is_used_once_and_in_order_when_a_text_repeats():
    plain = ["Approved by Example Person One (U1)", "Wire W-1", "Approved by Example Person One (U1)"]
    layout = as_layout([("Approved by", "Example Person One (U1)")] * 3)
    fields = pdf_structure(layout, page_lines(*plain, page=2))
    assert [(f.key, f.value, f.line, f.locator) for f in fields] == [
        ("Approved by", "Example Person One (U1)", 1, "2 line 1"), ("Approved by", "Example Person One (U1)", 3, "2 line 3")]


class FakePage:
    """A PDF page as pypdf hands it out: plain text by default, the layout text on request."""

    def __init__(self, rows, layout_fails=False):
        self.rows, self.layout_fails = rows, layout_fails

    def extract_text(self, extraction_mode="plain"):
        if extraction_mode != "layout":
            return "\n".join(as_plain(self.rows)) + "\n"
        if self.layout_fails:
            raise ValueError("no layout text for this page")
        return as_layout(self.rows)


def test_read_pdf_keeps_its_text_lines_and_adds_the_structure_page_by_page(monkeypatch):
    import pypdf

    pages = [FakePage(REGISTRY_PAGE), FakePage(CONTRACT_PAGE, layout_fails=True), FakePage(CONTRACT_PAGE)]
    monkeypatch.setattr(pypdf, "PdfReader", lambda stream: SimpleNamespace(pages=pages))
    fields = read_pdf(b"%PDF-1.7 three pages")
    text = [f for f in fields if f.kind == "text"]
    assert [(f.value, f.locator) for f in text] == [(value, f"{page} line {n}") for page, rows in enumerate((REGISTRY_PAGE, CONTRACT_PAGE, CONTRACT_PAGE), start=1)
                                                    for n, value in enumerate(as_plain(rows), start=1)]
    assert all(f.key == "text" and f.unit == "page" and f.quote == f.value and f.parts == [f.value] for f in text)
    # the structure of a page stands after that page's text lines; a page without layout text keeps its text lines only
    order = [(int(f.locator.split()[0]), f.kind != "text") for f in fields]
    assert order == sorted(order) and (1, True) in order and (2, True) not in order and (3, True) in order
    # tables are numbered through the document: two on the first page, the next one on the third
    assert sorted({(f.locator.split()[0], f.table) for f in fields if f.kind == "cell"}) == [("1", 1), ("1", 2), ("3", 3)]
    document = Document(path="", filename="file.pdf", content_type="pdf", status=READ, fields=fields)
    assert document.tables()[3][0]["CONTRACT TYPE"].value == "bill_and_hold" and document.tables()[3][0]["CONTRACT TYPE"].locator == "3 line 4"


def test_derived_pdf_fields_never_make_a_scan_look_like_text(monkeypatch):
    footer = Field(key="text", value="Example record Page 1 of 1", line=1, kind="text", unit="page", locator="1 line 1")
    derived = Field(key="Example record", value="Page 1 of 1 " * 6, line=1, kind="pair", unit="page", locator="1 line 1")
    monkeypatch.setattr(documents, "read_pdf", lambda raw: [footer, derived])
    scan = read_bytes(b"%PDF-1.7 scan", "receipt.pdf", "application/pdf")
    assert scan.status == documents.UNREADABLE and scan.fields == []
    assert scan.note == "the PDF holds only 26 characters of text (Example record Page 1 of 1): a scan, it needs a vision read"
