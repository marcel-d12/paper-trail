"""What the practice documents taught, as tests on synthetic inline documents. Every name, ID and amount is invented.

One block per lesson: people who are not on the ledger lines, goods past the stores, messages by fixed patterns, the
row for the supplier scheme, claims against receipts, sales without shipment, incentive margins, an override under
a delegation, stock counts; then what the exporter does with answers (subject, overrides across cases, one draft
per person, the family that learns from a clearing).
"""

from engine import proof
from engine.documents import READ, SECOND_READ, UNVERIFIED, Document, Field, read_bytes
from engine.export import build_run, merge_drafts, validate
from engine.facts import (Context, amount_of, answer_facts, classify_message, entity_ties, entry_pattern_from, labelled,
                          load_item_master, period_bounds)
from tests.synthetic import DOC_CONFIG, signal, signals_doc
from tests.test_documents import EMPTY_REGISTER, FILLED_REGISTER, REGISTRY, VOUCHER

ONE = "TX-2026-0000001"
CONFIG = {**DOC_CONFIG, "document_likelihood_ratios": {**DOC_CONFIG["document_likelihood_ratios"],
                                                         "document_refutes_innocent_explanation": 19,
                                                         "practice_api_not_established_in_same_family": 0.1},
          "likelihood_ratios": {**DOC_CONFIG["likelihood_ratios"], "20_fast_payment": 6, "25_supplier_paid_within_days": 1.5}}


def people():
    def row(person, number, name, line):
        return {"person_id": person, "employee_no": number, "name": name, "title": "Clerk", "department": "Finance",
                "file": "staff.csv", "line": line, "quote": f"{person},{number},{name},Clerk,Finance"}
    return {"U1": row("U1", "1001", "Example Person One", 2), "U2": row("U2", "1002", "Example Person Two", 3),
            "U3": row("U3", "1003", "Example Person Three", 4), "U4": row("U4", "1004", "Example Person Four", 5)}


def read(texts):
    return [(f"d-{i}", text if isinstance(text, Document) else read_bytes(text.encode(), name))
            for i, (name, text) in enumerate(texts.items(), start=1)]


def facts_of(texts, entries=None):
    return answer_facts(read(texts), ONE, Context(people(), entries or {}, entry_pattern_from(ONE)))


def answer(transaction_id, texts, memo=None):
    """One stored answer as the exporter reads it (see tests.synthetic.answer), with the four people of this file."""
    documents = [(f"d-{transaction_id}-{i}", read_bytes(text.encode(), name)) for i, (name, text) in enumerate(texts.items(), start=1)]
    facts = answer_facts(documents, transaction_id, Context(people(), {}, entry_pattern_from(transaction_id)))
    return {"transaction_id": transaction_id, "status": "ready", "unavailable": [],
            "entry": {"memo": memo, "document_number": "", "source": "Accounts Payable", "posting_date": "01/10/2026"} if memo else None,
            "documents": [{"document_id": i, "filename": d.filename, "content_type": d.content_type, "read_status": d.status,
                           "title": d.title, "fields": len(d.fields)} for i, d in documents],
            "facts": [f.as_dict() for f in facts]}


def codes(facts, person=None):
    return {f.code for f in facts if person is None or f.person_id == person}


def one(facts, code):
    return next(f for f in facts if f.code == code)


def row(result, key):
    return next(r for r in result["explanation"]["rows"] if r["key"] == key)


def ratio_names(result):
    return [r["name"] for r in result["ratios"]]


# ---- 1 and 2: the requester who accepts the delivery of their own goods order, past the stores -------------------------

ORDER = """Record,Purchase order
No.,PO-7001
Supplier,Vendor Nine (V-9)
Category,{category}
Requested by,Example Person One (U1)
Payment terms,{terms}
"""
RECEIPT = """<html><body><h1>Goods receipt and stores log extract PO-7001</h1>
<table><tr><th>Purchase order ....</th><td>PO-7001</td></tr>
<tr><th>Category ..........</th><td>{category}</td></tr>
<tr><th>Accepted by .......</th><td>{accepted}</td></tr></table>
<table><thead><tr><th>Stores log entry</th><th>Logged by</th></tr></thead>
<tbody><tr><td>{log}</td><td>{logger}</td></tr></tbody></table></body></html>"""
ONBOARDED = "Record,Change history about a ledger entry\nSupplier onboarded on,2025-02-07\nSupplier onboarded by,Example Person One (U1)\n"
VOUCHER_DATES = "Record,Accounts payable voucher\nInvoice date,2026-01-10\nSupplier,Vendor Nine (V-9)\n"
PAID = "Record,Payment run instruction\nPayment date,{paid}\nSupplier,Vendor Nine (V-9)\n"


def mails(*messages):
    blocks = "".join(f'<div class="m"><div><span>{sender}</span><span>{sent}</span></div><div>To: {to}</div>'
                     f'<div>{subject}</div><div><p>{text}</p></div></div>\n' for sender, sent, to, subject, text in messages)
    return f"<html><body><h1>Correspondence about a ledger entry</h1>\n{blocks}</body></html>"


PRESSING = ("Example Person One (U1)", "2026-01-04 11:37", "Example Person Four (U4)", "Please prioritise Vendor Nine",
            "Please prioritise Vendor Nine in the next run; the supplier is holding the next delivery.")
STORES_ASK = ("Example Person Three (U3)", "2026-01-08 13:21", "Example Person One (U1)", "Deliveries Vendor Nine",
              "No delivery from Vendor Nine has been booked through stores this month. Where is it being received?")
SIGNED_MYSELF = ("Example Person One (U1)", "2026-01-09 16:21", "Example Person Three (U3)", "Re: Deliveries Vendor Nine",
                 "Delivered direct to the line. I signed the receipts myself.")


def supplier_case(*, category="goods", accepted="Example Person One (U1)", log="None recorded", logger="-", terms="15 days",
                  paid="2026-01-11", messages=(PRESSING, STORES_ASK, SIGNED_MYSELF), onboarded=True):
    texts = {"purchase_order-1.csv": ORDER.format(category=category, terms=terms),
             "goods_receipt-1.html": RECEIPT.format(category=category, accepted=accepted, log=log, logger=logger),
             "ap_voucher-1.csv": VOUCHER_DATES, "payment_instruction-1.csv": PAID.format(paid=paid)}
    if messages:
        texts["entry_correspondence-1.html"] = mails(*messages)
    if onboarded:
        texts["entry_change_history-1.csv"] = ONBOARDED
    return facts_of(texts)


def test_dot_leaders_after_a_label_are_not_part_of_the_label():
    document = read_bytes(RECEIPT.format(category="goods", accepted="Example Person One (U1)", log="None recorded", logger="-").encode(), "r.html")
    assert document.get("Accepted by").value == "Example Person One (U1)" and document.get("accepted by").key == "Accepted by"
    assert document.get("category").value == "goods"


def test_a_requester_who_accepts_their_own_goods_past_the_stores_bypassed_the_three_way_match():
    facts = supplier_case()
    bypass = one(facts, "own_order_accepted_without_stores_log")
    assert bypass.type == "control" and bypass.person_id == "U1" and bypass.quote == "Example Person One (U1)"
    assert [s["quote"] for s in bypass.support] == ["Requested by,Example Person One (U1)", "None recorded", "goods"]   # order, stores log, category
    assert {"no_stores_log_entry", "order_accepted_by_requester", "counterparty_onboarded_by"} <= codes(facts)
    roles = {f.label for f in facts if f.type == "person_in_role" and f.person_id == "U1"}
    assert {"Requested by", "Accepted by", "Supplier onboarded by"} <= roles                               # the roles are facts


def test_services_have_no_stores_log_by_nature_and_an_unstated_category_is_not_judged():
    services = supplier_case(category="services")
    assert "own_order_accepted_without_stores_log" not in codes(services) and "no_stores_log_entry" not in codes(services)
    assert "no_stores_log_for_services" in codes(services) and "order_accepted_by_requester" in codes(services)
    unknown = supplier_case(category="-")
    assert "own_order_accepted_without_stores_log" not in codes(unknown) and one(unknown, "no_stores_log_entry").detail["category"] is None


def test_stores_that_booked_the_delivery_or_another_acceptor_are_no_bypass():
    logged = supplier_case(log="2026-01-10", logger="Example Person Three (U3)")
    assert "own_order_accepted_without_stores_log" not in codes(logged) and one(logged, "stores_log_entry_recorded").detail["logged_by"] == "U3"
    assert "order_accepted_by_requester" in codes(logged)                       # said, but it is no breach
    other = supplier_case(accepted="Example Person Three (U3)")
    assert "own_order_accepted_without_stores_log" not in codes(other) and "order_accepted_by_requester" not in codes(other)
    assert one(other, "no_stores_log_entry").type == "weakness" and one(other, "no_stores_log_entry").person_id is None


# ---- 3: messages, by fixed patterns --------------------------------------------------------------------------------

def test_a_mail_keeps_sender_addressee_date_subject_and_the_verbatim_sentence():
    document = read_bytes(mails(PRESSING, STORES_ASK).encode(), "mail.html")
    pairs = [(f.key, f.value) for f in document.fields if f.kind == "pair"]
    assert pairs[:4] == [("From", "Example Person One (U1)"), ("Sent", "2026-01-04 11:37"), ("To", "Example Person Four (U4)"),
                         ("Subject", "Please prioritise Vendor Nine")]
    assert [f.value for f in document.fields if f.kind == "text"] == [PRESSING[4], STORES_ASK[4]]
    assert all(f.line > 1 for f in document.fields if f.kind == "text")           # each sentence keeps its own line


def test_messages_are_classified_by_fixed_patterns_and_point_at_the_right_person():
    facts = supplier_case()
    pressing = one(facts, "payment_priority_requested")
    assert pressing.person_id == "U1" and pressing.quote == PRESSING[4] and pressing.detail["about"] == ["vendor nine"]
    assert pressing.detail["sender"] == "U1" and pressing.detail["addressee"] == "U4" and pressing.detail["sent"] == "2026-01-04 11:37"
    asked = one(facts, "stores_ask_where_delivery_is")
    assert asked.person_id == "U1" and asked.detail["sender"] == "U3"            # it points at the person who is asked
    assert one(facts, "receipts_signed_by_sender").person_id == "U1"


def test_routine_notices_and_look_alikes_carry_no_weight():
    routine = [("Claim EC-1 is approved and will be reimbursed in the next run.", "claim approved"),
               ("The supplier is asking when INV-1 will be paid. Which run is it in?", "payment status"),
               ("Please confirm the goods or services for 697613 were received so the invoice can be released.", "receipt confirmation requested"),
               ("You have my delegation for journal approvals from 2026-01-18 to 2026-12-24.", "delegation notice"),
               ("The amounts are as submitted.", "amounts confirmed by the claimant")]
    for text, name in routine:
        assert classify_message(None, [text])[:3] == ("routine_message", None, name)
    assert classify_message("Lunch", ["See you at noon."])[0] == "message"
    # an answer to the stores that does not say "I signed" is not an admission
    assert classify_message(None, ["Delivered direct to site. The receipt is signed and attached to the order."])[0] == "message"
    assert classify_message(None, ["One receipt total differs from the amount claimed on your latest claim."])[0] == "receipt_total_differs_from_claim"
    facts = supplier_case(messages=[("Example Person Four (U4)", "2026-01-04 09:00", "Example Person One (U1)", "Claim EC-1", routine[0][0])])
    notice = next(f for f in facts if f.type == "message")
    assert notice.code == "routine_message" and notice.detail["weighted"] is False and "no weight" in notice.statement


def test_a_message_about_another_order_is_not_about_this_entry():
    elsewhere = ("Example Person One (U1)", "2026-01-04 11:37", "Example Person Four (U4)", "Please prioritise PO-9999",
                 "Please prioritise PO-9999 in the next run; the supplier is holding the next delivery.")
    facts = supplier_case(messages=[elsewhere], onboarded=False)
    assert one(facts, "payment_priority_requested").detail["about"] == []
    result = proof.assess("U1", facts, rules=["fast_payment"], person_name="Example Person One")
    assert row(result, "goods_past_stores")["outcome"] == proof.UNDECIDED and result["level"] == 2
    own = ("Example Person One (U1)", "2026-01-04 11:37", "Example Person Four (U4)", "PO-7001", "Please prioritise PO-7001 in the next run.")
    assert one(supplier_case(messages=[own]), "payment_priority_requested").detail["about"] == ["po-7001"]


# ---- 4: the row for the supplier scheme: acts stay at level 2, a tie refutes ---------------------------------------------

SHAREHOLDER = REGISTRY.replace("Example Person Two", "Example Person One")
NOT_DECLARED = EMPTY_REGISTER.replace("U2", "U1")
DECLARED = FILLED_REGISTER.replace("U2", "U1").replace("Example Person Two", "Example Person One")


def supplier_documents(**extra):
    return {"purchase_order-1.csv": ORDER.format(category="goods", terms="15 days"),
            "goods_receipt-1.html": RECEIPT.format(category="goods", accepted="Example Person One (U1)", log="None recorded", logger="-"),
            "ap_voucher-1.csv": VOUCHER_DATES, "payment_instruction-1.csv": PAID.format(paid="2026-01-11"),
            "entry_correspondence-1.html": mails(PRESSING, STORES_ASK, SIGNED_MYSELF), "entry_change_history-1.csv": ONBOARDED, **extra}


def test_the_bypass_with_all_its_mails_is_an_act_and_stays_at_level_two():
    """The practice API did not establish anybody on an override alone: acts are told, and nothing is refuted by them."""
    result = proof.assess("U1", supplier_case(), rules=["fast_payment"], person_name="Example Person One")
    told = row(result, "goods_past_stores")
    assert told["outcome"] == proof.UNDECIDED and result["level"] == 2 and result["explanation"]["outcome"] == proof.UNDECIDED
    for said in ("accepted its delivery themselves while the stores log holds no entry", "signed the receipts themselves",
                 "asked accounts payable 1 time(s)", "the stores asked Example Person One", "took the supplier on",
                 "These are acts, not a benefit", "personnel file of Example Person One"):
        assert said in told["why"], said
    assert ratio_names(result) == [proof.RATIO_BREACH] and result["explanation"]["follow_up"] == "personnel_file"
    # with the requester's personnel file on file (and no tie found in it) nothing is left to ask for
    with_file = supplier_case() + facts_of({"personnel_file-1.csv": "Record,Personnel file\nPerson ID,U1\nHome address,1 Example Street; Town\n"})
    read = proof.assess("U1", with_file, rules=["fast_payment"], person_name="Example Person One")
    assert row(read, "goods_past_stores")["outcome"] == proof.UNDECIDED and "was compared" in row(read, "goods_past_stores")["why"]
    assert read["explanation"]["follow_up"] == "none" and read["level"] == 2


def test_the_bypass_refutes_only_together_with_an_undeclared_tie_to_the_supplier():
    tied = facts_of(supplier_documents(**{"registry_extract-1.html": SHAREHOLDER, "register-1.csv": NOT_DECLARED}))
    assert "person_named_as_owner" in codes(tied, "U1") and "no_disclosure_on_file" in codes(tied, "U1")
    result = proof.assess("U1", tied, rules=["fast_payment"], person_name="Example Person One")
    assert row(result, "goods_past_stores")["outcome"] == proof.REFUTED and row(result, "interest")["outcome"] == proof.REFUTED
    assert result["level"] == 4 and "a document ties Example Person One to the supplier" in result["steps"][2]["statement"]
    assert set(ratio_names(result)) == {proof.RATIO_BREACH, proof.RATIO_IDENTITY, proof.RATIO_REFUTED}
    # the same tie, declared: the innocent explanation holds, bypass or not
    declared = facts_of(supplier_documents(**{"registry_extract-1.html": SHAREHOLDER, "register-1.csv": DECLARED}))
    cleared = proof.assess("U1", declared, rules=["fast_payment"], person_name="Example Person One")
    assert row(cleared, "goods_past_stores")["outcome"] == proof.HOLDS and cleared["explanation"]["outcome"] == proof.HOLDS
    # a tie whose declaration cannot be checked (no register could be read) decides nothing
    unknown = facts_of(supplier_documents(**{"registry_extract-1.html": SHAREHOLDER}))
    open_ = proof.assess("U1", unknown, rules=["fast_payment"], person_name="Example Person One")
    assert row(open_, "goods_past_stores")["outcome"] == proof.UNDECIDED and open_["level"] == 2


def test_the_bypass_is_a_breach_that_no_other_row_clears_away():
    alone = supplier_case(messages=(), onboarded=False, terms="5 days")       # short terms: the early-payment row holds
    result = proof.assess("U1", alone, rules=["fast_payment"], person_name="Example Person One")
    assert row(result, "early_payment")["outcome"] == proof.HOLDS and row(result, "goods_past_stores")["outcome"] == proof.UNDECIDED
    assert result["explanation"]["outcome"] == proof.UNDECIDED and result["level"] == 2 and proof.RATIO_INNOCENT not in ratio_names(result)
    assert proof.RATIO_BREACH in ratio_names(result)
    # somebody else on the same case is cleared by the terms
    other = proof.assess("U4", alone, rules=["fast_payment"], person_name="Example Person Four")
    assert other["explanation"]["outcome"] == proof.HOLDS


def test_goods_booked_by_the_stores_and_paid_on_terms_hold_even_with_mails_and_onboarding():
    facts = supplier_case(log="2026-01-10", logger="Example Person Three (U3)", terms="5 days", paid="2026-01-14")
    result = proof.assess("U1", facts, rules=["supplier_paid_within_days"], person_name="Example Person One")
    assert row(result, "goods_past_stores")["outcome"] == proof.HOLDS and row(result, "early_payment")["outcome"] == proof.HOLDS
    assert result["level"] == 2 and proof.RATIO_BREACH not in ratio_names(result)     # pressing and onboarding are no breach
    # booked by the stores, but paid two weeks before the terms: neither cleared nor accused
    early = proof.assess("U1", supplier_case(log="2026-01-10", logger="Example Person Three (U3)"), rules=["fast_payment"])
    assert early["explanation"]["outcome"] == proof.UNDECIDED and early["level"] == 2


def test_rules_25_26_and_54_use_the_rows_they_belong_to_and_one_kind_has_no_row_yet():
    facts = supplier_case(log="2026-01-10", logger="Example Person Three (U3)", terms="5 days", paid="2026-01-14")
    for rule in ("supplier_paid_within_days", "new_supplier_paid_within_days", "fast_payment"):
        assert row(proof.assess("U4", facts, rules=[rule]), "early_payment")["outcome"] == proof.HOLDS
    assert "payroll_without_reporting_line" in proof.PAYROLL_RULES
    result = proof.assess("U4", [], rules=["split_orders_cluster"])
    assert row(result, "split_orders")["outcome"] == proof.UNDECIDED and "no row in the table yet" in row(result, "split_orders")["why"]
    assert result["level"] == 0 and result["explanation"]["outcome"] == proof.UNDECIDED
    # expenses moved into fixed assets got their row from the first answers of the final (tests/test_final_lessons.py):
    # without a document it is undecided in its own words, and still decides nothing
    result = proof.assess("U4", [], rules=["expense_moved_to_fixed_assets"])
    assert row(result, "costs_to_fixed_assets")["outcome"] == proof.UNDECIDED and "no row in the table yet" not in row(result, "costs_to_fixed_assets")["why"]
    assert result["level"] == 0 and result["explanation"]["outcome"] == proof.UNDECIDED


