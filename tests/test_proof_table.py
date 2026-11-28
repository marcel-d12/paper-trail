"""The table of innocent explanations: every row holds, is refuted, or stays undecided. All names and IDs are invented."""

import pytest

from engine import proof
from engine.documents import read_bytes
from engine.export import build_run, validate
from engine.facts import Context, answer_facts, entry_pattern_from, load_disclosures
from tests.synthetic import DOC_CONFIG, signals_doc, staff
from tests.test_documents import ENTRIES, HISTORY, HTML, REGISTRY, VOUCHER, WIRE
from tests.test_export import sent

ONE = "TX-2026-0000001"

SAME_PERSON = """Record,Journal voucher
Journal entry,TX-2026-0000001
Prepared by,Example Person One (U1)
Approved by,Example Person One (U1)

Account,Debit,Credit
Fees,10.00,
Cash,,10.00
"""

VENDOR_MASTER = """Record,Supplier master data
Number,V-9

Supplier ID,Name,Remittance account,Onboarded on
V-9,Vendor Nine,ACCT-000999000,2026-02-01
"""

REGISTER_FILE = """Record,Register of disclosed outside interests
Source,Test Co
Filter,all

Filed on,Employee,Supplier,Supplier ID,Nature
{rows}
"""
DECLARED_EARLY = "2026-01-15,Example Person Two (U2),Vendor Nine,V-9,ownership interest in supplier"
DECLARED_LATE = "2026-03-01,Example Person Two (U2),Vendor Nine,V-9,ownership interest in supplier"
SOMEBODY_ELSE = "2025-06-01,Example Person One (U1),Vendor Four,V-4,small shareholding in a supplier"
RELATIVE = '2025-06-01,Example Person Two (U2),-,-,"a relative owns Vendor Nine, which provides services to the company"'

PAID_ELSEWHERE = """Record,Payment run instruction
Journal entry,TX-2026-0000001
Supplier,Vendor Nine (V-9)
Beneficiary account,ACCT-000111222
Beneficiary account keyed manually by,Example Person One (U1)
"""

ADJUSTED = """Record,Accounts payable voucher
Journal entry,TX-2026-0000001

Later adjustment,Journal entry,Posted on,Amount
credit note,TX-2026-0000009,2026-02-03,100.00
"""

DUPLICATE_HISTORY = """Record,Change history about a ledger entry
Records,"TX-2026-0000020, TX-2026-0000022"

Changed at,Changed by,Record,Record type,Field,Old value,New value
2026-01-05 10:00,Example Person One (U1),TX-2026-0000022,purchases,dup_check,flagged,overridden
"""

CLAIM = """Record,Expense claim form
Claim,EC-1
Claimant,Example Person One
Later adjustments,{adjustment}

{table}
"""
OVER_RECEIPT = "Line,Merchant,Claimed,Receipt amount,Receipt no\n1,Hotel,300.00,120.00,R-77\n2,Taxi,40.00,40.00,R-78\n3,Taxi,40.00,40.00,R-78"
ALLOWANCE = "Line,Merchant,Claimed,Note\n1,Daily travel allowance,499.00,allowance per travel policy; no receipt required"

STATEMENT = """Record,Account statement extract
Account,ACCT-000000001

Date,Journal entry,Description,Paid out,Counterparty,Account
2026-01-20,TX-2026-0000001,Expense claim EC-1,300.00,Example Person One (U1),ACCT-000111222
"""
PAYEE = "Record,Payee setup record\nAccount,ACCT-000111222\nPayee name as keyed,{name}\nFirst payment,TX-2026-0000007\n"
HOLDER = "Record,Bank details on file\nAccount,ACCT-000111222\nAccount holder,Example Person One\n"

CONTRACT = """Record,Supplier contract file
Party,Vendor Nine

Reference,Contract type,Signed on
C-1,service agreement,2025-12-01
"""

