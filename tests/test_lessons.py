"""What the first practice answers taught the engine, as tests on tiny synthetic documents.

Every name, ID, account and amount here is invented; nothing comes from a dataset.
"""

import json

from engine import accuse, priority, proof
from engine.documents import read_bytes
from engine.export import build_run, validate
from engine.facts import Context, answer_facts, entity_ties, entry_pattern_from, latest_personal_entries
from tests.synthetic import DOC_CONFIG, answer, signal, signals_doc, staff
from tests.test_documents import ENTRIES, HISTORY, HTML, VOUCHER, WIRE
from tests.test_export import NOT_COVERED, ONE, TWO, self_approvals, sent
from tests.test_proof_table import PAYROLL_ENTRIES, REACTIVATED, codes, facts_of, names, outcome

OTHER = "TX-2026-0000022"

# ---- 1. pay after a break -------------------------------------------------------------------------------------------

PERSONNEL_FILE = """Record,Personnel file
Person ID,U1
Employee,Example Person One
Manager,{manager}
Leave date,2026-01-10
Payroll account,ACCT-000111222

HR action,Effective on,Amount,Reference
{actions}
"""
TIMESHEET = """Record,Timesheet and attendance summary
Person ID,U1

Period,Regular hours,Overtime hours,Payslip journal
{rows}
"""
BACK = "termination,2026-01-10,0.00,HR-1\nrehire,2026-01-15,0.00,HR-2"
MANAGER = "Example Person Two (U2)"


def payroll_facts(manager=MANAGER, actions=BACK, hours="2025-12,160,0,TX-2026-0000090\n2026-01,152,4,TX-2026-0000001", extra=None):
    texts = {"personnel.csv": PERSONNEL_FILE.format(manager=manager, actions=actions), "timesheet.csv": TIMESHEET.format(rows=hours)}
    return facts_of({**texts, **(extra or {})}, PAYROLL_ENTRIES)


def test_a_rehire_with_manager_and_time_records_is_the_innocent_explanation():
    facts = payroll_facts()
    assert {"rehire_recorded", "termination_recorded", "manager_recorded", "time_records_present", "time_record_for_pay_period"} <= codes(facts)
    manager = next(f for f in facts if f.code == "person_in_passive_role")
    assert manager.person_id == "U2" and manager.family == "reference"            # a manager named in a file did not act on the entry
    for rules in (["payroll_gap"], ["pay_after_final_pay"], ["headcount_control_total"]):
        subject = proof.assess("U1", facts, rules=rules, subject_user="U1", person_name="Example Person One")
        assert outcome(subject, "payroll_gap") == proof.HOLDS and subject["level"] == 2
        assert "rehire is recorded" in subject["note"] and "hours are recorded for the pay period" in subject["note"]
    # whoever set the record back to active is covered by the same recorded rehire
    with_change = payroll_facts(extra={"history.csv": REACTIVATED})
    changer = proof.assess("U2", with_change, rules=["payroll_gap"], subject_user="U1", person_name="Example Person Two")
    assert "payroll_record_changed_after_leave" in codes(with_change) and changer["explanation"]["outcome"] == proof.HOLDS


def test_a_withdrawn_resignation_also_explains_pay_after_a_final_pay():
    facts = payroll_facts(actions="resignation_withdrawn,2026-01-05,0.00,HR-3")
    assert "resignation_withdrawn_recorded" in codes(facts) and "termination_recorded" not in codes(facts)
    assert outcome(proof.assess("U1", facts, rules=["pay_after_final_pay"], subject_user="U1"), "payroll_gap") == proof.HOLDS