# ---- 5: every claim line against its receipt, which is another document ------------------------------------------------

CLAIM = """Record,Expense claim form
Claim,EC-1
Claimant,Example Person One
Person ID,U1
Later adjustments,None recorded

Line,Category,Merchant,Expense date,Claimed,Note
{lines}
"""
SLIP = """<html><body><div class="c"><div class="name">{merchant}</div><div>1 Example Street</div></div>
<table><tr><td>Receipt No.</td><td>{number}</td></tr><tr><td>Date</td><td>{date}</td></tr></table>
<table><tr><td>Tax</td><td>2.00</td></tr><tr><td>Total</td><td>{total}</td></tr></table></body></html>"""


def text_receipt(lines, name="expense_receipt-1.2.pdf"):
    """A receipt as the text layer of a PDF gives it: lines, no pairs."""
    return Document(path="", filename=name, content_type="application/pdf", status=READ,
                    fields=[Field(key="text", value=line, line=n, kind="text", unit="page", locator=f"1 line {n}", quote=line)
                            for n, line in enumerate(lines, start=1)])


def photo_receipt(total_confirmed=True):
    """A receipt as the vision reader gives it: pairs, each with how it was confirmed, and the transcript."""
    how = SECOND_READ if total_confirmed else UNVERIFIED
    pairs = [("Receipt No.", "R-3", SECOND_READ), ("Date", "January 23, 2026", SECOND_READ), ("Total", "USD 203.33", how)]
    return Document(path="", filename="expense_receipt-1.3.jpg", content_type="image/jpeg", status=READ, reader="vision",
                    fields=[Field(key=k, value=v, line=n, unit="page", locator=f"1 line {n}", quote=v, verification=m)
                            for n, (k, v, m) in enumerate(pairs, start=2)],
                    text_lines=[(1, "COURT INN"), (2, "Receipt No."), (3, "R-3")])


def test_amounts_and_labels_are_read_from_the_printed_text():
    assert str(amount_of("USD 395.63")) == "395.63" and str(amount_of("1,355,172.42")) == "1355172.42"
    assert str(amount_of("USD -17,327.04")) == "-17327.04" and amount_of("goods") is None and amount_of("") is None
    slip = text_receipt(["METRO CAB", "Receipt No. R-2", "Date 24 May 2026", "Total USD 400.84"])
    assert labelled(slip, "total").value == "USD 400.84" and labelled(slip, "total").quote == "Total USD 400.84"
    assert labelled(slip, "receipt no.", "receipt no").value == "R-2" and labelled(slip, "date").value == "24 May 2026"
    assert period_bounds("2025-Q4")[0].isoformat() == "2025-10-01" and period_bounds("2025-Q4")[1].isoformat() == "2025-12-31"
    assert period_bounds("2026-02")[1].isoformat() == "2026-02-28" and period_bounds("soon") is None


def test_a_claim_line_above_its_receipt_refutes_for_the_claimant_with_both_quotes():
    facts = facts_of({"claim_form-1.csv": CLAIM.format(lines="1,Office,Paper Shop,2026-04-02,499.20,-"),
                      "expense_receipt-1.1.html": SLIP.format(merchant="Paper Shop", number="R-1", date="2026-04-02", total="USD 395.63")})
    over = one(facts, "claim_exceeds_receipt")
    assert over.person_id == "U1" and over.quote.endswith("499.20,-") and over.detail["difference"] == "103.57"
    assert over.support[0]["quote"] == "USD 395.63" and over.support[0]["id"] == "d-2"            # the receipt is the other document
    assert "103.57 more than the receipt" in over.statement
    result = proof.assess("U1", facts, rules=["expense_claims"], person_name="Example Person One", subject_user="U1")
    assert row(result, "expense_claims")["outcome"] == proof.REFUTED and result["level"] == 3
    assert ratio_names(result) == [proof.RATIO_REFUTED]
    # the approver of the claim is not the claimant: the same facts do not refute anything for them
    approver = proof.assess("U2", facts, rules=["expense_claims"], person_name="Example Person Two", subject_user="U1")
    assert row(approver, "expense_claims")["outcome"] == proof.UNDECIDED and approver["level"] < 3


def test_a_second_claim_above_its_receipt_or_a_query_from_accounts_payable_is_a_second_source():
    first = facts_of({"claim_form-1.csv": CLAIM.format(lines="1,Office,Paper Shop,2026-04-02,499.20,-"),
                      "expense_receipt-1.1.html": SLIP.format(merchant="Paper Shop", number="R-1", date="2026-04-02", total="USD 395.63")})
    second = facts_of({"claim_form-2.csv": CLAIM.replace("EC-1", "EC-2").format(lines="1,Travel,Metro Cab,2026-05-24,496.53,-"),
                       "expense_receipt-2.1.pdf": text_receipt(["METRO CAB", "Receipt No. R-2", "Date 24 May 2026", "Total USD 400.84"])})
    for f in second:                                    # another answer: its documents have their own IDs
        f.document_id = "e-" + f.document_id
    assert one(second, "claim_exceeds_receipt").detail["receipt"] == "400.84"
    both = proof.assess("U1", first + second, rules=["expense_claims"], person_name="Example Person One", subject_user="U1")
    assert both["level"] == 4 and "the receipt of claim EC-1" in both["steps"][-1]["statement"]
    query = ("Example Person Four (U4)", "2026-10-11 14:26", "Example Person One (U1)", "Claim query",
             "One receipt total differs from the amount claimed on your latest claim. Please confirm which is right.")
    asked = facts_of({"claim_form-1.csv": CLAIM.format(lines="1,Office,Paper Shop,2026-04-02,499.20,-"),
                      "expense_receipt-1.1.html": SLIP.format(merchant="Paper Shop", number="R-1", date="2026-04-02", total="USD 395.63"),
                      "entry_correspondence-1.html": mails(query)})
    with_query = proof.assess("U1", asked, rules=["expense_claims"], person_name="Example Person One", subject_user="U1")
    assert with_query["level"] == 4 and "the query of accounts payable" in with_query["steps"][-1]["statement"]


def test_lines_that_equal_their_receipts_speak_for_the_claim_and_allowances_stay_undecided():
    lines = "1,Office,Byte Shop,2026-01-21,128.47,-\n2,Travel,Court Inn,2026-01-23,203.33,-\n3,Travel,Daily travel allowance,2026-01-09,51.63,receipt not retained; declaration on file"
    facts = facts_of({"claim_form-1.csv": CLAIM.format(lines=lines),
                      "expense_receipt-1.1.html": SLIP.format(merchant="Byte Shop", number="R-1", date="01/21/2026", total="USD 128.47"),
                      "expense_receipt-1.3.jpg": photo_receipt()})
    equal = [f for f in facts if f.code == "claim_line_matches_receipt"]
    assert [f.detail["receipt_no"] for f in equal] == ["R-1", "R-3"] and all("equal" in f.statement for f in equal)
    assert equal[1].detail["receipt_verification"] == SECOND_READ                 # the photo's total was confirmed by a second read
    bare = one(facts, "claim_line_without_receipt")
    assert bare.detail["note"] == "receipt not retained; declaration on file" and bare.type == "weakness"
    result = proof.assess("U1", facts, rules=["expense_claims"], person_name="Example Person One", subject_user="U1")
    assert row(result, "expense_claims")["outcome"] == proof.UNDECIDED and result["level"] == 2      # never cleared by it
    # the rule for the other near-threshold claims (whole amounts, several lines) uses the same row
    assert row(proof.assess("U1", facts, rules=["claims_near_threshold"], subject_user="U1"), "expense_claims")["outcome"] == proof.UNDECIDED
    assert "2 claim line(s) equal their receipts" in result["note"] and proof.RATIO_INNOCENT not in ratio_names(result)


def test_a_photo_total_nobody_confirmed_decides_nothing_and_the_line_is_not_called_unreceipted():
    lines = "1,Travel,Court Inn,2026-01-23,499.00,-"
    facts = facts_of({"claim_form-1.csv": CLAIM.format(lines=lines), "expense_receipt-1.3.jpg": photo_receipt(total_confirmed=False)})
    assert "claim_exceeds_receipt" not in codes(facts) and "claim_line_without_receipt" not in codes(facts)
    assert "not compared" in one(facts, "claim_line_receipt_unread").statement
    unreadable = Document(path="", filename="expense_receipt-1.3.jpg", content_type="image/jpeg", status="unreadable by code, needs a vision read")
    assert "claim_line_receipt_unread" in codes(facts_of({"claim_form-1.csv": CLAIM.format(lines=lines), "expense_receipt-1.3.jpg": unreadable}))


def test_a_receipt_of_another_merchant_or_day_is_not_this_lines_receipt():
    lines = "1,Office,Paper Shop,2026-04-02,499.20,-"
    other_day = facts_of({"claim_form-1.csv": CLAIM.format(lines=lines),
                          "expense_receipt-1.1.html": SLIP.format(merchant="Paper Shop", number="R-1", date="2026-04-09", total="USD 395.63")})
    other_shop = facts_of({"claim_form-1.csv": CLAIM.format(lines=lines),
                           "expense_receipt-1.1.html": SLIP.format(merchant="Ink World", number="R-1", date="2026-04-02", total="USD 395.63")})
    for facts in (other_day, other_shop):
        assert "claim_exceeds_receipt" not in codes(facts) and "claim_line_without_receipt" in codes(facts)


# ---- 6: an invoice without a shipment; a credit note that is a return ---------------------------------------------------

RELEASE = "Record,Sales order release record\nSales order,SO-1\nOrder type,{kind}\nSales representative,Example Person One (U1)\nBilling release overridden by,{overridden}\nNet order value,USD 500.00\n"
DISPATCH = "Record,Warehouse dispatch log extract\nSales order,SO-1\nOrder type,{kind}\n\nDelivery note,Shipped on\n{row}\n"
CONTRACTS = "Record,Customer contract file\nCustomer,Client Five (K-5)\n\nReference,Contract type,Term start,Term end\n{row}\n"
INVOICE = "Record,Invoice\nNo.,INV-1\nDate,2026-01-12\n"
HOLD_LIFTED = """Record,Change history about a ledger entry

Changed at,Changed by,Record,Record type,Field,Old value,New value
2026-01-12 15:06,Example Person Two (U2),TX-2026-0000001,sales,release_hold,awaiting shipment,released
"""


def sale(*, kind="goods", overridden="Example Person Two (U2)", shipped="None recorded,-", contract="CT-1,advance_billing,2022-12-03,2024-12-02",
         history=True, extra=None):
    texts = {"sales_order-1.csv": RELEASE.format(kind=kind, overridden=overridden),
             "dispatch_record-1.csv": DISPATCH.format(kind=kind, row=shipped),
             "contract_file-1.csv": CONTRACTS.format(row=contract), "customer_invoice-1.csv": INVOICE}
    if history:
        texts["entry_change_history-1.csv"] = HOLD_LIFTED
    return facts_of({**texts, **(extra or {})})


NO_CONTRACT = "None recorded,-,-,-"


def test_overriding_a_billing_hold_is_an_act_and_never_reaches_level_three():
    """The practice API established neither the person who overrode the release nor the representative."""
    facts = sale(contract=NO_CONTRACT)
    assert one(facts, "billing_release_overridden").person_id == "U2" and one(facts, "release_hold_lifted").person_id == "U2"
    assert one(facts, "no_dispatch_recorded").detail["order_type"] == "goods"
    result = proof.assess("U2", facts, rules=["sale_not_shipped_or_unpaid"], person_name="Example Person Two")
    told = row(result, "sale_without_shipment")
    assert told["outcome"] == proof.UNDECIDED and result["level"] == 2 and "act in the role" in told["why"]
    assert "overridden by Example Person Two" in told["why"] and ratio_names(result) == [proof.RATIO_BREACH]
    rep = proof.assess("U1", facts, rules=["sale_not_shipped_or_unpaid"], person_name="Example Person One")
    assert row(rep, "sale_without_shipment")["outcome"] == proof.UNDECIDED and rep["level"] == 2 and "Capped" in rep["note"]


def test_an_advance_billing_contract_explains_the_invoice_whatever_its_term_dates_say():
    expired = sale()                                             # the contract's stated term ended a year before the invoice
    assert one(expired, "contract_on_file").detail["advance_billing"] is True
    ended = one(expired, "contract_term_does_not_cover_date")
    assert ended.type == "weakness" and "does not cover the invoice date 2026-01-12" in ended.statement
    for user in ("U2", "U1"):
        result = proof.assess(user, expired, rules=["sale_not_shipped_or_unpaid"])
        assert row(result, "sale_without_shipment")["outcome"] == proof.HOLDS and result["explanation"]["outcome"] == proof.HOLDS
        assert "provides for billing before delivery" in row(result, "sale_without_shipment")["why"] and result["level"] == 2
    in_force = sale(contract="CT-1,advance_billing,2025-12-03,2026-12-02")
    assert "contract_covers_date" in codes(in_force) and "contract_term_does_not_cover_date" not in codes(in_force)
    assert row(proof.assess("U2", in_force, rules=["sale_not_shipped_or_unpaid"]), "sale_without_shipment")["outcome"] == proof.HOLDS
    # a contract of another type says nothing about billing before delivery
    framework = sale(contract="CT-1,framework,2025-12-03,2026-12-02")
    assert row(proof.assess("U2", framework, rules=["sale_not_shipped_or_unpaid"]), "sale_without_shipment")["outcome"] == proof.UNDECIDED


def test_a_delivery_note_explains_the_invoice_except_at_the_period_end():
    shipped = sale(shipped="DN-7,2026-01-12", overridden="None recorded", history=False, contract=NO_CONTRACT)
    assert one(shipped, "dispatch_recorded").detail["delivery_note"] == "DN-7"
    assert row(proof.assess("U1", shipped, rules=["sale_not_shipped_or_unpaid"]), "sale_without_shipment")["outcome"] == proof.HOLDS
    year_end = proof.assess("U4", shipped, rules=["year_end_outlier_invoice"])
    assert row(year_end, "sale_without_shipment")["outcome"] == proof.UNDECIDED and "following period" in row(year_end, "sale_without_shipment")["why"]


def test_services_are_not_dispatched_and_nobody_named_means_nobody_pointed_at():
    services = sale(kind="services", contract=NO_CONTRACT)
    assert one(services, "no_dispatch_recorded").detail["order_type"] == "services"
    assert "not on file" in row(proof.assess("U2", services, rules=["sale_not_shipped_or_unpaid"]), "sale_without_shipment")["why"]
    nobody = sale(overridden="None recorded", history=False, contract=NO_CONTRACT)
    result = proof.assess("U1", nobody, rules=["sale_not_shipped_or_unpaid"], person_name="Example Person One")
    assert row(result, "sale_without_shipment")["outcome"] == proof.UNDECIDED and "no document names who" in row(result, "sale_without_shipment")["why"]


CREDIT = "Record,Credit note\nNo.,CN-1\nDate,2026-01-12\nCustomer invoice,INV-1\nReason,{reason}\n"


def ledger_entry(*accounts):
    lines = [{"line": n, "account": account, "debit": debit, "credit": credit, "quote": f"{ONE},{n},{account},{debit},{credit}"}
             for n, (account, debit, credit) in enumerate(accounts, start=2)]
    return {ONE: {"entry_number": ONE, "source": "Sales", "memo": "Client Five credit note CN-1", "document_number": "CN-1",
                  "posting_date": "01/12/2026", "line": 2, "quote": lines[0]["quote"], "file": "raw/ledger.csv", "lines": lines}}


def test_a_credit_note_for_returned_goods_that_the_ledger_books_back_into_stock_is_a_return():
    back = ledger_entry(("SALES 001 Product sales", "100.00", ""), ("AR 001 Receivables", "", "100.00"),
                        ("INVENTORY 001 Inventory", "40.00", ""), ("COGS 001 Cost of goods sold", "", "40.00"))
    facts = facts_of({"credit_note-1.csv": CREDIT.format(reason="goods returned")}, entries=back)
    returned = one(facts, "credit_note_is_return")
    assert returned.quote == "Reason,goods returned" and returned.support[0]["source_type"] == "ledger"
    assert returned.support[0]["locator"] == "4" and "INVENTORY 001 Inventory" in returned.support[0]["quote"]
    assert row(proof.assess("U1", facts, rules=["credit_after_year_end"]), "credit_note")["outcome"] == proof.HOLDS
    # the same reason without goods coming back, or another reason, settles nothing
    only_revenue = ledger_entry(("SALES 001 Product sales", "100.00", ""), ("AR 001 Receivables", "", "100.00"))
    for reason, entries in (("goods returned", only_revenue), ("price adjustment agreed", back)):
        facts = facts_of({"credit_note-1.csv": CREDIT.format(reason=reason)}, entries=entries)
        assert "credit_note_is_return" not in codes(facts) and "credit_note_reason" in codes(facts)
        assert row(proof.assess("U1", facts, rules=["credit_after_year_end"]), "credit_note")["outcome"] == proof.UNDECIDED


# ---- 7: incentive statements ------------------------------------------------------------------------------------------

INCENTIVE = """Record,Incentive statement with credited invoices
Employee,Example Person One
Person ID,U1

Period,Prior year booked,Target,Booked,Payout,Credited after the period,Clawback due
{period},900.00,1000.00,{booked},40.00,{credited},{clawback}
"""


def test_a_target_met_by_less_than_this_one_invoice_is_a_lead_on_the_representative_and_never_proof():
    statement = INCENTIVE.format(period="2026-Q1", booked="1100.00", credited="0.00", clawback="0.00")
    facts = sale(shipped="DN-7,2026-01-12", overridden="None recorded", history=False, contract=NO_CONTRACT,
                 extra={"incentive_statement-1.csv": statement})
    told = one(facts, "incentive_statement")
    assert told.person_id == "U1" and told.detail["margin"] == "100.00" and told.detail["clawback_due"] == "0.00"
    lead = one(facts, "target_met_only_through_this_invoice")
    assert lead.type == "weakness" and lead.person_id == "U1" and lead.support[0]["quote"].endswith("USD 500.00")
    assert "margin of 100.00 is smaller than this one invoice (500.00" in lead.statement
    result = proof.assess("U1", facts, rules=["sale_not_shipped_or_unpaid"], person_name="Example Person One")
    assert row(result, "sale_without_shipment")["outcome"] == proof.UNDECIDED and result["level"] == 2
    assert proof.RATIO_BREACH not in ratio_names(result) and proof.RATIO_REFUTED not in ratio_names(result)
    # a wide margin, or an invoice outside the statement's period, is no lead
    wide = INCENTIVE.format(period="2026-Q1", booked="1900.00", credited="0.00", clawback="0.00")
    other_period = INCENTIVE.format(period="2025-Q4", booked="1100.00", credited="0.00", clawback="0.00")
    for text in (wide, other_period):
        assert "target_met_only_through_this_invoice" not in codes(sale(shipped="DN-7,2026-01-12", extra={"incentive_statement-1.csv": text}))