PERSONNEL = """Record,Personnel file
Person ID,U1
Leave date,2026-01-10

HR action,Effective on,Reference
{action}
"""
REACTIVATED = """Record,Change history about a ledger entry

Changed at,Changed by,Record,Record type,Field,Old value,New value
2026-01-20 09:00,Example Person Two (U2),U1,payroll,status,left,active
"""
PAYROLL_ENTRIES = {ONE: {"entry_number": ONE, "source": "Payroll", "memo": "Payroll 2026-01 employee 1001", "document_number": "",
                         "preparer_id": "", "posting_date": "01/25/2026", "line": 3, "quote": f"{ONE},01/25/2026,Payroll,Payroll 2026-01 employee 1001",
                         "file": "raw/ledger.csv"}}


def register(tmp_path, *rows):
    folder = tmp_path / "records" / "disclosures"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "all.csv").write_text(REGISTER_FILE.format(rows="\n".join(rows)), encoding="utf-8")
    (tmp_path / "records" / "index.csv").write_text("path,kind,title\ndisclosures/all.csv,disclosures,Register of disclosed outside interests\n")
    return load_disclosures(tmp_path / "records", staff())


def facts_of(texts, entries=None, disclosures=None):
    documents = [(f"d-{i}", read_bytes(text.encode(), name)) for i, (name, text) in enumerate(texts.items(), start=1)]
    return answer_facts(documents, ONE, Context(staff(), entries or ENTRIES, entry_pattern_from(ONE), disclosures))


def codes(facts):
    return {f.code for f in facts}


def outcome(result, key):
    return next(r["outcome"] for r in result["explanation"]["rows"] if r["key"] == key)


def names(result):
    return [r["name"] for r in result["ratios"]]


def test_the_table_has_a_row_for_every_kind_the_engine_decides():
    table = proof.explanation_table()
    assert [r["key"] for r in table] == ["self_approval", "interest", "early_payment", "goods_past_stores", "duplicate_payment",
                                         "bank_details_changed", "expense_claims", "payee_not_in_master", "sale_without_shipment", "credit_note",
                                         "stock_count", "split_orders", "costs_to_fixed_assets", "payroll_gap"]
    assert all(r["clearing_scope"] == "case" for r in table)
    # one measured exception: a supplier paid within days as a rule that turns out to have short terms lowers its siblings
    assert proof.clearing_scope("early_payment", "25_supplier_paid_within_days+repeats") == "family"
    assert proof.clearing_scope("early_payment", "20_fast_payment") == "case"
    assert proof.clearing_scope("interest", "25_supplier_paid_within_days") == "case"
    assert all(r[k] for r in table for k in ("situation", "innocent", "holds", "refuted", "undecided", "follow_up"))


# ---- self approval -------------------------------------------------------------------------------------------

def test_self_approval_holds_under_a_delegation_is_refuted_by_an_override_and_is_undecided_without_one():
    rules = ["self_approval"]
    covered = proof.assess("U1", facts_of({"voucher.csv": SAME_PERSON}), rules=rules, free_checks={"self_approval": proof.HOLDS})
    assert covered["explanation"]["outcome"] == proof.HOLDS and covered["level"] == 2 and proof.RATIO_INNOCENT in names(covered)
    # a delegation covers the date, but the voucher records the route 'override': the delegate approved their own entry
    # outside the workflow. That is said as it is documented and stays undecided; nobody is cleared, nobody is accused.
    both = proof.assess("U1", facts_of({"voucher.csv": VOUCHER}), rules=rules, free_checks={"self_approval": proof.HOLDS})
    assert outcome(both, "self_approval") == proof.UNDECIDED and both["explanation"]["outcome"] == proof.UNDECIDED
    assert both["level"] == 2 and proof.RATIO_INNOCENT not in names(both) and proof.RATIO_REFUTED not in names(both)
    assert "delegation covers the posting date" in both["note"] and "'override'" in both["note"]
    # no delegation and an override: an act by that person. It refutes only together with a tie between the payee and them.
    overridden = proof.assess("U1", facts_of({"voucher.csv": VOUCHER}), rules=rules, free_checks={"self_approval": proof.REFUTED})
    assert outcome(overridden, "self_approval") == proof.UNDECIDED and overridden["level"] == 2 and "an act, not a benefit" in overridden["note"]
    tied = proof.assess("U1", facts_of({"voucher.csv": VOUCHER, "history.csv": HISTORY, "wire.csv": WIRE, "payee.html": HTML}),
                        rules=rules, free_checks={"self_approval": proof.REFUTED})
    assert outcome(tied, "self_approval") == proof.REFUTED and tied["level"] == 4
    assert tied["explanation"]["free_rules"] == ["self_approval"] and "override" in tied["steps"][-2]["statement"]
    plain = proof.assess("U1", facts_of({"voucher.csv": SAME_PERSON}), rules=rules, free_checks={"self_approval": proof.REFUTED})
    assert outcome(plain, "self_approval") == proof.UNDECIDED and plain["level"] == 2 and plain["note"].startswith("Undecided")
    assert plain["explanation"]["follow_up"] == "none"          # another entry of the same payee brings the same documents
    untestable = proof.assess("U1", facts_of({"voucher.csv": VOUCHER}), rules=rules, free_checks={"self_approval": "not_testable"})
    assert untestable["level"] == 2 and "could not be made" in untestable["note"]


