"""What the first answers of the final taught about kinds of case the practice company never showed, as tests on
synthetic inline documents. Every name, ID and amount is invented.

Expenses moved into fixed assets by journal: a rightful transfer names its capital request and the asset register
holds the assets for the journal; a wrongful one names neither. A person is responsible only with act and own
benefit together: prepared and approved by themselves outside the workflow, nothing that makes it an investment,
and their own profit plan pays only because of this journal.
"""

from engine import proof
from engine.facts import Context, answer_facts, classify_message, entry_pattern_from
from tests.test_practice_lessons import ONE, codes, facts_of, one, people, read, row

RULE = ["expense_moved_to_fixed_assets"]
TRANSFER = """Record,Journal voucher
Voucher,JV-1
Posting date,2026-02-10
Journal entry,{entry}
Journal type,reclass
Purpose,Transfer to property and equipment - Vendor Nine service charges
Reason,{reason}
Prepared by,Example Person One (U1)
Approved by,{approver}
Approval route,{route}
Approval recorded by,{recorder}

Account,Debit,Credit
FIXED ASSET 001 Property and equipment,60000.00,
PROF FEES 001 Professional fees,,60000.00
Total,60000.00,60000.00
"""
OWN = dict(entry=ONE, reason="Transfer to property and equipment - Vendor Nine service charges", approver="Example Person One (U1)",
           route="override", recorder="Example Person One (U1)")
PLAN = """Record,Incentive plan statement
Employee number,{number}
Employee,{name}
Person ID,{person}

Plan,Period,Target,Result for the period (before depreciation and interest),Payout,Paid in
Management profit plan,2026-Q1,1000000.00,{result},500.00,None recorded
Management profit plan,2026-Q2,1000000.00,1500000.00,500.00,None recorded
"""
MINE = dict(number="1001", name="Example Person One", person="U1")
ASSETS = """Record,Fixed asset register entry
Journal entry,{entry}

Asset,Serial,In service,Cost,Life (months)
FA-1,SN-1,2026-02-10,60000.00,60
"""


def assess(facts, user="U1", name="Example Person One"):
    return proof.assess(user, facts, rules=RULE, person_name=name)


def test_own_transfer_outside_the_workflow_that_alone_carries_the_own_target_is_refuted():
    facts = facts_of({"journal_voucher-1.csv": TRANSFER.format(**OWN), "bonus_plan_statement-U1.csv": PLAN.format(result="1040000.00", **MINE)})
    moved = one(facts, "expense_moved_to_fixed_assets")
    assert moved.person_id == "U1" and moved.detail["amount"] == "60000.00" and moved.detail["capital_request"] is None
    gain = one(facts, "target_met_only_through_this_journal")
    assert gain.person_id == "U1" and gain.detail["period"] == "2026-Q1" and gain.detail["margin"] == "40000.00"
    result = assess(facts)
    assert row(result, "costs_to_fixed_assets")["outcome"] == proof.REFUTED and result["level"] >= 3
    # the statement quotes the plan's own row, and nothing reads it as a sales statement
    assert "incentive_statement" not in codes(facts) and "target_met_only_through_this_invoice" not in codes(facts)


def test_a_capital_request_with_recorded_assets_holds():
    covered = dict(OWN, reason="Capital request CX-2026-17 (line extension): installation charges of Vendor Nine; assets FA-1")
    facts = facts_of({"journal_voucher-1.csv": TRANSFER.format(**covered), "asset_journal_record-1.csv": ASSETS.format(entry=ONE),
                      "bonus_plan_statement-U1.csv": PLAN.format(result="1040000.00", **MINE)})
    assert one(facts, "capital_request_named").detail["capital_request"] == "CX-2026-17" and "asset_record_on_file" in codes(facts)
    result = assess(facts)
    assert row(result, "costs_to_fixed_assets")["outcome"] == proof.HOLDS and result["level"] < 3
    # a request named on the voucher without any recorded asset does not hold by itself, and refutes nothing either
    named_only = facts_of({"journal_voucher-1.csv": TRANSFER.format(**covered)})
    assert row(assess(named_only), "costs_to_fixed_assets")["outcome"] == proof.UNDECIDED