def test_invoices_credited_after_the_period_are_set_against_the_margin_and_the_clawback():
    harmless = facts_of({"credit_note-1.csv": CREDIT.format(reason="service credit agreed"),
                         "incentive_statement-1.csv": INCENTIVE.format(period="2025-Q4", booked="1500.00", credited="50.00", clawback="0.00")})
    fact = one(harmless, "target_met_without_credited_invoices")
    assert "stays met by 450.00 without it; clawback due 0.00" in fact.statement
    assert row(proof.assess("U2", harmless, rules=["credit_after_year_end"]), "credit_note")["outcome"] == proof.HOLDS
    needed = facts_of({"credit_note-1.csv": CREDIT.format(reason="service credit agreed"),
                       "incentive_statement-1.csv": INCENTIVE.format(period="2025-Q4", booked="1030.00", credited="50.00", clawback="0.00")})
    assert one(needed, "target_met_only_with_credited_invoices").type == "weakness"
    result = proof.assess("U1", needed, rules=["credit_after_year_end"], person_name="Example Person One")
    assert row(result, "credit_note")["outcome"] == proof.UNDECIDED and result["level"] < 3


# ---- 8: an override under a delegation -----------------------------------------------------------------------------------

SETUP = "Record,Payee setup record\nAccount,ACCT-000111222\nPayee name as keyed,Payee Seven\nAccount entered on that payment by,Example Person One (U1)\n"


def test_a_delegation_does_not_clear_a_delegate_who_approved_their_own_payment_outside_the_workflow():
    voucher = VOUCHER.replace("Journal entry,", "Purpose,Wire payment - Payee Seven per agreement\nJournal entry,", 1)
    facts = facts_of({"journal_voucher-1.csv": voucher, "payee_setup-1.csv": SETUP})
    assert {"approval_route_override", "payee_account_entered_by", "agreement_referred_to_not_on_file"} <= codes(facts)
    assert "none of the 2 documents behind the entry is that agreement" in one(facts, "agreement_referred_to_not_on_file").statement
    result = proof.assess("U1", facts, rules=["self_approval", "payee_not_in_master"], person_name="Example Person One",
                          free_checks={"self_approval": proof.HOLDS, "payee_not_in_master": proof.REFUTED})
    held = row(result, "self_approval")
    assert held["outcome"] == proof.UNDECIDED and result["explanation"]["outcome"] == proof.UNDECIDED and result["level"] == 2
    for said in ("a written delegation covers the posting date", "'override'", "entered the payee's account themselves",
                 "no agreement is among the documents"):
        assert said in held["why"], said
    assert proof.RATIO_INNOCENT not in ratio_names(result) and proof.RATIO_REFUTED not in ratio_names(result)
    # somebody else on the case, who did not override anything, is still covered by the delegation
    other = proof.assess("U2", facts, rules=["self_approval"], free_checks={"self_approval": proof.HOLDS})
    assert row(other, "self_approval")["outcome"] == proof.HOLDS
    # an agreement among the documents: nothing is said to be missing
    with_contract = facts_of({"journal_voucher-1.csv": voucher, "payee_setup-1.csv": SETUP,
                              "contract_file-1.csv": "Record,Supplier contract file\n\nReference,Contract type\nC-1,service agreement\n"})
    assert "agreement_referred_to_not_on_file" not in codes(with_contract)


def test_the_override_under_a_delegation_is_offered_as_a_calibration_probe_on_the_practice_case_only():
    voucher = VOUCHER.replace("TX-2026-0000001", "TX-0004")
    signals = [signal("10_self_approval", "TX-0004", "U1", "Payee Seven", exonerated=1, exoneration="delegation covers the date"),
               signal("12_payee_not_in_master", "TX-0004", "U1", "Payee Seven", exoneration="the payee is in no master record")]
    asked = [{"ts": "t", "case": "practice", "event": "sent", "transaction_id": "TX-0004", "reason": "r", "expected": None}]
    answers = [answer("TX-0004", {"journal_voucher-1.csv": voucher, "payee_setup-1.csv": SETUP}, "Wire payment - Payee Seven")]
    doc = signals_doc()
    doc["signals"] = signals
    for dataset, expected in (("practice", 1), ("final", 0)):
        run, notes = build_run(dataset=dataset, signals_doc=doc, config=CONFIG, staff=people(), relations=[], request_ledger=asked,
                               currency="EUR", generated_at="2026-01-01T10:00:00+0100", answers=answers)
        link = next(l for l in run["person_case_links"] if l["person_id"] == "U1")
        assert link["status"] == "candidate" and link["proof_level"] == 2 and "delegation" in link["proof_note"]
        assert len(notes["probe_drafts"]) == expected and notes["accusation_drafts"] == []
    assert notes["probe_drafts"] == []


# ---- what the practice API confirmed: an approval in another person's name, and a payee keyed under a wrong address ----

FORGED = """Record,Journal voucher
Journal entry,TX-2026-0000001
Prepared by,Example Person One (U1)
Approved by,Example Person Two (U2)
Approval route,override
Approval recorded by,Example Person One (U1)
"""
FORGED_HISTORY = """Record,Change history about a ledger entry

Changed at,Changed by,Record,Record type,Field,Old value,New value
2026-01-17 10:09,Example Person One (U1),TX-2026-0000001,manual_journals,approval,pending,approved as U2
"""
PAYEE_KEYED = ("Record,Payee setup record\nAccount,ACCT-000111222\nPayee name as keyed,Payee Seven\nAddress as keyed,{address}\n"
               "Account entered on that payment by,Example Person One (U1)\n")
PAYEE_REGISTRY = "Record,Company registry extract\nEntity,Payee Seven\nRegistered address,214 Larch Street; Harlow Bay\n"


def test_an_approval_recorded_by_the_preparer_in_another_persons_name_is_a_contradiction_and_refutes():
    facts = facts_of({"journal_voucher-1.csv": FORGED, "entry_change_history-1.csv": FORGED_HISTORY})
    forged = [f for f in facts if f.code == "approval_recorded_in_anothers_name"]
    assert len(forged) == 2 and all(f.person_id == "U1" and f.detail["approver"] == "U2" for f in forged)       # voucher and change history
    assert "names Example Person Two as approver, but the approval was recorded by Example Person One" in forged[0].statement
    preparer = proof.assess("U1", facts, rules=["payee_not_in_master"], person_name="Example Person One")
    assert row(preparer, "self_approval")["outcome"] == proof.REFUTED and preparer["level"] == 3
    assert "the named approver did not approve it" in preparer["steps"][-1]["statement"]
    # the person whose name stands on the approval is the trap: the same record clears them
    named = proof.assess("U2", facts, rules=["payee_not_in_master"], person_name="Example Person Two")
    assert named["explanation"]["outcome"] == proof.HOLDS and "did not approve this entry" in named["note"]
    assert proof.RATIO_INNOCENT in ratio_names(named) and named["level"] == 2
    # the innocent contrast: approving one's own entry by override, recorded as oneself, under a delegation
    own = proof.assess("U1", facts_of({"journal_voucher-1.csv": VOUCHER}), rules=["self_approval"],
                       free_checks={"self_approval": proof.HOLDS}, person_name="Example Person One")
    assert "approval_recorded_in_anothers_name" not in codes(facts_of({"journal_voucher-1.csv": VOUCHER}))
    assert row(own, "self_approval")["outcome"] == proof.UNDECIDED and own["level"] == 2


def test_a_payee_keyed_under_an_address_that_is_not_the_companys_refutes_for_whoever_entered_the_account():
    wrong = facts_of({"payee_setup-1.csv": PAYEE_KEYED.format(address="9681 Rowan Avenue; Wexcombe"), "registry_extract-1.csv": PAYEE_REGISTRY})
    differs = one(wrong, "payee_address_differs_from_registry")
    assert differs.person_id == "U1" and differs.quote.endswith("9681 Rowan Avenue; Wexcombe")
    assert differs.support[0]["quote"].endswith("214 Larch Street; Harlow Bay") and differs.support[0]["id"] == "d-2"    # both documents quoted
    result = proof.assess("U1", wrong, rules=["payee_not_in_master"], person_name="Example Person One")
    assert row(result, "payee_not_in_master")["outcome"] == proof.REFUTED and result["level"] == 3
    # both contradictions together are two sources on different documents
    both = facts_of({"journal_voucher-1.csv": FORGED, "entry_change_history-1.csv": FORGED_HISTORY,
                     "payee_setup-1.csv": PAYEE_KEYED.format(address="9681 Rowan Avenue; Wexcombe"), "registry_extract-1.csv": PAYEE_REGISTRY})
    assert proof.assess("U1", both, rules=["payee_not_in_master"], person_name="Example Person One")["level"] == 4
    # the same address, punctuation aside, is no contradiction: setting up and paying a payee is an act, and stays at level 2
    right = facts_of({"payee_setup-1.csv": PAYEE_KEYED.format(address='"214 Larch Street, Harlow Bay"'), "registry_extract-1.csv": PAYEE_REGISTRY})
    assert "payee_address_matches_registry" in codes(right) and "payee_address_differs_from_registry" not in codes(right)
    same = proof.assess("U1", right, rules=["payee_not_in_master"], person_name="Example Person One")
    assert row(same, "payee_not_in_master")["outcome"] == proof.UNDECIDED and same["level"] == 2
    # no registry extract on file: nothing to compare with, nothing said
    assert not [f for f in facts_of({"payee_setup-1.csv": PAYEE_KEYED.format(address="9681 Rowan Avenue; Wexcombe")})
                if f.code.startswith("payee_address")]
    # a registry extract as the text layer of a PDF gives it: capitals, the value on the same line or on the line below
    for lines in (["REGISTRAR OF COMPANIES", "REGISTERED ADDRESS   214 Larch Street; Harlow Bay"],
                  ["Registered address:", "214 Larch Street; Harlow Bay"]):
        pdf = text_receipt(lines, name="registry_extract-1.pdf")
        assert labelled(pdf, "registered address").value == "214 Larch Street; Harlow Bay"
        from_pdf = facts_of({"payee_setup-1.csv": PAYEE_KEYED.format(address="9681 Rowan Avenue; Wexcombe"), "registry_extract-1.pdf": pdf})
        assert one(from_pdf, "payee_address_differs_from_registry").detail["registered"] == "214 Larch Street; Harlow Bay"
    # a payee without any address and without a registry extract: said, with who entered the account, and nothing refuted by it
    bare = facts_of({"payee_setup-1.csv": PAYEE_KEYED.format(address="None recorded")})
    assert one(bare, "payee_without_address_or_registry").person_id == "U1"
    alone = proof.assess("U1", bare, rules=["payee_not_in_master"], person_name="Example Person One")
    assert row(alone, "payee_not_in_master")["outcome"] == proof.UNDECIDED and alone["level"] == 2


def test_a_missed_target_means_no_incentive_rested_on_the_credited_invoices():
    facts = facts_of({"credit_note-1.csv": CREDIT.format(reason="service credit agreed"),
                      "incentive_statement-1.csv": INCENTIVE.format(period="2025-Q4", booked="900.00", credited="50.00", clawback="0.00")})
    fact = one(facts, "target_met_without_credited_invoices")
    assert fact.detail["target_missed"] is True and "missed by 100.00 even with the 50.00" in fact.statement
    assert "target_met_only_with_credited_invoices" not in codes(facts)
    assert row(proof.assess("U2", facts, rules=["credit_after_year_end"]), "credit_note")["outcome"] == proof.HOLDS


def test_every_table_of_a_csv_record_is_read_not_only_the_first():
    text = ("Record,Change history about a ledger entry\nJournal entry,TX-2026-0000001\n\n"
            "Changed at,Changed by,Record,Record type,Field,Old value,New value\n"
            "2026-01-05 14:10,Example Person Two (U2),U1,people,payroll_bank_ref,-,ACCT-000111222\n\n"
            "HR actions on the employee record\nHR action,Effective on,Reference\nrehire,2026-01-15,HR-9\n")
    document = read_bytes(text.encode(), "entry_change_history-1.csv")
    assert [(f.table, f.row, f.key, f.value) for f in document.fields if f.table == 2] == [
        (2, 1, "HR action", "rehire"), (2, 1, "Effective on", "2026-01-15"), (2, 1, "Reference", "HR-9")]
    second = next(f for f in document.fields if f.table == 2)
    assert second.section == "HR actions on the employee record" and second.line == 9 and second.quote == "rehire,2026-01-15,HR-9"
    assert len(document.tables()[1]) == 1 and len(document.tables()[2]) == 1                    # the first table is unchanged
    assert "rehire_recorded" in codes(facts_of({"entry_change_history-1.csv": text}))


# ---- a supplier's bank details changed by a notice: whose account is the new one, and who filed the notice? ---------------

NOTICE_HISTORY = """Record,Change history about a ledger entry
Journal entry,TX-2026-0000001

Changed at,Changed by,Record,Record type,Field,Old value,New value
2026-01-22 10:40,Example Person One (U1),V-9,vendors,bank_notice,-,ACCT-000785719
"""
NOTICES = """Record,Supplier bank detail change notices
Supplier ID,{supplier_id}
Supplier,{supplier}

Effective on,New remittance account,Reason given
{row}
"""
MASTER = """Record,Supplier master data
Number,V-9

Supplier ID,Name,Remittance account
V-9,Vendor Nine Ltd,ACCT-000812073
"""
PAID_TO = ("Record,Payment run instruction\nJournal entry,TX-2026-0000001\nSupplier,Vendor Nine Ltd (V-9)\n"
           "Beneficiary account,{account}\n")
CONFIRMED = ("Record,Bank payment confirmation\nAccount holder,Our Own Company Inc\nDebited account,ACCT-000124220\n"
             "Beneficiary name,Vendor Nine Ltd\nBeneficiary account,{account}\n")
HOLDER = "Record,Bank details on file\nAccount,{account}\nAccount holder,{holder}\n"
CHANGED_BANK = ("Example Person One (U1)", "2026-02-09 15:51", "Example Person Four (U4)", "Bank details Vendor Nine Ltd",
                "The supplier has changed bank. The notice is on the supplier record; please use it for the reissued invoices.")
REISSUED = ("Example Person One (U1)", "2026-10-30 17:01", "Example Person Four (U4)", "Reissued invoice Vendor Nine Ltd",
            "The supplier has reissued an invoice under a new number for the second part of the order. Please process it against the same order.")


def diverted(*, holder="Private Person", account="ACCT-000785719", history=True, mail=(), with_holder=True, **extra):
    texts = {"vendor_change_history-1.csv": NOTICES.format(supplier_id="V-9", supplier="Vendor Nine Ltd",
                                                           row="2026-01-22,ACCT-000785719,supplier notified new bank details"),
             "vendor_master-1.csv": MASTER, "payment_instruction-1.csv": PAID_TO.format(account=account),
             "payment_confirmation-1.csv": CONFIRMED.format(account=account), **extra}
    if history:
        texts["entry_change_history-1.csv"] = NOTICE_HISTORY
    if with_holder:
        texts["account_holder-1.csv"] = HOLDER.format(account=account, holder=holder)
    if mail:
        texts["entry_correspondence-1.html"] = mails(*mail)
    return facts_of(texts)


def test_a_bank_notice_to_an_account_the_supplier_does_not_hold_is_carried_by_whoever_filed_it():
    facts = diverted()
    filed = one(facts, "bank_notice_filed_by")
    assert filed.type == "register" and filed.person_id == "U1" and filed.detail["account"] == "ACCT-000785719"      # an act, no more
    foreign = one(facts, "new_account_not_held_by_supplier")
    assert foreign.quote == "Account holder,Private Person" and "not by the supplier" in foreign.statement
    assert [x["quote"] for x in foreign.support] == ["2026-01-22,ACCT-000785719,supplier notified new bank details", "Supplier,Vendor Nine Ltd"]
    breach = one(facts, "bank_notice_to_account_of_another")
    assert breach.type == "control" and breach.person_id == "U1" and "names 'Private Person' as its holder" in breach.statement
    assert "payment_to_other_account" in codes(facts)
    result = proof.assess("U1", facts, rules=["duplicate_payment", "invoice_repeats_amount"], person_name="Example Person One")
    assert row(result, "bank_details_changed")["outcome"] == proof.REFUTED and result["level"] == 3   # act and contradiction: one source
    assert set(ratio_names(result)) == {proof.RATIO_BREACH, proof.RATIO_REFUTED}
    # whoever entered or paid the invoices followed the notice: on the lines, nothing refuted for them
    clerk = proof.assess("U4", facts, rules=["duplicate_payment"], person_name="Example Person Four")
    assert row(clerk, "bank_details_changed")["outcome"] == proof.UNDECIDED and "filed by Example Person One" in row(clerk, "bank_details_changed")["why"]
    assert row(clerk, "duplicate_payment")["outcome"] == proof.UNDECIDED and clerk["level"] <= 1 and proof.RATIO_BREACH not in ratio_names(clerk)


def test_the_mail_that_points_accounts_payable_to_the_notice_is_the_second_source():
    assert classify_message(None, [CHANGED_BANK[4]])[0] == "bank_change_pointed_out"
    assert classify_message(None, [REISSUED[4]])[0] == "reissued_invoice_pushed"
    assert classify_message(None, ["My bank details have changed. The signed form is attached."])[:3] == ("routine_message", None, "bank details notice")
    result = proof.assess("U1", diverted(mail=[CHANGED_BANK, REISSUED]), rules=["invoice_repeats_amount"], person_name="Example Person One")
    assert result["level"] == 4 and "the correspondence" in result["steps"][-1]["statement"]
    assert "told accounts payable that the supplier had changed bank" in result["steps"][-2]["statement"]


def test_a_new_account_the_supplier_itself_holds_is_a_real_bank_change():
    genuine = diverted(holder="Vendor Nine Limited")                      # legal form and case aside, the supplier itself
    assert "new_account_held_by_supplier" in codes(genuine) and "bank_notice_to_account_of_another" not in codes(genuine)
    filer = proof.assess("U1", genuine, rules=["invoice_repeats_amount"], person_name="Example Person One")
    assert row(filer, "bank_details_changed")["outcome"] == proof.HOLDS and row(filer, "duplicate_payment")["outcome"] == proof.HOLDS
    assert filer["explanation"]["outcome"] == proof.HOLDS and proof.RATIO_BREACH not in ratio_names(filer)       # filing it was no breach
    # the bank row answers only its own question: with another row of the case still open it clears nobody
    with_stock = genuine + facts_of({"stock_count_sheet-1.csv": COUNT})
    assert proof.assess("U1", with_stock, rules=["inventory_adjustment"], person_name="Example Person One")["explanation"]["outcome"] == proof.UNDECIDED


