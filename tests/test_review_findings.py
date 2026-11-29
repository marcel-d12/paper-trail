"""Regression tests for Part 1 findings (1.1 through 1.10) of REVIEW.md.

Every name, ID, account, address and amount here is invented; nothing comes from a dataset.
Each finding has negative tests proving innocent cases do not falsely refute, alongside positive
regression assertions proving genuine fraud patterns still refute.
"""

from __future__ import annotations

from engine import proof
from engine.documents import READ, Document, Field, read_bytes
from engine.facts import (
    Context,
    answer_facts,
    entity_ties,
    entry_pattern_from,
    load_disclosures,
    notice_accounts_across_answers,
)
from tests.synthetic import staff
from tests.test_documents import ENTRIES, REGISTRY

ONE = "TX-2026-0000001"
TWO = "TX-2026-0000002"


def read_docs(texts: dict[str, str | Document], prefix: str = "d") -> list[tuple[str, Document]]:
    return [
        (f"{prefix}-{i}", text if isinstance(text, Document) else read_bytes(text.encode("utf-8"), name))
        for i, (name, text) in enumerate(texts.items(), start=1)
    ]


def facts_of(
    texts: dict[str, str | Document],
    entries: dict | None = None,
    disclosures: dict | None = None,
    people: dict[str, dict] | None = None,
    tid: str = ONE,
) -> list:
    return answer_facts(
        read_docs(texts),
        tid,
        Context(people or staff(), entries if entries is not None else ENTRIES, entry_pattern_from(tid), disclosures),
    )


def row(result: dict, key: str) -> dict:
    return next(r for r in result["explanation"]["rows"] if r["key"] == key)


def codes(facts: list, person: str | None = None) -> set[str]:
    return {f.code for f in facts if person is None or f.person_id == person}


# ---- 1.1 duplicate_payment -----------------------------------------------------------------------------------------

VENDOR_MASTER_OLD = """Record,Supplier master data
Number,V-9

Supplier ID,Name,Remittance account,Onboarded on
V-9,Vendor Nine,ACCT-000999000,2026-02-01
"""

PAYMENT_MANUAL_NEW = """Record,Payment run instruction
Journal entry,TX-2026-0000001
Supplier,Vendor Nine (V-9)
Beneficiary account,ACCT-000111222
Beneficiary account keyed manually by,Example Person One (U1)
"""

BANK_CHANGE_HISTORY = """Record,Change history about a ledger entry
Journal entry,TX-2026-0000001

Changed at,Changed by,Record,Record type,Field,Old value,New value
2026-02-05 10:00,Example Person One (U1),V-9,vendors,bank_account,ACCT-000999000,ACCT-000111222
"""

HOLDER_SUPPLIER_NEW = """Record,Bank details on file
Account,ACCT-000111222
Account holder,Vendor Nine
"""

REGISTER_EARLY_U2 = """Record,Register of disclosed outside interests
Source,Test Co
Filter,all

Filed on,Employee,Supplier,Supplier ID,Nature
2026-01-15,Example Person Two (U2),Vendor Nine,V-9,ownership interest in supplier
"""


def _disclosures_from(tmp_path, csv_text: str, people: dict[str, dict] | None = None) -> dict:
    folder = tmp_path / "records" / "disclosures"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "all.csv").write_text(csv_text, encoding="utf-8")
    return load_disclosures(tmp_path / "records", people or staff())


def test_duplicate_payment_must_not_refute_clerk_when_bank_confirms_supplier_holds_new_account():
    # With bank change notice (new_account_held_by_supplier)
    with_notice = facts_of({
        "master.csv": VENDOR_MASTER_OLD,
        "payment.csv": PAYMENT_MANUAL_NEW,
        "history.csv": BANK_CHANGE_HISTORY,
        "holder.csv": HOLDER_SUPPLIER_NEW,
    })
    assert "new_account_held_by_supplier" in codes(with_notice)
    clerk = proof.assess("U1", with_notice, rules=["duplicate_payment"], person_name="Example Person One")
    assert row(clerk, "duplicate_payment")["outcome"] == proof.HOLDS
    assert clerk["explanation"]["outcome"] == proof.HOLDS
    assert clerk["level"] <= 2

    # Without bank change notice: one-off payment to supplier's second account (paid_account_held_by_supplier)
    without_notice = facts_of({
        "master.csv": VENDOR_MASTER_OLD,
        "payment.csv": PAYMENT_MANUAL_NEW,
        "holder.csv": HOLDER_SUPPLIER_NEW,
    })
    assert "paid_account_held_by_supplier" in codes(without_notice)
    clerk_one_off = proof.assess("U1", without_notice, rules=["duplicate_payment"], person_name="Example Person One")
    assert row(clerk_one_off, "duplicate_payment")["outcome"] == proof.HOLDS
    assert clerk_one_off["explanation"]["outcome"] == proof.HOLDS
    assert clerk_one_off["level"] <= 2


def test_duplicate_payment_must_not_refute_disclosed_owner_when_another_user_keys_other_account(tmp_path):
    disclosures = _disclosures_from(tmp_path, REGISTER_EARLY_U2)
    facts = facts_of(
        {
            "master.csv": VENDOR_MASTER_OLD,
            "payment.csv": PAYMENT_MANUAL_NEW,
            "registry.html": REGISTRY,
        },
        disclosures=disclosures,
    )
    owner = proof.assess("U2", facts, rules=["duplicate_payment"], person_name="Example Person Two")
    assert row(owner, "interest")["outcome"] == proof.HOLDS
    assert row(owner, "duplicate_payment")["outcome"] != proof.REFUTED
    assert owner["explanation"]["outcome"] in (proof.HOLDS, proof.UNDECIDED)
    assert owner["level"] <= 2

    # Positive regression: U1 who manually keyed the unconfirmed other account STILL refutes
    clerk = proof.assess("U1", facts, rules=["duplicate_payment"], person_name="Example Person One")
    assert row(clerk, "duplicate_payment")["outcome"] == proof.REFUTED
    assert clerk["level"] == 3

    # Positive regression: employee whose own payroll account is the diverted account STILL refutes
    u2_payroll = {
        **ENTRIES,
        "TX-2026-0000008": {
            "entry_number": "TX-2026-0000008",
            "source": "Payroll",
            "memo": "Payroll 2026-01 employee 1002",
            "document_number": "",
            "preparer_id": "",
            "line": 12,
            "quote": "TX-2026-0000008,Payroll,Payroll 2026-01 employee 1002",
            "file": "raw/ledger.csv",
        },
    }
    diverted_to_u2 = facts_of(
        {
            "master.csv": VENDOR_MASTER_OLD,
            "payment.csv": PAYMENT_MANUAL_NEW,
            "payee.csv": "Record,Payee setup record\nAccount,ACCT-000111222\nPayee name as keyed,Vendor Nine\nFirst payment,TX-2026-0000008\n",
        },
        entries=u2_payroll,
    )
    recipient = proof.assess("U2", diverted_to_u2, rules=["duplicate_payment"], person_name="Example Person Two")
    assert row(recipient, "duplicate_payment")["outcome"] == proof.REFUTED
    assert recipient["level"] >= 3


# ---- 1.2 payroll_gap & household fact ------------------------------------------------------------------------------

LEAVER_POST_ENTRIES = {
    ONE: {
        "entry_number": ONE,
        "source": "Payroll",
        "memo": "Payroll 2026-01 employee 1001",
        "document_number": "",
        "preparer_id": "",
        "posting_date": "01/25/2026",
        "line": 3,
        "quote": f"{ONE},01/25/2026,Payroll,Payroll 2026-01 employee 1001",
        "file": "raw/ledger.csv",
    }
}