def test_the_three_marks_of_a_phantom_refute_it_but_only_for_whoever_a_document_names():
    no_manager = payroll_facts(manager="None recorded", extra={"history.csv": REACTIVATED})
    assert "no_manager_recorded" in codes(no_manager)
    subject = proof.assess("U1", no_manager, rules=["payroll_gap"], subject_user="U1", person_name="Example Person One")
    assert outcome(subject, "payroll_gap") == proof.UNDECIDED and subject["level"] == 2      # the paid person is not accused for being paid
    # whoever changed the payroll record acted in their role: named, a breach, and no more than level 2
    changer = proof.assess("U2", no_manager, rules=["payroll_gap"], subject_user="U1", person_name="Example Person Two")
    assert outcome(changer, "payroll_gap") == proof.UNDECIDED and changer["level"] == 2 and "an act, not a benefit" in changer["note"]

    no_hours = payroll_facts(hours="2025-12,160,0,TX-2026-0000090")                           # nothing for the pay period 2026-01
    assert "no_time_record_for_pay_period" in codes(no_hours) and "time_record_for_pay_period" not in codes(no_hours)
    assert outcome(proof.assess("U1", no_hours, rules=["payroll_gap"], subject_user="U1"), "payroll_gap") == proof.UNDECIDED
    empty = payroll_facts(hours="None recorded,-,-,-")
    assert "no_time_records" in codes(empty)

    foreign = payroll_facts(extra={"payslip.csv": "Record,Payslip\nPerson ID,U1\nPaid to account,ACCT-000111222\n",
                                   "holder.csv": "Record,Bank details on file\nAccount,ACCT-000111222\nAccount holder,Example Person Two\n"})
    tie = next(f for f in foreign if f.code == "pay_account_held_by_other")
    assert tie.person_id == "U2" and tie.family == "identity" and "Example Person Two".lower() in tie.statement.lower()
    # the name on the account alone is a tie without an act (a namesake is possible): undecided, level 2
    holder = proof.assess("U2", foreign, rules=["payroll_gap"], subject_user="U1", person_name="Example Person Two")
    assert outcome(holder, "payroll_gap") == proof.UNDECIDED and holder["level"] == 2 and "a tie without an act" in holder["note"]
    # the same holder also changed the employee's record: tie and act together refute
    both = payroll_facts(extra={"payslip.csv": "Record,Payslip\nPerson ID,U1\nPaid to account,ACCT-000111222\n",
                                "holder.csv": "Record,Bank details on file\nAccount,ACCT-000111222\nAccount holder,Example Person Two\n",
                                "history.csv": REACTIVATED})
    holder = proof.assess("U2", both, rules=["payroll_gap"], subject_user="U1", person_name="Example Person Two")
    assert outcome(holder, "payroll_gap") == proof.REFUTED and holder["level"] >= 3
    assert proof.assess("U1", both, rules=["payroll_gap"], subject_user="U1")["level"] == 2      # the subject is never accused on this row


# ---- 2. early payment and the contract terms -------------------------------------------------------------------------

ORDER = "Record,Purchase order\nSupplier,Vendor Nine\nPayment terms,{terms}\n"
AP_DATES = "Record,Accounts payable voucher\nJournal entry,TX-2026-0000001\nInvoice date,2026-01-10\n"
PAID = "Record,Payment run instruction\nJournal entry,TX-2026-0000002\nPayment date,{paid}\n"


def test_short_contract_terms_clear_an_early_payment_and_long_terms_do_not():
    short = facts_of({"order.csv": ORDER.format(terms="5 days"), "voucher.csv": AP_DATES, "payment.csv": PAID.format(paid="2026-01-12")})
    on_terms = next(f for f in short if f.code == "paid_on_contract_terms")
    assert on_terms.detail["terms_days"] == 5 and on_terms.quote and "3 day(s) before it was due" in on_terms.statement
    cleared = proof.assess("U1", short, rules=["fast_payment"])
    assert outcome(cleared, "early_payment") == proof.HOLDS and proof.RATIO_INNOCENT in names(cleared)

    long = facts_of({"order.csv": ORDER.format(terms="30 days"), "voucher.csv": AP_DATES, "payment.csv": PAID.format(paid="2026-01-15")})
    early = next(f for f in long if f.code == "paid_well_before_terms")
    assert early.detail["early_by"] == 25 and "paid_on_contract_terms" not in codes(long)
    assert outcome(proof.assess("U1", long, rules=["fast_payment"]), "early_payment") == proof.UNDECIDED

    # without the two dates only clearly short terms count; long terms alone say nothing
    assert "paid_on_contract_terms" in codes(facts_of({"order.csv": ORDER.format(terms="7 days")}))
    silent = facts_of({"order.csv": ORDER.format(terms="30 days")})
    assert "payment_terms_stated" in codes(silent) and not {"paid_on_contract_terms", "paid_well_before_terms"} & codes(silent)