# ---- an employee tied to the counterparty --------------------------------------------------------------------------

def test_a_declaration_in_the_free_register_before_onboarding_clears_the_partner(tmp_path):
    found = register(tmp_path, SOMEBODY_ELSE, DECLARED_EARLY)
    assert [f["file"] for f in found["files"]] == ["disclosures/all.csv"] and len(found["rows"]) == 2   # the index is not a register
    facts = facts_of({"registry.html": REGISTRY, "master.csv": VENDOR_MASTER}, disclosures=found)
    declared = next(f for f in facts if f.code == "interest_disclosed")
    assert declared.source_type == "free_file" and declared.document_id == "disclosures/all.csv" and declared.locator == "7"
    assert declared.quote == DECLARED_EARLY and "on or before the onboarding date 2026-02-01" in declared.statement
    result = proof.assess("U2", facts, rules=["fast_payment"], person_name="Example Person Two")
    assert outcome(result, "interest") == proof.HOLDS and result["level"] == 2
    assert names(result) == [proof.RATIO_IDENTITY, proof.RATIO_INNOCENT] and "line 7" in result["note"]


def test_a_late_or_missing_declaration_refutes_and_an_unreadable_register_decides_nothing(tmp_path):
    # The tie refutes only for a person who also acts on the entry (here: the owner requested the order).
    order = {"order.csv": "Record,Purchase order\nRequested by,Example Person Two (U2)\n"}
    late = facts_of({"registry.html": REGISTRY, "master.csv": VENDOR_MASTER, **order}, disclosures=register(tmp_path, DECLARED_LATE))
    assert "interest_disclosed_late" in codes(late) and "after the onboarding date" in next(f for f in late if f.code == "interest_disclosed_late").statement
    too_late = proof.assess("U2", late, rules=["fast_payment"])
    assert outcome(too_late, "interest") == proof.REFUTED and too_late["level"] == 4      # the registry and the register

    nothing = facts_of({"registry.html": REGISTRY, "master.csv": VENDOR_MASTER, **order}, disclosures=register(tmp_path, SOMEBODY_ELSE))
    searched = next(f for f in nothing if f.code == "no_disclosure_in_register")
    assert searched.quote == "Filed on,Employee,Supplier,Supplier ID,Nature" and searched.locator == "5"
    assert "searched in full (1 entry)" in searched.statement and searched.person_id == "U2"
    undeclared = proof.assess("U2", nothing, rules=["fast_payment"])
    assert undeclared["level"] == 4 and [s["level"] for s in undeclared["steps"]] == [2, 3, 4]

    # A tie without an act: the same owner, undeclared, on no document of the order. Not established on the practice case.
    apart = facts_of({"registry.html": REGISTRY, "master.csv": VENDOR_MASTER}, disclosures=register(tmp_path, SOMEBODY_ELSE))
    only_tied = proof.assess("U2", apart, rules=["fast_payment"])
    assert outcome(only_tied, "interest") == proof.UNDECIDED and only_tied["level"] == 2 and names(only_tied) == []
    late_only = proof.assess("U2", facts_of({"registry.html": REGISTRY, "master.csv": VENDOR_MASTER},
                                            disclosures=register(tmp_path, DECLARED_LATE)), rules=["fast_payment"])
    assert outcome(late_only, "interest") == proof.UNDECIDED and "a tie without an act" in late_only["note"] and late_only["level"] == 2

    no_register = proof.assess("U2", facts_of({"registry.html": REGISTRY, "master.csv": VENDOR_MASTER, **order}), rules=["fast_payment"])
    assert outcome(no_register, "interest") == proof.UNDECIDED and no_register["level"] == 2
    assert no_register["explanation"]["follow_up"] == "none"