SPOUSE_U2_PERSONNEL = """<html><body><h1>Personnel file</h1>
<table class="kv"><tr><th>Person ID</th><td>U2</td></tr><tr><th>Home address</th><td>5 Shared Street; Town</td></tr>
<tr><th>Payroll account</th><td>ACCT-000333444</td></tr></table>
<h3>Emergency contacts and household</h3>
<table><thead><tr><th>Contact</th><th>Relationship</th><th>Address</th></tr></thead>
<tbody><tr><td>Example Person One</td><td>spouse</td><td>5 Shared Street; Town</td></tr></tbody></table>
</body></html>
"""

HR_STATUS_CHANGE_U2 = """Record,Change history about a ledger entry

Changed at,Changed by,Record,Record type,Field,Old value,New value
2026-01-12 09:00,Example Person Two (U2),U1,people,payroll_status,leaver,active
"""


def test_pay_after_leave_to_employees_own_account_must_not_refute_hr_spouse(tmp_path):
    context = Context(staff(), LEAVER_POST_ENTRIES, entry_pattern_from(ONE), _disclosures_from(tmp_path, REGISTER_EARLY_U2))
    pay_docs = read_docs(
        {
            "personnel.csv": (
                "Record,Personnel file\nPerson ID,U1\nEmployee,Example Person One\n"
                "Manager,Example Person Two (U2)\nLeave date,2026-01-10\n"
                "Home address,5 Shared Street; Town\nPayroll account,ACCT-000111222\n"
            ),
            "payee_setup.csv": (
                "Record,Payee setup record\nAccount,ACCT-000111222\n"
                "Payee name as keyed,Example Person One\nAddress as keyed,5 Shared Street; Town\n"
            ),
            "history.csv": HR_STATUS_CHANGE_U2,
        },
        prefix="d-pay",
    )
    spouse_docs = read_docs({"personnel_u2.html": SPOUSE_U2_PERSONNEL}, prefix="d-spouse")
    ties = entity_ties([(ONE, pay_docs), (TWO, spouse_docs)], context)
    assert any(f.code == "account_holder_is_household_member" and f.person_id == "U2" for f in ties.get(ONE, []))

    facts = answer_facts(pay_docs, ONE, context, extra=ties.get(ONE, []))
    hr_spouse = proof.assess("U2", facts, rules=["pay_after_final_pay"], subject_user="U1", person_name="Example Person Two")
    assert row(hr_spouse, "payroll_gap")["outcome"] == proof.UNDECIDED
    assert hr_spouse["explanation"]["outcome"] != proof.REFUTED
    assert hr_spouse["level"] <= 2


def test_agreed_severance_to_household_account_must_not_refute_hr_spouse(tmp_path):
    disclosures = _disclosures_from(tmp_path, REGISTER_EARLY_U2)
    facts = facts_of(
        {
            "personnel.csv": (
                "Record,Personnel file\nPerson ID,U1\nEmployee,Example Person One\n"
                "Manager,Example Person Two (U2)\nLeave date,2026-01-10\n"
                "Home address,5 Shared Street; Town\nPayroll account,ACCT-000111222\n\n"
                "HR action,Effective on,Amount,Reference\n"
                "severance_agreement,2026-01-10,5000.00,HR-501\n"
            ),
            "payslip.html": (
                "<html><body><h1>Payslip</h1>"
                "<table class=\"kv\"><tr><th>Person ID</th><td>U1</td></tr>"
                "<tr><th>Pay period</th><td>2026-01</td></tr>"
                "<tr><th>Paid to account</th><td>ACCT-000111222</td></tr></table>"
                "<div class=\"net\"><span class=\"l\">Net pay</span><span class=\"v\">USD 3,000.00</span></div>"
                "</body></html>"
            ),
            "bank.csv": (
                "Record,Bank details on file\nAccount,ACCT-000111222\n"
                "Account holder,Example Person Two\nHolder address,5 Shared Street; Town\n"
            ),
            "history.csv": HR_STATUS_CHANGE_U2,
        },
        entries=LEAVER_POST_ENTRIES,
        disclosures=disclosures,
    )
    assert "account_holder_lives_with_employee" in codes(facts)
    hr_spouse = proof.assess("U2", facts, rules=["pay_after_final_pay"], subject_user="U1", person_name="Example Person Two")
    assert row(hr_spouse, "payroll_gap")["outcome"] in (proof.UNDECIDED, proof.HOLDS)
    assert hr_spouse["explanation"]["outcome"] != proof.REFUTED
    assert hr_spouse["level"] <= 2

    # Positive regression: post-leave pay diverted to an account held by U2 at a DIFFERENT address STILL refutes U2
    diverted = facts_of(
        {
            "personnel.csv": (
                "Record,Personnel file\nPerson ID,U1\nEmployee,Example Person One\n"
                "Leave date,2026-01-10\nHome address,12 Oak Road; Northtown\n"
                "Payroll account,ACCT-000111222\n"
            ),
            "payslip.html": (
                "<html><body><h1>Payslip</h1>"
                "<table class=\"kv\"><tr><th>Person ID</th><td>U1</td></tr>"
                "<tr><th>Pay period</th><td>2026-01</td></tr>"
                "<tr><th>Paid to account</th><td>ACCT-000111222</td></tr></table></body></html>"
            ),
            "bank.csv": (
                "Record,Bank details on file\nAccount,ACCT-000111222\n"
                "Account holder,Example Person Two\nHolder address,99 Culprit Lane; Southville\n"
            ),
            "history.csv": HR_STATUS_CHANGE_U2,
        },
        entries=LEAVER_POST_ENTRIES,
    )
    assert "account_holder_lives_with_employee" not in codes(diverted)
    culprit = proof.assess("U2", diverted, rules=["pay_after_final_pay"], subject_user="U1", person_name="Example Person Two")
    assert row(culprit, "payroll_gap")["outcome"] == proof.REFUTED
    assert culprit["level"] >= 3


# ---- 1.3 interest: internal role labels without (ID) & routine AP role vs namesake in registry ---------------------

CONTRACT_INTERNAL_SIGNATORY = """Record,Supplier contract file
Supplier,Vendor Nine
Signatory,Example Person One
Account manager,Example Person One
Procurement officer,Example Person One
"""

ORDER_REQUESTED_U1 = """Record,Purchase order
No.,PO-7001
Supplier,Vendor Nine (V-9)
Requested by,Example Person One (U1)
Payment terms,5 days
"""

VOUCHER_PREPARED_U1 = """Record,Accounts payable voucher
Journal entry,TX-2026-0000001
Supplier,Vendor Nine (V-9)
Prepared by,Example Person One (U1)
"""

REGISTRY_U1_OTHER_ADDR = """<html><body><h1>Company registry extract</h1>
<table class="kv"><tr><th>Entity</th><td>Vendor Nine</td></tr>
<tr><th>Registered address</th><td>88 Distant Avenue; Farport</td></tr></table>
<h3>Members</h3>
<table><thead><tr><th>Name</th><th>Holding</th></tr></thead>
<tbody><tr><td>Example Person One</td><td>100 percent</td></tr></tbody></table>
</body></html>
"""

PERSONNEL_U1_HOME = """Record,Personnel file
Person ID,U1
Employee,Example Person One
Home address,4 Quiet Road; Southville
Payroll account,ACCT-000333444
"""

REGISTER_EMPTY = """Record,Register of disclosed outside interests
Source,Test Co
Filter,all

Filed on,Employee,Supplier,Supplier ID,Nature
2025-06-01,Example Person Two (U2),Vendor Four,V-4,unrelated shareholding
"""