# ---- 3. the duplicate check overridden ------------------------------------------------------------------------------------

AP_VOUCHER = """Record,Accounts payable voucher
Journal entry,{entry}
Duplicate check result,overridden
Duplicate check overridden by,Example Person One (U1)

Later adjustment,Journal entry,Posted on,Amount
None recorded,-,-,-
"""
OPEN_DUPLICATE = {"duplicate_payment": proof.REFUTED}     # the rule's own test: the ledger holds no refund, credit or void


def test_an_override_of_the_duplicate_check_is_an_act_at_level_two_however_often():
    one = facts_of({"voucher.csv": AP_VOUCHER.format(entry=ONE)})
    assert {"duplicate_check_overridden", "no_later_adjustment_recorded"} <= codes(one)
    assert next(f for f in one if f.code == "duplicate_check_overridden").detail["record"] == ONE
    single = proof.assess("U1", one, rules=["duplicate_payment"], free_checks=OPEN_DUPLICATE, person_name="Example Person One")
    assert outcome(single, "duplicate_payment") == proof.UNDECIDED and single["level"] == 2
    assert names(single) == [proof.RATIO_BREACH] and "routine role" not in single["note"]        # an active bypass, not a routine role
    assert single["explanation"]["follow_up"] == "any"

    # The practice API did not establish a person with three such overrides: repeating the act does not make it a benefit.
    two = facts_of({"voucher.csv": AP_VOUCHER.format(entry=ONE), "voucher2.csv": AP_VOUCHER.format(entry=OTHER)})
    repeated = proof.assess("U1", two, rules=["duplicate_payment"], free_checks=OPEN_DUPLICATE, person_name="Example Person One")
    assert outcome(repeated, "duplicate_payment") == proof.UNDECIDED and repeated["level"] == 2
    assert "on 2 invoice(s)" in repeated["note"] and "act in the role" in repeated["note"] and proof.RATIO_REFUTED not in names(repeated)
    # the same two overrides prove nothing once the ledger shows the duplicates were corrected
    corrected = proof.assess("U1", two, rules=["duplicate_payment"], free_checks={"duplicate_payment": proof.HOLDS})
    assert outcome(corrected, "duplicate_payment") == proof.HOLDS
    # and somebody else on the same documents is not pulled in
    assert proof.assess("U2", two, rules=["duplicate_payment"], free_checks=OPEN_DUPLICATE)["level"] <= 1


# ---- 4. a payee set up by the person who pays it ---------------------------------------------------------------------------

PAYEE_SETUP = """Record,Payee setup record
Account,ACCT-000777888
Payee name as keyed,Vendor Nine
Address as keyed,12 Mill Lane; Northtown
Account entered on that payment by,Example Person One (U1)
"""
PAYEE_VOUCHER = "Record,Journal voucher\nJournal entry,TX-2026-0000001\nPrepared by,Example Person One (U1)\nApproved by,Example Person Two (U2)\nApproval route,workflow\n"
APPROVAL = """Record,Approval record

Item,Shown to the approver
1,journal request W-1
2,supporting schedule
"""
OWNERS = """<html><body><h1>Company registry extract</h1>
<table class="kv"><tr><th>Entity</th><td>Vendor Nine</td></tr><tr><th>Registered address</th><td>12 Mill Lane; Northtown</td></tr></table>
<h3>Members</h3>
<table><thead><tr><th>Name</th><th>Holding</th></tr></thead><tbody><tr><td>Pat Sample</td><td>100 percent</td></tr></tbody></table>
</body></html>
"""
PAYEE_DOCS = {"setup.csv": PAYEE_SETUP, "voucher.csv": PAYEE_VOUCHER, "approval.csv": APPROVAL, "registry.html": OWNERS}