def test_without_the_holder_record_or_the_filer_nothing_is_refuted():
    no_holder = diverted(with_holder=False)             # what the payment order calls the beneficiary is not the holder
    assert not [f for f in no_holder if f.code.startswith("new_account") or f.code == "bank_notice_to_account_of_another"]
    result = proof.assess("U1", no_holder, rules=["duplicate_payment"], person_name="Example Person One")
    assert row(result, "bank_details_changed")["outcome"] == proof.UNDECIDED and result["level"] == 2 and proof.RATIO_BREACH not in ratio_names(result)
    nobody = diverted(history=False)                    # the holder is not the supplier, but no document says who filed the notice
    assert "new_account_not_held_by_supplier" in codes(nobody) and "bank_notice_to_account_of_another" not in codes(nobody)
    left = proof.assess("U4", nobody, rules=["duplicate_payment"], person_name="Example Person Four")
    assert row(left, "bank_details_changed")["outcome"] == proof.UNDECIDED and "No document names who filed the notice" in row(left, "bank_details_changed")["why"]
    # an honest repeat: no notice at all, the money went to the account of the master data: the row does not even appear
    honest = facts_of({"vendor_change_history-1.csv": NOTICES.format(supplier_id="V-9", supplier="Vendor Nine Ltd", row="None recorded,-,-"),
                       "vendor_master-1.csv": MASTER, "payment_instruction-1.csv": PAID_TO.format(account="ACCT-000812073"),
                       "account_holder-1.csv": HOLDER.format(account="ACCT-000812073", holder="Vendor Nine Ltd")})
    cleared = proof.assess("U4", honest, rules=["invoice_repeats_amount"], person_name="Example Person Four")
    assert [r["key"] for r in cleared["explanation"]["rows"]] == ["duplicate_payment"] and cleared["explanation"]["outcome"] == proof.HOLDS
    assert "paid_account_held_by_supplier" in codes(honest)
    # "paid to the account of the master data" is not "paid to the supplier" when the bank names somebody else as its holder
    poisoned = facts_of({"vendor_master-1.csv": MASTER, "payment_instruction-1.csv": PAID_TO.format(account="ACCT-000812073"),
                         "account_holder-1.csv": HOLDER.format(account="ACCT-000812073", holder="Private Person")})
    assert {"payment_to_suppliers_own_account", "paid_account_not_held_by_supplier"} <= codes(poisoned)
    open_ = proof.assess("U4", poisoned, rules=["invoice_repeats_amount"], person_name="Example Person Four")
    assert open_["explanation"]["outcome"] == proof.UNDECIDED and "not the supplier's own" in row(open_, "duplicate_payment")["why"]


def test_one_account_on_the_notices_of_two_suppliers_is_found_across_answers_and_counts_suppliers_not_answers():
    from engine.facts import notice_accounts_across_answers
    ctx = Context(people(), {}, entry_pattern_from(ONE))
    notice = lambda supplier_id, supplier: read_bytes(NOTICES.format(
        supplier_id=supplier_id, supplier=supplier, row="2026-01-22,ACCT-000785719,supplier notified new bank details").encode(), "vendor_change_history.csv")
    history = read_bytes(NOTICE_HISTORY.encode(), "entry_change_history.csv")
    same_supplier = [("TX-1", [("a", notice("V-9", "Vendor Nine Ltd")), ("h", history)]), ("TX-2", [("b", notice("V-9", "Vendor Nine Ltd"))])]
    assert notice_accounts_across_answers(same_supplier, ctx) == {}                       # one supplier in two answers is one notice
    two = [("TX-1", [("a", notice("V-9", "Vendor Nine Ltd")), ("h", history)]),
           ("TX-2", [("b", notice("V-7", "Vendor Seven Co")), ("h2", read_bytes(NOTICE_HISTORY.replace("V-9", "V-7").encode(), "entry_change_history.csv"))])]
    found = notice_accounts_across_answers(two, ctx)
    assert set(found) == {"TX-1", "TX-2"}
    fact = found["TX-1"][0]
    assert fact.code == "same_account_on_notices_of_two_suppliers" and fact.person_id == "U1" and fact.detail["same_filer"] is True
    assert "Vendor Nine Ltd and on that of Vendor Seven Co" in fact.statement and fact.support[0]["transaction_id"] == "TX-2"
    # with that fact the filer stands at level 4 without any mail
    result = proof.assess("U1", diverted() + found["TX-1"], rules=["invoice_repeats_amount"], person_name="Example Person One")
    assert result["level"] == 4 and "the same account on another supplier's notice" in result["steps"][-1]["statement"]


# ---- 9: stock count sheets --------------------------------------------------------------------------------------------

COUNT = """Record,Stock count sheet
Count,SC-1
Counted by,Example Person Two (U2)
Net variance,USD -90.00

Item,Description,Book quantity,Counted quantity,Unit cost,Variance
A-1,Bolt,10,10,1.00,0.00
A-2,Bearing,50,40,10.00,-100.00
A-3,Washer,5,15,1.00,10.00
"""


def test_a_stock_count_sheet_names_the_item_that_carries_the_variance_and_who_counted_and_decides_nothing():
    facts = facts_of({"stock_count_sheet-1.csv": COUNT})
    variance = one(facts, "stock_count_variance")
    assert variance.detail == {"item": "A-2", "item_variance": "-100.00", "net_variance": "-90.00", "lines_with_variance": 2,
                               "lines": 3, "counted_by": "U2"}
    assert variance.quote.startswith("A-2,Bearing") and "counted by Example Person Two" in variance.statement
    assert variance.person_id is None and variance.type == "weakness"
    # the journal that booked the count is not "a later adjustment" of anything
    named = facts_of({"stock_count_sheet-1.csv": COUNT.replace("Count,SC-1", "Count,SC-1\nAdjustment journal,TX-2026-0000001")})
    assert "later_adjustment_recorded" not in codes(named)
    result = proof.assess("U2", facts, rules=["inventory_adjustment"], person_name="Example Person Two")
    assert row(result, "stock_count")["outcome"] == proof.UNDECIDED and "movements of that item" in row(result, "stock_count")["why"]
    assert result["level"] == 2 and "movements of that item" in result["note"] and proof.RATIO_BREACH not in ratio_names(result)
    assert "'Counted by' in Stock count sheet" in result["note"]                 # why level 2: a document names them, no more


# ---- the exporter: what an answer belongs to, and what one person did in several cases --------------------------------

def build(signals, answers, *, dataset="t", asked=None, extra_ledger=()):
    doc = signals_doc()
    doc["report"]["rules"] += [{"rule": rule, "criterion": "c", "exoneration": "e", "kind": "cash_out", "expect": "the order",
                                "standard": "ISA 240", "status": "ok"}
                               for rule in ("20_fast_payment", "25_supplier_paid_within_days", "12_payee_not_in_master")]
    doc["signals"] = signals
    ledger = asked or [{"ts": "t", "case": dataset, "event": "sent", "transaction_id": a["transaction_id"], "reason": "r", "expected": None}
                       for a in answers]
    return build_run(dataset=dataset, signals_doc=doc, config=CONFIG, staff=people(), relations=[], request_ledger=ledger + list(extra_ledger),
                     currency="EUR", generated_at="2026-01-01T10:00:00+0100", synthetic=True, answers=answers)


SHORT_TERMS = {"purchase_order-1.csv": "Record,Purchase order\nNo.,PO-1001\nCategory,goods\nPayment terms,5 days\n"}


def test_an_answer_belongs_to_the_subject_its_entry_names_not_only_to_the_entry_a_rule_cites():
    signals = [signal("25_supplier_paid_within_days", "TX-0001", "U4", "Vendor One"),
               signal("25_supplier_paid_within_days", "TX-0011", "U4", "Vendor Eleven"),
               signal("20_fast_payment", "TX-0021", "U4", "Vendor Twenty")]
    run, notes = build(signals, [answer("TX-0099", SHORT_TERMS, "Vendor One inv 4711"), answer("TX-0098", SHORT_TERMS, "Vendor Unknown inv 1")])
    assert validate(run) == []
    one_case = next(c for c in run["cases"] if c["title"].startswith("Vendor One"))
    assert notes["answer_cases"] == {"TX-0099": [one_case["case_id"]], "TX-0098": []}
    assert one_case["queue"] == "cleared" and notes["cases"][one_case["case_id"]]["requested_entries"] == ["TX-0099"]
    link = next(l for l in run["person_case_links"] if l["case_id"] == one_case["case_id"])
    assert link["status"] == "cleared" and "payment terms of 5 days" in link["cleared_reason"]
    assert "TX-0001" not in [r["transaction_id"] for r in run["next_requests"]]                 # a cleared case leaves the queue
    # "Vendor One" is not "Vendor Eleven", and a name inside another word is no match
    assert notes["cases"][next(c["case_id"] for c in run["cases"] if c["title"].startswith("Vendor Eleven"))]["requested_entries"] == []
    # the answer nobody's case holds stays visible, with what its documents say by themselves
    orphan = notes["answers_without_case"][0]
    assert orphan["transaction_id"] == "TX-0098" and orphan["entry"] == "Vendor Unknown inv 1" and "no rule flagged" in orphan["why"]


def test_a_clearing_by_contract_terms_lowers_the_siblings_paid_within_days_as_a_rule_but_not_rule_twenty():
    def family_after(rule):
        signals = [signal(rule, "TX-0001", "U4", "Vendor One"), signal(rule, "TX-0011", "U4", "Vendor Eleven")]
        run, notes = build(signals, [answer("TX-0001", SHORT_TERMS, "Vendor One inv 1")])
        sibling = next(l for l in run["person_case_links"] if l["status"] == "candidate")
        return [r for r in sibling["suspicion"]["likelihood_ratios"] if r["name"].startswith("family_evidence")], notes["families"][0]
    moved, family = family_after("25_supplier_paid_within_days")
    assert len(moved) == 1 and moved[0]["ratio"] < 1 and family["evidence"] == "0 confirmed, 1 cleared"
    assert family["cleared_by"] == {"the contract terms are short: the supplier is simply paid on time": 1}
    # rule 20: the terms clear that one supplier for a reason of its own. With no case of the kind confirmed that counts
    # half, so the unread sibling is lowered less than by a clearing that applies to it too
    half, family = family_after("20_fast_payment")
    assert [r["name"] for r in half] == ["family_evidence_1_cleared_for_own_reason_none_confirmed"] and moved[0]["ratio"] < half[0]["ratio"] < 1
    assert family["evidence"] == "0 confirmed, 1 cleared (1 for a reason of its own)" and family["own_reason_weight"] == 0.5


def test_a_case_without_anybody_on_the_staff_list_is_still_cleared_by_its_documents():
    signals = [signal("25_supplier_paid_within_days", "TX-0001", "U9", "Vendor One")]            # U9 is not in the staff records
    run, notes = build(signals, [answer("TX-0001", SHORT_TERMS, "Vendor One inv 1")])
    assert validate(run) == [] and run["cases"][0]["queue"] == "cleared" and run["next_requests"] == []
    assert notes["cases"][run["cases"][0]["case_id"]]["status"] == "cleared"


def test_a_person_the_documents_point_at_gets_a_link_and_the_one_on_the_ledger_line_stays_on_the_lines():
    signals = [signal("20_fast_payment", "TX-0001", "U4", "Vendor Nine", amount=900.0)]
    texts = supplier_documents(**{"approval_record-1.csv": "Record,Approval record\nApproved by,Example Person Four (U4)\n"})
    run, notes = build(signals, [answer("TX-0001", texts, "Vendor Nine inv 1")])
    assert validate(run) == []
    links = {l["person_id"]: l for l in run["person_case_links"]}
    assert set(links) == {"U1", "U4"}                                   # the stores supervisor who only asked gets no link
    found = links["U1"]                                                 # on no ledger line: the documents made this link
    assert found["proof_level"] == 2 and found["status"] == "candidate" and "These are acts, not a benefit" in found["proof_note"]
    assert "document_control_breach_by_person" in [r["name"] for r in found["suspicion"]["likelihood_ratios"]]
    assert links["U4"]["proof_level"] == 2 and links["U4"]["status"] == "candidate"
    assert "named only in a routine role" in links["U4"]["proof_note"] and "'Approved by' in Approval record" in links["U4"]["proof_note"]
    assert notes["accusation_drafts"] == []
    quoted = {e["source"]["quote"] for e in run["evidence"] if e["case_id"] == found["case_id"]}
    assert {"None recorded", PRESSING[4], STORES_ASK[4]} <= quoted                              # verbatim, from the files
    # with the undeclared tie on another document the same person is ready, and the draft cites the entry we hold first
    tied = supplier_documents(**{"registry_extract-1.html": SHAREHOLDER, "register-1.csv": NOT_DECLARED})
    run, notes = build(signals + [signal("20_fast_payment", "TX-0002", "U4", "Vendor Nine", amount=5000.0)],
                       [answer("TX-0077", tied, "Vendor Nine inv 77")])
    link = next(l for l in run["person_case_links"] if l["person_id"] == "U1")
    assert validate(run) == [] and link["proof_level"] == 4 and link["status"] == "ready_to_accuse"
    [draft] = notes["accusation_drafts"]
    assert draft["name"] == "Example Person One" and draft["transaction_ids"] == ["TX-0077", "TX-0002", "TX-0001"]


def test_overrides_in_two_cases_are_two_acts_and_nobody_becomes_ready():
    voucher = """<html><body><h1>Accounts payable voucher</h1><table>
<tr><th>Journal entry</th><td>{entry}</td></tr><tr><th>Duplicate check result</th><td>overridden</td></tr>
<tr><th>Duplicate check overridden by</th><td>Example Person One (U1)</td></tr></table></body></html>"""
    signals = [signal("21_duplicate_payment", "TX-0001", "U2", "Vendor One", amount=300.0),
               signal("21_duplicate_payment", "TX-0011", "U2", "Vendor Eleven", amount=200.0)]
    answers = [answer("TX-0001", {"ap_voucher-1.html": voucher.format(entry="TX-0001")}, "Vendor One inv 1"),
               answer("TX-0011", {"ap_voucher-2.html": voucher.format(entry="TX-0011")}, "Vendor Eleven inv 9")]
    run, notes = build(signals, answers)
    mine = [l for l in run["person_case_links"] if l["person_id"] == "U1"]
    assert validate(run) == [] and len(mine) == 2 and all(l["proof_level"] == 2 and l["status"] == "candidate" for l in mine)
    assert all("act in the role" in l["proof_note"] for l in mine) and notes["accusation_drafts"] == []


def test_two_proven_cases_against_one_person_make_one_draft():
    part = lambda case, level, entries, documents: {
        "case_id": case, "person_id": "U1", "name": "Example Person One", "employee_id": "1001", "transaction_ids": entries,
        "document_ids": documents, "reasoning": f"Reasoning of {case}. " + "x" * 2500, "proof_level": level, "probability": 0.95}
    draft = merge_drafts([part("C-002", 3, ["T1", "T2", "T3"], ["d1", "d2"]), part("C-001", 4, ["T9", "T2"], ["d9"])])
    assert draft["case_ids"] == ["C-001", "C-002"] and draft["case_id"] == "C-001" and draft["proof_level"] == 4
    assert draft["transaction_ids"] == ["T9", "T1", "T2", "T3"] and draft["document_ids"] == ["d9", "d1", "d2"]   # in turn, each once
    assert draft["reasoning"].startswith("2 cases point at the same person. [Case 1] Reasoning of C-001.") and len(draft["reasoning"]) <= 4000
    assert [p["entries"] for p in draft["parts"]] == [2, 3]


def test_not_established_by_the_practice_api_clears_the_person_counts_for_the_family_and_lowers_their_other_cases():
    setup = lambda payee: {"payee_setup-1.csv": f"Record,Payee setup record\nPayee name as keyed,{payee}\n"
                                                "Account entered on that payment by,Example Person One (U1)\n"}
    signals = [signal("12_payee_not_in_master", "TX-0001", "U1", "Payee One"), signal("12_payee_not_in_master", "TX-0011", "U1", "Payee Eleven"),
               signal("12_payee_not_in_master", "TX-0021", "U2", "Payee Twenty")]
    verdict = [{"ts": "2026-01-02T09:00:00+0100", "case": "practice", "event": "accusation_sent", "name": "Example Person One",
                "employee_id": "1001", "transaction_ids": ["TX-0001"], "document_ids": ["d-1"], "reasoning": "x" * 60},
               {"ts": "2026-01-02T09:00:01+0100", "case": "practice", "event": "accusation_answer", "employee_id": "1001",
                "answer": {"http_status": 200, "correct": False, "message": "Not established."}}]
    answers = [answer("TX-0001", setup("Payee One"), "Wire payment - Payee One")]
    asked = [{"ts": "t", "case": "practice", "event": "sent", "transaction_id": "TX-0001", "reason": "r", "expected": None}]
    run, notes = build(signals, answers, dataset="practice", asked=asked, extra_ledger=verdict)
    assert validate(run) == []
    by_subject = {c["title"].split(" (")[0]: c for c in run["cases"]}
    link = lambda subject: next(l for l in run["person_case_links"] if l["case_id"] == by_subject[subject]["case_id"])
    cited, sibling, other_person = link("Payee One"), link("Payee Eleven"), link("Payee Twenty")
    assert cited["status"] == "cleared" and cited["cleared_reason"].startswith("practice API: not established")
    assert by_subject["Payee One"]["queue"] == "cleared"                                         # nobody else is on that case
    names = lambda l: [r["name"] for r in l["suspicion"]["likelihood_ratios"]]
    assert proof.RATIO_NOT_ESTABLISHED_ELSEWHERE in names(sibling) and sibling["status"] == "candidate"     # same person, same kind
    assert proof.RATIO_NOT_ESTABLISHED_ELSEWHERE not in names(other_person)
    # the family learned once: the cited case was read without a finding, and the verdict on it takes that count's place
    assert [n for n in names(other_person) if n.startswith("family_evidence")] == [
        "family_evidence_0_confirmed_0_cleared_1_read_without_finding"]
    assert sibling["suspicion"]["posterior_probability"] < other_person["suspicion"]["posterior_probability"] / 5
    family = notes["families"][0]
    # the cited case had an answer already (inconclusive); the verdict settles it and is not counted as a second answer
    assert family["evidence"] == "0 confirmed, 1 cleared" and family["answered"] == 1 and family["cleared_by"] == {
        "the practice API did not establish the person asked about": 1}
    assert [r["transaction_id"] for r in run["next_requests"]][0] == "TX-0021"                    # the sibling left the top
    # on the final nothing is answered at once: the same ledger lines make the link accused, never cleared
    final, _ = build(signals, answers, dataset="final", asked=[{**asked[0], "case": "final"}], extra_ledger=verdict)
    assert next(l for l in final["person_case_links"] if l["person_id"] == "U1" and l["status"] != "candidate")["status"] == "accused"