def test_internal_signatory_without_id_token_is_not_counterparty_owner(tmp_path):
    disclosures = _disclosures_from(tmp_path, REGISTER_EMPTY)
    facts = facts_of(
        {
            "contract.csv": CONTRACT_INTERNAL_SIGNATORY,
            "order.csv": ORDER_REQUESTED_U1,
            "personnel.csv": "Record,Personnel file\nPerson ID,U2\nEmployee,Example Person Two\nManager,Example Person One\n",
        },
        disclosures=disclosures,
    )
    assert "person_named_as_owner" not in codes(facts, "U1")
    result = proof.assess("U1", facts, rules=["fast_payment"], person_name="Example Person One")
    assert all(r["outcome"] != proof.REFUTED for r in result["explanation"]["rows"])
    assert result["level"] <= 2


def test_routine_ap_clerk_is_not_corroborated_against_namesake_in_registry(tmp_path):
    disclosures = _disclosures_from(tmp_path, REGISTER_EMPTY)
    facts = facts_of(
        {
            "registry.html": REGISTRY_U1_OTHER_ADDR,
            "voucher.csv": VOUCHER_PREPARED_U1,
            "order.csv": "Record,Purchase order\nNo.,PO-7001\nSupplier,Vendor Nine (V-9)\nPayment terms,5 days\n",
            "personnel_u1.csv": PERSONNEL_U1_HOME,
        },
        disclosures=disclosures,
    )
    clerk = proof.assess("U1", facts, rules=["supplier_paid_within_days"], person_name="Example Person One")
    assert row(clerk, "interest")["outcome"] != proof.REFUTED
    assert clerk["explanation"]["outcome"] in (proof.HOLDS, proof.UNDECIDED)
    assert clerk["level"] <= 2

    # Positive regression 1: employee who requested the order AND stands in the registry undeclared STILL refutes
    requester_facts = facts_of(
        {
            "registry.html": REGISTRY_U1_OTHER_ADDR,
            "order.csv": ORDER_REQUESTED_U1,
        },
        disclosures=disclosures,
    )
    requester = proof.assess("U1", requester_facts, rules=["supplier_paid_within_days"], person_name="Example Person One")
    assert row(requester, "interest")["outcome"] == proof.REFUTED
    assert requester["level"] == 4

    # Positive regression 2: routine AP clerk with a HARD tie (same home address as registered address) STILL refutes
    same_addr_registry = REGISTRY_U1_OTHER_ADDR.replace("88 Distant Avenue; Farport", "4 Quiet Road; Southville")
    hard_tie = facts_of(
        {
            "registry.html": same_addr_registry,
            "voucher.csv": VOUCHER_PREPARED_U1,
            "personnel_u1.csv": PERSONNEL_U1_HOME,
        },
        disclosures=disclosures,
    )
    tied_clerk = proof.assess("U1", hard_tie, rules=["supplier_paid_within_days"], person_name="Example Person One")
    assert row(tied_clerk, "interest")["outcome"] == proof.REFUTED
    assert tied_clerk["level"] == 4


# ---- 1.4 self_approval: free-text tokens, workflow route, and written delegation HOLDS -----------------------------

DELEGATION_HISTORY = """Record,Change history about a ledger entry

Changed at,Changed by,Record,Record type,Field,Old value,New value
2026-01-17 10:09,Example Person One (U1),TX-2026-0000001,manual_journals,approval_status,pending,approved per delegation U2
"""

DATE_TOKEN_HISTORY = """Record,Change history about a ledger entry

Changed at,Changed by,Record,Record type,Field,Old value,New value
2025-11-30 10:09,Example Person One (U1),TX-2026-0000001,manual_journals,approval_status,pending,approved 2025-11-30
"""

WORKFLOW_VOUCHER_RECORDED_BY_PREPARER = """Record,Journal voucher
Journal entry,TX-2026-0000001
Prepared by,Example Person One (U1)
Approved by,Example Person Two (U2)
Approval route,workflow
Approval recorded by,Example Person One (U1)
"""

GENUINE_FORGED_VOUCHER = """Record,Journal voucher
Journal entry,TX-2026-0000001
Prepared by,Example Person One (U1)
Approved by,Example Person Two (U2)
Approval route,override
Approval recorded by,Example Person One (U1)
"""

GENUINE_FORGED_HISTORY = """Record,Change history about a ledger entry

Changed at,Changed by,Record,Record type,Field,Old value,New value
2026-01-17 10:09,Example Person One (U1),TX-2026-0000001,manual_journals,approval,pending,approved as U2
"""


def test_delegated_approval_note_in_change_history_must_not_refute_as_forged():
    # 1. Free-text delegation note in change history must not match U2 as forged approval
    facts = facts_of({"history.csv": DELEGATION_HISTORY}, entries=ENTRIES)
    assert "approval_recorded_in_anothers_name" not in codes(facts)
    result = proof.assess(
        "U1", facts, rules=["self_approval"], free_checks={"self_approval": proof.HOLDS}, person_name="Example Person One"
    )
    assert row(result, "self_approval")["outcome"] in (proof.HOLDS, proof.UNDECIDED)
    assert result["level"] <= 2

    # 2. A date like "approved 2025-11-30" must not collide with employee_no "2025"
    staff_with_2025 = {
        **staff(),
        "U9": {
            "person_id": "U9",
            "employee_no": "2025",
            "name": "Example Person Nine",
            "title": "Clerk",
            "department": "Finance",
            "file": "staff.csv",
            "line": 9,
            "quote": "U9,2025,Example Person Nine,Clerk,Finance",
        },
    }
    date_facts = facts_of({"history.csv": DATE_TOKEN_HISTORY}, entries=ENTRIES, people=staff_with_2025)
    assert "approval_recorded_in_anothers_name" not in codes(date_facts)
    date_res = proof.assess(
        "U1", date_facts, rules=["self_approval"], free_checks={"self_approval": proof.REFUTED}, person_name="Example Person One"
    )
    assert row(date_res, "self_approval")["outcome"] == proof.UNDECIDED
    assert date_res["level"] <= 2

    # 3. Even if "approved as U2" is recorded, a valid written delegation covering the posting date keeps it undecided
    forged_under_delegation = facts_of({"voucher.csv": GENUINE_FORGED_VOUCHER, "history.csv": GENUINE_FORGED_HISTORY}, entries=ENTRIES)
    delegated = proof.assess(
        "U1",
        forged_under_delegation,
        rules=["self_approval"],
        free_checks={"self_approval": proof.HOLDS},
        person_name="Example Person One",
    )
    assert row(delegated, "self_approval")["outcome"] == proof.UNDECIDED
    assert delegated["level"] <= 2


def test_workflow_voucher_recorded_by_preparer_must_not_refute_as_forged():
    facts = facts_of({"voucher.csv": WORKFLOW_VOUCHER_RECORDED_BY_PREPARER}, entries=ENTRIES)
    assert "approval_recorded_in_anothers_name" not in codes(facts)
    result = proof.assess(
        "U1", facts, rules=["self_approval"], free_checks={"self_approval": proof.REFUTED}, person_name="Example Person One"
    )
    assert row(result, "self_approval")["outcome"] == proof.UNDECIDED
    assert result["level"] <= 2

    # Positive regression: genuine override recorded in another's name WITHOUT delegation STILL refutes
    forged = facts_of({"voucher.csv": GENUINE_FORGED_VOUCHER, "history.csv": GENUINE_FORGED_HISTORY}, entries=ENTRIES)
    assert len([f for f in forged if f.code == "approval_recorded_in_anothers_name"]) == 2
    culprit = proof.assess("U1", forged, rules=["self_approval"], person_name="Example Person One")
    assert row(culprit, "self_approval")["outcome"] == proof.REFUTED
    assert culprit["level"] >= 3