# ---- duplicate payment ---------------------------------------------------------------------------------------------

def test_duplicate_payment_holds_with_an_adjustment_and_is_refuted_only_by_another_account():
    rules = ["duplicate_payment"]
    caught = facts_of({"voucher.csv": ADJUSTED})
    assert "later_adjustment_recorded" in codes(caught)
    assert proof.assess("U1", caught, rules=rules)["explanation"]["outcome"] == proof.HOLDS

    elsewhere = facts_of({"master.csv": VENDOR_MASTER, "payment.csv": PAID_ELSEWHERE})
    other = next(f for f in elsewhere if f.code == "payment_to_other_account")
    assert other.person_id == "U1" and "ACCT-000999000" in other.statement
    keyed = proof.assess("U1", elsewhere, rules=rules)
    assert outcome(keyed, "duplicate_payment") == proof.REFUTED and keyed["level"] == 3     # one document: not two independent sources
    assert proof.assess("U2", elsewhere, rules=rules)["level"] == 1                          # the breach is documented, U2 is not named

    override_only = facts_of({"history.csv": DUPLICATE_HISTORY})
    assert "duplicate_check_overridden" in codes(override_only)
    clerk = proof.assess("U1", override_only, rules=rules, free_checks={"duplicate_payment": proof.REFUTED})
    # an override is an active bypass of a control by a named person (not a routine role), and still only an act
    assert outcome(clerk, "duplicate_payment") == proof.UNDECIDED and clerk["level"] == 2
    assert "overrode the duplicate check on 1 invoice(s)" in clerk["note"] and "Capped" not in clerk["note"]
    assert clerk["explanation"]["follow_up"] == "any" and names(clerk) == [proof.RATIO_BREACH]
    # once the payment record shows the supplier's own account the money reached the supplier itself: a repeated billing or
    # an error, from which nobody else gained. That holds, override or not (the practice API did not establish such a person).
    paid_right = facts_of({"history.csv": DUPLICATE_HISTORY, "master.csv": VENDOR_MASTER,
                           "payment.csv": PAID_ELSEWHERE.replace("ACCT-000111222", "ACCT-000999000")})
    assert "payment_to_suppliers_own_account" in codes(paid_right) and "payment_to_other_account" not in codes(paid_right)
    settled = proof.assess("U1", paid_right, rules=rules, free_checks={"duplicate_payment": proof.REFUTED})
    assert outcome(settled, "duplicate_payment") == proof.HOLDS and "reached the supplier itself" in settled["note"]
    assert outcome(proof.assess("U1", paid_right, rules=["invoice_repeats_amount"]), "duplicate_payment") == proof.HOLDS


# ---- expense claims and the claimant's own account ------------------------------------------------------------------------

def test_expense_claims_need_a_receipt_that_says_less_and_an_allowance_alone_is_undecided():
    rules = ["expense_claims"]
    over = facts_of({"claim.csv": CLAIM.format(adjustment="None recorded", table=OVER_RECEIPT)})
    assert {"claim_exceeds_receipt", "same_receipt_claimed_twice"} <= codes(over)
    claimant = proof.assess("U1", over, rules=rules, subject_user="U1", person_name="Example Person One")
    assert outcome(claimant, "expense_claims") == proof.REFUTED and claimant["level"] == 3
    assert "300.00 against a receipt of 120.00" in claimant["steps"][-1]["statement"]
    assert proof.assess("U2", over, rules=rules, subject_user="U1")["level"] <= 1            # the approver is not the claimant

    allowance = facts_of({"claim.csv": CLAIM.format(adjustment="None recorded", table=ALLOWANCE)})
    undecided = proof.assess("U1", allowance, rules=rules, subject_user="U1", free_checks={"expense_claims": proof.REFUTED})
    assert outcome(undecided, "expense_claims") == proof.UNDECIDED and undecided["level"] == 2
    assert undecided["ratios"] == [] and "suspicion, not proof" in undecided["note"] and undecided["explanation"]["follow_up"] == "none"

    repaid = facts_of({"claim.csv": CLAIM.format(adjustment="repaid on 2026-02-01", table=ALLOWANCE)})
    assert proof.assess("U1", repaid, rules=rules, subject_user="U1")["explanation"]["outcome"] == proof.HOLDS