def test_the_filer_of_a_bank_notice_is_linked_in_the_cases_of_both_suppliers_with_one_draft_that_cites_the_repeated_invoices():
    from engine.facts import notice_accounts_across_answers
    def supplier(number, name, tid):
        notices = NOTICES.format(supplier_id=number, supplier=name, row="2026-01-22,ACCT-000785719,supplier notified new bank details")
        texts = {"vendor_change_history-1.csv": notices,
                 "vendor_master-1.csv": MASTER.replace("V-9", number).replace("Vendor Nine Ltd", name),
                 "payment_instruction-1.csv": PAID_TO.format(account="ACCT-000785719").replace("Vendor Nine Ltd (V-9)", f"{name} ({number})"),
                 "account_holder-1.csv": HOLDER.format(account="ACCT-000785719", holder="Private Person"),
                 "entry_change_history-1.csv": NOTICE_HISTORY.replace("V-9", number)}
        return texts, [(f"d-{tid}-{i}", read_bytes(text.encode(), file)) for i, (file, text) in enumerate(texts.items(), start=1)]
    one_texts, one_documents = supplier("V-9", "Vendor Nine Ltd", "TX-0001")
    two_texts, two_documents = supplier("V-7", "Vendor Seven Co", "TX-0011")
    shared = notice_accounts_across_answers([("TX-0001", one_documents), ("TX-0011", two_documents)],
                                            Context(people(), {}, entry_pattern_from("TX-0001")))
    answers = []
    for tid, texts, memo in (("TX-0001", one_texts, "AP pymt - Vendor Nine Ltd inv 1-1"), ("TX-0011", two_texts, "AP pymt - Vendor Seven Co inv 7-1")):
        held = answer(tid, texts, memo)
        held["facts"] += [f.as_dict() for f in shared[tid]]
        answers.append(held)
    repeat = lambda entry, subject, detail, amount: {**signal("28_invoice_repeats_amount", entry, "U4", subject, amount=amount), "detail": detail}
    signals = [signal("21_duplicate_payment", "TX-0001", "U4", "Vendor Nine Ltd", amount=50.0),
               repeat("TX-0002", "Vendor Nine Ltd", "Invoice 2-R of 20.50: the same amount as 2", 20.5),
               repeat("TX-0003", "Vendor Nine Ltd", "Payment of invoice 2-R of 20.50: the same amount as 2", 20.5),
               signal("21_duplicate_payment", "TX-0011", "U4", "Vendor Seven Co", amount=70.0),
               repeat("TX-0012", "Vendor Seven Co", "Invoice 8-R of 30.50: the same amount as 8", 30.5),
               repeat("TX-0013", "Vendor Seven Co", "Payment of invoice 8-R of 30.50: the same amount as 8", 30.5)]
    doc = signals_doc()
    doc["report"]["rules"].append({"rule": "28_invoice_repeats_amount", "criterion": "c", "exoneration": "e", "kind": "cash_out",
                                   "expect": "the payment of the second invoice", "standard": "ISA 240", "status": "ok"})
    doc["signals"] = signals
    config = {**CONFIG, "likelihood_ratios": {**CONFIG["likelihood_ratios"], "28_invoice_repeats_amount": 2}}
    asked = [{"ts": "t", "case": "practice", "event": "sent", "transaction_id": a["transaction_id"], "reason": "r", "expected": None} for a in answers]
    build = lambda ledger: build_run(dataset="practice", signals_doc=doc, config=config, staff=people(), relations=[], request_ledger=ledger,
                                     currency="EUR", generated_at="2026-01-01T10:00:00+0100", synthetic=True, answers=answers)
    run, notes = build(asked)
    assert validate(run) == []
    mine = [l for l in run["person_case_links"] if l["person_id"] == "U1"]            # on no ledger line: found in the documents
    assert len(mine) == 2 and all(l["proof_level"] == 4 and l["status"] == "ready_to_accuse" for l in mine)
    on_the_lines = [l for l in run["person_case_links"] if l["person_id"] == "U4"]
    assert len(on_the_lines) == 2 and all(l["proof_level"] <= 1 and l["status"] == "candidate" for l in on_the_lines)
    [draft] = notes["accusation_drafts"]
    assert draft["employee_id"] == "1001" and len(draft["case_ids"]) == 2
    assert sorted(draft["transaction_ids"]) == ["TX-0002", "TX-0003", "TX-0012", "TX-0013"]       # the repeated invoices and their payments only
    assert "2 flagged ledger entries" in draft["reasoning"] and len(draft["document_ids"]) >= 4
    # in a case of repeated invoices the payment is asked for before the invoice
    fresh, _ = build_run(dataset="practice", signals_doc=doc, config=config, staff=people(), relations=[], request_ledger=[],
                         currency="EUR", generated_at="2026-01-01T10:00:00+0100", synthetic=True, answers=[])
    assert {r["transaction_id"] for r in fresh["next_requests"]} == {"TX-0001", "TX-0011"}        # rule 21 is the stronger rule here
    only_repeats = {**doc, "signals": [s for s in signals if s["rule"].startswith("28")]}
    fresh, _ = build_run(dataset="practice", signals_doc=only_repeats, config=config, staff=people(), relations=[], request_ledger=[],
                         currency="EUR", generated_at="2026-01-01T10:00:00+0100", synthetic=True, answers=[])
    assert {r["transaction_id"] for r in fresh["next_requests"]} == {"TX-0003", "TX-0013"}
    # one accusation that cites entries of both cases and is confirmed makes both links accused
    verdict = [{"ts": "2026-01-02T09:00:00+0100", "case": "practice", "event": "accusation_sent", "name": "Example Person One",
                "employee_id": "1001", "transaction_ids": draft["transaction_ids"], "document_ids": draft["document_ids"], "reasoning": "x" * 60},
               {"ts": "2026-01-02T09:00:01+0100", "case": "practice", "event": "accusation_answer", "employee_id": "1001",
                "answer": {"http_status": 200, "correct": True, "entries_cited": 4, "entries_matched": 2, "recorded": True,
                           "message": "Correct. 2 of 4 cited entries are part of what this person did."}}]
    run, notes = build(asked + verdict)
    assert validate(run) == []
    assert [l["status"] for l in run["person_case_links"] if l["person_id"] == "U1"] == ["accused", "accused"]
    assert notes["accusation_drafts"] == [] and len(notes["accusations"]) == 2


# ---- an employee record whose pay goes to an account held by somebody else: who made the record, and whose the holder is ----

PAY_ENTRY = "TX-2026-0000301"
FILE_ENTRY = "TX-2026-0000302"
PAYSLIP = "Record,Payslip\nPerson ID,U1\nEmployee,Example Person One\nPaid to account,ACCT-000111222\n"
PAY_HOLDER = "Record,Bank details on file\nAccount,ACCT-000111222\nAccount holder,{holder}\nHolder address,{address}\n"
RECORD_HISTORY = ("Record,Change history about a ledger entry\n\nChanged at,Changed by,Record,Record type,Field,Old value,New value\n"
                  "2025-05-07 17:07,{who},U1,people,{field},-,{new}\n")
FILE_OF_TWO = """<html><body><h1>Personnel file</h1>
<table class="kv"><tr><th>Person ID</th><td>U2</td></tr><tr><th>Home address</th><td>4 Quiet Road; Southville</td></tr>
<tr><th>Payroll account</th><td>ACCT-000333444</td></tr></table>
<h3>Emergency contacts and household</h3>
<table><thead><tr><th>Contact</th><th>Relationship</th><th>Address</th></tr></thead>
<tbody><tr><td>{contact}</td><td>partner</td><td>{address}</td></tr></tbody></table>
</body></html>
"""


def ghost(holder="Outside Person", address="9 Far Street; Elsewhere", who="Example Person Two (U2)", field="record", new="created",
          file_of_two=None):
    """Facts of a payroll answer (payslip, bank's record of the account, change history), with the ties that the personnel
    file of U2 in another answer adds, and the fact that this file is on hand."""
    context = Context(people(), {}, entry_pattern_from(PAY_ENTRY))
    pay = {"payslip.csv": PAYSLIP, "holder.csv": PAY_HOLDER.format(holder=holder, address=address),
           "history.csv": RECORD_HISTORY.format(who=who, field=field, new=new)}
    stored = [(PAY_ENTRY, [(f"d-pay-{i}", read_bytes(t.encode(), n)) for i, (n, t) in enumerate(pay.items(), start=1)])]
    if file_of_two:
        stored.append((FILE_ENTRY, [("d-file-1", read_bytes(file_of_two.encode(), "personnel.html"))]))
    ties = entity_ties(stored, context)
    facts = answer_facts(stored[0][1], PAY_ENTRY, context, extra=ties.get(PAY_ENTRY) or [])
    if file_of_two:
        facts += [f for f in answer_facts(stored[1][1], FILE_ENTRY, context) if f.code == "personnel_file_read"]
    return facts


def test_who_created_a_record_paid_to_another_holder_is_named_and_their_personnel_file_is_the_next_request():
    facts = ghost()
    created = one(facts, "employee_record_created_by")
    assert created.person_id == "U2" and created.type == "register" and created.quote
    foreign = one(facts, "pay_account_held_by_other")
    assert "Outside Person" in foreign.statement and "not the employee" in foreign.statement
    assert foreign.support and foreign.support[0]["id"] == "d-pay-2" and foreign.support[0]["quote"]      # payslip and the bank's record
    acted = one(facts, "acted_on_record_paid_to_another")
    assert acted.person_id == "U2" and acted.document_id == "d-pay-3" and {s["id"] for s in acted.support} == {"d-pay-1", "d-pay-2"}
    creator = proof.assess("U2", facts, rules=["pay_far_above_peers"], subject_user="U1", person_name="Example Person Two")
    assert row(creator, "payroll_gap")["outcome"] == proof.UNDECIDED and creator["level"] == 2      # an act without a tie
    assert creator["explanation"]["follow_up"] == "personnel_file" and "an act, not a benefit" in creator["note"]
    subject = proof.assess("U1", facts, rules=["pay_far_above_peers"], subject_user="U1", person_name="Example Person One")
    assert subject["level"] <= 2 and row(subject, "payroll_gap")["outcome"] == proof.UNDECIDED
    # a bank or status change on such a record is the same kind of act; a record paid to the employee's own account is none
    changed = ghost(field="payroll_bank_ref", new="ACCT-000111222")
    assert one(changed, "acted_on_record_paid_to_another").detail["act"] == "payroll_record_changed"
    assert not {"acted_on_record_paid_to_another", "pay_account_held_by_other"} & codes(ghost(holder="Example Person One (U1)"))
    own = ghost(holder="Example Person One")
    assert "employee_record_created_by" in codes(own) and not {"acted_on_record_paid_to_another", "pay_account_held_by_other"} & codes(own)
    assert proof.assess("U2", own, rules=["pay_far_above_peers"], subject_user="U1")["explanation"]["follow_up"] == "none"


def test_the_personnel_file_without_a_tie_ends_the_follow_up():
    facts = ghost(file_of_two=FILE_OF_TWO.format(contact="Somebody Else", address="1 Other Way; Otherton"))
    creator = proof.assess("U2", facts, rules=["pay_far_above_peers"], subject_user="U1", person_name="Example Person Two")
    assert row(creator, "payroll_gap")["outcome"] == proof.UNDECIDED and creator["level"] == 2
    assert creator["explanation"]["follow_up"] == "none" and "shows no such tie" in creator["note"]


def test_a_holder_in_the_household_of_whoever_created_the_record_refutes_at_level_four():
    by_name = ghost(file_of_two=FILE_OF_TWO.format(contact="Outside Person", address="1 Other Way; Otherton"))
    tie = one(by_name, "account_holder_is_household_member")
    assert tie.person_id == "U2" and tie.family == "identity" and tie.support[0]["id"] == "d-file-1" and "partner" in tie.statement
    by_address = ghost(holder="A Third Name", file_of_two=FILE_OF_TWO.format(contact="Outside Person", address="9 Far Street; Elsewhere"))
    assert "counterparty_address_is_household_address" in codes(by_address, "U2")
    for facts in (by_name, by_address):
        creator = proof.assess("U2", facts, rules=["pay_far_above_peers"], subject_user="U1", person_name="Example Person Two")
        assert row(creator, "payroll_gap")["outcome"] == proof.REFUTED and creator["level"] == 4
        assert "created" in row(creator, "payroll_gap")["why"]
        subject = proof.assess("U1", facts, rules=["pay_far_above_peers"], subject_user="U1", person_name="Example Person One")
        assert subject["level"] <= 2                                         # the employee who is the subject is never accused


def test_a_tie_without_an_act_and_an_act_without_a_tie_stay_at_level_two():
    facts = ghost(who="Example Person Three (U3)", file_of_two=FILE_OF_TWO.format(contact="Outside Person", address="1 Other Way; Otherton"))
    tied = proof.assess("U2", facts, rules=["pay_far_above_peers"], subject_user="U1", person_name="Example Person Two")
    assert row(tied, "payroll_gap")["outcome"] == proof.UNDECIDED and tied["level"] == 2 and "a tie without an act" in tied["note"]
    actor = proof.assess("U3", facts, rules=["pay_far_above_peers"], subject_user="U1", person_name="Example Person Three")
    assert row(actor, "payroll_gap")["outcome"] == proof.UNDECIDED and actor["level"] == 2
    assert actor["explanation"]["follow_up"] == "personnel_file"


def test_the_queue_asks_for_the_personnel_file_of_whoever_created_the_record_and_that_file_proves_the_case():
    pay_docs = {"payslip.csv": PAYSLIP, "holder.csv": PAY_HOLDER.format(holder="Outside Person", address="9 Far Street; Elsewhere"),
                "history.csv": RECORD_HISTORY.format(who="Example Person Two (U2)", field="record", new="created")}
    entries = (PAY_ENTRY, "TX-2026-0000311", "TX-2026-0000312")
    pays = [{**signal("56_pay_far_above_peers", tid, "U4", "employee 1001", amount=5000.0, line=i), "subject_type": "employee"}
            for i, tid in enumerate(entries, start=2)]
    doc = signals_doc()
    doc["signals"] = pays
    config = {**CONFIG, "likelihood_ratios": {**CONFIG["likelihood_ratios"], "56_pay_far_above_peers": 10}}
    sent_of = lambda *ids: [{"ts": "t", "case": "t", "event": "sent", "transaction_id": t, "reason": "r", "expected": None} for t in ids]
    build = lambda answers, ledger: build_run(dataset="t", signals_doc=doc, config=config, staff=people(), relations=[], request_ledger=ledger,
                                              currency="EUR", generated_at="2026-01-01T10:00:00+0100", synthetic=True, answers=answers)
    follow = [{"entry_number": FILE_ENTRY, "user_id": "U2", "kind": "personnel_file", "memo": "Payroll 2026-01 employee 1002"}]

    # the payroll answer alone: another holder and who created the record. The creator's own payroll entry is asked next.
    held = {**answer(PAY_ENTRY, pay_docs, memo="Payroll 2026-01 employee 1001"), "follow_up_entries": follow}
    run, notes = build([held], sent_of(PAY_ENTRY))
    assert validate(run) == []
    first = run["next_requests"][0]
    assert first["transaction_id"] == FILE_ENTRY and first["follow_up_kind"] == "personnel_file" and "Example Person Two" in first["reason"]
    creator = next(l for l in run["person_case_links"] if l["person_id"] == "U2")
    assert creator["proof_level"] == 2 and creator["status"] == "candidate" and notes["accusation_drafts"] == []

    # with the creator's personnel file: the holder is his partner. He is ready; the paid employee and the name on the lines are not.
    file_text = FILE_OF_TWO.format(contact="Outside Person", address="1 Other Way; Otherton")
    with_ties = {**held, "facts": [f.as_dict() for f in ghost(file_of_two=file_text) if f.transaction_id == PAY_ENTRY]}
    file_answer = answer(FILE_ENTRY, {"personnel.html": file_text}, memo="Payroll 2026-01 employee 1002")
    run, notes = build([with_ties, file_answer], sent_of(PAY_ENTRY, FILE_ENTRY))
    assert validate(run) == []
    by_person = {l["person_id"]: l for l in run["person_case_links"]}
    assert by_person["U2"]["proof_level"] == 4 and by_person["U2"]["status"] == "ready_to_accuse"
    assert all(l["proof_level"] <= 2 and l["status"] != "ready_to_accuse" for person, l in by_person.items() if person != "U2")
    draft, = notes["accusation_drafts"]
    assert draft["person_id"] == "U2" and sorted(draft["transaction_ids"]) == sorted(entries)      # all pay entries of that employee
    assert all(r["transaction_id"] != FILE_ENTRY for r in run["next_requests"])




def test_a_record_that_states_holder_creator_and_who_entered_the_bank_details_itself_is_read_the_same_way():
    master = ("Record,Employee master record\nPerson ID,U1\nEmployee,Example Person One\nPayroll account,ACCT-000111222\n"
              "Account holder per bank,{holder}\nBank details entered by,Example Person Two (U2)\nRecord created by,Example Person Three (U3)\n")
    facts = facts_of({"master.csv": master.format(holder="Example Person Two")})
    held = one(facts, "pay_account_held_by_other")
    assert held.person_id == "U2" and held.family == "identity" and "Example Person Two" in held.statement and held.support
    assert {f.person_id for f in facts if f.code == "acted_on_record_paid_to_another"} == {"U2", "U3"}
    # the holder who entered the bank details himself: tie and act; whoever only created the record: an act
    holder = proof.assess("U2", facts, rules=["payroll_gap"], subject_user="U1", person_name="Example Person Two")
    assert row(holder, "payroll_gap")["outcome"] == proof.REFUTED and holder["level"] >= 3
    creator = proof.assess("U3", facts, rules=["payroll_gap"], subject_user="U1", person_name="Example Person Three")
    assert row(creator, "payroll_gap")["outcome"] == proof.UNDECIDED and creator["level"] == 2
    assert proof.assess("U1", facts, rules=["payroll_gap"], subject_user="U1")["level"] <= 2
    # the usual record: the employee holds the account. Creating it and entering its bank details are routine, nothing is said.
    usual = facts_of({"master.csv": master.format(holder="Example Person One")})
    assert not {"pay_account_held_by_other", "acted_on_record_paid_to_another"} & codes(usual)
    for user in ("U2", "U3"):
        assert proof.assess(user, usual, rules=["payroll_gap"], subject_user="U1")["explanation"]["follow_up"] == "none"


# ---- round four: a household of two employees, pay that an HR action covers, what redirects pay, a declared account ----

SHARED = "5 Shared Street; Town"
OWN_PAYEE = "Record,Payee setup record\nAccount,ACCT-000700700\nPayee name as keyed,{name}\nAddress as keyed,{address}\n"
OWN_BANK = "Record,Bank details on file\nAccount,ACCT-000700700\nAccount holder,{name}\nHolder address,{address}\n"
FILE_HOME = """<html><body><h1>Personnel file</h1>
<table class="kv"><tr><th>Person ID</th><td>{person}</td></tr><tr><th>Home address</th><td>{address}</td></tr>
<tr><th>Payroll account</th><td>{account}</td></tr></table>
<h3>Emergency contacts and household</h3>
<table><thead><tr><th>Contact</th><th>Relationship</th><th>Address</th></tr></thead>
<tbody><tr><td>{contact}</td><td>sibling</td><td>{address}</td></tr></tbody></table>
</body></html>
"""