# ---- 1.5 revenue rows: credit_hold, returned goods, and order/period join ------------------------------------------

CREDIT_HOLD_HISTORY = """Record,Change history about a ledger entry

Changed at,Changed by,Record,Record type,Field,Old value,New value
2026-01-15 11:00,Example Person One (U1),TX-2026-0000001,sales,credit_hold,held,released
"""

PRICE_HOLD_HISTORY = """Record,Change history about a ledger entry

Changed at,Changed by,Record,Record type,Field,Old value,New value
2026-01-15 11:00,Example Person One (U1),TX-2026-0000001,sales,price_hold,held,released
"""

SALES_ORDER_U1 = """Record,Sales order release record
Sales order,SO-1
Order type,goods
Sales representative,Example Person One (U1)
Billing release overridden by,{overridden}
Net order value,USD 500.00
Invoice date,2026-01-15
"""

DISPATCH_NONE_SO1 = """Record,Warehouse dispatch log extract
Sales order,SO-1
Order type,goods

Delivery note,Shipped on
None recorded,-
"""

INCENTIVE_Q1_NARROW_CREDITED = """Record,Incentive statement with credited invoices
Employee,Example Person One
Person ID,U1

Period,Prior year booked,Target,Booked,Payout,Credited after the period,Clawback due
2026-Q1,900.00,1000.00,1030.00,40.00,50.00,0.00
"""

CREDIT_RETURN = """Record,Credit note
No.,CN-1
Date,2026-01-20
Customer invoice,INV-1
Reason,goods returned
"""

RETURN_LEDGER_ENTRIES = {
    ONE: {
        "entry_number": ONE,
        "source": "Sales",
        "memo": "Client Five credit note CN-1",
        "document_number": "CN-1",
        "posting_date": "01/20/2026",
        "line": 2,
        "quote": f"{ONE},2,SALES 001 Product sales,500.00,",
        "file": "raw/ledger.csv",
        "lines": [
            {"line": 2, "account": "SALES 001 Product sales", "debit": "500.00", "credit": "", "quote": f"{ONE},2,SALES,500.00,"},
            {"line": 3, "account": "AR 001 Receivables", "debit": "", "credit": "500.00", "quote": f"{ONE},3,AR,,500.00"},
            {"line": 4, "account": "INVENTORY 001 Inventory", "debit": "200.00", "credit": "", "quote": f"{ONE},4,INVENTORY,200.00,"},
            {"line": 5, "account": "COGS 001 Cost of goods sold", "debit": "", "credit": "200.00", "quote": f"{ONE},5,COGS,,200.00"},
        ],
    }
}


def test_credit_hold_release_with_returned_goods_must_not_refute_revenue_rows():
    # 1. credit_hold and price_hold must not emit release_hold_lifted
    facts = facts_of(
        {
            "sales_order.csv": SALES_ORDER_U1.format(overridden="None recorded"),
            "dispatch.csv": DISPATCH_NONE_SO1,
            "history.csv": CREDIT_HOLD_HISTORY,
            "price_history.csv": PRICE_HOLD_HISTORY,
            "incentive.csv": INCENTIVE_Q1_NARROW_CREDITED,
            "credit_note.csv": CREDIT_RETURN,
        },
        entries=RETURN_LEDGER_ENTRIES,
    )
    assert "release_hold_lifted" not in codes(facts)
    assert "credit_note_is_return" in codes(facts)
    result = proof.assess(
        "U1", facts, rules=["sale_not_shipped_or_unpaid", "credit_after_year_end"], person_name="Example Person One"
    )
    assert row(result, "credit_note")["outcome"] == proof.HOLDS
    assert row(result, "sale_without_shipment")["outcome"] != proof.REFUTED
    assert result["level"] <= 2

    # 2. Even with a genuine billing release override, verified returned goods into stock must hold on credit_note
    with_override = facts_of(
        {
            "sales_order.csv": SALES_ORDER_U1.format(overridden="Example Person One (U1)"),
            "dispatch.csv": DISPATCH_NONE_SO1,
            "incentive.csv": INCENTIVE_Q1_NARROW_CREDITED,
            "credit_note.csv": CREDIT_RETURN,
        },
        entries=RETURN_LEDGER_ENTRIES,
    )
    res_override = proof.assess(
        "U1", with_override, rules=["sale_not_shipped_or_unpaid", "credit_after_year_end"], person_name="Example Person One"
    )
    assert row(res_override, "credit_note")["outcome"] == proof.HOLDS
    assert row(res_override, "sale_without_shipment")["outcome"] != proof.REFUTED
    assert res_override["level"] <= 2


def test_unrelated_orders_and_periods_pooled_for_same_customer_must_not_refute_revenue_rows():
    # Entry 1 (TX-1, SO-1, Q1): U1 overrides release on SO-1 (service order, not unshipped goods)
    tx1_facts = facts_of(
        {
            "sales_order-1.csv": SALES_ORDER_U1.format(overridden="Example Person One (U1)").replace("Order type,goods", "Order type,services"),
            "dispatch-1.csv": DISPATCH_NONE_SO1.replace("Order type,goods", "Order type,services"),
        },
        entries={},
        tid=ONE,
    )
    # Entry 2 (TX-2, SO-2, Q2): unshipped goods order SO-2 overridden by U2 (NOT U1), with U1 incentive narrow in Q3
    tx2_facts = facts_of(
        {
            "sales_order-2.csv": SALES_ORDER_U1.format(overridden="Example Person Two (U2)").replace("SO-1", "SO-2").replace("2026-01-15", "2026-05-10"),
            "dispatch-2.csv": DISPATCH_NONE_SO1.replace("SO-1", "SO-2"),
        },
        entries={},
        tid=TWO,
    )
    tx3_facts = facts_of(
        {
            "sales_order-3.csv": SALES_ORDER_U1.format(overridden="None recorded").replace("SO-1", "SO-3").replace("2026-01-15", "2026-08-15"),
            "incentive-3.csv": INCENTIVE_Q1_NARROW_CREDITED.replace("2026-Q1", "2026-Q3"),
        },
        entries={},
        tid="TX-2026-0000003",
    )
    pooled = tx1_facts + tx2_facts + tx3_facts
    result = proof.assess("U1", pooled, rules=["sale_not_shipped_or_unpaid"], person_name="Example Person One")
    assert row(result, "sale_without_shipment")["outcome"] != proof.REFUTED
    assert result["level"] <= 2

    # Positive regression: same order & entry with release_hold lifted (awaiting shipment -> released) + own gain STILL refutes
    genuine = facts_of(
        {
            "sales_order.csv": SALES_ORDER_U1.format(overridden="None recorded"),
            "dispatch.csv": DISPATCH_NONE_SO1,
            "history.csv": (
                "Record,Change history about a ledger entry\n\n"
                "Changed at,Changed by,Record,Record type,Field,Old value,New value\n"
                "2026-01-15 11:00,Example Person One (U1),TX-2026-0000001,sales,release_hold,awaiting shipment,released\n"
            ),
            "incentive.csv": INCENTIVE_Q1_NARROW_CREDITED,
        },
        entries={},
    )
    assert "release_hold_lifted" in codes(genuine)
    culprit = proof.assess("U1", genuine, rules=["sale_not_shipped_or_unpaid"], person_name="Example Person One")
    assert row(culprit, "sale_without_shipment")["outcome"] == proof.REFUTED
    assert culprit["level"] >= 3


# ---- 1.6 free disclosure register: separate ID/Name columns & punctuation/legal-form tolerance ---------------------