def test_the_payee_account_entered_by_the_preparer_is_a_breach_and_asks_for_the_personnel_file():
    facts = facts_of(PAYEE_DOCS)
    assert {"payee_account_entered_by", "payee_account_entered_by_preparer", "approval_basis", "approved_without_agreement"} <= codes(facts)
    shown = next(f for f in facts if f.code == "approval_basis")
    assert shown.detail["items"] == ["journal request W-1", "supporting schedule"]
    preparer = proof.assess("U1", facts, rules=["payee_not_in_master"], person_name="Example Person One")
    assert preparer["level"] == 2 and proof.RATIO_BREACH in names(preparer)
    assert outcome(preparer, "payee_not_in_master") == proof.UNDECIDED and preparer["explanation"]["follow_up"] == "personnel_file"
    assert "personnel file" in preparer["note"]
    approver = proof.assess("U2", facts, rules=["payee_not_in_master"], person_name="Example Person Two")
    assert approver["level"] == 2 and "routine role" in approver["note"]                        # approved in the workflow: on the lines


def payee_signals():
    return [signal("12_payee_not_in_master", ONE, "U1", "Vendor Nine", exoneration="payee appears in no company record", amount=500.0, line=3),
            signal("12_payee_not_in_master", TWO, "U1", "Vendor Nine", exoneration="payee appears in no company record", amount=400.0, line=4)]


def build(signals, answers=None, ledger=None, dataset="t"):
    doc = signals_doc()
    doc["signals"] = signals
    return build_run(dataset=dataset, signals_doc=doc, config=DOC_CONFIG, staff=staff(), relations=[], request_ledger=ledger or [],
                     currency="EUR", generated_at="2026-01-01T10:00:00+0100", synthetic=True, answers=answers or [])


def test_the_queue_proposes_the_entry_that_brings_the_personnel_file_once():
    personal = "TX-2026-0000090"
    held = {**answer(ONE, PAYEE_DOCS, ENTRIES),
            "follow_up_entries": [{"entry_number": personal, "user_id": "U1", "kind": "personnel_file", "memo": "Payroll 2026-01 employee 1001"}]}
    run, notes = build(payee_signals(), [held], sent(ONE))
    assert validate(run) == []
    first = run["next_requests"][0]
    assert first["transaction_id"] == personal and first["follow_up"] is True and first["follow_up_kind"] == "personnel_file"
    assert "personnel file of Example Person One" in first["reason"] and "household" in first["expected"]
    # asked once: when it is in the ledger and showed no tie, the case is not chased further as a follow-up
    run, _ = build(payee_signals(), [held], sent(ONE, personal))
    assert all(r["transaction_id"] != personal and "follow_up" not in r for r in run["next_requests"])


def test_latest_personal_entry_is_found_in_the_ledger_file(tmp_path):
    ledger = tmp_path / "ledger.csv"
    ledger.write_text("Entry number,Posting date,Source,Document number,Memo\n"
                      "TX-2026-0000005,01/25/2026,Payroll,PAYSLIP-2026-01-1001,Payroll 2026-01 employee 1001\n"
                      "TX-2026-0000006,02/10/2026,Expense Claims,EC-9,Expense claim EC-9 employee 1001\n"
                      "TX-2026-0000007,02/25/2026,Payroll,PAYSLIP-2026-02-1001,Payroll 2026-02 employee 1001\n"
                      "TX-2026-0000008,03/01/2026,Expense Claims,EC-10,Expense claim EC-10 employee 1001\n"
                      "TX-2026-0000009,03/02/2026,Expense Claims,EC-11,Expense claim EC-11 employee 10010\n", encoding="utf-8")
    found = latest_personal_entries(ledger, staff(), {"U1", "U2"})
    assert found["U1"]["entry_number"] == "TX-2026-0000007" and found["U1"]["payroll"] is True      # payroll before a later expense claim
    assert "U2" not in found and latest_personal_entries(None, staff(), {"U1"}) == {}