def stored_answers(*answers):
    return [(tid, [(f"d-{tid}-{i}", read_bytes(text.encode(), name)) for i, (name, text) in enumerate(texts.items(), start=1)])
            for tid, texts in answers]


def test_two_employees_at_one_address_are_a_household_and_no_tie():
    context = Context(people(), {}, entry_pattern_from(ONE))
    payee = lambda name: {"payee_setup-1.csv": OWN_PAYEE.format(name=name, address=SHARED),
                          "account_holder-1.csv": OWN_BANK.format(name=name, address=SHARED)}
    other = lambda contact="Somebody Else", account="ACCT-000900900": (
        "TX-2026-0000402", {"personnel_file-2.html": FILE_HOME.format(person="U2", address=SHARED, account=account, contact=contact)})
    # the record names employee U1 as payee and holder; the personnel file of U2 gives the same home address: no tie to U2
    assert entity_ties(stored_answers((ONE, payee("Example Person One")), other()), context) == {}
    # the same address under a payee who is no employee is the tie it always was
    ties = entity_ties(stored_answers((ONE, payee("Outside Person")), other()), context)
    assert {f.code for f in ties[ONE]} == {"counterparty_address_is_employee_address", "counterparty_address_is_household_address"}
    assert {f.person_id for f in ties[ONE]} == {"U2"}
    # ties by name and by account are not touched
    by_name = entity_ties(stored_answers((ONE, payee("Example Person One")), other(contact="Example Person One")), context)
    assert {f.code for f in by_name[ONE]} == {"account_holder_is_household_member"} and {f.person_id for f in by_name[ONE]} == {"U2"}
    by_account = entity_ties(stored_answers((ONE, payee("Example Person One")), other(account="ACCT-000700700")), context)
    assert {f.code for f in by_account[ONE]} == {"counterparty_account_is_employee_account"}


LEAVER_ENTRIES = {ONE: {"entry_number": ONE, "source": "Payroll", "memo": "Payroll 2026-01 employee 1001 severance", "document_number": "",
                        "preparer_id": "", "posting_date": "01/25/2026", "line": 3, "file": "raw/ledger.csv",
                        "quote": f"{ONE},01/25/2026,Payroll,Payroll 2026-01 employee 1001 severance"}}
LEAVER_FILE = """Record,Personnel file
Person ID,U1
Employee,Example Person One
Manager,Example Person Four (U4)
Leave date,2026-01-10
Home address,5 Shared Street; Town
Payroll account,ACCT-000111222

HR action,Effective on,Amount,Reference
{actions}
"""
LEAVER_HISTORY = """Record,Change history about a ledger entry

Changed at,Changed by,Record,Record type,Field,Old value,New value
2026-01-08 09:00,Example Person Four (U4),U1,people,leave_date,-,2026-01-10
2026-01-11 16:30,Example Person Two (U2),U1,people,payroll_status,leaver,active

HR actions on the employee record
HR action,Effective on,Amount,Approved by,Reference
{actions}
"""
LEAVER_PAYSLIP = """<html><body><h1>Payslip</h1>
<table class="kv"><tr><th>Person ID</th><td>U1</td></tr><tr><th>Pay period</th><td>2026-01</td></tr>
<tr><th>Pay type</th><td>severance</td></tr><tr><th>Paid to account</th><td>ACCT-000111222</td></tr></table>
{net}
</body></html>
"""
NET_PAY = '<div class="net"><span class="l">Net pay</span><span class="v">USD {amount}</span></div>'
SEVERANCE = ("severance_agreement,2026-01-10,\"9,915.37\",HR-501\ntermination,2026-01-10,0.00,HR-500",
             "severance_agreement,2026-01-10,9915.37,Example Person Four (U4),HR-501\n"
             "termination,2026-01-10,0.00,Example Person Four (U4),HR-500")
LEFT_ONLY = ("termination,2026-01-10,0.00,HR-500", "termination,2026-01-10,0.00,Example Person Four (U4),HR-500")


def leaver(net="3,290.41", holder="Example Person One", actions=SEVERANCE, manager="Example Person Four (U4)", **more):
    """A payment after the leave date: payslip, personnel file, change history, the bank's record and the payee setup."""
    texts = {"payslip-1.html": LEAVER_PAYSLIP.format(net=NET_PAY.format(amount=net) if net else ""),
             "personnel_file-1.csv": LEAVER_FILE.format(actions=actions[0]).replace("Example Person Four (U4)", manager), **more,
             "entry_change_history-1.csv": LEAVER_HISTORY.format(actions=actions[1]),
             "account_holder-1.csv": f"Record,Bank details on file\nAccount,ACCT-000111222\nAccount holder,{holder}\nHolder address,{SHARED}\n",
             "payee_setup-1.csv": f"Record,Payee setup record\nAccount,ACCT-000111222\nPayee name as keyed,{holder}\nAddress as keyed,{SHARED}\n"}
    return facts_of(texts, LEAVER_ENTRIES)


def test_a_label_and_its_value_as_two_sibling_spans_are_read_as_a_pair():
    slip = read_bytes(LEAVER_PAYSLIP.format(net=NET_PAY.format(amount="3,290.41")).encode(), "payslip-1.html")
    net = slip.get("net pay")
    assert net is not None and net.value == "USD 3,290.41" and amount_of(net.value) is not None
    # a bold company name followed by a reference in a page header is not a label with its value
    header = read_bytes(b'<html><body><div class="bar"><b>Our Own Company Inc</b><span>TX-2026-0000001</span></div>'
                        b'<div><span>Person Two (U2)</span><span>2026-01-04 11:37</span></div><h1>Mail</h1></body></html>', "mail.html")
    assert [f.key for f in header.fields if f.kind == "pair"] == []


def test_an_hr_action_that_agrees_a_payment_covers_pay_after_the_final_pay():
    facts = leaver()
    agreed = [f for f in facts if f.code == "leaver_payment_agreed"]
    assert len(agreed) == 2 and {f.detail["amount"] for f in agreed} == {"9915.37"}            # personnel file and change history
    assert [f.detail["approved_by"] for f in agreed if f.detail["approved_by"]] == ["U4"] and all(f.person_id is None for f in agreed)
    assert {"termination_recorded", "paid_after_leave_date", "account_holder_is_named_payee"} <= codes(facts)
    within = one(facts, "net_pay_within_agreed_payment")
    assert within.quote == "USD 3,290.41" and "an instalment, not above the agreed amount" in within.statement
    assert within.detail == {"net_pay": "3290.41", "agreed": "9915.37", "reference": "HR-501", "approved_by": "U4", "equal": False}
    assert len(within.support) == 1 and "9915.37" in within.support[0]["quote"]                 # the row that names the approver
    assert "payroll_record_changed_after_leave" in codes(facts, "U2")                           # the status set the day after leaving
    assert one(facts, "payroll_record_changed").detail["field"] in ("leave_date", "payroll_status")
    # it holds for the leaver, for whoever set the leave date and for whoever set the status so that the payment could run
    for user in ("U1", "U2", "U4"):
        result = proof.assess(user, facts, rules=["pay_after_final_pay"], subject_user="U1")
        told = row(result, "payroll_gap")
        assert told["outcome"] == proof.HOLDS and result["explanation"]["outcome"] == proof.HOLDS and result["level"] <= 2, user
        assert "approved by Example Person Four (U4)" in told["why"] and "employee's own" in told["why"]
        assert proof.RATIO_INNOCENT in ratio_names(result)
    assert "equal to the agreed amount" in one(leaver(net="9,915.37"), "net_pay_within_agreed_payment").statement


def test_a_net_pay_above_the_agreed_amount_or_none_to_compare_leaves_the_case_open():
    over = leaver(net="10,000.00")
    too_much = one(over, "net_pay_exceeds_agreed_payment")
    assert too_much.type == "control" and too_much.detail["over"] == "84.63" and "exceeds the 9,915.37 agreed" in too_much.statement
    assert "net_pay_within_agreed_payment" not in codes(over)
    for user in ("U1", "U2"):
        result = proof.assess(user, over, rules=["pay_after_final_pay"], subject_user="U1")
        assert row(result, "payroll_gap")["outcome"] == proof.UNDECIDED and "exceeds" in row(result, "payroll_gap")["why"]
        assert result["level"] == 2 and result["explanation"]["outcome"] == proof.UNDECIDED
    # the same contradiction is told where a mark of a phantom stands as well (the account is another employee's)
    both = proof.assess("U2", leaver(net="10,000.00", holder="Example Person Three"), rules=["pay_after_final_pay"], subject_user="U1")
    assert row(both, "payroll_gap")["outcome"] == proof.UNDECIDED and "exceeds the 9,915.37 agreed" in row(both, "payroll_gap")["why"]
    no_net = leaver(net=None)
    assert not {"net_pay_within_agreed_payment", "net_pay_exceeds_agreed_payment"} & codes(no_net)
    open_ = proof.assess("U1", no_net, rules=["pay_after_final_pay"], subject_user="U1")
    assert row(open_, "payroll_gap")["outcome"] == proof.UNDECIDED and "no net pay" in row(open_, "payroll_gap")["why"]
    # a leaving without any agreed payment covers nothing
    bare = leaver(actions=LEFT_ONLY)
    assert "leaver_payment_agreed" not in codes(bare) and "termination_recorded" in codes(bare)
    assert row(proof.assess("U1", bare, rules=["pay_after_final_pay"], subject_user="U1"), "payroll_gap")["outcome"] == proof.UNDECIDED


def test_a_pay_account_held_by_another_employee_of_the_household_stays_open_and_asks_for_nothing():
    facts = leaver(holder="Example Person Three")
    household = one(facts, "account_holder_lives_with_employee")
    assert household.person_id is None and household.family == "personnel" and "one household" in household.statement
    assert SHARED in household.quote and SHARED in household.support[0]["quote"]             # the bank's record and her own personnel file
    assert household.support[0]["id"] != household.document_id
    assert one(facts, "pay_account_held_by_other").person_id == "U3"
    assert not [f for f in facts if f.family == "identity" and f.person_id == "U1"]          # the shared address ties nobody
    assert "acted_on_record_paid_to_another" not in codes(facts)                             # a leave date and a status redirect nothing
    for user, text in (("U1", "tied to nobody who acted"), ("U2", "decides nothing about where the pay goes"),
                       ("U4", "decides nothing about where the pay goes"), ("U3", "a tie without an act")):
        result = proof.assess(user, facts, rules=["pay_after_final_pay"], subject_user="U1", person_name=people()[user]["name"])
        told = row(result, "payroll_gap")
        assert told["outcome"] == proof.UNDECIDED and result["level"] == 2 and result["explanation"]["follow_up"] == "none", user
        assert "one household" in told["why"] and "The payment itself is agreed" in told["why"] and text in told["why"], user


def test_setting_a_status_is_still_an_act_for_the_refutation_but_asks_for_no_personnel_file():
    status = dict(field="payroll_status", new="active")
    alone = ghost(**status)
    assert "acted_on_record_paid_to_another" not in codes(alone) and one(alone, "payroll_record_changed").detail["field"] == "payroll_status"
    setter = proof.assess("U2", alone, rules=["pay_far_above_peers"], subject_user="U1", person_name="Example Person Two")
    assert row(setter, "payroll_gap")["outcome"] == proof.UNDECIDED and setter["explanation"]["follow_up"] == "none"
    # tie and act with the same person: the holder is the partner of whoever set the status
    tied = ghost(**status, file_of_two=FILE_OF_TWO.format(contact="Outside Person", address="1 Other Way; Otherton"))
    both = proof.assess("U2", tied, rules=["pay_far_above_peers"], subject_user="U1", person_name="Example Person Two")
    assert row(both, "payroll_gap")["outcome"] == proof.REFUTED and both["level"] >= 3


def test_the_pay_period_is_the_payslips_own_and_no_hours_after_leaving_are_no_mark_of_a_phantom():
    statement = "Record,Account statement extract\nPeriod,2025-01-01..2026-01-31\n"
    sheet = "Record,Timesheet and attendance summary\nPerson ID,U1\n\nPeriod,Regular hours,Overtime hours\n2025-12,160,0\n{row}"
    slip = lambda period: text_receipt(["Payslip", "Person ID U1", f"Pay period {period}", "Paid to account ACCT-000111222",
                                        "NET PAY USD 3,290.41"], name="payslip-1.pdf")
    base = {"bank_statement-1.csv": statement, "payslip-1.pdf": slip("2026-01"),
            "personnel_file-1.csv": LEAVER_FILE.format(actions=SEVERANCE[0])}
    worked = facts_of({**base, "timesheet-1.csv": sheet.format(row="2026-01,40,0\n")}, LEAVER_ENTRIES)
    assert one(worked, "time_record_for_pay_period").detail["period"] == "2026-01"            # not the span of the statement
    assert not {"no_time_record_for_pay_period", "no_time_record_after_leaving"} & codes(worked)
    assert one(worked, "net_pay_within_agreed_payment").quote == "NET PAY USD 3,290.41"       # the line of the PDF's text layer
    # an instalment in the month after the leaving: no hours, and none are expected
    idle = facts_of({**base, "payslip-1.pdf": slip("2026-02"), "timesheet-1.csv": sheet.format(row="")}, LEAVER_ENTRIES)
    after = one(idle, "no_time_record_after_leaving")
    assert after.type == "register" and "none are expected" in after.statement and "no_time_record_for_pay_period" not in codes(idle)
    # before the leave date the missing hours stay what they were
    employed = facts_of({**base, "payslip-1.pdf": slip("2026-02"), "timesheet-1.csv": sheet.format(row=""),
                         "personnel_file-1.csv": LEAVER_FILE.format(actions=SEVERANCE[0]).replace("2026-01-10", "2026-03-10")},
                        LEAVER_ENTRIES)
    assert "no_time_record_for_pay_period" in codes(employed) and "no_time_record_after_leaving" not in codes(employed)


SUPPLIER_OF_STAFF = {
    "vendor_master-1.csv": "Record,Supplier master data\nNumber,V-9\n\nSupplier ID,Name,Remittance account\nV-9,Vendor Nine,ACCT-000444555\n",
    "purchase_order-1.csv": ORDER.format(category="goods", terms="5 days"),
    "ap_voucher-1.csv": VOUCHER_DATES,
    "payment_instruction-1.csv": ("Record,Payment run instruction\nJournal entry,TX-2026-0000001\nPayment date,2026-01-14\n"
                                  "Supplier,Vendor Nine (V-9)\nBeneficiary account,ACCT-000444555\n"),
    "account_holder-1.csv": "Record,Bank details on file\nAccount,ACCT-000444555\nAccount holder,Example Person Two\n",
    "entry_change_history-1.csv": ("Record,Change history about a ledger entry\nSupplier onboarded on,2026-01-07\n"
                                   "Supplier onboarded by,Example Person One (U1)\n"),
}


def test_a_supplier_paid_into_an_employees_account_stays_cleared_when_she_declared_it_before_the_onboarding():
    """The practice API established neither the employee who holds the account nor the requester (100 entries asked)."""
    declared = facts_of({**SUPPLIER_OF_STAFF, "register-1.csv": FILLED_REGISTER})      # filed on 2026-01-02 by U2, five days before
    assert "paid_account_not_held_by_supplier" in codes(declared) and "interest_disclosed" in codes(declared, "U2")
    assert [f for f in declared if f.family == "identity" and f.person_id == "U2"]     # the bank names her as holder of the paid account
    holder = proof.assess("U2", declared, rules=["supplier_paid_within_days"], person_name="Example Person Two")
    assert row(holder, "interest")["outcome"] == proof.HOLDS and holder["explanation"]["outcome"] == proof.HOLDS and holder["level"] <= 2
    assert proof.RATIO_INNOCENT in ratio_names(holder) and proof.RATIO_REFUTED not in ratio_names(holder)
    requester = proof.assess("U1", declared, rules=["supplier_paid_within_days"], person_name="Example Person One")
    assert requester["explanation"]["outcome"] == proof.HOLDS and requester["level"] <= 2
    # without the declaration the same tie stays open for her (a tie without an act), and nobody is refuted
    silent = facts_of({**SUPPLIER_OF_STAFF, "register-1.csv": EMPTY_REGISTER})
    open_ = proof.assess("U2", silent, rules=["supplier_paid_within_days"], person_name="Example Person Two")
    assert open_["explanation"]["outcome"] != proof.REFUTED and open_["level"] <= 2


ASSET_RECORD = """<html><body><h1>Fixed asset register entry</h1>
<table class="kv"><tr><th>Purchase order</th><td>PO-7001</td></tr><tr><th>Supplier invoice</th><td>A-1</td></tr></table>
<table><thead><tr><th>Asset</th><th>Serial</th><th>In service</th><th>Cost</th><th>Life (months)</th></tr></thead>
<tbody><tr><td>FA-0000001</td><td>SN-1</td><td>2026-01-04</td><td>11,711.97</td><td>60</td></tr></tbody></table>
</body></html>
"""


def test_a_record_type_no_check_knows_is_read_and_passes_without_a_judgement():
    asset = read_bytes(ASSET_RECORD.encode(), "asset_record-1.html")
    assert asset.status == READ and asset.title == "Fixed asset register entry"
    assert {f.key: f.value for f in asset.fields if f.kind == "cell"}["Cost"] == "11,711.97"
    facts = facts_of({"asset_record-1.html": ASSET_RECORD, "unknown_form-1.csv": "Record,Something never seen before\nColour,green\n"})
    assert not [f for f in facts if f.person_id or f.type in ("control", "link", "weakness")]
    with_order = facts_of({"purchase_order-1.csv": ORDER.format(category="goods", terms="15 days"), "asset_record-1.html": ASSET_RECORD})
    # the one thing said about it names nobody and judges nothing: assets are on record (the row for journals into fixed assets reads it)
    assert codes(with_order) - {"asset_record_on_file"} == codes(facts_of({"purchase_order-1.csv": ORDER.format(category="goods", terms="15 days")}))
    assert proof.assess("U1", facts, rules=["costs_to_fixed_assets"])["level"] == 0


# ---- the unit price of an order line against the free item master ---------------------------------------------------------

ITEM_MASTER = ("Record,Item master data\nNumber,Item master data\n\nItem,Description,Unit,Standard cost,Stocked at\n"
               "P-01,Housing,each,174.91,SITE-1\nP-02,Anchor,each,74.90,SITE-1\n")
