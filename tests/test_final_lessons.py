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


# ---- a count raised at somebody's written request, and that person's own stock plan -------------------------------------

from engine.facts import Fact                                                     # noqa: E402
from tests.test_practice_lessons import mails                                     # noqa: E402
from tests.test_proof_table import PAID_ELSEWHERE, VENDOR_MASTER                  # noqa: E402

COUNT_RAISED = """Record,Stock count sheet
Count,SC-9
Counted on,2026-03-31
Counted by,Example Person Two (U2)
Net variance,USD 2100.00

Item,Description,Book quantity,Counted quantity,Unit cost,Variance
A-1,Bolt,100,200,20.00,2000.00
A-2,Bearing,50,60,10.00,100.00
"""
COUNT_HISTORY = """Record,Change history about a ledger entry

Changed at,Changed by,Record,Record type,Field,Old value,New value
2026-03-31 11:03,Example Person Two (U2),TX-2026-0000001,stock_counts,counted_quantity,A-1: 100,A-1: 200
"""
STOCK_PLAN = """Record,Incentive plan statement
Employee number,{number}
Employee,{name}
Person ID,{person}

Plan,Period,Target,Site's net stock count variance for the period,Payout,Paid in
Site stock result plan,2026,500.00,{result},300.00,None recorded
"""
DICTATED = ("Example Person One (U1)", "2026-03-31 10:44", "Example Person Two (U2)", "Count SC-9",
            "Part of each went to the hall and I counted those there. Please enter the totals for SC-9 so the sheet shows both: "
            "A-1 200. I will attach the hall count sheet.")
NO_SHEET = ("Example Person Two (U2)", "2026-04-06 14:36", "Example Person One (U1)", "Hall count sheet SC-9",
            "I still do not have the hall count sheet for SC-9; the file holds only my bay tally.")


def test_a_count_raised_on_a_written_request_that_alone_carries_the_requesters_own_stock_plan_is_refuted():
    texts = {"stock_count_sheet-1.csv": COUNT_RAISED, "entry_change_history-1.csv": COUNT_HISTORY,
             "entry_correspondence-1.html": mails(DICTATED, NO_SHEET), "bonus_plan_statement-U1.csv": STOCK_PLAN.format(result="2100.00", **MINE)}
    facts = facts_of(texts)
    assert one(facts, "counted_quantity_changed").detail["raised"] is True
    request = one(facts, "count_raised_on_written_request")
    assert request.person_id == "U1" and request.detail["worth"] == "2000.00" and request.support
    assert one(facts, "target_met_only_through_raised_count").person_id == "U1"
    requester = proof.assess("U1", facts, rules=["stock_write_up"], person_name="Example Person One")
    assert row(requester, "stock_count")["outcome"] == proof.REFUTED and requester["level"] >= 3
    # whoever keyed the totals on that request did their job
    counter = proof.assess("U2", facts, rules=["stock_write_up"], person_name="Example Person Two")
    assert row(counter, "stock_count")["outcome"] != proof.REFUTED and counter["level"] <= 2
    # the plan is met comfortably without the raise, or it is somebody else's plan: an act without own benefit
    for plan in (STOCK_PLAN.format(result="9000.00", **MINE),
                 STOCK_PLAN.format(result="2100.00", number="1003", name="Example Person Three", person="U3")):
        other = facts_of({**texts, "bonus_plan_statement-U1.csv": plan})
        assert "target_met_only_through_raised_count" not in codes(other, "U1")
        assert row(proof.assess("U1", other, rules=["stock_write_up"], person_name="Example Person One"), "stock_count")["outcome"] == proof.UNDECIDED
    # a message without a change history that shows the raise is no act
    assert "count_raised_on_written_request" not in codes(facts_of({k: v for k, v in texts.items() if "history" not in k}))


# ---- a payment redirected on a written request: the clerk who keyed it, and the requester --------------------------------

REDIRECT = ("Example Person Two (U2)", "2026-01-05 10:00", "Example Person One (U1)", "Reissued invoice Vendor Nine",
            "The supplier has reissued an invoice under a new number. Please pay it to the account details I forwarded rather than "
            "the master record.")


def test_a_clerk_who_keys_an_account_on_a_written_request_is_not_the_one_and_the_requester_needs_a_tie():
    paid = {"master.csv": VENDOR_MASTER, "payment.csv": PAID_ELSEWHERE}
    judge = lambda user, name, facts: proof.assess(user, facts, rules=["duplicate_payment"], person_name=name)
    # without any request on file nothing changes: whoever keyed the foreign account carries it
    assert row(judge("U1", "Example Person One", facts_of(paid)), "duplicate_payment")["outcome"] == proof.REFUTED
    asked = facts_of({**paid, "entry_correspondence-1.html": mails(REDIRECT)})
    assert classify_message(REDIRECT[3], [REDIRECT[4]])[0] == "pay_to_forwarded_account"       # the more specific pattern names it
    assert one(asked, "payment_redirect_requested").person_id == "U2"
    clerk = judge("U1", "Example Person One", asked)
    assert row(clerk, "duplicate_payment")["outcome"] == proof.UNDECIDED and clerk["level"] == 2
    assert "on a written request" in row(clerk, "duplicate_payment")["why"]
    # the request is the requester's act; it is not yet a benefit, and their personnel file would decide
    requester = judge("U2", "Example Person Two", asked)
    assert row(requester, "duplicate_payment")["outcome"] == proof.UNDECIDED and requester["level"] == 2
    assert requester["explanation"]["follow_up"] == "personnel_file"
    # a document that ties the account to the requester makes it one
    tie = Fact(type="link", code="counterparty_address_is_employee_address", label="Address as keyed", value="4 Quiet Road; Southville",
               statement="Payee setup record gives the address '4 Quiet Road; Southville' under 'Address as keyed'; the same address is "
                         "the 'Home address' in the personnel file of Example Person Two.", family="identity", person_id="U2",
               person_name="Example Person Two", document_id="d-9", transaction_id=ONE)
    tied = judge("U2", "Example Person Two", asked + [tie])
    assert row(tied, "duplicate_payment")["outcome"] == proof.REFUTED and tied["level"] >= 3
    assert row(judge("U1", "Example Person One", asked + [tie]), "duplicate_payment")["outcome"] == proof.UNDECIDED



# ---- what the releaser wrote to the warehouse about an invoice without a shipment ---------------------------------------

def test_the_message_that_nothing_ships_is_cited_with_a_refuted_sale_and_decides_nothing_by_itself():
    from tests.test_practice_lessons import NARROW, NO_CONTRACT, sale
    wrote = ("Example Person One (U1)", "2026-01-13 17:03", "Example Person Three (U3)", "Re: Orders Customer Seven",
             "Nothing ships for now. The customer will call the units off later; leave them in stock and keep the invoices as they are.")
    released = lambda **more: sale(overridden="Example Person One (U1)", contract=NO_CONTRACT, history=False, **more)
    both = released(extra={"incentive_statement-1.csv": NARROW, "entry_correspondence-1.html": mails(wrote)})
    result = proof.assess("U1", both, rules=["sale_not_shipped_or_unpaid"], person_name="Example Person One")
    told = row(result, "sale_without_shipment")
    assert told["outcome"] == proof.REFUTED and "Nothing ships for now" in told["why"]
    # the message without the own benefit: still an act in the role, as before
    alone = released(extra={"entry_correspondence-1.html": mails(wrote)})
    assert row(proof.assess("U1", alone, rules=["sale_not_shipped_or_unpaid"], person_name="Example Person One"),
               "sale_without_shipment")["outcome"] == proof.UNDECIDED