def test_a_payment_to_the_named_persons_own_account_is_routine():
    own = facts_of({"statement.csv": STATEMENT, "payee.csv": PAYEE.format(name="Example Person One"), "holder.csv": HOLDER})
    link = next(f for f in own if f.type == "link")
    assert link.code == "payment_to_employees_own_account" and link.family == "reference" and "own name" in link.statement
    assert "account_holder_is_named_payee" in codes(own) and not [f for f in own if f.family == "identity"]
    result = proof.assess("U1", own, rules=["expense_claims"], subject_user="U1")
    assert result["level"] == 2 and proof.RATIO_IDENTITY not in names(result)

    # the same account keyed under another name is a tie to somebody else
    foreign = facts_of({"statement.csv": STATEMENT.replace("Example Person One (U1)", "Vendor Nine"),
                        "payee.csv": PAYEE.format(name="Vendor Nine"), "holder.csv": HOLDER})
    assert {f.code for f in foreign if f.family == "identity"} == {"counterparty_account_is_employee_account", "person_named_as_owner"}
    # no document says under which name the account is keyed: nothing shows it was meant to be somebody else's
    unnamed = facts_of({"statement.csv": STATEMENT.replace("Example Person One (U1)", "-"),
                        "payee.csv": "Record,Payee setup record\nAccount,ACCT-000111222\nFirst payment,TX-2026-0000007\n"})
    assert next(f for f in unnamed if f.type == "link").code == "employee_account_without_payee_name"


# ---- a payee outside the master data ------------------------------------------------------------------------------------

def test_payee_outside_the_master_data_holds_with_a_contract_or_a_disclosed_related_party(tmp_path):
    rules = ["payee_not_in_master"]
    with_contract = facts_of({"wire.csv": WIRE, "contract.csv": CONTRACT})
    assert "contract_on_file" in codes(with_contract)
    assert proof.assess("U1", with_contract, rules=rules)["explanation"]["outcome"] == proof.HOLDS

    related = facts_of({"wire.csv": WIRE}, disclosures=register(tmp_path, SOMEBODY_ELSE, RELATIVE))
    named = next(f for f in related if f.code == "related_party_disclosed")
    assert named.source_type == "free_file" and named.locator == "7" and "a relative owns Vendor Nine" in named.statement
    assert proof.assess("U1", related, rules=rules)["explanation"]["outcome"] == proof.HOLDS

    tied = facts_of({"voucher.csv": VOUCHER, "history.csv": HISTORY, "wire.csv": WIRE, "payee.html": HTML})
    payee_tied = proof.assess("U1", tied, rules=rules, free_checks={"payee_not_in_master": proof.REFUTED})
    assert outcome(payee_tied, "payee_not_in_master") == proof.REFUTED and payee_tied["level"] == 4
    nobody = proof.assess("U1", facts_of({"wire.csv": WIRE}), rules=rules, free_checks={"payee_not_in_master": proof.REFUTED})
    assert outcome(nobody, "payee_not_in_master") == proof.UNDECIDED and nobody["level"] == 0


# ---- pay after a break ---------------------------------------------------------------------------------------------------