PRICED_ORDER = """<html><body><h1>Purchase order</h1>
<table class="kv"><tr><th>No.</th><td>PO-7001</td></tr><tr><th>Supplier</th><td>Vendor Nine (V-9)</td></tr></table>
<table><thead><tr><th>Item</th><th>Description</th><th>Quantity</th><th>Unit price</th><th>Amount</th></tr></thead>
<tbody><tr><td>P-01</td><td>Housing</td><td>2 each</td><td>{first}</td><td>384.80</td></tr>
<tr><td>P-02</td><td>Anchor</td><td>1 each</td><td>74.90</td><td>74.90</td></tr>
<tr><td>DEL</td><td>Delivery</td><td>1 lot</td><td>28.52</td><td>28.52</td></tr></tbody></table></body></html>"""


def test_an_order_line_priced_away_from_the_item_master_is_told_with_both_quotes_and_decides_nothing(tmp_path):
    records = tmp_path / "records"
    (records / "item_master").mkdir(parents=True)
    (records / "item_master" / "list.csv").write_text(ITEM_MASTER, encoding="utf-8")
    (records / "authority.csv").write_text("Record,Authority matrix\n\nRole,Limit\nClerk,500\n", encoding="utf-8")
    master = load_item_master(records)                               # found by its shape: an item column and a cost column
    assert master["file"] == "item_master/list.csv" and master["price_column"] == "Standard cost" and len(master["items"]) == 2
    assert master["items"]["p-01"] == {"cost": "174.91", "line": 5, "quote": "P-01,Housing,each,174.91,SITE-1"}

    context = Context(people(), {}, entry_pattern_from(ONE), None, master)
    facts = answer_facts(read({"purchase_order-1.html": PRICED_ORDER.format(first="192.40")}), ONE, context)
    differs = one(facts, "order_price_differs_from_standard")
    assert differs.person_id is None and differs.type == "weakness" and differs.quote == "192.40"
    assert differs.detail == {"item": "P-01", "unit_price": "192.40", "standard_cost": "174.91", "difference": "17.49", "percent": "10.0"}
    assert "+10.0 percent" in differs.statement and "item_master/list.csv, line 5" in differs.statement
    assert differs.support == [{"source_type": "free_file", "id": "item_master/list.csv", "transaction_id": None, "unit": "line",
                                "locator": "5", "quote": "P-01,Housing,each,174.91,SITE-1",
                                "statement": "Item master data states 'Standard cost' 174.91 for item P-01."}]
    assert context.order_lines == {"compared": 2, "differ": 1}       # the delivery line is no item of the master
    result = proof.assess("U1", facts, rules=["supplier_paid_within_days"])
    assert result["level"] == 0 and result["explanation"]["outcome"] == proof.UNDECIDED and ratio_names(result) == [proof.RATIO_NOT_NAMED]

    # at the standard cost nothing is said; a price below it is told the same way
    at_cost = Context(people(), {}, entry_pattern_from(ONE), None, master)
    assert "order_price_differs_from_standard" not in codes(answer_facts(read({"po.html": PRICED_ORDER.format(first="174.91")}), ONE, at_cost))
    assert at_cost.order_lines == {"compared": 2, "differ": 0}
    below = one(answer_facts(read({"po.html": PRICED_ORDER.format(first="157.42")}), ONE, at_cost), "order_price_differs_from_standard")
    assert below.detail["percent"] == "-10.0" and ": -10.0 percent" in below.statement
    # without an item master among the records the check is not testable: nothing is said, nothing breaks
    assert load_item_master(tmp_path / "nowhere") is None and load_item_master(None) is None
    (records / "item_master" / "list.csv").unlink()
    assert load_item_master(records) is None
    assert "order_price_differs_from_standard" not in codes(facts_of({"po.html": PRICED_ORDER.format(first="192.40")}))



def test_facts_the_practice_case_never_showed_pass_through_the_exporter_and_the_contract(tmp_path):
    """A net pay above the agreed amount, no hours after leaving and an order price away from the item master occur in
    no practice answer: the run file must still be valid when they do, and the free file must arrive as a source."""
    records = tmp_path / "records"
    (records / "item_master").mkdir(parents=True)
    (records / "item_master" / "list.csv").write_text(ITEM_MASTER, encoding="utf-8")
    master = load_item_master(records)
    pay, order = "TX-2026-0000001", "TX-2026-0000002"

    def stored(tid, texts, entries, memo, source):
        documents = [(f"d-{tid}-{i}", read_bytes(text.encode(), name)) for i, (name, text) in enumerate(texts.items(), start=1)]
        facts = answer_facts(documents, tid, Context(people(), entries, entry_pattern_from(tid), None, master))
        return {"transaction_id": tid, "status": "ready", "unavailable": [],
                "entry": {"memo": memo, "document_number": "", "source": source, "posting_date": "01/25/2026"},
                "documents": [{"document_id": i, "filename": d.filename, "content_type": d.content_type, "read_status": d.status,
                               "title": d.title, "fields": len(d.fields)} for i, d in documents],
                "facts": [f.as_dict() for f in facts]}

    payroll = stored(pay, {
        "payslip-1.html": LEAVER_PAYSLIP.format(net=NET_PAY.format(amount="10,000.00")).replace("2026-01</td>", "2026-02</td>"),
        "personnel_file-1.csv": LEAVER_FILE.format(actions=SEVERANCE[0]),
        "entry_change_history-1.csv": LEAVER_HISTORY.format(actions=SEVERANCE[1]),
        "timesheet-1.csv": "Record,Timesheet and attendance summary\nPerson ID,U1\n\nPeriod,Regular hours,Overtime hours\n2025-12,160,0\n",
        "account_holder-1.csv": f"Record,Bank details on file\nAccount,ACCT-000111222\nAccount holder,Example Person One\nHolder address,{SHARED}\n",
        "payee_setup-1.csv": f"Record,Payee setup record\nAccount,ACCT-000111222\nPayee name as keyed,Example Person One\n"},
        LEAVER_ENTRIES, "Payroll 2026-02 employee 1001 severance", "Payroll")
    ordered = stored(order, {"purchase_order-1.html": PRICED_ORDER.format(first="192.40")}, {}, "Vendor Nine inv 1", "Accounts Payable")
    carried = {f["code"] for a in (payroll, ordered) for f in a["facts"]}
    assert {"net_pay_exceeds_agreed_payment", "no_time_record_after_leaving", "order_price_differs_from_standard"} <= carried

    doc = signals_doc()
    doc["signals"] = [{**signal("53_pay_after_final_pay", pay, "U2", "employee 1001", amount=10000.0, line=2), "subject_type": "employee"},
                      signal("25_supplier_paid_within_days", order, "U4", "Vendor Nine", amount=500.0, line=3)]
    ledger = [{"ts": "t", "case": "t", "event": "sent", "transaction_id": t, "reason": "r", "expected": None} for t in (pay, order)]
    config = {**CONFIG, "likelihood_ratios": {**CONFIG["likelihood_ratios"], "53_pay_after_final_pay": 2}}
    run, notes = build_run(dataset="t", signals_doc=doc, config=config, staff=people(), relations=[], request_ledger=ledger,
                           currency="EUR", generated_at="2026-01-01T10:00:00+0100", synthetic=True, answers=[payroll, ordered])
    assert validate(run) == []
    told = " | ".join(e["statement"] for e in run["evidence"])
    assert "exceeds the 9,915.37 agreed" in told and "none are expected" in told and "+10.0 percent" in told
    from_master = [e for e in run["evidence"] if e["source"]["id"] == "item_master/list.csv"]
    assert from_master and from_master[0]["source"]["quote"] == "P-01,Housing,each,174.91,SITE-1"
    assert from_master[0]["source"]["source_type"] == "free_file" and from_master[0]["source"]["locator"]["value"] == "5"
    # none of the three accuses or clears anybody
    assert notes["accusation_drafts"] == [] and all(l["proof_level"] <= 2 and l["status"] == "candidate" for l in run["person_case_links"])


# ---- round five: a family learns downward from what was read, without pulling a proven person below the threshold ------

def early_paid(count):
    return [signal("20_fast_payment", f"TX-{i:04d}", "U4", f"Vendor {i:02d}", amount=500.0 + i, line=2 + i) for i in range(1, count + 1)]


def read_plainly(i, **more):
    """An answer whose documents decide nothing and ask for nothing further."""
    return {**answer(f"TX-{i:04d}", {"purchase_order-1.csv": f"Record,Purchase order\nNo.,PO-{i}\nSupplier,Vendor {i:02d}\nCategory,services\n"},
                     f"Vendor {i:02d} inv {i}"), **more}


def test_a_family_learns_from_cases_read_in_full_without_a_finding_and_the_stop_line_cuts_it_sooner():
    signals = early_paid(10)
    above = lambda run: sum(1 for r in run["next_requests"] if not r["below_stop_line"])
    family_of = lambda notes: notes["families"][0]
    run, notes = build(signals, [])
    assert above(run) == 10 and family_of(notes)["evidence"] == "untested"
    # two cases read without a finding: the kind is worth less, the rest is still asked
    run, notes = build(signals, [read_plainly(1), read_plainly(2)])
    assert validate(run) == [] and family_of(notes)["evidence"] == "0 confirmed, 0 cleared, 2 read without a finding"
    assert above(run) == 8 and family_of(notes)["mean"] < family_of(notes)["prior_mean"]
    # the third one takes the kind below the stop line: seven requests are not made
    run, notes = build(signals, [read_plainly(i) for i in (1, 2, 3)])
    assert validate(run) == [] and above(run) == 0 and len(run["next_requests"]) == 7
    assert family_of(notes)["evidence"] == "0 confirmed, 0 cleared, 3 read without a finding" and family_of(notes)["read_without_finding"] == 3
    told = [e["summary"] for e in run["events"] if e["type"] == "probability_changed" and "read in full without a finding" in e["summary"]]
    assert told and "it counts as one case of this kind that did not prove real" in told[0]
    # the cases that were read keep their own status and are not moved by what their siblings lacked
    by_title = {c["case_id"]: c["title"] for c in run["cases"]}
    for link in run["person_case_links"]:
        moved = [r["name"] for r in link["suspicion"]["likelihood_ratios"] if r["name"].startswith("family_evidence")]
        was_read = by_title[link["case_id"]].startswith(("Vendor 01", "Vendor 02", "Vendor 03"))
        assert link["status"] == "candidate" and (moved == [] if was_read else len(moved) == 3), by_title[link["case_id"]]
    assert all(notes["cases"][c]["outcome"] == "inconclusive" for c, t in by_title.items() if t.startswith("Vendor 01"))
    # with the weight at zero the kind learns nothing from them, as before: all seven stay above the line
    doc = signals_doc()
    doc["signals"] = signals
    ledger = [{"ts": "t", "case": "t", "event": "sent", "transaction_id": f"TX-{i:04d}", "reason": "r", "expected": None} for i in (1, 2, 3)]
    deaf = {**CONFIG, "layer_b": {"family_weight_read_without_finding": 0}}
    old, old_notes = build_run(dataset="t", signals_doc=doc, config=deaf, staff=people(), relations=[], request_ledger=ledger,
                               currency="EUR", generated_at="2026-01-01T10:00:00+0100", synthetic=True,
                               answers=[read_plainly(i) for i in (1, 2, 3)])
    assert above(old) == 7 and abs(old_notes["families"][0]["mean"] - old_notes["families"][0]["prior_mean"]) < 1e-9


def test_a_case_that_was_not_read_in_full_teaches_its_family_nothing():
    signals = early_paid(4)
    # a document that was not delivered, or one the code could not read, may hold what decides the case
    for answered in (read_plainly(1, unavailable=["supplier_invoice-1.pdf"]),
                     {**read_plainly(1), "documents": read_plainly(1)["documents"] + [
                         {"document_id": "d-x", "filename": "expense_receipt-1.jpg", "content_type": "image/jpeg",
                          "read_status": "unreadable by code, needs a vision read", "title": "", "fields": 0}]}):
        run, notes = build(signals, [answered])
        family = notes["families"][0]
        assert family["evidence"] == "0 confirmed, 0 cleared, 1 inconclusive" and abs(family["mean"] - family["prior_mean"]) < 1e-9
        assert not any(r["name"].startswith("family_evidence") for l in run["person_case_links"] for r in l["suspicion"]["likelihood_ratios"])


def test_ten_siblings_read_without_a_finding_do_not_pull_a_proven_person_below_the_threshold():
    """A kind of case with a weak rule (ratio 0.5) and ten look-alikes read first: whoever a tie and an act then prove
    is ready all the same, because a case with documents of its own is judged by them."""
    entries = (PAY_ENTRY, "TX-2026-0000311", "TX-2026-0000312")
    pays = [{**signal("56_pay_far_above_peers", tid, "U4", "employee 1001", amount=5000.0, line=i), "subject_type": "employee"}
            for i, tid in enumerate(entries, start=2)]
    others, read = [], []
    for n in range(1, 11):
        number, first = 2000 + n, f"TX-2026-00009{n:02d}"
        for k in range(3):
            others.append({**signal("56_pay_far_above_peers", first if k == 0 else f"TX-2026-0001{n:02d}{k}", "U4", f"employee {number}",
                                    amount=4000.0, line=20 + 3 * n + k), "subject_type": "employee"})
        read.append(answer(first, {"payslip-1.csv": f"Record,Payslip\nEmployee number,{number}\nPay period,2026-01\n"},
                           memo=f"Payroll 2026-01 employee {number}"))
    pay_docs = {"payslip.csv": PAYSLIP, "holder.csv": PAY_HOLDER.format(holder="Outside Person", address="9 Far Street; Elsewhere"),
                "history.csv": RECORD_HISTORY.format(who="Example Person Two (U2)", field="record", new="created")}
    file_text = FILE_OF_TWO.format(contact="Outside Person", address="1 Other Way; Otherton")
    proven = {**answer(PAY_ENTRY, pay_docs, memo="Payroll 2026-01 employee 1001"),
              "facts": [f.as_dict() for f in ghost(file_of_two=file_text) if f.transaction_id == PAY_ENTRY]}
    file_answer = answer(FILE_ENTRY, {"personnel.html": file_text}, memo="Payroll 2026-01 employee 1002")
    spare = [{**signal("56_pay_far_above_peers", f"TX-2026-00030{k}", "U4", "employee 3001", amount=4000.0, line=90 + k),
              "subject_type": "employee"} for k in range(3)]
    doc = signals_doc()
    doc["signals"] = pays + others + spare
    config = {**CONFIG, "likelihood_ratios": {**CONFIG["likelihood_ratios"], "56_pay_far_above_peers": 0.5}}
    answers = read + [proven, file_answer]
    ledger = [{"ts": "t", "case": "t", "event": "sent", "transaction_id": a["transaction_id"], "reason": "r", "expected": None} for a in answers]
    run, notes = build_run(dataset="t", signals_doc=doc, config=config, staff=people(), relations=[], request_ledger=ledger,
                           currency="EUR", generated_at="2026-01-01T10:00:00+0100", synthetic=True, answers=answers)
    assert validate(run) == []
    family = next(f for f in notes["families"] if f["confirmed"])
    assert family["evidence"] == "1 confirmed, 0 cleared, 10 read without a finding"
    creator = next(l for l in run["person_case_links"] if l["person_id"] == "U2")
    assert creator["proof_level"] == 4 and creator["status"] == "ready_to_accuse"
    assert not any("read_without_finding" in r["name"] for r in creator["suspicion"]["likelihood_ratios"])
    assert [d["person_id"] for d in notes["accusation_drafts"]] == ["U2"]
    # the one case nobody has read carries what the ten showed (and what the proven one showed)
    unread = next(c["case_id"] for c in run["cases"] if c["title"].startswith("employee 3001"))
    moved = [r["ratio"] for l in run["person_case_links"] if l["case_id"] == unread for r in l["suspicion"]["likelihood_ratios"]
             if r["name"].startswith("family_evidence")]
    assert len(moved) == 11 and sum(r < 1 for r in moved) == 10 and sum(r > 1 for r in moved) == 1


# ---- a payee outside the supplier list that is what it claims to be: three documents ------------------------------------

WIRE_ENTRIES = {
    "TX-2026-0000001": {"entry_number": "TX-2026-0000001", "source": "General", "memo": "Wire payment - Harmless Capital dues",
                        "document_number": "W-2", "preparer_id": "U1", "posting_date": "01/20/2026", "line": 3, "file": "raw/ledger.csv",
                        "quote": "TX-2026-0000001,General,Wire payment - Harmless Capital dues"},
    "TX-2026-0000003": {"entry_number": "TX-2026-0000003", "source": "General", "memo": "Wire payment - Harmless Capital dues",
                        "document_number": "W-1", "preparer_id": "U1", "posting_date": "01/05/2026", "line": 5, "file": "raw/ledger.csv",
                        "quote": "TX-2026-0000003,General,Wire payment - Harmless Capital dues"},
    "TX-2026-0000007": {"entry_number": "TX-2026-0000007", "source": "Payroll", "memo": "Payroll 2026-01 employee 1001", "document_number": "",
                        "preparer_id": "", "posting_date": "01/25/2026", "line": 9, "file": "raw/ledger.csv",
                        "quote": "TX-2026-0000007,Payroll,Payroll 2026-01 employee 1001"},
}
WIRE_VOUCHER = ("Record,Journal voucher\nJournal entry,TX-2026-0000001\nPrepared by,Example Person One (U1)\n"
                "Approved by,Example Person Two (U2)\nApproval route,workflow\n")
WIRE_SETUP = ("Record,Payee setup record\nAccount,ACCT-000386016\nPayee name as keyed,Harmless Capital\nAddress as keyed,{address}\n"
              "First payment,{first}\nAccount entered on that payment by,{entered}\n")
WIRE_STATEMENT = ("Record,Account statement extract\nPeriod,2025-01-01..2026-01-31\n\n"
                  "Date,Journal entry,Description,Paid out,Counterparty,Account\n"
                  "2026-01-20,TX-2026-0000001,Wire payment - Harmless Capital dues,650.00,{counterparty},ACCT-000386016\n")
WIRE_REGISTRY = """<html><body><h1>Company registry extract</h1>
<table class="kv"><tr><th>Entity</th><td>Harmless Capital</td></tr><tr><th>Registered address</th><td>9867 Foundry Street; Eastmere</td></tr></table>
<h3>Members</h3>
<table><thead><tr><th>Name</th><th>Holding</th></tr></thead><tbody><tr><td>Somebody Outside</td><td>100 percent</td></tr></tbody></table>
</body></html>
"""


def wire_payee(address="9867 Foundry Street; Eastmere", first="TX-2026-0000003", entered="None recorded", counterparty="Harmless Capital",
               registry=True, statement=True):
    texts = {"journal_voucher-1.csv": WIRE_VOUCHER, "payee_setup-1.csv": WIRE_SETUP.format(address=address, first=first, entered=entered)}
    if statement:
        texts["bank_statement-1.csv"] = WIRE_STATEMENT.format(counterparty=counterparty)
    if registry:
        texts["registry_extract-1.html"] = WIRE_REGISTRY
    return facts_of(texts, WIRE_ENTRIES)