# ---- 5. ties between a counterparty and an employee's private side, across answers ----------------------------------------

HOME = """<html><body><h1>Personnel file</h1>
<table class="kv"><tr><th>Person ID</th><td>U2</td></tr><tr><th>Home address</th><td>4 Quiet Road; Southville</td></tr>
<tr><th>Payroll account</th><td>ACCT-000333444</td></tr></table>
<h3>Emergency contacts and household</h3>
<table><thead><tr><th>Contact</th><th>Relationship</th><th>Address</th></tr></thead>
<tbody><tr><td>Pat Sample</td><td>spouse</td><td>12 Mill Lane; Northtown</td></tr></tbody></table>
</body></html>
"""


def stored(*answers):
    return [(tid, [(f"d-{tid}-{i}", read_bytes(text.encode(), name)) for i, (name, text) in enumerate(texts.items(), start=1)])
            for tid, texts in answers]


def test_a_household_member_who_owns_the_payee_ties_it_to_the_employee_with_both_quotes():
    context = Context(staff(), ENTRIES, entry_pattern_from(ONE))
    everything = stored((ONE, PAYEE_DOCS), ("TX-2026-0000090", {"personnel.html": HOME}))
    ties = entity_ties(everything, context)
    assert set(ties) == {ONE}                                                    # the tie belongs to the answer about the payee
    by_code = {f.code: f for f in ties[ONE]}
    assert {"counterparty_owner_is_household_member", "counterparty_address_is_household_address"} <= set(by_code)
    owner = by_code["counterparty_owner_is_household_member"]
    assert owner.person_id == "U2" and owner.family == "identity" and owner.quote == "Pat Sample"
    assert owner.support[0]["id"].startswith("d-TX-2026-0000090") and owner.support[0]["quote"] == "Pat Sample"
    assert "spouse" in owner.statement

    facts = answer_facts(everything[0][1], ONE, context, extra=ties[ONE])
    tied = proof.assess("U2", facts, rules=["payee_not_in_master"], person_name="Example Person Two")
    assert outcome(tied, "payee_not_in_master") == proof.REFUTED and tied["level"] >= 3
    # the preparer set the payee up, but the tie is not his: he stays undecided
    assert outcome(proof.assess("U1", facts, rules=["payee_not_in_master"]), "payee_not_in_master") == proof.UNDECIDED
    # nothing is tied when the private detail is the employee's own record, or when no personnel file is on disk
    assert entity_ties(stored((ONE, PAYEE_DOCS)), context) == {}
    own = PAYEE_SETUP.replace("Vendor Nine", "Example Person Two").replace("12 Mill Lane; Northtown", "4 Quiet Road; Southville")
    assert entity_ties(stored((ONE, {"setup.csv": own}), (TWO, {"personnel.html": HOME})), context) == {}


# ---- 6. an accusation that was sent ------------------------------------------------------------------------------------------

def accusation(case="t", correct=True):
    return [{"ts": "2026-01-02T09:00:00+0100", "case": case, "event": "accusation_sent", "name": "Example Person One", "employee_id": "1001",
             "transaction_ids": [ONE, TWO], "document_ids": ["d-1"], "reasoning": "x" * 60},
            {"ts": "2026-01-02T09:00:01+0100", "case": case, "event": "accusation_answer", "employee_id": "1001",
             "answer": {"correct": correct, "message": "2 of 2 cited entries match", "entries_matched": 2}}]