REGISTER_SEPARATE_COLUMNS = """Record,Register of disclosed outside interests
Source,Test Co
Filter,all

Filed on,Employee ID,Employee,Supplier,Supplier ID,Nature
2025-01-01,U2,Example Person Two,Vendor Nine,V-9,owner
"""

REGISTER_PUNCTUATION_AND_LEGAL_FORM = """Record,Register of disclosed outside interests
Source,Test Co
Filter,all

Filed on,Employee,Supplier,Supplier ID,Nature
2025-01-01,Example Person Two (U2),"Vendor Nine, LLC",-,owner
"""

REGISTER_NO_LEGAL_FORM = """Record,Register of disclosed outside interests
Source,Test Co
Filter,all

Filed on,Employee,Supplier,Supplier ID,Nature
2025-01-01,Example Person Two (U2),Vendor Nine,-,owner
"""

ORDER_REQUESTED_U2 = """Record,Purchase order
No.,PO-7002
Supplier,Vendor Nine LLC
Requested by,Example Person Two (U2)
"""

REGISTRY_U2_LLC = REGISTRY.replace("Vendor Nine", "Vendor Nine LLC")


def test_disclosure_register_with_separate_id_and_name_columns_must_not_emit_no_disclosure(tmp_path):
    disclosures = _disclosures_from(tmp_path, REGISTER_SEPARATE_COLUMNS)
    facts = facts_of(
        {
            "registry.html": REGISTRY,
            "order.csv": "Record,Purchase order\nNo.,PO-7002\nSupplier,Vendor Nine (V-9)\nRequested by,Example Person Two (U2)\n",
        },
        disclosures=disclosures,
    )
    assert "no_disclosure_in_register" not in codes(facts, "U2")
    assert "interest_disclosed" in codes(facts, "U2")
    owner = proof.assess("U2", facts, rules=["fast_payment"], person_name="Example Person Two")
    assert row(owner, "interest")["outcome"] == proof.HOLDS
    assert owner["level"] <= 2

    # Positive regression: an employee NOT in the separate-column register who owns and orders STILL refutes
    other_facts = facts_of(
        {
            "registry.html": REGISTRY.replace("Example Person Two", "Example Person One"),
            "order.csv": "Record,Purchase order\nNo.,PO-7003\nSupplier,Vendor Nine (V-9)\nRequested by,Example Person One (U1)\n",
        },
        disclosures=disclosures,
    )
    assert "no_disclosure_in_register" in codes(other_facts, "U1")
    culprit = proof.assess("U1", other_facts, rules=["fast_payment"], person_name="Example Person One")
    assert row(culprit, "interest")["outcome"] == proof.REFUTED
    assert culprit["level"] == 4


def test_disclosure_matching_tolerates_punctuation_and_legal_form(tmp_path):
    for idx, reg_text in enumerate((REGISTER_PUNCTUATION_AND_LEGAL_FORM, REGISTER_NO_LEGAL_FORM)):
        sub = tmp_path / f"case_{idx}"
        disclosures = _disclosures_from(sub, reg_text)
        facts = facts_of(
            {
                "registry.html": REGISTRY_U2_LLC,
                "order.csv": ORDER_REQUESTED_U2,
            },
            disclosures=disclosures,
        )
        assert "no_disclosure_in_register" not in codes(facts, "U2")
        assert "interest_disclosed" in codes(facts, "U2")
        owner = proof.assess("U2", facts, rules=["fast_payment"], person_name="Example Person Two")
        assert row(owner, "interest")["outcome"] == proof.HOLDS
        assert owner["level"] <= 2


# ---- 1.7 payee_not_in_master: address abbreviations, entity check, single-doc payee_setup --------------------------

PAYEE_ABBREV_SETUP = """Record,Payee setup record
Account,ACCT-000777888
Payee name as keyed,Vendor Nine
Address as keyed,12 Mill St; Ste 4; Northtown
Account entered on that payment by,Example Person One (U1)
"""

REGISTRY_FULL_STREET = """<html><body><h1>Company registry extract</h1>
<table class="kv"><tr><th>Entity</th><td>Vendor Nine</td></tr>
<tr><th>Registered address</th><td>12 Mill Street; Suite 4; Northtown</td></tr></table>
</body></html>
"""

REGISTRY_OTHER_ENTITY = """<html><body><h1>Company registry extract</h1>
<table class="kv"><tr><th>Entity</th><td>Unrelated Corp Ltd</td></tr>
<tr><th>Registered address</th><td>999 Other Boulevard; Elsewhere</td></tr></table>
</body></html>
"""

SINGLE_DOC_PAYEE_SETUP = """Record,Payee setup record
Account,ACCT-000777888
Payee name as keyed,Vendor Nine
Account holder,Example Person Two
Account entered on that payment by,Example Person Two (U2)
"""


def test_abbreviated_or_operating_payee_address_alone_must_not_refute_clerk():
    # 1. Standard street/unit abbreviations ("St" vs "Street", "Ste" vs "Suite") match the registered address
    facts = facts_of({
        "payee_setup.csv": PAYEE_ABBREV_SETUP,
        "registry.html": REGISTRY_FULL_STREET,
    })
    assert "payee_address_differs_from_registry" not in codes(facts)
    assert "payee_address_matches_registry" in codes(facts)
    clerk = proof.assess("U1", facts, rules=["payee_not_in_master"], person_name="Example Person One")
    assert row(clerk, "payee_not_in_master")["outcome"] == proof.UNDECIDED
    assert clerk["level"] <= 2

    # 2. Trailing postal code on one side only does not trigger address contradiction
    with_zip = facts_of({
        "payee_setup.csv": PAYEE_ABBREV_SETUP.replace("12 Mill St; Ste 4; Northtown", "12 Mill St; Ste 4; Northtown 10001"),
        "registry.html": REGISTRY_FULL_STREET,
    })
    assert "payee_address_differs_from_registry" not in codes(with_zip)
    assert "payee_address_matches_registry" in codes(with_zip)

    # 3. Registry extract belonging to a DIFFERENT entity must not be compared against this payee
    other_entity = facts_of({
        "payee_setup.csv": PAYEE_ABBREV_SETUP,
        "registry.html": REGISTRY_OTHER_ENTITY,
    })
    assert "payee_address_differs_from_registry" not in codes(other_entity)
    clerk_other = proof.assess("U1", other_entity, rules=["payee_not_in_master"], person_name="Example Person One")
    assert row(clerk_other, "payee_not_in_master")["outcome"] == proof.UNDECIDED
    assert clerk_other["level"] <= 2

    # Positive regression: genuinely different address for the SAME entity STILL refutes
    real_mismatch = facts_of({
        "payee_setup.csv": PAYEE_ABBREV_SETUP.replace("12 Mill St; Ste 4; Northtown", "9681 Rowan Avenue; Wexcombe"),
        "registry.html": REGISTRY_FULL_STREET,
    })
    assert "payee_address_differs_from_registry" in codes(real_mismatch, "U1")
    culprit = proof.assess("U1", real_mismatch, rules=["payee_not_in_master"], person_name="Example Person One")
    assert row(culprit, "payee_not_in_master")["outcome"] == proof.REFUTED
    assert culprit["level"] == 3