def test_a_payee_that_three_documents_show_to_be_what_it_claims_holds_for_whoever_has_no_breach_of_their_own():
    facts = wire_payee()
    named, first = one(facts, "bank_names_payee_as_holder"), one(facts, "first_payment_is_no_employee_pay")
    assert "Counterparty" in named.statement and named.support[0]["quote"].endswith("Harmless Capital") and named.person_id is None
    assert first.support[0]["source_type"] == "ledger" and first.support[0]["locator"] == "5" and "source General" in first.statement
    assert "payee_address_matches_registry" in codes(facts)
    for user in ("U1", "U2"):                                  # prepared and approved in the workflow: no breach of their own
        result = proof.assess(user, facts, rules=["payee_not_in_master"], person_name=people()[user]["name"])
        told = row(result, "payee_not_in_master")
        assert told["outcome"] == proof.HOLDS and told["scope"] == "family" and result["explanation"]["outcome"] == proof.HOLDS, user
        for quote in ("the bank names 'Harmless Capital'", "is the registered address of the company", "neither a payroll nor an expense entry"):
            assert quote in told["why"], quote
    # the bank's own record of the account says the same as the statement line
    by_holder = facts_of({"payee_setup-1.csv": WIRE_SETUP.format(address="x" * 12, first="-", entered="None recorded"),
                          "account_holder-1.csv": "Record,Bank details on file\nAccount,ACCT-000386016\nAccount holder,Harmless Capital\n"})
    assert "Account holder" in one(by_holder, "bank_names_payee_as_holder").statement
    # whoever entered the payee's account and prepared the payment has a breach of their own: for that person it stays open
    own_setup = wire_payee(entered="Example Person One (U1)")
    preparer = proof.assess("U1", own_setup, rules=["payee_not_in_master"], person_name="Example Person One")
    assert row(preparer, "payee_not_in_master")["outcome"] == proof.UNDECIDED and preparer["explanation"]["follow_up"] == "personnel_file"
    assert row(proof.assess("U2", own_setup, rules=["payee_not_in_master"]), "payee_not_in_master")["outcome"] == proof.HOLDS


def test_one_of_the_three_documents_missing_or_failing_leaves_the_payee_row_as_it_was():
    undecided = lambda facts, user="U2": row(proof.assess(user, facts, rules=["payee_not_in_master"]), "payee_not_in_master")["outcome"]
    # no registry extract; no line of the bank for the account; the bank names somebody else
    assert undecided(wire_payee(registry=False)) == proof.UNDECIDED
    assert undecided(wire_payee(statement=False)) == proof.UNDECIDED
    other = wire_payee(counterparty="Somebody Else")
    assert "bank_names_payee_as_holder" not in codes(other) and undecided(other) == proof.UNDECIDED
    # the first payment is an employee's payroll entry (the shape of the first confirmed person), or is not in the ledger
    payroll = wire_payee(first="TX-2026-0000007")
    assert "first_payment_is_no_employee_pay" not in codes(payroll) and undecided(payroll) == proof.UNDECIDED
    assert "first_payment_is_no_employee_pay" not in codes(wire_payee(first="TX-2026-0000999"))
    # the keyed address is not the registered one (the shape of the second confirmed person): refuted for whoever entered it
    wrong = wire_payee(address="9681 Rowan Avenue; Wexcombe", entered="Example Person One (U1)")
    assert "payee_address_differs_from_registry" in codes(wrong, "U1") and undecided(wrong, "U1") == proof.REFUTED
    assert undecided(wrong, "U2") == proof.UNDECIDED


def test_a_payee_cleared_on_three_documents_lowers_its_siblings_as_a_clearing_that_concerns_them():
    wires = [signal("12_payee_not_in_master", f"TX-2026-000000{i}", "U2", f"Payee {i}", amount=500.0 + i, line=2 + i) for i in (1, 4, 5)]
    wires[0]["subject"] = "Harmless Capital"
    texts = {"journal_voucher-1.csv": WIRE_VOUCHER, "bank_statement-1.csv": WIRE_STATEMENT.format(counterparty="Harmless Capital"),
             "payee_setup-1.csv": WIRE_SETUP.format(address="9867 Foundry Street; Eastmere", first="TX-2026-0000003", entered="None recorded"),
             "registry_extract-1.html": WIRE_REGISTRY}
    documents = [(f"d-{i}", read_bytes(text.encode(), name)) for i, (name, text) in enumerate(texts.items(), start=1)]
    facts = answer_facts(documents, "TX-2026-0000001", Context(people(), WIRE_ENTRIES, entry_pattern_from("TX-2026-0000001")))
    held = {"transaction_id": "TX-2026-0000001", "status": "ready", "unavailable": [],
            "entry": {"memo": "Wire payment - Harmless Capital dues", "document_number": "", "source": "General", "posting_date": "01/20/2026"},
            "documents": [{"document_id": i, "filename": d.filename, "content_type": d.content_type, "read_status": d.status,
                           "title": d.title, "fields": len(d.fields)} for i, d in documents],
            "facts": [f.as_dict() for f in facts]}
    run, notes = build(wires, [held])
    assert validate(run) == []
    cleared = next(c for c in run["cases"] if c["title"].startswith("Harmless Capital"))
    assert cleared["queue"] == "cleared" and notes["cases"][cleared["case_id"]]["outcome"] == "cleared"
    family = notes["families"][0]
    assert family["evidence"] == "0 confirmed, 1 cleared" and family["cleared_for_own_reason"] == 0 and family["mean"] < family["prior_mean"]
    siblings = [l for l in run["person_case_links"] if l["case_id"] != cleared["case_id"]]
    assert siblings and all(any(r["name"] == "family_evidence_0_confirmed_1_cleared" for r in l["suspicion"]["likelihood_ratios"]) for l in siblings)


# ---- tie and act with the same person in a case that only a rule without a row of its own flagged ----------------------

def test_tie_and_act_without_a_declaration_reach_level_three_where_the_flagging_rule_has_no_row_of_its_own():
    """Split orders and costs moved to fixed assets have no innocent explanation of their own that could refute; the
    row for an undeclared interest does not hang on the rule, and 'refuted' wins over 'undecided'."""
    tied = facts_of(supplier_documents(**{"registry_extract-1.html": SHAREHOLDER, "register-1.csv": NOT_DECLARED}))
    declared = facts_of(supplier_documents(**{"registry_extract-1.html": SHAREHOLDER, "register-1.csv": DECLARED}))
    for rule in ("split_orders_cluster", "expense_moved_to_fixed_assets"):
        result = proof.assess("U1", tied, rules=[rule], person_name="Example Person One")
        assert row(result, "interest")["outcome"] == proof.REFUTED and result["explanation"]["outcome"] == proof.REFUTED, rule
        assert result["level"] >= 3 and proof.RATIO_REFUTED in ratio_names(result), rule
        # a tie without an act stays at level two, and a declaration in time still clears
        bystander = proof.assess("U4", tied, rules=[rule], person_name="Example Person Four")
        assert bystander["level"] <= 2 and bystander["explanation"]["outcome"] != proof.REFUTED, rule
        cleared = proof.assess("U1", declared, rules=[rule], person_name="Example Person One")
        assert row(cleared, "interest")["outcome"] == proof.HOLDS and cleared["explanation"]["outcome"] != proof.REFUTED, rule



def test_no_time_records_alone_do_not_keep_a_covered_leaver_open_but_a_second_mark_does():
    no_hours = "Record,Timesheet and attendance summary\nPerson ID,U1\n\nPeriod,Regular hours,Overtime hours\nNone recorded,-,-\n"
    salaried = leaver(**{"timesheet-1.csv": no_hours})
    assert "no_time_records" in codes(salaried)
    for user in ("U1", "U2"):
        result = proof.assess(user, salaried, rules=["pay_after_final_pay"], subject_user="U1")
        told = row(result, "payroll_gap")
        assert told["outcome"] == proof.HOLDS and "No time records are on file" in told["why"], user
    # with no manager on record as well, or with the account held by somebody else, the case stays open
    unmanaged = leaver(manager="None recorded", **{"timesheet-1.csv": no_hours})
    assert {"no_time_records", "no_manager_recorded"} <= codes(unmanaged)
    assert row(proof.assess("U1", unmanaged, rules=["pay_after_final_pay"], subject_user="U1"), "payroll_gap")["outcome"] == proof.UNDECIDED
    foreign = leaver(holder="Example Person Three", **{"timesheet-1.csv": no_hours})
    assert row(proof.assess("U1", foreign, rules=["pay_after_final_pay"], subject_user="U1"), "payroll_gap")["outcome"] == proof.UNDECIDED


# ---- revenue: the release of an unshipped goods invoice and the releaser's own incentive, with one person ---------------

NARROW = INCENTIVE.format(period="2026-Q1", booked="1100.00", credited="0.00", clawback="0.00")      # met by 100, the invoice is 500
WITH_CREDITS = INCENTIVE.format(period="2026-Q1", booked="1030.00", credited="50.00", clawback="0.00")


def test_release_and_own_incentive_with_the_same_person_refute_and_either_half_alone_does_not():
    released_by = lambda who, **more: sale(overridden=who, contract=NO_CONTRACT, history=False, **more)
    # both halves with U1: the representative lifted the hold himself, nothing was shipped, no contract, and his target hung on it
    both = released_by("Example Person One (U1)", extra={"incentive_statement-1.csv": NARROW})
    result = proof.assess("U1", both, rules=["sale_not_shipped_or_unpaid"], person_name="Example Person One")
    told = row(result, "sale_without_shipment")
    assert told["outcome"] == proof.REFUTED and result["level"] >= 3 and proof.RATIO_REFUTED in ratio_names(result)
    for said in ("lifted the billing hold", "nothing was dispatched", "Act and own benefit with the same person",
                 "No answered case has confirmed this combination yet"):
        assert said in told["why"], said
    # the release alone (whoever released had no incentive at stake): an act in the role
    alone = released_by("Example Person One (U1)")
    assert row(proof.assess("U1", alone, rules=["sale_not_shipped_or_unpaid"]), "sale_without_shipment")["outcome"] == proof.UNDECIDED
    # the two halves with two people (the practice case): U2 released, the target is U1's. Nobody is refuted
    split = released_by("Example Person Two (U2)", extra={"incentive_statement-1.csv": NARROW})
    for user in ("U1", "U2"):
        open_ = proof.assess(user, split, rules=["sale_not_shipped_or_unpaid"], person_name=people()[user]["name"])
        assert row(open_, "sale_without_shipment")["outcome"] == proof.UNDECIDED and open_["level"] == 2, user
        assert proof.RATIO_REFUTED not in ratio_names(open_)
    # a contract that provides for billing before delivery, or a delivery note, takes the release its weight
    covered = sale(overridden="Example Person One (U1)", history=False, extra={"incentive_statement-1.csv": NARROW})
    assert row(proof.assess("U1", covered, rules=["sale_not_shipped_or_unpaid"]), "sale_without_shipment")["outcome"] == proof.HOLDS
    shipped = sale(overridden="Example Person One (U1)", contract=NO_CONTRACT, history=False, shipped="DN-7,2026-01-12",
                   extra={"incentive_statement-1.csv": NARROW})
    assert row(proof.assess("U1", shipped, rules=["sale_not_shipped_or_unpaid"]), "sale_without_shipment")["outcome"] == proof.UNDECIDED
    # a service order needs no shipment: no refutation either
    service = sale(kind="services", overridden="Example Person One (U1)", contract=NO_CONTRACT, history=False,
                   extra={"incentive_statement-1.csv": NARROW})
    assert row(proof.assess("U1", service, rules=["sale_not_shipped_or_unpaid"]), "sale_without_shipment")["outcome"] != proof.REFUTED


def test_the_credit_note_row_refutes_only_with_the_same_two_halves_and_stays_a_lead_otherwise():
    credit = {"credit_note-1.csv": CREDIT.format(reason="service credit agreed"), "incentive_statement-1.csv": WITH_CREDITS}
    both = sale(overridden="Example Person One (U1)", contract=NO_CONTRACT, history=False, extra=credit)
    assert "target_met_only_with_credited_invoices" in codes(both, "U1")
    result = proof.assess("U1", both, rules=["credit_after_year_end"], person_name="Example Person One")
    assert row(result, "credit_note")["outcome"] == proof.REFUTED and result["level"] >= 3
    # the statement alone, or the release by somebody else: a lead on the representative, never proof
    lead = proof.assess("U1", facts_of(credit), rules=["credit_after_year_end"], person_name="Example Person One")
    assert row(lead, "credit_note")["outcome"] == proof.UNDECIDED and lead["level"] < 3
    other = sale(overridden="Example Person Two (U2)", contract=NO_CONTRACT, history=False, extra=credit)
    for user in ("U1", "U2"):
        assert row(proof.assess(user, other, rules=["credit_after_year_end"]), "credit_note")["outcome"] == proof.UNDECIDED, user


def test_two_lines_without_a_receipt_are_not_one_receipt_claimed_twice():
    """On the synthetic companies a claim form writes 'no receipt required' into the receipt column of an allowance line;
    two such lines made an innocent claimant look proven."""
    from engine.facts import is_receipt_reference
    form = ("Record,Expense claim\nEmployee,Example Person One (U1)\n\nLine,Merchant,Claimed,Receipt amount,Receipt no\n"
            "1,Per diem,40.00,40.00,{first}\n2,Per diem,40.00,40.00,{second}\n")
    for words in ("no receipt required", "None", "n/a", "-", "not required (allowance 2)"):
        facts = facts_of({"claim-1.csv": form.format(first=words, second=words)})
        assert "same_receipt_claimed_twice" not in codes(facts), words
        result = proof.assess("U1", facts, rules=["expense_claims"], subject_user="U1", person_name="Example Person One")
        assert result["level"] < 3 and result["explanation"]["outcome"] != proof.REFUTED, words
    # the same receipt number on two lines is what it always was
    twice = facts_of({"claim-1.csv": form.format(first="R-78", second="R-78")})
    assert "same_receipt_claimed_twice" in codes(twice)
    assert is_receipt_reference("R-78") and is_receipt_reference("2026/0041") and not is_receipt_reference("no receipt required")
    assert not is_receipt_reference("") and not is_receipt_reference(None) and not is_receipt_reference("receipt lost, see note 3")


def test_ten_payees_cleared_on_three_documents_do_not_pull_a_proven_person_on_the_ledger_lines_below_the_threshold():
    """A clearing that concerns the siblings lowers the cases nobody has read; whoever a tie and an act prove in a case
    with documents of its own stays ready, also with a weak rule (ratio 0.5) and ten harmless payees read before."""
    from tests.test_lessons import HOME, PAYEE_DOCS
    def stored(tid, texts, entries, extra=()):
        documents = [(f"d-{tid}-{i}", read_bytes(text.encode(), name)) for i, (name, text) in enumerate(texts.items(), start=1)]
        context = Context(people(), entries, entry_pattern_from("TX-2026-0000001"))
        facts = answer_facts(documents, tid, context, extra=list(extra))
        return documents, {"transaction_id": tid, "status": "ready", "unavailable": [],
                           "entry": {"memo": "Wire payment", "document_number": "", "source": "General", "posting_date": "01/20/2026"},
                           "documents": [{"document_id": i, "filename": d.filename, "content_type": d.content_type, "read_status": d.status,
                                          "title": d.title, "fields": len(d.fields)} for i, d in documents],
                           "facts": [f.as_dict() for f in facts]}
    harmless, signals = [], []
    for n in range(1, 11):
        tid, payee = f"TX-2026-00002{n:02d}", f"Harmless Payee {n:02d}"
        texts = {"journal_voucher-1.csv": WIRE_VOUCHER.replace("Example Person One (U1)", "Example Person Three (U3)")
                                                      .replace("Example Person Two (U2)", "Example Person Four (U4)"),
                 "bank_statement-1.csv": WIRE_STATEMENT.format(counterparty=payee).replace("Harmless Capital", payee),
                 "payee_setup-1.csv": WIRE_SETUP.format(address="9867 Foundry Street; Eastmere", first="TX-2026-0000003",
                                                        entered="None recorded").replace("Harmless Capital", payee),
                 "registry_extract-1.html": WIRE_REGISTRY.replace("Harmless Capital", payee)}
        harmless.append(stored(tid, texts, WIRE_ENTRIES)[1])
        signals.append(signal("12_payee_not_in_master", tid, "U3", payee, amount=500.0 + n, line=10 + n))
    # the proven one: the payee's owner is a household member of U2, who approved the wire and stands on the ledger lines
    proven_tid, file_tid = "TX-2026-0000301", "TX-2026-0000302"
    proven_documents = [(f"d-{proven_tid}-{i}", read_bytes(text.encode(), name)) for i, (name, text) in enumerate(PAYEE_DOCS.items(), start=1)]
    file_documents = [(f"d-{file_tid}-1", read_bytes(HOME.encode(), "personnel.html"))]
    ties = entity_ties([(proven_tid, proven_documents), (file_tid, file_documents)], Context(people(), {}, entry_pattern_from(proven_tid)))
    proven = stored(proven_tid, PAYEE_DOCS, {}, extra=ties[proven_tid])[1]
    file_answer = stored(file_tid, {"personnel.html": HOME}, {})[1]
    signals.append(signal("12_payee_not_in_master", proven_tid, "U2", "Vendor Nine", amount=900.0, line=40))
    signals.append(signal("12_payee_not_in_master", "TX-2026-0000401", "U3", "Unread Payee", amount=450.0, line=41))
    doc = signals_doc()
    doc["signals"] = signals
    config = {**CONFIG, "likelihood_ratios": {**CONFIG["likelihood_ratios"], "12_payee_not_in_master": 0.5}}
    answers = harmless + [proven, file_answer]
    ledger = [{"ts": "t", "case": "t", "event": "sent", "transaction_id": a["transaction_id"], "reason": "r", "expected": None} for a in answers]
    run, notes = build_run(dataset="t", signals_doc=doc, config=config, staff=people(), relations=[], request_ledger=ledger,
                           currency="EUR", generated_at="2026-01-01T10:00:00+0100", synthetic=True, answers=answers)
    assert validate(run) == []
    family = next(f for f in notes["families"] if f["confirmed"])
    assert family["evidence"] == "1 confirmed, 10 cleared" and family["cleared_for_own_reason"] == 0
    tied = next(l for l in run["person_case_links"] if l["person_id"] == "U2" and l["proof_level"] >= 3)
    assert tied["status"] == "ready_to_accuse" and tied["suspicion"]["posterior_probability"] >= 0.9
    assert not any(r["name"].startswith("family_evidence") and r["ratio"] < 1 for r in tied["suspicion"]["likelihood_ratios"])
    assert [d["person_id"] for d in notes["accusation_drafts"]] == ["U2"]
    # the payee nobody has read carries the ten clearings
    unread = next(c["case_id"] for c in run["cases"] if c["title"].startswith("Unread Payee"))
    lowered = [r["ratio"] for l in run["person_case_links"] if l["case_id"] == unread for r in l["suspicion"]["likelihood_ratios"]
               if r["name"].startswith("family_evidence") and r["ratio"] < 1]
    assert len(lowered) == 10