def proving_answer():
    return answer(ONE, {"voucher.csv": VOUCHER, "history.csv": HISTORY, "wire.csv": WIRE, "payee.html": HTML}, ENTRIES)


def test_a_sent_accusation_makes_the_link_accused_and_only_the_practice_api_confirms():
    run, notes = build(self_approvals(), [proving_answer()], sent(ONE) + accusation("practice"), dataset="practice")
    assert validate(run) == []
    link = next(l for l in run["person_case_links"] if l["person_id"] == "U1")
    assert link["status"] == "accused" and link["accusation"]["practice_api"] == {"correct": True, "message": "2 of 2 cited entries match",
                                                                                 "entries_matched": 2}
    event = next(e for e in run["events"] if e["type"] == "person_accused")
    assert event["person_id"] == "U1" and event["data"] == {} and "Confirmed by the practice API: correct" in event["summary"]
    assert notes["accusation_drafts"] == [] and notes["probe_drafts"] == []                    # an accused person leaves the drafts
    assert notes["curve"]["points"][-1]["persons_accused"] == 1 and notes["accusations"][0]["name"] == "Example Person One"
    state = notes["cases"][link["case_id"]]
    assert state["accused"] == ["Example Person One"] and state["practice_api_correct"] is True and state["status"] == "proven"
    assert run["next_requests"] == []

    # on any other dataset the API says nothing at once: the link is accused, and no confirmation is invented
    run, notes = build(self_approvals(), [proving_answer()], sent(ONE) + accusation("t"))
    link = next(l for l in run["person_case_links"] if l["person_id"] == "U1")
    assert validate(run) == [] and link["status"] == "accused" and "practice_api" not in link["accusation"]
    assert "practice API" not in next(e for e in run["events"] if e["type"] == "person_accused")["summary"]
    assert notes["cases"][link["case_id"]]["practice_api_correct"] is None

    # 'not established' is the practice API's label for a person who is not responsible: the link is cleared with that reason
    wrong, notes = build(self_approvals(), [proving_answer()], sent(ONE) + accusation("practice", correct=False), dataset="practice")
    link = next(l for l in wrong["person_case_links"] if l["person_id"] == "U1")
    assert validate(wrong) == [] and link["status"] == "cleared" and link["cleared_reason"].startswith("practice API: not established")
    assert link["accusation"]["practice_api"]["correct"] is False and not any(e["type"] == "person_accused" for e in wrong["events"])
    assert notes["not_established"][0]["name"] == "Example Person One" and notes["accusations"] == [] and notes["accusation_drafts"] == []
    # (the owner whose name stands in the payee record appears on no document of the entry: a tie without an act, no link)
    assert not [l for l in wrong["person_case_links"] if l["person_id"] == "U2"]
    assert wrong["cases"][0]["queue"] == "cleared" and wrong["next_requests"] == []       # nobody is left on the case
    # an accusation the API refused (rate limit) does not stand: nothing is cleared, nothing confirmed, and the person is
    # not accused, so the auditor is offered the accusation again
    limited = [dict(e) for e in accusation("practice")]
    limited[1]["answer"] = {"http_status": 429, "code": "LIMITED", "message": "retry in 57 seconds"}
    run, notes = build(self_approvals(), [proving_answer()], sent(ONE) + limited, dataset="practice")
    link = next(l for l in run["person_case_links"] if l["person_id"] == "U1")
    assert link["status"] == "ready_to_accuse" and not link.get("accusation") and notes["not_established"] == []
    assert not any(e["type"] == "person_accused" for e in run["events"]) and notes["accusations"] == []


# ---- 7. calibration probes ---------------------------------------------------------------------------------------------------

def duplicate_signals():
    return [signal("21_duplicate_payment", ONE, "U2", "Vendor Eight", amount=900.0, line=3),
            signal("21_duplicate_payment", OTHER, "U2", "Vendor Eight", amount=900.0, line=4)]