def test_single_payee_setup_document_with_name_only_holder_refutes_at_level_three_and_no_higher():
    """The review asked for 'undecided' here. Not taken: a master record that names the holder of an account and says
    that this very person entered the account is the pattern itself, and on the synthetic companies every such
    record (six of six) belonged to a culprit; with the stricter rule the benchmark fell from 6 to 3 of 31. What the
    review is right about: one sheet is one source, so it never reaches level 4 alone."""
    facts = facts_of({"payee_setup.csv": SINGLE_DOC_PAYEE_SETUP})
    result = proof.assess("U2", facts, rules=["payee_not_in_master"], person_name="Example Person Two")
    assert row(result, "payee_not_in_master")["outcome"] == proof.REFUTED
    assert result["level"] == 3

    # Positive regression: a SECOND independent document (bank holder record) + separate setup STILL refutes
    two_docs = facts_of({
        "payee_setup.csv": (
            "Record,Payee setup record\nAccount,ACCT-000777888\nPayee name as keyed,Vendor Nine\n"
            "Account entered on that payment by,Example Person Two (U2)\n"
        ),
        "holder.csv": "Record,Bank details on file\nAccount,ACCT-000777888\nAccount holder,Example Person Two\n",
    })
    proven = proof.assess("U2", two_docs, rules=["payee_not_in_master"], person_name="Example Person Two")
    assert row(proven, "payee_not_in_master")["outcome"] == proof.REFUTED
    assert proven["level"] >= 3


# ---- 1.8 duplicate staff names, non-matching personnel file, non-household contacts, work addresses ----------------

EMP_MASTER_SINGLE_DOC = """Record,Employee master record
Person ID,U1
Employee,Example Person One
Payroll account,ACCT-000111222
Account holder per bank,Example Person Two
Bank details entered by,Example Person Two (U2)
"""

PERSONNEL_U2_UNRELATED = """Record,Personnel file
Person ID,U2
Employee,Example Person Two
Home address,77 Different Street; Elsewhere
Payroll account,ACCT-000888999
"""

PERSONNEL_U1_WITH_WORK_ADDR = """Record,Personnel file
Person ID,U1
Employee,Example Person One
Home address,4 Quiet Road; Southville
Work address,100 Industrial Park; Springfield
Employer address,100 Industrial Park; Springfield
Email address,example.one@company.example
"""

PERSONNEL_U2_FRIEND_CONTACT = """<html><body><h1>Personnel file</h1>
<table class="kv"><tr><th>Person ID</th><td>U2</td></tr>
<tr><th>Home address</th><td>4 Quiet Road; Southville</td></tr>
<tr><th>Payroll account</th><td>ACCT-000333444</td></tr></table>
<h3>Emergency contacts and household</h3>
<table><thead><tr><th>Contact</th><th>Relationship</th><th>Address</th></tr></thead>
<tbody><tr><td>Pat Sample</td><td>friend</td><td>88 Unrelated Avenue; Farport</td></tr>
<tr><td>Sam Colleague</td><td>colleague</td><td>99 Other Road; Farport</td></tr></tbody></table>
</body></html>
"""


def test_duplicate_staff_names_must_not_pick_arbitrary_employee_as_account_holder():
    dup_staff = {
        **staff(),
        "U9": {
            "person_id": "U9",
            "employee_no": "1009",
            "name": "Example Person Two",
            "title": "Analyst",
            "department": "Operations",
            "file": "staff.csv",
            "line": 9,
            "quote": "U9,1009,Example Person Two,Analyst,Operations",
        },
    }
    facts = facts_of({"employee_master.csv": EMP_MASTER_SINGLE_DOC}, entries={}, people=dup_staff)
    held = next(f for f in facts if f.code == "pay_account_held_by_other")
    assert held.person_id is None
    assert held.family != "identity"
    u2 = proof.assess("U2", facts, rules=["payroll_gap"], subject_user="U1", person_name="Example Person Two")
    assert row(u2, "payroll_gap")["outcome"] == proof.UNDECIDED
    assert u2["level"] <= 2

    # Positive regression: unambiguous unique staff name STILL attributes to U2
    unique_facts = facts_of({"employee_master.csv": EMP_MASTER_SINGLE_DOC}, entries={})
    unique_held = next(f for f in unique_facts if f.code == "pay_account_held_by_other")
    assert unique_held.person_id == "U2"
    assert unique_held.family == "identity"


def test_non_matching_personnel_file_must_not_promote_single_doc_payroll_to_level_four():
    facts = facts_of(
        {
            "employee_master.csv": EMP_MASTER_SINGLE_DOC,
            "personnel_u2.csv": PERSONNEL_U2_UNRELATED,
        },
        entries={},
    )
    assert "personnel_file_read" in codes(facts, "U2")
    result = proof.assess("U2", facts, rules=["payroll_gap"], subject_user="U1", person_name="Example Person Two")
    assert result["level"] <= 3


def test_work_address_on_personnel_file_must_not_create_identity_tie():
    context = Context(staff(), {}, entry_pattern_from(ONE))
    payee_docs = read_docs(
        {
            "payee_setup.csv": (
                "Record,Payee setup record\nAccount,ACCT-000555666\n"
                "Payee name as keyed,Site Canteen LLC\nAddress as keyed,100 Industrial Park; Springfield\n"
            )
        },
        prefix="d-payee",
    )
    pers_docs = read_docs({"personnel_u1.csv": PERSONNEL_U1_WITH_WORK_ADDR}, prefix="d-pers")
    # Across answers (entity_ties)
    assert entity_ties([(ONE, payee_docs), (TWO, pers_docs)], context) == {}
    # Within the same answer (cross_checks)
    same_answer = answer_facts(payee_docs + pers_docs, ONE, context)
    assert "counterparty_address_is_employee_address" not in codes(same_answer)

    # Positive regression: matching HOME address STILL creates counterparty_address_is_employee_address
    home_payee = read_docs(
        {
            "payee_setup.csv": (
                "Record,Payee setup record\nAccount,ACCT-000555666\n"
                "Payee name as keyed,Home Shell LLC\nAddress as keyed,4 Quiet Road; Southville\n"
            )
        },
        prefix="d-home",
    )
    home_ties = entity_ties([(ONE, home_payee), (TWO, pers_docs)], context)
    assert any(f.code == "counterparty_address_is_employee_address" and f.person_id == "U1" for f in home_ties.get(ONE, []))


def test_non_household_emergency_contacts_must_not_create_household_ties():
    context = Context(staff(), {}, entry_pattern_from(ONE))
    payee_docs = read_docs(
        {
            "registry.html": (
                "<html><body><h1>Company registry extract</h1>"
                "<table class=\"kv\"><tr><th>Entity</th><td>Vendor Nine</td></tr></table>"
                "<h3>Members</h3><table><thead><tr><th>Name</th><th>Holding</th></tr></thead>"
                "<tbody><tr><td>Pat Sample</td><td>100 percent</td></tr></tbody></table></body></html>"
            ),
            "bank.csv": "Record,Bank details on file\nAccount,ACCT-000555666\nAccount holder,Sam Colleague\n",
        },
        prefix="d-vendor",
    )
    pers_docs = read_docs({"personnel_u2.html": PERSONNEL_U2_FRIEND_CONTACT}, prefix="d-pers")
    assert entity_ties([(ONE, payee_docs), (TWO, pers_docs)], context) == {}


# ---- 1.9 expense_claims: split folio, unread second receipt, and currency mismatch ---------------------------------

SPLIT_FOLIO_CLAIM = """Record,Expense claim form
Claim,EC-78
Claimant,Example Person One
Person ID,U1
Later adjustments,None recorded

Line,Category,Merchant,Claimed,Receipt amount,Receipt no
1,Room,Grand Hotel,160.00,200.00,R-78
2,Meals,Grand Hotel,40.00,200.00,R-78
"""

TWO_CAB_CLAIM = """Record,Expense claim form
Claim,EC-79
Claimant,Example Person One
Person ID,U1
Later adjustments,None recorded

Line,Category,Merchant,Expense date,Claimed,Note
1,Travel,City Cab,2026-03-10,15.00,-
2,Travel,City Cab,2026-03-10,45.00,-
"""