def test_an_act_without_own_benefit_and_a_benefit_without_the_act_stay_undecided():
    voucher = {"journal_voucher-1.csv": TRANSFER.format(**OWN)}
    # the target was met comfortably without the journal
    far = facts_of({**voucher, "bonus_plan_statement-U1.csv": PLAN.format(result="1400000.00", **MINE)})
    assert "target_met_only_through_this_journal" not in codes(far)
    undecided = assess(far)
    assert row(undecided, "costs_to_fixed_assets")["outcome"] == proof.UNDECIDED and undecided["level"] == 2
    # the plan that hinges on it belongs to somebody else: no own benefit of the preparer
    other = facts_of({**voucher, "bonus_plan_statement-U2.csv": PLAN.format(result="1040000.00", number="1002", name="Example Person Two", person="U2")})
    assert "target_met_only_through_this_journal" not in codes(other)
    assert row(assess(other), "costs_to_fixed_assets")["outcome"] == proof.UNDECIDED
    # the journal is of another period than the narrow target
    late = facts_of({"journal_voucher-1.csv": TRANSFER.format(**OWN).replace("2026-02-10", "2026-05-10"),
                     "bonus_plan_statement-U1.csv": PLAN.format(result="1040000.00", **MINE)})
    assert "target_met_only_through_this_journal" not in codes(late)
    # through the workflow, approved by somebody else: the preparer's narrow target alone is a motive, not an act outside the rules
    regular = dict(OWN, approver="Example Person Two (U2)", route="workflow", recorder="None recorded")
    workflow = facts_of({"journal_voucher-1.csv": TRANSFER.format(**regular), "bonus_plan_statement-U1.csv": PLAN.format(result="1040000.00", **MINE)})
    assert "target_met_only_through_this_journal" in codes(workflow)
    assert row(assess(workflow), "costs_to_fixed_assets")["outcome"] == proof.UNDECIDED
    assert row(assess(workflow, "U2", "Example Person Two"), "costs_to_fixed_assets")["outcome"] == proof.UNDECIDED


def test_the_capital_request_of_another_journal_covers_only_that_journal():
    two = "TX-2026-0000002"
    mine = facts_of({"journal_voucher-1.csv": TRANSFER.format(**OWN), "bonus_plan_statement-U1.csv": PLAN.format(result="1040000.00", **MINE)})
    covered = dict(entry=two, reason="Capital request CX-2026-18 (ventilation): installation charges; assets FA-2",
                   approver="Example Person Three (U3)", route="workflow", recorder="None recorded")
    theirs = answer_facts(read({"journal_voucher-2.csv": TRANSFER.format(**covered).replace("Example Person One (U1)", "Example Person Two (U2)"),
                                "asset_journal_record-2.csv": ASSETS.format(entry=two)}), two, Context(people(), {}, entry_pattern_from(two)))
    both = mine + theirs
    assert row(assess(both), "costs_to_fixed_assets")["outcome"] == proof.REFUTED
    assert row(assess(both, "U2", "Example Person Two"), "costs_to_fixed_assets")["outcome"] == proof.HOLDS


def test_a_journal_between_other_accounts_is_no_transfer_into_fixed_assets():
    accrual = TRANSFER.format(**OWN).replace("FIXED ASSET 001 Property and equipment", "ACCRUALS 001 Accrued expenses")
    assert "expense_moved_to_fixed_assets" not in codes(facts_of({"journal_voucher-1.csv": accrual}))
    purchase = TRANSFER.format(**OWN).replace("PROF FEES 001 Professional fees", "AP 001 Accounts payable")
    assert "expense_moved_to_fixed_assets" not in codes(facts_of({"journal_voucher-1.csv": purchase}))


def test_two_sentences_of_the_finals_mails_are_recognised_and_nothing_near_them():
    code, points_at, _, _ = classify_message("Close journals", ["The close journals moved service charges into property and equipment. "
                                                               "I cannot find a capital request or an asset number for them."])
    assert (code, points_at) == ("capital_request_not_found", "addressee")
    code, points_at, _, _ = classify_message("Re: Orders", ["Nothing ships for now. Leave them in stock and keep the invoices as they are."])
    assert (code, points_at) == ("nothing_ships_invoices_stay", "sender")
    assert classify_message("Capital request", ["Please find the capital request attached."])[0] not in ("capital_request_not_found",)
    assert classify_message("Shipping", ["Everything ships tomorrow."])[0] != "nothing_ships_invoices_stay"