def test_pay_after_a_leave_date_is_not_refuted_by_whoever_changed_the_record():
    rules = ["payroll_gap"]
    left = {"personnel.csv": PERSONNEL.format(action="None recorded,-,-")}
    reactivated = facts_of({**left, "history.csv": REACTIVATED}, entries=PAYROLL_ENTRIES)
    after = next(f for f in reactivated if f.code == "paid_after_leave_date")
    assert after.detail == {"leave_date": "2026-01-10", "paid_on": "2026-01-25"} and after.support[0]["source_type"] == "ledger"
    assert "payroll_record_changed_after_leave" in codes(reactivated)
    changer = proof.assess("U2", reactivated, rules=rules)       # changing the record is an act: a breach, level 2, nothing refuted
    assert outcome(changer, "payroll_gap") == proof.UNDECIDED and changer["level"] == 2 and proof.RATIO_REFUTED not in names(changer)

    nobody = proof.assess("U2", facts_of(left, entries=PAYROLL_ENTRIES), rules=rules)
    assert outcome(nobody, "payroll_gap") == proof.UNDECIDED and "no document shows who" in nobody["explanation"]["rows"][0]["why"]

    rehired = facts_of({"personnel.csv": PERSONNEL.format(action="rehire,2026-01-15,HR-9"), "history.csv": REACTIVATED}, entries=PAYROLL_ENTRIES)
    assert "rehire_recorded" in codes(rehired)
    assert proof.assess("U2", rehired, rules=rules)["explanation"]["outcome"] == proof.HOLDS


def test_a_kind_of_case_without_a_row_never_reaches_level_three():
    elsewhere = facts_of({"master.csv": VENDOR_MASTER, "payment.csv": PAID_ELSEWHERE})
    result = proof.assess("U1", elsewhere, rules=["split_below_limit"])
    assert result["explanation"]["outcome"] is None and result["level"] == 2 and result["explanation"]["rows"] == []


# ---- through the exporter ---------------------------------------------------------------------------------------------------

def held_answer(texts, entries=None, disclosures=None, transaction_id=ONE):
    documents = [(f"d-{transaction_id}-{i}", read_bytes(text.encode(), name)) for i, (name, text) in enumerate(texts.items(), start=1)]
    context = Context(staff(), entries or ENTRIES, entry_pattern_from(transaction_id), disclosures)
    return {"transaction_id": transaction_id, "status": "ready", "unavailable": [],
            "documents": [{"document_id": i, "filename": d.filename, "content_type": d.content_type, "read_status": d.status,
                           "title": d.title, "fields": len(d.fields)} for i, d in documents],
            "facts": [f.as_dict() for f in answer_facts(documents, transaction_id, context)]}


def flagged(rule, entry, user, subject, subject_type, exoneration, amount=100.0, line=3, exonerated=0):
    return {"rule": rule, "entry_number": entry, "user_id": user, "amount": amount, "entry_amount": amount, "subject": subject,
            "subject_type": subject_type, "detail": f"{rule} on {entry}", "exonerated": exonerated, "exoneration": exoneration,
            "line": line, "quote": f"{entry},1,line text,{user}", "source_file": "raw/ledger.csv"}


def run_of(signals, answers, ledger, quotes=None):
    doc = signals_doc()
    doc["report"]["rules"] += [{"rule": r, "criterion": "c", "exoneration": "e", "kind": "cash_out", "expect": "x", "standard": "ISA 240", "status": "ok"}
                               for r in ("20_fast_payment", "50_expense_claims", "12_payee_not_in_master")]
    doc["signals"] = signals
    config = {**DOC_CONFIG, "likelihood_ratios": {**DOC_CONFIG["likelihood_ratios"], "20_fast_payment": 6, "50_expense_claims": 6}}
    return build_run(dataset="t", signals_doc=doc, config=config, staff=staff(), relations=[], request_ledger=ledger,
                     exoneration_quotes=quotes or {}, currency="EUR", generated_at="2026-01-01T10:00:00+0100", synthetic=True, answers=answers)


def test_the_expense_claimant_stays_at_level_two_without_a_forced_follow_up():
    claims = [flagged("50_expense_claims", f"TX-2026-000000{i}", "U1", "employee 1001", "employee", "no repayment recorded", line=2 + i)
              for i in (1, 2, 3)]
    held = held_answer({"claim.csv": CLAIM.format(adjustment="None recorded", table=ALLOWANCE), "statement.csv": STATEMENT,
                        "payee.csv": PAYEE.format(name="Example Person One"), "holder.csv": HOLDER})
    run, notes = run_of(claims, [held], sent(ONE))
    assert validate(run) == []
    link = next(l for l in run["person_case_links"] if l["person_id"] == "U1")
    assert link["proof_level"] == 2 and link["status"] == "candidate" and link["proof_note"].startswith("Undecided")
    assert [r["name"] for r in link["suspicion"]["likelihood_ratios"]] == ["expense_claims", "pattern_repeats"]   # nothing from the own account
    assert notes["accusation_drafts"] == []
    again = run["next_requests"][0]
    assert "follow_up" not in again and again["answers_held"] == 1 and again["expected_persons"] < again["probability"]