CAB_RECEIPT_15 = """<html><body><div class="c"><div class="name">City Cab</div></div>
<table><tr><td>Receipt No.</td><td>R-15</td></tr><tr><td>Date</td><td>2026-03-10</td></tr></table>
<table><tr><td>Total</td><td>USD 15.00</td></tr></table></body></html>"""

FX_CLAIM = """Record,Expense claim form
Claim,EC-80
Claimant,Example Person One
Person ID,U1
Later adjustments,None recorded

Line,Category,Merchant,Expense date,Claimed,Note
1,Travel,Hotel Paris,2026-04-05,USD 110.00,-
"""

FX_RECEIPT_EUR = """<html><body><div class="c"><div class="name">Hotel Paris</div></div>
<table><tr><td>Receipt No.</td><td>R-80</td></tr><tr><td>Date</td><td>2026-04-05</td></tr></table>
<table><tr><td>Total</td><td>EUR 100.00</td></tr></table></body></html>"""


def test_split_hotel_folio_on_one_claim_is_not_same_receipt_claimed_twice():
    facts = facts_of({"claim.csv": SPLIT_FOLIO_CLAIM}, entries={})
    assert "same_receipt_claimed_twice" not in codes(facts)
    claimant = proof.assess("U1", facts, rules=["expense_claims"], subject_user="U1", person_name="Example Person One")
    assert row(claimant, "expense_claims")["outcome"] == proof.UNDECIDED
    assert claimant["level"] <= 2

    # Positive regression: two lines claiming the SAME receipt whose sum EXCEEDS the receipt STILL refutes
    over_split = SPLIT_FOLIO_CLAIM.replace("2,Meals,Grand Hotel,40.00,200.00,R-78", "2,Meals,Grand Hotel,80.00,200.00,R-78")
    over_facts = facts_of({"claim.csv": over_split}, entries={})
    assert "same_receipt_claimed_twice" in codes(over_facts)
    culprit = proof.assess("U1", over_facts, rules=["expense_claims"], subject_user="U1", person_name="Example Person One")
    assert row(culprit, "expense_claims")["outcome"] == proof.REFUTED
    assert culprit["level"] == 3


def test_unread_second_receipt_must_not_match_line_against_cheaper_receipt():
    unreadable = Document(
        path="",
        filename="expense_receipt-2.jpg",
        content_type="image/jpeg",
        status="unreadable by code, needs a vision read",
    )
    # Test both row orders (15 then 45, and 45 then 15)
    for claim_csv in (
        TWO_CAB_CLAIM,
        TWO_CAB_CLAIM.replace(
            "1,Travel,City Cab,2026-03-10,15.00,-\n2,Travel,City Cab,2026-03-10,45.00,-",
            "1,Travel,City Cab,2026-03-10,45.00,-\n2,Travel,City Cab,2026-03-10,15.00,-",
        ),
    ):
        facts = facts_of(
            {
                "claim.csv": claim_csv,
                "expense_receipt-1.html": CAB_RECEIPT_15,
                "expense_receipt-2.jpg": unreadable,
            },
            entries={},
        )
        assert "claim_exceeds_receipt" not in codes(facts)
        assert "claim_line_receipt_unread" in codes(facts)
        claimant = proof.assess("U1", facts, rules=["expense_claims"], subject_user="U1", person_name="Example Person One")
        assert row(claimant, "expense_claims")["outcome"] == proof.UNDECIDED
        assert claimant["level"] <= 2

    # Positive regression: single line exceeding its readable receipt STILL refutes even if another receipt is unread
    single_over = facts_of(
        {
            "claim.csv": TWO_CAB_CLAIM.replace("1,Travel,City Cab,2026-03-10,15.00,-\n", ""),
            "expense_receipt-1.html": CAB_RECEIPT_15,
            "expense_receipt-2.jpg": unreadable,
        },
        entries={},
    )
    assert "claim_exceeds_receipt" in codes(single_over)
    culprit = proof.assess("U1", single_over, rules=["expense_claims"], subject_user="U1", person_name="Example Person One")
    assert row(culprit, "expense_claims")["outcome"] == proof.REFUTED
    assert culprit["level"] == 3


def test_foreign_currency_receipt_must_not_compare_raw_numbers():
    facts = facts_of(
        {
            "claim.csv": FX_CLAIM,
            "expense_receipt-1.html": FX_RECEIPT_EUR,
        },
        entries={},
    )
    assert "claim_exceeds_receipt" not in codes(facts)
    claimant = proof.assess("U1", facts, rules=["expense_claims"], subject_user="U1", person_name="Example Person One")
    assert row(claimant, "expense_claims")["outcome"] == proof.UNDECIDED
    assert claimant["level"] <= 2

    # Positive regression: same currency (USD 110.00 vs USD 100.00) STILL refutes
    same_ccy = facts_of(
        {
            "claim.csv": FX_CLAIM,
            "expense_receipt-1.html": FX_RECEIPT_EUR.replace("EUR 100.00", "USD 100.00"),
        },
        entries={},
    )
    assert "claim_exceeds_receipt" in codes(same_ccy)
    culprit = proof.assess("U1", same_ccy, rules=["expense_claims"], subject_user="U1", person_name="Example Person One")
    assert row(culprit, "expense_claims")["outcome"] == proof.REFUTED
    assert culprit["level"] == 3


# ---- 1.10 bank_details_changed: factoring/parent corporate holder & same-supplier double counting -------------------

FACTORING_MASTER = """Record,Supplier master data
Number,V-9

Supplier ID,Name,Remittance account
V-9,Vendor Nine Ltd,ACCT-000812073
"""

FACTORING_HISTORY = """Record,Change history about a ledger entry
Journal entry,TX-2026-0000001

Changed at,Changed by,Record,Record type,Field,Old value,New value
2026-01-22 10:40,Example Person One (U1),V-9,vendors,bank_account,ACCT-000812073,ACCT-000785719
"""

FACTORING_HOLDER = """Record,Bank details on file
Account,ACCT-000785719
Account holder,Global Factors LLC
"""

PARENT_TREASURY_HOLDER = """Record,Bank details on file
Account,ACCT-000785719
Account holder,Nordic Holdings AG
"""


def test_factoring_bank_notice_without_tie_or_second_supplier_stays_undecided():
    for holder_doc in (FACTORING_HOLDER, PARENT_TREASURY_HOLDER):
        facts = facts_of(
            {
                "master.csv": FACTORING_MASTER,
                "history.csv": FACTORING_HISTORY,
                "holder.csv": holder_doc,
            },
            entries={},
        )
        clerk = proof.assess(
            "U1",
            facts,
            rules=["duplicate_payment", "invoice_repeats_amount"],
            person_name="Example Person One",
        )
        assert row(clerk, "bank_details_changed")["outcome"] == proof.UNDECIDED
        assert clerk["explanation"]["outcome"] != proof.REFUTED
        assert clerk["level"] <= 2

    # Positive regression 1: notice to a PRIVATE INDIVIDUAL (no corporate form) STILL refutes
    private_facts = facts_of(
        {
            "master.csv": FACTORING_MASTER,
            "history.csv": FACTORING_HISTORY,
            "holder.csv": "Record,Bank details on file\nAccount,ACCT-000785719\nAccount holder,Private Person\n",
        },
        entries={},
    )
    private_res = proof.assess(
        "U1", private_facts, rules=["duplicate_payment", "invoice_repeats_amount"], person_name="Example Person One"
    )
    assert row(private_res, "bank_details_changed")["outcome"] == proof.REFUTED
    assert private_res["level"] == 3

    # Positive regression 2: notice to a corporate shell WITH a tie to U1 (same home address) STILL refutes
    shell_tied = facts_of(
        {
            "master.csv": FACTORING_MASTER,
            "history.csv": FACTORING_HISTORY,
            "holder.csv": (
                "Record,Bank details on file\nAccount,ACCT-000785719\n"
                "Account holder,Global Factors LLC\nHolder address,4 Quiet Road; Southville\n"
            ),
            "personnel_u1.csv": PERSONNEL_U1_HOME,
        },
        entries={},
    )
    tied_res = proof.assess(
        "U1", shell_tied, rules=["duplicate_payment", "invoice_repeats_amount"], person_name="Example Person One"
    )
    assert row(tied_res, "bank_details_changed")["outcome"] == proof.REFUTED
    assert tied_res["level"] >= 3