def test_probes_exist_only_on_the_practice_case_and_say_what_is_not_proven(tmp_path, capsys):
    held = answer(ONE, {"voucher.csv": AP_VOUCHER.format(entry=ONE)}, ENTRIES)
    run, notes = build(duplicate_signals(), [held], sent(ONE), dataset="practice")
    assert validate(run) == [] and notes["accusation_drafts"] == []
    probe = notes["probe_drafts"][0]
    assert probe["probe"] is True and probe["name"] == "Example Person One" and probe["kind_of_case"] == "duplicate_payment"
    assert probe["reasoning"].startswith("Calibration probe on the practice case, not a proven accusation.")
    assert 50 <= len(probe["reasoning"]) <= 4000 and "Not proven:" in probe["reasoning"] and "on 1 invoice(s)" in probe["not_proven"]
    assert probe["document_ids"] and probe["transaction_ids"][0] == ONE
    assert probe["teaches"]["if_correct"] and probe["teaches"]["if_wrong"]
    _, elsewhere = build(duplicate_signals(), [held], sent(ONE))
    assert elsewhere["probe_drafts"] == []                                          # never on a dataset whose API does not answer

    practice = tmp_path / "practice"
    practice.mkdir()
    (practice / "probe_drafts.json").write_text(json.dumps({"drafts": notes["probe_drafts"]}), encoding="utf-8")
    assert accuse.main([str(practice), "--probe"]) == 0 and "Example Person One" in capsys.readouterr().out
    assert accuse.main([str(practice), "--probe", "--person", "1001"]) == 0
    shown = capsys.readouterr().out
    assert "CALIBRATION PROBE" in shown and "NOT a proven accusation" in shown and "Dry run: nothing was sent" in shown
    other = tmp_path / "final"
    other.mkdir()
    (other / "probe_drafts.json").write_text(json.dumps({"drafts": notes["probe_drafts"]}), encoding="utf-8")
    assert accuse.main([str(other), "--probe"]) == 2 and "Refused" in capsys.readouterr().err
    (other / "accusation_drafts.json").write_text(json.dumps({"drafts": notes["probe_drafts"]}), encoding="utf-8")
    assert accuse.main([str(other), "--person", "1001"]) == 2                       # a probe may not leave under another name either


# ---- 8. what a clearing says about the family -------------------------------------------------------------------------------

def test_a_cleared_look_alike_counts_half_against_the_unread_cases_of_its_family_while_none_is_confirmed():
    early = [signal("20_fast_payment", ONE, "U1", "Vendor Nine", exoneration="needs the documents", amount=50.0, line=3),
             signal("20_fast_payment", OTHER, "U1", "Vendor Six", exoneration="needs the documents", amount=40.0, line=7)]
    terms = answer(ONE, {"order.csv": ORDER.format(terms="5 days"), "voucher.csv": AP_DATES, "payment.csv": PAID.format(paid="2026-01-12")}, ENTRIES)
    run, notes = build(early, [terms], sent(ONE))
    assert validate(run) == []
    cleared = next(c for c in run["cases"] if c["title"].startswith("Vendor Nine"))
    assert cleared["queue"] == "cleared" and notes["cases"][cleared["case_id"]]["outcome"] == priority.CLEARED
    link = next(l for l in run["person_case_links"] if l["case_id"] == cleared["case_id"])
    assert link["status"] == "cleared" and "payment terms of 5 days" in link["cleared_reason"]
    family = next(f for f in notes["families"] if f["family"].startswith("fast payment"))
    assert family["cleared"] == 1 and family["cleared_for_own_reason"] == 1 and family["own_reason_weight"] == 0.5
    assert family["mean"] < family["prior_mean"]              # half an observation against the kind: no case of it is confirmed
    sibling = next(r for r in run["next_requests"] if " Vendor Six:" in r["reason"])
    assert sibling["optimism_bonus"] == 0.0 and abs(sibling["probability"] - sibling["expected_persons"]) < 1e-9