def test_the_partner_who_declared_in_the_free_register_is_cleared_with_the_register_line(tmp_path):
    fast = [flagged("20_fast_payment", ONE, "U1", "Vendor Nine", "supplier", "not testable from free data"),
            flagged("20_fast_payment", "TX-2026-0000002", "U1", "Vendor Nine", "supplier", "not testable from free data", line=4)]
    held = held_answer({"registry.html": REGISTRY, "master.csv": VENDOR_MASTER}, disclosures=register(tmp_path, SOMEBODY_ELSE, DECLARED_EARLY))
    run, notes = run_of(fast, [held], sent(ONE))
    assert validate(run) == []
    partner = next(l for l in run["person_case_links"] if l["person_id"] == "U2")
    assert partner["status"] == "cleared" and partner["proof_level"] == 2
    assert "declared before the counterparty was taken on" in partner["cleared_reason"] and "disclosures/all.csv line 7" in partner["cleared_reason"]
    cited = [e for e in run["evidence"] if e["source"]["source_type"] == "free_file" and e["source"]["id"] == "disclosures/all.csv"]
    assert cited and cited[0]["kind"] == "free_document" and cited[0]["source"]["quote"] == DECLARED_EARLY
    assert cited[0]["source"]["transaction_id"] is None
    cleared = [e for e in run["events"] if e["type"] == "person_cleared" and e["person_id"] == "U2"]
    assert cleared and cited[0]["evidence_id"] in cleared[0]["refs"]
    case = next(c for c in run["cases"] if c["title"].startswith("Vendor Nine"))
    assert case["queue"] == "cleared" and run["next_requests"] == [] and notes["accusation_drafts"] == []
    assert all(l["status"] == "cleared" for l in run["person_case_links"] if l["case_id"] == case["case_id"])


def test_a_follow_up_asks_for_the_entry_the_documents_refer_to():
    pair = [flagged("21_duplicate_payment", f"TX-2026-00000{n}", "U1", "Vendor Eight", "supplier", "no refund or correction found",
                    amount=amount, line=n) for n, amount in ((20, 900.0), (21, 950.0), (22, 100.0))]
    held = held_answer({"history.csv": DUPLICATE_HISTORY}, transaction_id="TX-2026-0000020")
    run, _ = run_of(pair, [held], sent("TX-2026-0000020"))
    assert validate(run) == []
    first = run["next_requests"][0]
    assert first["follow_up"] is True and first["transaction_id"] == "TX-2026-0000022"     # not the larger TX-...21


def test_a_payee_the_register_names_as_related_party_is_cleared_at_rule_level_with_the_line():
    text = "disclosed related party: the register of disclosed interests names the payee, declared by Example Person Two (U2) (disclosures/all.csv line 7)"
    payee = [flagged("12_payee_not_in_master", ONE, "U1", "Agency Seven", "payee", text, exonerated=1)]
    run, _ = run_of(payee, [], [], quotes={("disclosures/all.csv", 7): RELATIVE})
    assert validate(run) == []
    test = run["signals"][0]["exoneration_test"]
    assert test["result"] == "innocent_explanation_holds" and test["sources"][0]["quote"] == RELATIVE
    assert test["sources"][0]["locator"] == {"unit": "line", "value": "7"}
    link = run["person_case_links"][0]
    assert link["status"] == "cleared" and "disclosed related party" in link["cleared_reason"] and run["next_requests"] == []


@pytest.mark.parametrize("text", ["2026-01-15", "01/15/2026", "15.01.2026", "15 Jan 2026", "January 15, 2026", "2026-01-15 10:30"])
def test_dates_are_read_in_the_usual_spellings(text):
    from engine.facts import parse_any_date
    assert parse_any_date(text).isoformat() == "2026-01-15" and parse_any_date("None recorded") is None