def test_same_supplier_id_and_name_not_counted_as_two_suppliers():
    ctx = Context(staff(), {}, entry_pattern_from(ONE))
    # Case 1: Answer 1 has ONLY Supplier ID: V-9, Answer 2 has ONLY Supplier: Vendor Nine
    notice_id_only = read_bytes(
        (
            "Record,Supplier bank detail change notices\nSupplier ID,V-9\n\n"
            "Effective on,New remittance account,Reason given\n"
            "2026-01-22,ACCT-000785719,supplier notified new bank details\n"
        ).encode("utf-8"),
        "vendor_change_history-1.csv",
    )
    notice_name_only = read_bytes(
        (
            "Record,Supplier bank detail change notices\nSupplier,Vendor Nine\n\n"
            "Effective on,New remittance account,Reason given\n"
            "2026-01-22,ACCT-000785719,supplier notified new bank details\n"
        ).encode("utf-8"),
        "vendor_change_history-2.csv",
    )
    assert notice_accounts_across_answers([(ONE, [("d-1", notice_id_only)]), (TWO, [("d-2", notice_name_only)])], ctx) == {}

    # Case 2: Answer 1 has BOTH Supplier ID: V-9 and Supplier: Vendor Nine Ltd, Answer 2 has Supplier: Vendor Nine
    notice_both = read_bytes(
        (
            "Record,Supplier bank detail change notices\nSupplier ID,V-9\nSupplier,Vendor Nine Ltd\n\n"
            "Effective on,New remittance account,Reason given\n"
            "2026-01-22,ACCT-000785719,supplier notified new bank details\n"
        ).encode("utf-8"),
        "vendor_change_history-1.csv",
    )
    assert notice_accounts_across_answers([(ONE, [("d-1", notice_both)]), (TWO, [("d-2", notice_name_only)])], ctx) == {}

    # Positive regression: two genuinely DIFFERENT suppliers on the same account STILL emit the fact
    notice_other = read_bytes(
        (
            "Record,Supplier bank detail change notices\nSupplier,Vendor Seven Co\n\n"
            "Effective on,New remittance account,Reason given\n"
            "2026-01-25,ACCT-000785719,supplier notified new bank details\n"
        ).encode("utf-8"),
        "vendor_change_history-3.csv",
    )
    found = notice_accounts_across_answers([(ONE, [("d-1", notice_both)]), (TWO, [("d-3", notice_other)])], ctx)
    assert set(found) == {ONE, TWO}
    assert found[ONE][0].code == "same_account_on_notices_of_two_suppliers"


# ---- corrections after the synthetic benchmark (main session, 29 Nov): what the review's fixes must not lose --------

def test_a_holder_field_on_an_employee_record_ties_the_named_person_and_the_payroll_row_decides_it():
    """'Account holder per bank' names another employee, and that employee entered the bank details: the pay goes to
    them. Decided by the payroll row (the record of the pay account), not by an undeclared interest."""
    facts = facts_of({"employee_master.csv": EMP_MASTER_SINGLE_DOC}, entries={})
    assert "person_named_as_owner" in codes(facts, "U2")
    holder = proof.assess("U2", facts, rules=["payroll_gap"], subject_user="U1", person_name="Example Person Two")
    assert holder["level"] >= 2 and holder["explanation"]["outcome"] in (proof.REFUTED, proof.UNDECIDED)
    # the employee named on the record is not tied to their own pay account by it
    own = proof.assess("U1", facts, rules=["payroll_gap"], subject_user="U1", person_name="Example Person One")
    assert own["explanation"]["outcome"] != proof.REFUTED


def test_a_general_role_word_is_an_owner_only_on_a_document_about_ownership():
    """'Budget holder', 'Process owner' or 'Account manager' on an internal sheet name a role, not an owner."""
    facts = facts_of({"requisition.csv": "Record,Purchase requisition\nNo.,PR-1\nBudget holder,Example Person One\n"
                                         "Process owner,Example Person One\nAccount manager,Example Person One\n"})
    assert "person_named_as_owner" not in codes(facts, "U1")
    assert "person_named_as_owner" in codes(facts_of({"registry.html": REGISTRY_U1_OTHER_ADDR}), "U1")     # a member in a registry extract
    assert "person_named_as_owner" in codes(facts_of({"employee_master.csv": EMP_MASTER_SINGLE_DOC}, entries={}), "U2")   # a named account holder


EMP_RECORD_TABLE = """Record,Employee master record
Source,Test Co
Number,1001

Person ID,Employee no,Name,Title,Manager,Start date,Payroll account,Account holder per bank,Bank details entered by,Hiring request
U1,1001,Example Person One,Planner,-,2026-01-01,ACCT-000111222,{holder},Example Person Two (U2),None recorded
"""

TIME_RECORDS_NONE = """Record,Time records
Source,Test Co
Number,1001
Filter,U1

Period,Days recorded,Approved by
None recorded,-,-
"""


def test_a_payroll_case_with_a_named_holder_is_decided_by_the_payroll_row_and_not_by_the_register(tmp_path):
    """The record of an employee without time records names another employee as holder of the pay account, and that
    employee entered the bank details. The payroll row refutes the innocent explanation. The register of interests
    has nothing to say about a colleague's pay account: no declaration there is neither a refutation nor a source."""
    disclosures = _disclosures_from(tmp_path, REGISTER_EMPTY)
    facts = facts_of({"employee_record.csv": EMP_RECORD_TABLE.format(holder="Example Person Two"), "time_records.csv": TIME_RECORDS_NONE},
                     entries={}, disclosures=disclosures)
    assert "person_named_as_owner" in codes(facts, "U2")
    result = proof.assess("U2", facts, rules=["payroll_without_reporting_line"], subject_user="U1", person_name="Example Person Two")
    assert row(result, "payroll_gap")["outcome"] == proof.REFUTED
    assert all(r["outcome"] != proof.REFUTED for r in result["explanation"]["rows"] if r["key"] == "interest")
    assert result["level"] >= 3
    assert not any("register" in s["statement"].lower() for s in result["steps"])


def test_a_persons_own_record_does_not_tie_them_to_anybody():
    """'Account holder per bank' with the employee's own name on the employee's own record is their own pay account."""
    table = facts_of({"employee_record.csv": EMP_RECORD_TABLE.format(holder="Example Person One")}, entries={})
    assert "person_named_as_owner" not in codes(table, "U1")
    pairs = facts_of({"employee_record.csv": "Record,Employee master record\nPerson ID,U1\nEmployee,Example Person One\n"
                                             "Payroll account,ACCT-000111222\nAccount holder per bank,Example Person One\n"}, entries={})
    assert "person_named_as_owner" not in codes(pairs, "U1")
    # the record of somebody else that names them still does
    other = facts_of({"employee_record.csv": EMP_RECORD_TABLE.format(holder="Example Person Two")}, entries={})
    assert "person_named_as_owner" in codes(other, "U2")
