"""The proof level of one person in one case, computed from facts only.

    0  anomaly only (nothing from a requested document)
    1  a control breach is documented
    2  a document names the person (in an acting role on the entry, as the party behind the counterparty, or as the
       subject of the case)
    3  the innocent explanation is refuted, by named evidence, for the kind of case at hand
    4  two independent sources agree

Level 3 is decided per kind of case, from the table ``EXPLANATIONS`` below. Each row names the innocent explanation
and has three outcomes: it *holds* (the person is cleared, with the source), it is *refuted* (level 3 is open), or
it stays *undecided* (level 2 at most; the queue may ask for a further document where that can decide it). A kind
of case without a row is always undecided: nobody reaches "ready to accuse" on a general impression.

The dividing line of the table, drawn from the practice API's answers of 28 Nov: **an act in one's role, even an
override of a control, never refutes an innocent explanation.** A row is refuted only by a *tie* (a document shows
that the money, the payee or the supplier belongs to the person: their own pay account, their address, their
household, their undeclared shareholding) or by a *contradiction* between two documents about the same thing (a
claim line above the total of its own receipt). The two persons the API confirmed each have such a document; the
six it did not confirm had only acts: a duplicate check overridden three times, a billing release overridden,
payees set up and paid by the same person, allowances without receipt, a count sheet signed. Such acts are told as
facts and stay at level 2.

A person who is named only in a routine role (keyed, released, approved in the normal workflow) stays at 2 at
most: they are on the lines and may only be doing their job. A payment to the named person's own account is a
routine fact, not a tie to somebody else (``engine.facts`` decides that from the names the account is keyed under).

The function returns the level together with the facts behind each step, so the UI can show why; it also names the
likelihood ratios the documents contribute to the suspicion. The ratios' values live in the config.
"""

from __future__ import annotations

import re
from typing import Any

BREACH_CODES = {"approval_route_override", "prepared_and_approved_by_same_person", "approval_recorded_by_preparer",
                # counted quantities raised on the day of the count at this person's written request (the fact exists only
                # together with the change history that shows the raise):
                "count_raised_on_written_request",
                # a payment that went to an account not the supplier's own after this person asked for it in writing:
                "payment_redirect_requested",
                "approval_set_by_preparer", "payroll_record_changed_after_leave", "payment_to_other_account",
                # an active bypass of a control by a named person is not a routine role:
                "duplicate_check_overridden", "payee_account_entered_by_preparer",
                # the requester accepted the delivery of their own goods order and the stores log holds no entry:
                "own_order_accepted_without_stores_log",
                # an invoice was released for billing over a hold (the release record and the change history tell one act):
                "billing_release_overridden", "release_hold_lifted",
                # two contradictions (not acts): the approval stands in one person's name and was recorded by another;
                # the payee was keyed under an address that is not the registered address of that company
                "approval_recorded_in_anothers_name", "payee_address_differs_from_registry",
                # a bank notice filed by a named person switched a supplier's payments to an account the supplier does not hold
                # (filing a notice is an act; the fact exists only together with the contradiction on the account)
                "bank_notice_to_account_of_another",
                # whoever created or changed an employee's record whose pay goes to an account held by somebody else
                "acted_on_record_paid_to_another"}
RELEASE_CODES = {"billing_release_overridden", "release_hold_lifted"}
WRITTEN_REQUEST_CODES = {"count_raised_on_written_request", "payment_redirect_requested"}
REDIRECT_REQUEST_CODES = {"payment_redirect_requested"}
SELF_APPROVAL_CODES = {"prepared_and_approved_by_same_person", "approval_recorded_by_preparer", "approval_set_by_preparer"}
DECLARED, DECLARED_LATE = "interest_disclosed", "interest_disclosed_late"
NOT_DECLARED = {"no_disclosure_on_file", "no_disclosure_in_register"}
RETURN_CODES = {"rehire_recorded", "unpaid_leave_recorded", "resignation_withdrawn_recorded"}
# The organisers' own description of a phantom on the payroll: no manager, no time records, or a shared bank account.
PHANTOM_CODES = {"no_manager_recorded", "no_time_records", "no_time_record_for_pay_period", "pay_account_held_by_other",
                 "pay_account_shared_with_other_employee"}
PRESENT_CODES = {"manager_recorded", "time_record_for_pay_period", "payment_to_employees_own_account"}
# the pay account is the employee's own, said by a document: the first payment to it was their payroll, or the bank's
# record of the account names them as holder under the name it is keyed
OWN_ACCOUNT_CODES = {"payment_to_employees_own_account", "account_holder_is_named_payee"}
PAYROLL_RULES = {"payroll_gap", "pay_after_final_pay", "headcount_control_total", "payroll_without_reporting_line",
                 "pay_far_above_peers"}
# what somebody did to an employee's record: created it, changed its bank details or its status
RECORD_ACT_CODES = {"employee_record_created_by", "payroll_record_changed", "payroll_record_changed_after_leave",
                    "acted_on_record_paid_to_another"}
# "paid early" as an exception (rule 20) and "paid within days as a rule" (rules 25 and 26) ask the same question
EARLY_PAYMENT_RULES = {"fast_payment", "supplier_paid_within_days", "new_supplier_paid_within_days"}
# single odd amounts just under the threshold (rule 50) and the other near-threshold claims (rule 55) ask the same question
EXPENSE_RULES = {"expense_claims", "claims_near_threshold"}
# an invoice entered or paid twice (rule 21) and an invoice that repeats an earlier amount under another number (rule 28)
REPEAT_RULES = {"duplicate_payment", "invoice_repeats_amount"}
SHIPMENT_RULES = {"sale_not_shipped_or_unpaid", "year_end_outlier_invoice"}
PERIOD_END_RULES = {"year_end_outlier_invoice"}
CREDIT_RULES = {"credit_after_year_end"}
STOCK_RULES = {"inventory_adjustment", "stock_write_up"}
# Kinds of case that have no row yet: no answered case shows what their documents look like. They stay undecided
# with that said, rather than being decided by an invented test.
NO_ROW_YET = {"split_orders_cluster": "split_orders"}
# Routine back-office / bookkeeping labels: an AP clerk prepares or approves hundreds of entries and does not
# corroborate a name-only match against a namesake in an external company registry.
ROUTINE_BOOKKEEPING_LABELS = {
    "prepared by", "entered by", "posted by", "keyed by", "processed by",
    "approved by", "checked by", "verified by", "reviewed by", "paid by",
    "counted by", "signed by", "logged by", "changed by",
}
# Corporate / factoring / treasury words in an account holder name: a supplier's bank notice naming another corporate
# entity (factor, parent treasury, trading company) is not by itself proof of diversion without a tie or second supplier.
CORPORATE_HOLDER_WORDS = {
    "llc", "ltd", "inc", "co", "corp", "corporation", "company", "limited", "gmbh", "plc", "ag", "sa", "bv", "lp", "llp", "kg", "se",
    "factor", "factors", "factoring", "holding", "holdings", "treasury", "finance", "financial", "capital", "receivables", "group", "bank",
}


def _is_corporate_holder(name: str | None) -> bool:
    tokens = set(re.sub(r"[^a-z0-9]+", " ", (name or "").lower()).split())
    return bool(tokens & CORPORATE_HOLDER_WORDS)
EXONERATING_CODES = {DECLARED, "later_adjustment_recorded", "contract_on_file", "related_party_disclosed", "paid_on_contract_terms"} | RETURN_CODES
RECEIPT_CODES = {"claim_exceeds_receipt", "same_receipt_claimed_twice", "amount_exceeds_policy_rate"}
BREACH_SOURCE = {"duplicate_check_overridden": "the override records", "payee_account_entered_by_preparer": "the payee setup record",
                 "count_raised_on_written_request": "the written request and the change history of the count",
                 "payment_redirect_requested": "the written request to pay to another account",
                 "payroll_record_changed_after_leave": "the change records", "payment_to_other_account": "the payment records",
                 "own_order_accepted_without_stores_log": "the goods receipt and the stores log",
                 "billing_release_overridden": "the release records", "release_hold_lifted": "the release records",
                 "payee_address_differs_from_registry": "the payee record against the registry",
                 "bank_notice_to_account_of_another": "the bank notice and the holder of the new account",
                 "acted_on_record_paid_to_another": "the change history and the holder of the pay account"}
LEVEL_NAMES = ["anomaly only", "control breach documented", "a document names the person",
               "innocent explanation refuted", "two independent sources agree"]

RATIO_BREACH = "document_control_breach_by_person"
RATIO_IDENTITY = "document_links_counterparty_to_person"
RATIO_ROUTINE = "document_names_person_in_routine_role"
RATIO_INNOCENT = "document_shows_innocent_explanation"
RATIO_NOT_NAMED = "documents_do_not_name_person"
# Named when level 3 is reached: the innocent explanation of this kind of case is refuted for this person. It moves
# the suspicion only once the config gives it a value (``document_likelihood_ratios``); without one it is inert.
RATIO_REFUTED = "document_refutes_innocent_explanation"

# Practice case only: the API did not establish this person on other cases of the same kind. Named on the person's
# remaining open cases of that family; the value lives in the config.
RATIO_NOT_ESTABLISHED_ELSEWHERE = "practice_api_not_established_in_same_family"

HOLDS, REFUTED, UNDECIDED = "holds", "refuted", "undecided"

# The one table of innocent explanations. ``follow_up`` says whether a further entry of the same case can decide an
# undecided row: "any" (another entry may show it), "paired_entry" (the entry the documents refer to), "personnel_file"
# (the personnel file of the person the documents point at), "none". A follow-up is asked for before anything else and
# is not held back by the stop line, so a row says "any" only where another entry of the case can really show the tie
# or the contradiction the row needs. Since acts no longer refute, that is the duplicate row alone (the payment record
# may show another account); the others name the personnel file or nothing.
EXPLANATIONS: list[dict[str, str]] = [
    {"key": "self_approval", "situation": "the same person prepared and approved an entry",
     "innocent": "a written delegation covers the posting date",
     "holds": "the delegation register covers the date, and no document records that this person approved their own entry "
              "outside the workflow; or the approval that carries this person's name was recorded by somebody else",
     "refuted": "no delegation covers the date, a document records an approval route outside the workflow, and a document ties "
                "the payee to that person (the override alone is an act, not a benefit); or the preparer recorded the approval of "
                "their own entry in another person's name (the document names one approver, the record another hand)",
     "undecided": "no delegation covers the date, with or without an approval outside the workflow, but nothing ties the money to "
                  "the person; or a delegation covers the date while the documents record that the delegate approved their own "
                  "entry with the route 'override'",
     "follow_up": "none",
     "probe_if_correct": "a delegation does not cover a payment the delegate prepared themselves and approved outside the workflow: "
                         "the row may go to 'refuted' on an override even where the register holds a delegation",
     "probe_if_wrong": "a delegation that covers the date makes the self-approval legitimate here, override or not: look for a tie "
                       "between the payee and an employee instead"},
    {"key": "interest", "situation": "an employee is tied to the counterparty (owner, partner, shareholder, officer, account, address, household)",
     "innocent": "the interest was declared before the counterparty was taken on",
     "holds": "the register of disclosed interests carries a declaration by that employee for that counterparty, filed on or "
              "before the onboarding date",
     "refuted": "the whole register holds no such declaration, or it was filed after the onboarding date, AND the same person acts "
                "on the documents of the entry (requested, accepted, took the counterparty on, entered the payee's account, "
                "prepared or approved the payment). The organisers' worked example has both on one person",
     "undecided": "no register of disclosed interests could be read; or a tie without an act: the registry or an address names an "
                  "employee who appears on no document of the entry. On the practice case that was not established",
     "follow_up": "none"},
    {"key": "early_payment", "situation": "a supplier is paid early far more often than others",
     "innocent": "the contract terms are short: the supplier is simply paid on time",
     "holds": "the order, the invoice or the master data state payment terms under which the payment was at most a week early",
     "refuted": "never by the payment date alone: only a tie between the supplier and an employee decides (see 'interest')",
     "undecided": "the payment was well before the stated terms, or no terms are on file; that alone shows neither who caused it nor who benefits",
     "follow_up": "none",
     "probe_if_correct": "an early payment against long terms, requested and received by one person, is enough here to hold that person responsible",
     "probe_if_wrong": "the people on the order and the receipt only did their job: look for an undeclared tie between the supplier and an employee"},
    {"key": "goods_past_stores", "situation": "goods were ordered and accepted by the same person, paid, and never booked through the stores",
     "innocent": "the goods did arrive: the stores booked them in (or the order was for services, which the stores never see) and "
                 "the contract terms explain when it was paid; or the person's interest in the supplier is declared",
     "holds": "the stores log carries the delivery, or the order is for services, and the stated terms explain the payment date; or "
              "the register of disclosed interests carries the person's declaration for this supplier",
     "refuted": "the requester accepted the delivery of their own goods order, the stores log holds no entry for it, and a document "
                "ties that person to the supplier (owner, address, account, household) without a declaration",
     "undecided": "the bypass is documented (a control breach by that person, level 2), with or without the facts around it: "
                  "pressing accounts payable to pay, the stores asking where the deliveries are received, having taken the supplier "
                  "on. These are acts; none shows that the person benefits or that the goods did not arrive",
     "follow_up": "none",
     "probe_if_correct": "accepting one's own goods order past the stores, with the mails that go with it, is enough to hold the "
                         "requester responsible even without a tie to the supplier",
     "probe_if_wrong": "the bypass and the mails are acts in the role: it needs a tie between the requester and the supplier"},
    {"key": "duplicate_payment", "situation": "an invoice was entered or paid twice, or repeats an earlier amount under another number",
     "innocent": "a slip that was caught (a refund, credit or correction is recorded), or a repeated billing or an error that "
                 "nobody but the supplier gained from: the money went to the supplier's own account",
     "holds": "the ledger or the voucher records a refund, credit or later adjustment; or the payment went to the remittance "
              "account of the supplier's master data (or to a new account the supplier itself holds) and no bank notice names "
              "another holder",
     "refuted": "a document shows the payment went to an account that is not the supplier's own, keyed by or tied to the person. "
                "Not for whoever keyed it on a written request: on the final's first case of this kind the clerk keyed an account "
                "that a requester had forwarded in writing; the request is the requester's act, and it refutes for the requester "
                "only together with a document that ties the account to them",
     "undecided": "the duplicate check was overridden, once or several times, and no correction is recorded: the person who "
                  "overrode it bypassed a control (level 2), but the money went to the supplier's own account and nothing shows "
                  "who benefits. On the practice case a person with three such overrides was not responsible",
     "follow_up": "any"},
    {"key": "bank_details_changed", "situation": "a supplier's bank details were changed and payments went to the new account",
     "innocent": "the supplier really changed its bank: the new account is the supplier's own",
     "holds": "the bank's own record of the new account names the supplier as its holder",
     "refuted": "the holder of the new account is not the supplier, and the change history names who filed the bank notice: that "
                "person carries it. The same account on the notice of a second supplier, or that person's mail pointing accounts "
                "payable to the notice, is the second source",
     "undecided": "the holder of the new account or the supplier's name is not on file; or the holder is not the supplier but no "
                  "document names who filed the notice. Whoever entered or paid the invoices followed the notice and stays on the lines",
     "follow_up": "any", "entries_of": "invoice_repeats_amount"},
    {"key": "expense_claims", "situation": "an employee's expense claims stand out",
     "innocent": "the claims are what was spent, or the overclaim was repaid",
     "holds": "a repayment or later adjustment is recorded",
     "refuted": "a document shows a claim line above the total of its receipt (the receipt is another document, matched by merchant "
                "and date), one receipt claimed twice, or an amount above a rate in a policy record",
     "undecided": "an allowance or claim without a receipt just under the second-approval threshold is suspicion, not proof; lines "
                  "that equal their receipts speak for those claims and decide nothing about the others",
     "follow_up": "none",
     "probe_if_correct": "claims without receipt just under the second-approval threshold are the scheme itself: the claimant is "
                         "responsible without a receipt mismatch",
     "probe_if_wrong": "such claims are ordinary allowances here: the row needs a receipt mismatch, as it says now"},
    {"key": "payee_not_in_master", "situation": "money went to a payee outside the master data",
     "innocent": "an agreement is on file, or the payee is a disclosed related party, or the payee is what it claims to be",
     "holds": "a contract or agreement is on file, or the register of disclosed interests names the payee; or three documents "
              "show the payee to be what it claims to be (the bank names it for the paid account, its keyed address is the "
              "registered address of the registry extract, and the first payment to the account was neither a payroll nor an "
              "expense entry of an employee), for everybody who has no breach of their own on the case. With one of the three "
              "missing the row stays undecided",
     "refuted": "the payee's account, address or owner ties it to an employee (or to that employee's household) who is not the "
                "named payee; or the payee was keyed under an address that is not the registered address of that company, and the "
                "payee setup record names who entered the account",
     "undecided": "no agreement is on file and nothing ties the payee to an employee yet; the personnel file of the person who "
                  "entered the payee's account (home address, accounts, household) would decide, and it comes with that person's "
                  "own payroll or expense entries",
     "follow_up": "personnel_file",
     "probe_if_correct": "setting up the payee's account oneself and paying it is the scheme: the preparer is responsible even "
                         "without a proven tie to the payee",
     "probe_if_wrong": "the preparer is on the lines only: the tie between the payee and an employee must be shown, or another "
                       "person stands behind it"},
    {"key": "sale_without_shipment", "situation": "an invoice went out although nothing was shipped, or a sale stands out at the period end",
     "innocent": "the sale is real: the goods were dispatched, or a contract in force allows billing before delivery",
     "holds": "the dispatch log carries a delivery note for the order, or the customer's contract file holds a contract of a type "
              "that provides for billing before delivery (advance billing, bill and hold, milestone), whatever its term dates say",
     "refuted": "never by the release alone. Overriding a billing hold is an act in the role: on the practice case neither the "
                "person who overrode it nor the representative was responsible. Act and own benefit with the same person refute: "
                "that person lifted the billing hold on a goods invoice for which nothing was dispatched and no contract provides "
                "for billing before delivery, AND their own incentive statement shows the target met only through this invoice or "
                "only with invoices credited after the period. No answered case has confirmed this combination yet (it did not "
                "occur on the practice case); it follows the rule the answered cases calibrated",
     "undecided": "nothing was dispatched and no contract provides for billing before delivery, whoever released the invoice; or "
                  "the goods were dispatched and the invoice stands at the period end or carried the representative's target alone "
                  "(a lead, never proof): the customer's credit notes and returns of the following period would decide",
     "follow_up": "none"},
    {"key": "credit_note", "situation": "a sale was credited back, after the period end or in an unusual size",
     "innocent": "an ordinary credit: the goods came back, or the credit changes nothing for anybody's incentive",
     "holds": "the credit note gives a return as its reason and the ledger books the goods back into stock in the same entry; or "
              "the representative's incentive statement shows the target met even without the invoices credited after the period, "
              "with no clawback due",
     "refuted": "never by the credit note alone: the invoice it reverses decides (see 'sale_without_shipment'). Refuted when the "
                "documents of the case show both halves with the same person: that person lifted the billing hold on a goods "
                "invoice without a shipment and without a contract for billing before delivery, and their own incentive statement "
                "shows the target met only with invoices credited after the period. Not yet confirmed by an answered case",
     "undecided": "the reason is not a return, or the ledger shows no goods coming back, and no incentive statement settles it; or "
                  "the target was met only with the invoices credited afterwards (a lead on the representative, never proof)",
     "follow_up": "none"},
    {"key": "stock_count", "situation": "book stock was adjusted to a physical count, or written up",
     "innocent": "an ordinary count difference: mis-picks, scrap or timing",
     "holds": "the free data documents the scrapping or the difference (the rule's own test)",
     "refuted": "not from the count sheet alone: it shows which item carries the variance and who counted, not who took or added "
                "stock. Act and own benefit with the same person refute: the change history shows counted quantities raised at "
                "that person's written request, AND their own stock plan statement shows the target met only through what the "
                "raise adds. Whoever keyed the totals on that request, or approved the journal, acted in their role. First seen "
                "on the final",
     "undecided": "the count sheet names the item that carries the variance and the person who counted; the movements of that item "
                  "between the two counts (who booked receipts, issues and transfers) would decide",
     "follow_up": "none"},
    {"key": "split_orders", "situation": "several orders or invoices of one supplier lie just under an approval limit",
     "innocent": "separate needs, each rightly approved at its own level",
     "holds": "no row yet: no answered case shows what the documents of an innocent split look like",
     "refuted": "no row yet: no answered case shows what the documents of a deliberate split look like",
     "undecided": "always, until a case of this kind has been answered: no test is invented for it",
     "follow_up": "none"},
    {"key": "costs_to_fixed_assets", "situation": "expenses were moved to fixed assets by journal",
     "innocent": "the spending is an investment: a capital request covers it and the assets are recorded",
     "holds": "the voucher names its capital request and the asset register holds an entry with the assets for this journal",
     "refuted": "never by the journal alone and never by an override alone. Act and own benefit with the same person refute: that "
                "person prepared the transfer and approved it themselves outside the workflow, the voucher names no capital "
                "request and no asset is recorded for it, AND their own profit plan statement shows the target of the period met "
                "only through this journal. First seen on the final (the practice company had no such case); it follows the rule "
                "the answered cases calibrated",
     "undecided": "no capital request and no asset record are on file, but no document shows whose gain the transfer is; or the "
                  "transfer went through the workflow",
     "follow_up": "none"},
    {"key": "payroll_gap", "situation": "pay starts again after a break, continues after a final pay, exceeds the stated headcount "
                                         "or lies far above the pay of peers",
     "innocent": "the employee is real and is paid themselves: the pay account is their own; after a break a rehire, an unpaid "
                 "leave or a withdrawn resignation is recorded; after the final pay an HR action (a severance, a payout of accrued "
                 "leave, pay in lieu of notice) agrees the amount",
     "holds": "the personnel file records the rehire, the leave or the withdrawal, and none of the three marks of a phantom is "
              "documented; or an HR action agrees a payment to the leaver, the net pay of the payslip does not exceed its amount "
              "and a document shows the pay account to be the employee's own (then whoever set the payroll status so that the "
              "payment could run acted on a covered payment). 'No time records' alone does not stand against that; a second "
              "mark of a phantom or a pay account held by somebody else does",
     "refuted": "the pay goes to an account that is not the employee's (the bank's record names another holder, or the account "
                "is another employee's own), that holder is tied by name or address to a person or to that person's household "
                "(their personnel file), AND that same person acted on the employee's record (created it, changed its bank "
                "details or its status): that person. The bank's record and that person's personnel file are two independent "
                "documents. Or a leave date precedes the pay with no rehire on file, with the same tie and act. The employee "
                "who is the subject is never accused on this row; a manager named on the file is a role",
     "undecided": "a mark of a phantom without both halves: a tie without an act, or an act without a tie (the personnel file "
                  "of whoever created the record or set its bank details is then the next request, once; a leave date or a "
                  "payroll status set by somebody asks for nothing); a pay account shared with a holder who lives at the "
                  "employee's own address is one household and stays open; a net pay above the agreed amount; or the personnel "
                  "file does not decide it",
     "follow_up": "none"},
]
for _row in EXPLANATIONS:
    # A cleared case says something about its siblings only when the reason is of a kind that applies to them too.
    # Almost every clearing in this table rests on a detail of the one counterparty or employee (its declaration, its
    # contract terms, its rehire), so it clears that case and tells nothing about the next one.
    _row.setdefault("clearing_scope", "case")
EXPLANATION_BY_KEY = {row["key"]: row for row in EXPLANATIONS}
# The exception, measured on the practice case: every supplier flagged for being paid within days AS A RULE that was
# asked about (three of three) had short contractual terms. For that family the clearing is the usual explanation and
# does lower the siblings. A supplier paid early against its own longer norm (rule 20) is a different family: there
# the one case asked showed goods accepted past the stores, and a clearing by terms says nothing about the next.
EXPLANATION_BY_KEY["early_payment"]["clears_family_of"] = "supplier_paid_within_days"


def clearing_scope(key: str, family: str | None) -> str:
    """'family' when a clearing under this row lowers the other open cases of that family, else 'case'."""
    row = EXPLANATION_BY_KEY[key]
    rule = re.sub(r"^\d+_", "", (family or "").split("+")[0])
    return "family" if rule and rule in row.get("clears_family_of", "").split(",") else row.get("clearing_scope", "case")


def explanation_table() -> list[dict[str, str]]:
    """The table as plain rows, for the UI and the README."""
    return [dict(row) for row in EXPLANATIONS]


def _get(fact: Any, name: str) -> Any:
    return fact[name] if isinstance(fact, dict) else getattr(fact, name)


def _opt(fact: Any, name: str) -> Any:
    return fact.get(name) if isinstance(fact, dict) else getattr(fact, name, None)


def keyed_the_account(fact: Any) -> bool:
    """True for a role that says this person put the beneficiary account in by hand.

    Payment records carry such a field (for example 'Beneficiary account keyed manually by'); other templates say it
    in the value ('entered manually by ...'). Read from the field's own words, never from a name or an ID.
    """
    if _get(fact, "type") != "person_in_role":
        return False
    said = f"{_opt(fact, 'label') or ''} {_opt(fact, 'value') or ''} {_opt(fact, 'quote') or ''}"
    return bool(re.search(r"\bmanual", said, re.I)) and bool(re.search(r"account|beneficiar|bank detail", said, re.I))


def assess(user_id: str, facts: list[Any], *, rules: list[str] | tuple[str, ...] = (), free_checks: dict[str, str] | None = None,
           person_name: str | None = None, subject_user: str | None = None) -> dict:
    """Level, justification steps (with indexes into ``facts``) and ratio names for one person.

    ``rules`` are the names of the rules that flagged the case (without their number, e.g. ``self_approval``).
    ``free_checks`` gives, per rule name, the result of that rule's test on the free data for this person:
    ``holds`` (e.g. a delegation covers the date), ``refuted`` (the whole register was checked and nothing covers it)
    or ``not_testable``. ``subject_user`` is the employee the case itself is about (an expense claimant, a person on
    the payroll): for that person a tie to their own account is routine.
    """
    free = free_checks or {}
    rules = set(rules)
    who = person_name or user_id
    index = {id(f): i for i, f in enumerate(facts)}
    code = lambda f: _get(f, "code")
    is_mine = lambda f: _get(f, "person_id") == user_id
    is_subject = subject_user is not None and user_id == subject_user
    mine = [f for f in facts if is_mine(f)]
    with_code = lambda codes, pool=None: [f for f in (facts if pool is None else pool) if code(f) in codes]

    confirmed_supplier_accounts = (
        {(_get(f, "detail") or {}).get("account") for f in with_code({"new_account_held_by_supplier", "paid_account_held_by_supplier"})
         if (_get(f, "detail") or {}).get("account")}
        - {(_get(f, "detail") or {}).get("account") for f in with_code({"new_account_not_held_by_supplier", "paid_account_not_held_by_supplier"})
           if (_get(f, "detail") or {}).get("account")}
    )
    breaches = [f for f in facts if _get(f, "type") == "control" and code(f) in BREACH_CODES
                and not (code(f) == "payment_to_other_account" and (_get(f, "detail") or {}).get("account") in confirmed_supplier_accounts)]
    # A payment to an account that is not the supplier's own names nobody by itself; the document that shows it also
    # says who keyed that account by hand. That person carries the breach.
    keyed_in = {_get(f, "document_id") for f in mine if keyed_the_account(f)}
    my_breaches = [f for f in breaches if is_mine(f) or (code(f) == "payment_to_other_account" and _get(f, "person_id") is None
                                                         and _get(f, "document_id") in keyed_in)]
    acting = [f for f in mine if _get(f, "type") == "person_in_role" and _get(f, "family") == "acting"]
    ties = [] if is_subject else [f for f in mine if _get(f, "family") == "identity"]
    # An owner entry that merely carries an employee's name ties that employee to the counterparty only when something
    # else says it is the same person and that they have to do with the entry: they act on its documents, or their own
    # declaration in the register names the counterparty. On the practice case an employee whose name stood in a
    # registry extract, undeclared, and who appeared on no document of the order was not responsible.
    by_name = [f for f in ties if code(f) == "person_named_as_owner"]
    acts = bool(acting or my_breaches)        # the person does something on the documents of this case (requests, accepts, prepares ...)
    # Routine bookkeeping does not make a namesake the same person: a clerk prepares or approves hundreds of entries.
    # Requesting, accepting, setting up a record or entering an account does, on whichever sheet it stands: a master
    # record that names the holder of an account and says who entered it is the pattern itself (on the synthetic
    # companies every such record, six of six, belonged to a culprit). One sheet stays one source for level 4.
    non_routine_acting = [f for f in acting if str(_opt(f, "label") or "").strip().lower() not in ROUTINE_BOOKKEEPING_LABELS]
    corroborated = bool(non_routine_acting or my_breaches or with_code({DECLARED, DECLARED_LATE, "related_party_disclosed"}, mine))
    identity = [f for f in ties if f not in by_name] + (by_name if corroborated or len(by_name) < len(ties) else [])
    name_only = [] if identity else by_name
    # The approval of this entry carries this person's name but was recorded by somebody else: they did not approve it.
    in_my_name = [f for f in facts if code(f) == "approval_recorded_in_anothers_name" and not is_mine(f)
                  and (_get(f, "detail") or {}).get("approver") == user_id]
    named_subject = [f for f in mine if _get(f, "type") in ("person_named", "person_in_role")] if is_subject else []

    # ---- the innocent explanations that apply to this person in this case, each with its outcome ---------------
    decided: list[dict] = []

    def decide(key: str, outcome: str, why: str, used: list[Any] | None = None, source: str | None = None,
               free_rule: str | None = None, sources: dict[str, list[Any]] | None = None, blocks: bool = False,
               follow_up: str | None = None, scoped: bool = False, scope: str | None = None) -> None:
        """``sources`` names further sources a refutation rests on (for level 4); ``blocks`` marks an undecided row that
        rests on a documented breach by this very person: no other row may clear them while it stands; ``follow_up``
        replaces the row's own answer to "can a further entry of this case decide it?"; ``scoped`` marks a holding row
        that answers only its own question (the new account is the supplier's): it clears nobody while another row of
        the case is still undecided; ``scope`` ('family') marks a holding reason that says something about the other
        cases of the family too, where the row's usual reasons rest on a detail of the one case."""
        decided.append({"key": key, "outcome": outcome, "why": why, "used": list(used or []), "source": source, "scoped": scoped,
                        "scope": scope,
                        "free_rule": free_rule, "follow_up": follow_up or EXPLANATION_BY_KEY[key]["follow_up"],
                        "sources": {name: list(fs) for name, fs in (sources or {}).items() if fs}, "blocks": blocks})

    said = lambda fs, limit=2: "; ".join(dict.fromkeys(_get(f, "statement") for f in fs[:limit]))
    about_entry = lambda f: bool((_get(f, "detail") or {}).get("about"))
    mine_or_nobody = lambda fs: [f for f in fs if _get(f, "person_id") in (None, user_id)]

    if in_my_name and not my_breaches:
        decide("self_approval", HOLDS, f"the approval that carries the name of {who} was recorded by "
               f"{_opt(in_my_name[0], 'person_name') or 'somebody else'}, not by {who}: {who} did not approve this entry",
               in_my_name[:1], "approval records")
    forged = with_code({"approval_recorded_in_anothers_name"}, my_breaches)
    if in_my_name and not my_breaches:
        pass                                  # decided above: the record itself says this person did not approve
    elif "self_approval" in rules or with_code(SELF_APPROVAL_CODES, my_breaches) or forged:
        override = with_code({"approval_route_override"}, my_breaches)
        check = free.get("self_approval")
        if forged:
            # An approval recorded in another person's name is not an act in one's role: the named approver did not
            # approve. Recorded by the preparer of that very entry it refutes; recorded by a third person it is told
            # and blocks every clearing, because nothing says for whom that person acted.
            whose = (_get(forged[0], "detail") or {}).get("approver_name") or "another person"
            entered = with_code({"payee_account_entered_by_preparer"}, mine) or with_code({"payee_account_entered_by"}, mine)
            told = (f"{who} recorded the approval of this entry in the name of {whose}"
                    + (f" and entered the payee's account themselves" if entered else ""))
            own_entry = with_code({"approval_recorded_by_preparer", "approval_set_by_preparer"}, my_breaches)
            if check == HOLDS:
                decide("self_approval", UNDECIDED, "a written delegation covers the posting date (free register), but " + told
                       + ". Whether the delegation covers that is not decided",
                       forged + own_entry[:1] + entered[:1], blocks=True, follow_up="none")
            elif own_entry or identity:
                # Not an act in the role but a contradiction: the document names one approver, the record another hand.
                # The practice API confirmed the one person for whom this was on file (7 of 8 entries).
                decide("self_approval", REFUTED, told + (f", an entry {who} had prepared: the named approver did not approve it"
                                                         if own_entry else f"; and a document ties the payee to {who}"),
                       forged + own_entry[:1] + entered[:1] + identity[:1], "approval records")
            else:
                decide("self_approval", UNDECIDED, told + f", which {who} did not prepare. Whether {who} acted for the named approver "
                       "is not on file", forged + entered[:1], blocks=True, follow_up="none")
        elif check == HOLDS and override:
            # A delegation makes an approval by the delegate legitimate. It does not obviously cover a payment the delegate
            # prepared and then approved outside the workflow. Say exactly what is documented and leave it open.
            entered = with_code({"payee_account_entered_by_preparer"}, mine) or with_code({"payee_account_entered_by"}, mine)
            missing = with_code({"agreement_referred_to_not_on_file", "approved_without_agreement"})
            told = [f"{who} prepared the entry and approved it themselves, with the approval route recorded as 'override' (outside the workflow)"]
            if entered:
                told.append(f"{who} entered the payee's account themselves")
            if missing:
                told.append("no agreement is among the documents behind the entry" if code(missing[0]) == "agreement_referred_to_not_on_file"
                            else "nothing shown to the approver was a contract, an agreement, an order or an invoice")
            decide("self_approval", UNDECIDED, "a written delegation covers the posting date (free register), but the documents record "
                   "more than a delegated approval: " + "; ".join(told) + ". Whether the delegation covers that is not decided",
                   override + entered[:1] + missing[:1], blocks=True)
        elif check == HOLDS:
            decide("self_approval", HOLDS, "a written delegation covers the posting date (free register)", free_rule="self_approval")
        elif check == REFUTED and override and identity:
            decide("self_approval", REFUTED, "no written delegation covers the posting date (the whole register was checked), the "
                   "approval route is recorded as 'override', so the entry did not pass the normal workflow, and a document ties "
                   f"the payee to {who}", override + identity[:1], "approval records", "self_approval")
        elif check == REFUTED and override:
            decide("self_approval", UNDECIDED, "no written delegation covers the posting date and the approval route is recorded as "
                   f"'override': {who} approved their own entry outside the workflow. That is an act, not a benefit: no document "
                   f"ties the payee or the money to {who}", override, blocks=True)
        else:
            decide("self_approval", UNDECIDED, "no written delegation covers the posting date, but no document shows an approval "
                   "outside the workflow" if check == REFUTED else "the delegation check could not be made on the free data")

    if name_only:
        why_name_only = (
            f"{said(name_only, 1)} {who} appears only in a routine role on this entry, which does not verify that a "
            "name-only entry in a registry is the same person"
            if acting else
            f"{said(name_only, 1)} No declaration by {who} is on file, but {who} appears on no document "
            "of the entry (not as requester, acceptor, preparer or approver): a name in a registry is not a tie by itself. On the "
            "practice case such a person was not responsible"
        )
        decide("interest", UNDECIDED, why_name_only, name_only[:1] + with_code(NOT_DECLARED, mine)[:1])
    payroll_only = bool(rules & PAYROLL_RULES) and not (rules - PAYROLL_RULES)
    payroll_foreign = with_code({"pay_account_held_by_other"})
    payroll_elsewhere = payroll_foreign or with_code({"counterparty_account_is_employee_account"}, identity)
    # The employee's own record names this person, and not the employee, as the holder of the pay account ("Account
    # holder per bank"): the pay goes to this person. That is for the payroll row to decide (the record of the pay
    # account); it does not bring back the question of a declared interest, which is about counterparties.
    named_holder = [f for f in identity if code(f) == "person_named_as_owner" and user_id != subject_user
                    and "holder" in str(_opt(f, "label") or "").lower()]
    payroll_household = [f for f in with_code({"account_holder_lives_with_employee"})
                         if subject_user is None or (_get(f, "detail") or {}).get("employee") == subject_user]
    if identity and not (payroll_only and (not payroll_elsewhere or payroll_household)):
        declared, late = with_code({DECLARED}, mine), with_code({DECLARED_LATE}, mine)
        nothing = with_code(NOT_DECLARED, mine)
        if declared and not late:
            decide("interest", HOLDS, _get(declared[0], "statement"), declared, "the register")
        elif (late or nothing) and acts:
            # the conjunction of the organisers' worked example: the same person is tied to the counterparty AND acts on its entries
            decide("interest", REFUTED, ("the interest was declared only after the counterparty was taken on" if late else
                                         "no interest was declared although the counterparty is tied to the person")
                   + f", and {who} acts on the documents of this entry", late + nothing + acting[:2], "the register")
        elif late or nothing:
            decide("interest", UNDECIDED, f"a document ties the counterparty to {who} and no declaration stands in the register in "
                   f"time, but {who} appears on no document of the entry (not as requester, acceptor, preparer or approver): a tie "
                   "without an act. On the practice case that was not established", identity[:1] + late[:1] + nothing[:1])
        else:
            decide("interest", UNDECIDED, "no register of disclosed interests could be read")

    if rules & EARLY_PAYMENT_RULES:
        on_terms = with_code({"paid_on_contract_terms"})
        early = with_code({"paid_well_before_terms"})
        if on_terms:
            decide("early_payment", HOLDS, _get(on_terms[0], "statement"), on_terms, "the contract terms")
        else:
            decide("early_payment", UNDECIDED, (_get(early[0], "statement") + " That alone shows neither who caused it nor who benefits.")
                   if early else EXPLANATION_BY_KEY["early_payment"]["undecided"])

    # ---- goods ordered and accepted by the same person: did they pass the stores?
    bypass = with_code({"own_order_accepted_without_stores_log"}, my_breaches)
    own_order = with_code({"order_accepted_by_requester"}, mine)
    if bypass or own_order:
        pressed = [f for f in with_code({"payment_priority_requested"}, mine) if about_entry(f)]
        asked = [f for f in with_code({"stores_ask_where_delivery_is"}, mine) if about_entry(f)]
        took_on = with_code({"counterparty_onboarded_by"}, mine)
        admitted = with_code({"receipts_signed_by_sender"}, mine)       # the same act as the acceptance, in the person's own words
        declared = [f for f in with_code({DECLARED}, mine) if not with_code({DECLARED_LATE}, mine)]
        logged = with_code({"stores_log_entry_recorded", "no_stores_log_for_services"})
        on_terms = with_code({"paid_on_contract_terms"})
        points = []
        if admitted:
            points.append(f"{who} writes that they signed the receipts themselves")
        if pressed:
            points.append(f"{who} asked accounts payable {len(pressed)} time(s) to pay this supplier ahead of the others")
        if asked:
            points.append(f"the stores asked {who} where this supplier's deliveries are received, because none was booked through them")
        if took_on:
            points.append(f"{who} took the supplier on")
        around = admitted[:1] + pressed[:2] + asked[:1] + took_on[:1]
        told = (f"{who} requested the goods order and accepted its delivery themselves while the stores log holds no entry for it"
                + ("; " + "; ".join(points) if points else ""))
        if declared:
            decide("goods_past_stores", HOLDS, _get(declared[0], "statement"), declared, "the register")
        elif bypass and identity and with_code(NOT_DECLARED | {DECLARED_LATE}, mine):
            decide("goods_past_stores", REFUTED, told + f"; and a document ties {who} to the supplier, with no declaration on file "
                   "before the supplier was taken on", bypass + around + identity[:1] + with_code(NOT_DECLARED | {DECLARED_LATE}, mine)[:1],
                   sources={"the correspondence": pressed + asked, "the tie between counterparty and person": identity})
        elif bypass and identity:
            decide("goods_past_stores", UNDECIDED, told + f"; and a document ties {who} to the supplier, but no register of disclosed "
                   "interests could be read to see whether that was declared", bypass + around + identity[:1], blocks=True)
        elif bypass:
            on_file = with_code({"personnel_file_read"}, mine)
            decide("goods_past_stores", UNDECIDED, told + f". These are acts, not a benefit: no document ties {who} to the supplier"
                   + (f" (the personnel file of {who} is on file and was compared with the supplier's owner, address and account: no "
                      "match)" if on_file else f" (the personnel file of {who}, with home address, accounts and household, would show a tie)")
                   + ", and none shows that the goods did not arrive", bypass + around + on_file[:1], blocks=True,
                   follow_up="none" if on_file else "personnel_file")
        elif logged and on_terms:
            decide("goods_past_stores", HOLDS, said(logged, 1) + " " + said(on_terms, 1), logged[:1] + on_terms[:1], "the stores log")
        else:
            decide("goods_past_stores", UNDECIDED, f"{who} requested the order and accepted its delivery; "
                   + ("the stores booked it in, but the stated terms do not explain the payment date" if logged
                      else "what the stores saw of it is not on the documents"))

    # ---- a supplier's bank details were changed: whose account is the new one, and who filed the notice?
    notices = with_code({"bank_notice_filed_by", "bank_details_changed"})
    foreign, supplier_holds = with_code({"new_account_not_held_by_supplier"}), with_code({"new_account_held_by_supplier"})
    if notices or foreign or supplier_holds:
        my_notice = with_code({"bank_notice_to_account_of_another"}, my_breaches)
        shared = mine_or_nobody(with_code({"same_account_on_notices_of_two_suppliers"}))
        pointed = with_code({"bank_change_pointed_out"}, mine)
        pushed = with_code({"reissued_invoice_pushed"}, mine)
        corporate_only = bool(my_notice) and all(_is_corporate_holder((_get(f, "detail") or {}).get("holder")) for f in my_notice)
        if foreign and my_notice and (not corporate_only or identity or shared or pointed):
            decide("bank_details_changed", REFUTED, said(my_notice, 1)
                   + (" " + said(shared, 1) if shared else "")
                   + (f" {who} told accounts payable that the supplier had changed bank and to use the notice" if pointed else ""),
                   my_notice + foreign[:1] + shared[:1] + pointed[:1] + pushed[:1], "the bank notice and the holder of the new account",
                   sources={"the same account on another supplier's notice": shared, "the correspondence": pointed})
        elif foreign and my_notice:
            on_file = with_code({"personnel_file_read"}, mine)
            decide("bank_details_changed", UNDECIDED, said(my_notice, 1)
                   + f" The holder is another corporate entity (which may be a factor, parent treasury or trading name), "
                     f"and nothing ties it to {who} or links the account to a second supplier",
                   my_notice + foreign[:1], follow_up="none" if on_file else "personnel_file")
        elif supplier_holds and not foreign:
            decide("bank_details_changed", HOLDS, said(supplier_holds, 1), supplier_holds[:1], "the holder of the new account", scoped=True)
        elif foreign:
            filers = sorted({str(_opt(f, "person_name")) for f in with_code({"bank_notice_to_account_of_another"}) if _opt(f, "person_name")})
            decide("bank_details_changed", UNDECIDED, said(foreign, 1) + (f" The notice was filed by {', '.join(filers)}, not by {who}: "
                   f"whoever entered or paid the invoices followed it" if filers else " No document names who filed the notice"),
                   foreign[:1], follow_up="none")
        else:
            decide("bank_details_changed", UNDECIDED, "a bank notice changed the supplier's remittance account; the bank's record of "
                   "the new account's holder, or the supplier's name, is not among the documents", notices[:1])

    if rules & REPEAT_RULES:
        adjusted = with_code({"later_adjustment_recorded"})
        elsewhere = with_code({"payment_to_other_account"})
        overrides = with_code({"duplicate_check_overridden"}, my_breaches)
        own_account = with_code({"payment_to_suppliers_own_account"})
        records = sorted({str((_get(f, "detail") or {}).get("record") or _get(f, "document_id")) for f in overrides})
        # the money reached the supplier itself: its master-data account, or a new/paid account the supplier holds; and
        # the bank's record names nobody else as the holder of an account that was paid (the master data may carry such an account)
        held_by_other = with_code({"paid_account_not_held_by_supplier"})
        paid_by_supplier = with_code({"paid_account_held_by_supplier"})
        supplier_confirmed = supplier_holds + paid_by_supplier
        unconfirmed_elsewhere = [f for f in elsewhere if (_get(f, "detail") or {}).get("account") not in confirmed_supplier_accounts]
        unconfirmed_accounts = {(_get(f, "detail") or {}).get("account") for f in unconfirmed_elsewhere if (_get(f, "detail") or {}).get("account")}
        doc_accounts: dict[str, set[str]] = {}
        for f in facts:
            if _get(f, "type") == "account_ref" and (_get(f, "detail") or {}).get("account"):
                doc_accounts.setdefault(_get(f, "document_id"), set()).add(_get(f, "detail")["account"])

        def _ties_to_other_account(fact: Any) -> bool:
            c = code(fact)
            if c == "counterparty_account_is_employee_account":
                acct = (_get(fact, "detail") or {}).get("account") or (_get(fact, "detail") or {}).get("value")
                return not unconfirmed_accounts or not acct or acct in unconfirmed_accounts
            if c in ("account_holder_is_household_member", "person_named_as_owner",
                     "counterparty_address_is_employee_address", "counterparty_address_is_household_address"):
                if c == "person_named_as_owner":
                    label = str(_opt(fact, "label") or "").lower()
                    if "holder" not in label and "account" not in label:
                        return False
                elif c in ("counterparty_address_is_employee_address", "counterparty_address_is_household_address"):
                    where = f"{_opt(fact, 'document_title') or ''} {_opt(fact, 'label') or ''}".lower()
                    if "regist" in where:
                        return False
                accts = doc_accounts.get(_get(fact, "document_id"))
                return not (unconfirmed_accounts and accts and not (accts & unconfirmed_accounts))
            return False

        tied_to_other = [f for f in identity if _ties_to_other_account(f)]
        to_supplier = (own_account or supplier_confirmed) and not foreign and not held_by_other and not unconfirmed_elsewhere
        if adjusted or any(free.get(rule) == HOLDS for rule in REPEAT_RULES):
            decide("duplicate_payment", HOLDS, _get(adjusted[0], "statement") if adjusted else
                   "the ledger records a refund or correction for this invoice", adjusted, "the payment records")
        elif to_supplier:
            decide("duplicate_payment", HOLDS, said((own_account or supplier_confirmed), 1) + " The money reached the supplier itself: a "
                   "repeated billing or an error, from which nobody else gained"
                   + (f" ({who} overrode the duplicate check, which is an act in the role)" if overrides else ""),
                   (own_account or supplier_confirmed)[:1] + overrides[:1], "the payment records")
        elif unconfirmed_elsewhere and tied_to_other:
            asked = with_code(REDIRECT_REQUEST_CODES, mine)
            decide("duplicate_payment", REFUTED, "a document shows the payment went to an account that is not the supplier's own, "
                   f"and a document ties that account to {who}" + (f". {_get(asked[0], 'statement')}" if asked else ""),
                   unconfirmed_elsewhere + tied_to_other[:2] + asked[:1], "the payment records",
                   sources={"the written request to pay to another account": asked})
        elif unconfirmed_elsewhere and with_code(REDIRECT_REQUEST_CODES, mine):
            # Asked accounts payable in writing to pay to account details they forwarded: an act, and the account is not
            # the supplier's own. Whose account it is decides, and that is in this person's personnel file.
            asked = with_code(REDIRECT_REQUEST_CODES, mine)
            on_file = with_code({"personnel_file_read"}, mine)
            decide("duplicate_payment", UNDECIDED, f"{_get(asked[0], 'statement')} That is an act, not yet a benefit: no document "
                   f"ties the account to {who}; the personnel file of {who} "
                   + ("is on file and shows no such tie" if on_file else "(home address, household) would decide it"),
                   asked[:1] + unconfirmed_elsewhere[:1], blocks=True, follow_up="none" if on_file else "personnel_file")
        elif unconfirmed_elsewhere and any(f in my_breaches for f in unconfirmed_elsewhere):
            keyed = [f for f in mine if keyed_the_account(f)]
            # First seen on the final: the clerk keyed an account that a requester had forwarded in writing. Keying on such
            # a request is an act in the role; the request is the requester's act. Without any such request on file the
            # keying itself stays what the documents show.
            told = [f for f in with_code(REDIRECT_REQUEST_CODES) if _get(f, "person_id") != user_id]
            if told:
                decide("duplicate_payment", UNDECIDED, "a document shows the payment went to an account that is not the supplier's "
                       f"own, keyed by hand by {who} on a written request: {_get(told[0], 'statement')} Keying an account that a "
                       "requester forwards is an act in the role", unconfirmed_elsewhere[:1] + keyed[:1] + told[:1], blocks=True,
                       follow_up="none")
            else:
                decide("duplicate_payment", REFUTED, "a document shows the payment went to an account that is not the supplier's own"
                       + (f", keyed by hand by {who}" if keyed else ""), unconfirmed_elsewhere + keyed, "the payment records")
        elif unconfirmed_elsewhere:
            decide("duplicate_payment", UNDECIDED, said(unconfirmed_elsewhere, 1) + f" Nothing shows that {who} keyed that account or is tied to it",
                   unconfirmed_elsewhere[:1], follow_up="none")
        elif held_by_other:
            decide("duplicate_payment", UNDECIDED, said(held_by_other, 1) + " The account of the master data is not the supplier's own; "
                   f"nothing shows that {who} set it up or is tied to it", held_by_other[:1], follow_up="none")
        elif overrides:
            # the payment record is all a further entry could add; once it shows the supplier's own account, nothing is left to ask
            decide("duplicate_payment", UNDECIDED,
                   f"{who} overrode the duplicate check on {len(records)} invoice(s) ({', '.join(records)}) and no correction is "
                   "recorded. Overriding the check is an act in the role: "
                   + ("the money went to the supplier's own account" if own_account else "where the money went is not on file yet")
                   + f", and nothing shows that {who} benefits", overrides + own_account[:1], follow_up="none" if own_account else None)
        elif own_account:
            decide("duplicate_payment", UNDECIDED, "no refund is recorded and the money went to the supplier's own account; "
                   "nothing shows that this person overrode the duplicate check", own_account[:1], follow_up="none")
        else:
            decide("duplicate_payment", UNDECIDED, "no refund is recorded; neither where the money went nor who overrode the "
                   "duplicate check is on file yet")

    receipts = mine_or_nobody(with_code(RECEIPT_CODES))       # a fact that names the claimant counts for the claimant only
    if rules & EXPENSE_RULES or any(is_mine(f) for f in receipts):
        repaid = with_code({"later_adjustment_recorded", "repayment_recorded"})
        claimant = is_subject or any("claimant" in str(_get(f, "label")).lower() for f in mine) or any(is_mine(f) for f in receipts)
        if repaid or any(free.get(rule) == HOLDS for rule in EXPENSE_RULES):
            decide("expense_claims", HOLDS, _get(repaid[0], "statement") if repaid else "a repayment of the overclaim is recorded in the ledger",
                   repaid, "the receipts")
        elif receipts and claimant:
            # every claim with a mismatch is a document of its own; a query from accounts payable is another
            per_claim: dict[str, list[Any]] = {}
            for f in receipts:
                claim = (_get(f, "detail") or {}).get("claim") or _get(f, "document_id")
                per_claim.setdefault(f"the receipt of claim {claim}", []).append(f)
            queried = with_code({"receipt_total_differs_from_claim"}, mine)
            decide("expense_claims", REFUTED, said(receipts, 3), receipts + queried[:1],
                   sources={**per_claim, "the query of accounts payable": queried})
        else:
            equal = mine_or_nobody(with_code({"claim_line_matches_receipt"}))
            bare = mine_or_nobody(with_code({"claim_line_without_receipt"}))
            why = EXPLANATION_BY_KEY["expense_claims"]["undecided"].split(";")[0]
            if equal:
                why = (f"{len(equal)} claim line(s) equal their receipts, which speaks for those claims; "
                       + (f"{len(bare)} line(s) carry no receipt; " if bare else "") + why)
            decide("expense_claims", UNDECIDED, why, equal[:3] + bare[:3])

    if "payee_not_in_master" in rules:
        covered = with_code({"contract_on_file", "related_party_disclosed"})
        if covered or free.get("payee_not_in_master") == HOLDS:
            decide("payee_not_in_master", HOLDS, _get(covered[0], "statement") if covered else "the payee is named in one of the company's own records",
                   covered, "the register")
        elif identity and acts:
            decide("payee_not_in_master", REFUTED, f"the payee's account or address ties it to {who}, who is not the named payee "
                   f"and who acts on the documents of this entry", identity + acting[:2], "the tie between counterparty and person")
        elif identity:
            decide("payee_not_in_master", UNDECIDED, f"the payee's account or address ties it to {who}, who appears on no document "
                   "of the entry: a tie without an act", identity[:1])
        elif with_code({"payee_address_differs_from_registry"}, my_breaches):
            wrong = with_code({"payee_address_differs_from_registry"}, my_breaches)
            decide("payee_not_in_master", REFUTED, said(wrong, 1), wrong, "the payee record against the registry")
        elif (with_code({"bank_names_payee_as_holder"}) and with_code({"payee_address_matches_registry"})
              and with_code({"first_payment_is_no_employee_pay"}) and not my_breaches
              and not with_code({"payee_address_differs_from_registry"})):
            # The payee is what it claims to be, on three documents: the bank names it for the account, it sits at its
            # registered address, and the first payment to the account was an ordinary entry. That is the usual harmless
            # payee and says something about its siblings too. It holds for nobody who has a breach of their own here.
            three = (with_code({"bank_names_payee_as_holder"})[:1] + with_code({"payee_address_matches_registry"})[:1]
                     + with_code({"first_payment_is_no_employee_pay"})[:1])
            decide("payee_not_in_master", HOLDS, "the payee is what it claims to be: " + " ".join(_get(f, "statement") for f in three),
                   three, "the payee's own records", scope="family")
        elif with_code({"personnel_file_read"}, mine):
            # the document that could decide it is on file and was compared (address, accounts, household): no match
            on_file = with_code({"personnel_file_read"}, mine)
            decide("payee_not_in_master", UNDECIDED, f"no agreement is on file, and the personnel file of {who} is on file and was "
                   f"compared with the payee's address, account and owner: neither the home address, nor an account, nor a "
                   f"household member of {who} matches. Nothing ties the payee to {who}", on_file[:1], follow_up="none")
        elif with_code({"payee_without_address_or_registry"}, mine):
            bare = with_code({"payee_without_address_or_registry"}, mine)
            decide("payee_not_in_master", UNDECIDED, said(bare, 1) + f" That fits a payee that is no company, but by itself it shows "
                   f"no benefit for {who}: the account of the payee, or the personnel file of {who}, would have to show the tie", bare[:1])
        else:
            decide("payee_not_in_master", UNDECIDED, EXPLANATION_BY_KEY["payee_not_in_master"]["undecided"])

    # ---- an invoice without a shipment, or a sale that stands out at the period end
    released = with_code(RELEASE_CODES)
    shipped, not_shipped = with_code({"dispatch_recorded"}), with_code({"no_dispatch_recorded"})
    # Act and own benefit with the same person: this person lifted the billing hold on a goods invoice for which nothing
    # was dispatched and no contract provides for billing before delivery, AND their own incentive statement shows the
    # target met only through this invoice, or only with invoices credited after the period. An override alone is an
    # act in the role, a narrow margin alone is a motive: neither refutes. No answered case has shown the two together
    # yet (on the practice case whoever released had no incentive at stake, and whoever had one had not released).
    my_release = with_code(RELEASE_CODES, my_breaches)
    my_gain = with_code({"target_met_only_through_this_invoice", "target_met_only_with_credited_invoices"}, mine)
    bare_goods = [f for f in not_shipped if "good" in str((_get(f, "detail") or {}).get("order_type") or "")]
    billed_ahead = [f for f in with_code({"contract_on_file"}) if (_get(f, "detail") or {}).get("advance_billing")]
    returned_goods = with_code({"credit_note_is_return"})

    def _linked_own_scheme(gains: list[Any]) -> list[Any]:
        if not (my_release and gains and bare_goods) or billed_ahead or shipped or returned_goods:
            return []
        for r in my_release:
            r_tid = _opt(r, "transaction_id") or ""
            r_rec = str((_get(r, "detail") or {}).get("record") or "").strip().lower()
            for b in bare_goods:
                b_tid = _opt(b, "transaction_id") or ""
                b_ord = str((_get(b, "detail") or {}).get("order") or "").strip().lower()
                same_entry = bool(r_tid and b_tid and r_tid == b_tid)
                same_order = bool(r_rec and b_ord and r_rec == b_ord)
                if not (same_entry or same_order):
                    continue
                # If both name explicit order references that differ (and r_rec is not the entry number itself), do not join.
                if r_rec and b_ord and r_rec != b_ord and r_rec != b_tid.lower():
                    continue
                for g in gains:
                    g_tid = _opt(g, "transaction_id") or ""
                    if g_tid and b_tid and g_tid == b_tid:
                        return [r, b, g]
                    if code(g) == "target_met_only_with_credited_invoices":
                        g_period = str((_get(g, "detail") or {}).get("period") or "").strip()
                        r_when = str((_get(r, "detail") or {}).get("changed_at") or "").strip()[:10]
                        if g_period and r_when and re.fullmatch(r"\d{4}-\d{2}-\d{2}", r_when):
                            q_match = re.fullmatch(r"(\d{4})[- ]?Q([1-4])", g_period, re.I)
                            if q_match:
                                y, m = int(r_when[:4]), int(r_when[5:7])
                                if y == int(q_match.group(1)) and (m - 1) // 3 + 1 == int(q_match.group(2)):
                                    return [r, b, g]
                            elif r_when.startswith(g_period):
                                return [r, b, g]
        return []

    own_scheme = _linked_own_scheme(my_gain)
    own_credit_scheme = _linked_own_scheme(with_code({"target_met_only_with_credited_invoices"}, mine))
    own_scheme_why = (f"{who} lifted the billing hold on a goods invoice for which nothing was dispatched and no contract provides "
                      f"for billing before delivery, and the incentive statement of {who} shows what that was worth: "
                      f"{_get(own_scheme[2], 'statement')} Act and own benefit with the same person. No answered case has confirmed "
                      "this combination yet: on the practice case whoever released had no incentive at stake, and whoever had one "
                      "had not released") if own_scheme else ""
    if rules & SHIPMENT_RULES or released or shipped or not_shipped:
        goods_not_shipped = [f for f in not_shipped if "good" in str((_get(f, "detail") or {}).get("order_type") or "")]
        advance = [f for f in with_code({"contract_on_file"}) if (_get(f, "detail") or {}).get("advance_billing")]
        ended = with_code({"contract_term_does_not_cover_date"})
        lead = with_code({"target_met_only_through_this_invoice"}, mine)
        if own_scheme:
            # what this person wrote about it (first seen on the final: "nothing ships for now ... keep the invoices as
            # they are") is cited with the rest and counts as a source of its own
            said_so = with_code({"nothing_ships_invoices_stay"}, mine)
            decide("sale_without_shipment", REFUTED, own_scheme_why + (f". {_get(said_so[0], 'statement')}" if said_so else ""),
                   own_scheme + said_so[:1], "the incentive statement",
                   sources={"this person's own message to the warehouse": said_so})
        elif shipped and (lead or rules & PERIOD_END_RULES):
            decide("sale_without_shipment", UNDECIDED, said(shipped, 1) + (" " + said(lead, 1) if lead else "")
                   + " The customer's credit notes and returns of the following period would decide", shipped[:1] + lead[:1])
        elif shipped:
            decide("sale_without_shipment", HOLDS, said(shipped, 1), shipped[:1], "the dispatch log")
        elif advance:
            decide("sale_without_shipment", HOLDS, said(advance, 1) + " The contract provides for billing before delivery"
                   + (" (its stated term does not cover the invoice date; on the practice case such an invoice was not a false sale)"
                      if ended else ""), advance[:1] + ended[:1], "the contract file")
        elif goods_not_shipped and released:
            names = ", ".join(sorted({str(_opt(f, "person_name") or "somebody") for f in released}))
            decide("sale_without_shipment", UNDECIDED, "nothing was dispatched and no contract provides for billing before delivery; "
                   f"the billing release was overridden by {names}. Overriding a billing hold is an act in the role: it does not "
                   "show who benefits", goods_not_shipped[:1] + released[:2])
        elif goods_not_shipped:
            decide("sale_without_shipment", UNDECIDED, "nothing was dispatched for this goods order and no contract provides for "
                   "billing before delivery; no document names who released the invoice", goods_not_shipped[:1])
        else:
            decide("sale_without_shipment", UNDECIDED, "no dispatch log is among the documents, or the order type is not stated: "
                   "whether the goods left is not on file")

    # ---- a credit note: a return, or a credit that changes nobody's incentive
    credits = with_code({"credit_note_is_return", "credit_note_reason"})
    if rules & CREDIT_RULES or credits:
        returned = with_code({"credit_note_is_return"})
        harmless = with_code({"target_met_without_credited_invoices"})
        needed = with_code({"target_met_only_with_credited_invoices"})
        if returned:
            decide("credit_note", HOLDS, said(returned[:1]), returned[:1], "the credit note")
        elif own_credit_scheme:
            credit_why = (f"{who} lifted the billing hold on a goods invoice for which nothing was dispatched and no contract provides "
                          f"for billing before delivery, and the incentive statement of {who} shows what that was worth: "
                          f"{_get(own_credit_scheme[2], 'statement')} Act and own benefit with the same person. No answered case has confirmed "
                          "this combination yet: on the practice case whoever released had no incentive at stake, and whoever had one "
                          "had not released")
            decide("credit_note", REFUTED, credit_why, own_credit_scheme, "the incentive statement")
        elif needed:
            decide("credit_note", UNDECIDED, said(needed, 1), needed[:1])
        elif harmless:
            decide("credit_note", HOLDS, said(harmless[:1]), harmless[:1], "the credit note")
        else:
            decide("credit_note", UNDECIDED, (said(credits, 1) + " " if credits else "") + "Neither a return into stock nor an "
                   "incentive statement settles it")

    # ---- a stock count: which item carries the variance, who counted; never decided from the sheet
    variance = with_code({"stock_count_variance"})
    # Act and own benefit with the same person (first seen on the final): the counted quantities were raised at this
    # person's written request, and their own stock plan pays only because of what the raise adds. Whoever keyed the
    # higher totals on that request, and whoever approved the adjustment journal, did their job.
    my_count_request = with_code({"count_raised_on_written_request"}, my_breaches)
    my_count_gain = with_code({"target_met_only_through_raised_count"}, mine)
    if my_count_request and my_count_gain:
        no_sheet = with_code({"count_sheet_missing"})
        decide("stock_count", REFUTED, f"{_get(my_count_request[0], 'statement')} {_get(my_count_gain[0], 'statement')} Act and own "
               "benefit with the same person" + (f". {_get(no_sheet[0], 'statement')}" if no_sheet else ""),
               my_count_request[:1] + my_count_gain[:1] + no_sheet[:1], "the stock plan statement",
               sources={"the counter's reminder about the missing count sheet": no_sheet})
    elif rules & STOCK_RULES or variance:
        if all(free.get(rule) == HOLDS for rule in rules & STOCK_RULES) and rules & STOCK_RULES:
            decide("stock_count", HOLDS, "the free data documents the difference (the rule's own test)")
        elif variance:
            decide("stock_count", UNDECIDED, said(variance, 1) + " The movements of that item between the two counts (who booked "
                   "receipts, issues and transfers) would decide", variance[:1])
        else:
            decide("stock_count", UNDECIDED, EXPLANATION_BY_KEY["stock_count"]["undecided"])

    # ---- expenses moved into fixed assets by journal
    # Every transfer is judged with the documents of its own entry: the capital request of one journal says nothing
    # about another journal of the same case.
    moved_to_assets = with_code({"expense_moved_to_fixed_assets"})
    if "expense_moved_to_fixed_assets" in rules or moved_to_assets:
        of_entry = lambda fs, move: [f for f in fs if _opt(f, "transaction_id") == _opt(move, "transaction_id")]
        requested, recorded_assets = with_code({"capital_request_named"}), with_code({"asset_record_on_file"})
        covered = lambda move: bool(of_entry(requested, move) and of_entry(recorded_assets, move))
        bare = [m for m in moved_to_assets if not covered(m)]
        my_move = with_code({"expense_moved_to_fixed_assets"}, mine)
        my_bare = [m for m in my_move if not covered(m)]
        not_found = with_code({"capital_request_not_found"})
        # Act and own benefit with the same person, on one entry: prepared, approved by themselves outside the workflow,
        # nothing that makes it an investment, and their own plan pays only because of this journal.
        own_scheme_assets: list[Any] = []
        for move in my_bare:
            outside = of_entry(with_code({"approval_route_override"}, my_breaches), move)
            own_approval = of_entry(with_code(SELF_APPROVAL_CODES, my_breaches), move)
            gain = of_entry(with_code({"target_met_only_through_this_journal"}, mine), move)
            if outside and own_approval and gain:
                own_scheme_assets = [move, own_approval[0], outside[0], gain[0]]
                break
        if own_scheme_assets:
            move, _, _, gain = own_scheme_assets
            asked = of_entry(not_found, move)
            decide("costs_to_fixed_assets", REFUTED,
                   f"{_get(move, 'statement')} {who} approved the transfer themselves, outside the workflow, and no asset is "
                   f"recorded for it. {_get(gain, 'statement')} Act and own benefit with the same person"
                   + (f". {_get(asked[0], 'statement')}" if asked else ""),
                   own_scheme_assets + asked[:1], "the profit plan statement",
                   sources={"the query about the missing capital request": asked})
        elif moved_to_assets and not bare:
            first = moved_to_assets[0]
            decide("costs_to_fixed_assets", HOLDS, f"{_get(of_entry(requested, first)[0], 'statement')} "
                   f"{_get(of_entry(recorded_assets, first)[0], 'statement')}",
                   of_entry(requested, first)[:1] + of_entry(recorded_assets, first)[:1], "the asset register")
        elif my_move and not my_bare:
            first = my_move[0]
            decide("costs_to_fixed_assets", HOLDS, f"the transfer {who} prepared is covered: {_get(of_entry(requested, first)[0], 'statement')} "
                   f"{_get(of_entry(recorded_assets, first)[0], 'statement')}",
                   of_entry(requested, first)[:1] + of_entry(recorded_assets, first)[:1], "the asset register", scoped=True)
        elif bare:
            own = [m for m in my_bare if of_entry(with_code({"approval_route_override"}, my_breaches), m)
                   and of_entry(with_code(SELF_APPROVAL_CODES, my_breaches), m)]
            shown = (own or my_bare or bare)[0]
            decide("costs_to_fixed_assets", UNDECIDED, f"{_get(shown, 'statement')} No asset is recorded for it"
                   + (f", and {who} approved it themselves outside the workflow; but no document shows a gain for {who}"
                      if own else "; no document shows whose gain it is"), [shown], blocks=bool(own))
        else:
            decide("costs_to_fixed_assets", UNDECIDED, EXPLANATION_BY_KEY["costs_to_fixed_assets"]["undecided"])

    for rule, key in NO_ROW_YET.items():
        if rule in rules:
            decide(key, UNDECIDED, "this kind of case has no row in the table yet (" + EXPLANATION_BY_KEY[key]["situation"]
                   + "): no answered case shows what its documents look like, so nothing is decided from them")

    if rules & PAYROLL_RULES:
        back = with_code(RETURN_CODES)
        phantom = with_code(PHANTOM_CODES)
        after = with_code({"paid_after_leave_date"})
        # The pay goes to an account that is not the employee's: the bank's record names another holder, or the account
        # is this (other) person's own according to their personnel file.
        foreign = with_code({"pay_account_held_by_other"})
        elsewhere = foreign or with_code({"counterparty_account_is_employee_account"}, identity) or named_holder
        on_record = with_code(RECORD_ACT_CODES, mine)        # this person created or changed the employee's record
        # of these acts only creating the record or setting its bank details decides where the money goes
        redirecting = with_code({"acted_on_record_paid_to_another"}, mine)
        acted = said(redirecting or on_record, 1) if on_record else f"{who} acts on the documents of this entry"
        file_read = with_code({"personnel_file_read"}, mine)
        # A payment after the final pay that an HR action agrees, to the employee's own account, not above the amount
        agreed = sorted(with_code({"leaver_payment_agreed"}),     # the row that names the approver tells more: it comes first
                        key=lambda f: not (_get(f, "detail") or {}).get("approved_by"))
        within = with_code({"net_pay_within_agreed_payment"})
        too_much = with_code({"net_pay_exceeds_agreed_payment"})
        own_account = [f for f in with_code(OWN_ACCOUNT_CODES) if subject_user is None or _get(f, "person_id") == subject_user]
        household = payroll_household
        aside = ((" " + _get(household[0], "statement")) if household else "") + (
            (" The payment itself is agreed: " + _get((within or agreed)[0], "statement")) if agreed and not too_much else "") + (
            (" " + _get(too_much[0], "statement")) if too_much else "")
        # "No time records" by itself does not keep such a payment open (salaried staff have none); it does together
        # with a second mark of a phantom or with a pay account held by somebody else.
        time_only = bool(phantom) and all(code(f) == "no_time_records" for f in phantom)
        if agreed and within and own_account and not too_much and (not phantom or time_only):
            decide("payroll_gap", HOLDS, f"{_get(agreed[0], 'statement')} {_get(within[0], 'statement')} The pay account is the "
                   f"employee's own: {_get(own_account[0], 'statement')}"
                   + (" No time records are on file for this employee; with the pay account their own and no other mark of a "
                      "phantom, that alone leaves nothing open." if time_only else ""),
                   agreed[:1] + within[:1] + own_account[:1] + after[:1] + (phantom[:1] if time_only else []), "the personnel file")
        elif phantom:
            marks = "; ".join(dict.fromkeys(_get(f, "statement") for f in (foreign[:1] + [f for f in phantom if f not in foreign])[:3]))
            marks += aside
            if elsewhere and identity and (acts or on_record) and not household:
                # the conjunction: the money goes to this person's side, and this person made or changed the record
                matching_file_read = [
                    f for f in file_read
                    if any(s.get("id") == _get(f, "document_id") for t in identity for s in (_opt(t, "support") or []))
                ]
                decide("payroll_gap", REFUTED, f"{marks} {said(identity, 1)} And {acted}".rstrip("."),
                       elsewhere[:1] + identity[:2] + on_record[:1] + [f for f in phantom if f not in elsewhere][:2],
                       "the record of the pay account", sources={f"the personnel file of {who}": matching_file_read})
            elif elsewhere and identity and (acts or on_record) and household:
                decide("payroll_gap", UNDECIDED, f"{marks} The holder lives at the employee's own address (one household); "
                       f"that {who} acted on the record does not by itself refute an innocent household arrangement.",
                       elsewhere[:1] + identity[:1] + on_record[:1] + household[:1], follow_up="none")
            elif identity:
                decide("payroll_gap", UNDECIDED, marks + (
                    f" A document ties the pay account to {who}, but {who} appears on no document of the entry and on no change "
                    "to the record: a tie without an act." if elsewhere else
                    f" A document ties the employee's payee record to {who}, but the pay account is the employee's own as far as "
                    "the documents say: sharing an address is not receiving the pay."), identity[:1] + phantom[:2])
            elif foreign and redirecting:
                decide("payroll_gap", UNDECIDED, f"{marks} {acted} That is an act, not a benefit: no document ties the holder of "
                       f"the account to {who}" + ("; the personnel file of " + who + " is on file and shows no such tie."
                                                 if file_read else "; the personnel file of " + who + " (home address, household) "
                                                 "would decide it."), foreign[:1] + redirecting[:1] + household[:1], blocks=True,
                       follow_up="none" if file_read else "personnel_file")
            elif foreign and on_record:
                # a leave date or a payroll status set by this person: an act in the role that sends no money anywhere
                decide("payroll_gap", UNDECIDED, f"{marks} {acted} That decides nothing about where the pay goes (neither the "
                       f"record itself nor its bank details), and no document ties the holder of the account to {who}.",
                       foreign[:1] + on_record[:1] + household[:1])
            elif foreign:
                decide("payroll_gap", UNDECIDED, marks + " The holder of the account is tied to nobody who acted on the employee's "
                       "record, and nothing shows that the pay was meant for anybody but the employee.", foreign[:1] + household[:1])
            else:
                decide("payroll_gap", UNDECIDED, marks + " No document shows who receives the pay"
                       + (f"; that {who} changed the payroll record is an act, not a benefit." if my_breaches else "."))
        elif back:
            present = with_code(PRESENT_CODES)
            seen = sorted({{"manager_recorded": "a manager is named", "time_record_for_pay_period": "hours are recorded for the pay period",
                            "payment_to_employees_own_account": "the pay goes to the employee's own account"}[code(f)] for f in present})
            decide("payroll_gap", HOLDS, _get(back[0], "statement") + (f" None of the marks of a phantom is documented: {', '.join(seen)}."
                                                                      if seen else ""), back + present[:4], "the personnel file")
        elif after and elsewhere and identity and (acts or on_record) and not household:
            decide("payroll_gap", REFUTED, "a leave date precedes the pay and no rehire is recorded; a document ties the paid "
                   f"account to {who}, and {acted}", after + elsewhere[:1] + identity[:1] + on_record[:1], "the personnel file")
        elif after and elsewhere and identity:
            decide("payroll_gap", UNDECIDED, "a leave date precedes the pay and no rehire is recorded, and a document ties the paid "
                   f"account to {who}, but {who} appears on no document of the entry and on no change to the record: a tie "
                   "without an act", after + elsewhere[:1] + identity[:1])
        elif too_much:
            decide("payroll_gap", UNDECIDED, f"{_get(too_much[0], 'statement')} That contradicts the HR action that should cover "
                   "the payment, but no document shows who caused it or who benefits", too_much[:1] + agreed[:1] + after[:1])
        elif agreed and after:
            missing = ("the payslip shows no net pay to set against the agreed amount" if not within else
                       "no document shows the pay account to be the employee's own")
            decide("payroll_gap", UNDECIDED, f"{_get(agreed[0], 'statement')} It would cover the payment after the leave date, but "
                   f"{missing}", agreed[:1] + within[:1] + after[:1])
        else:
            decide("payroll_gap", UNDECIDED, "a leave date precedes the pay and no rehire is recorded, but no document shows who "
                   "caused it" if after else EXPLANATION_BY_KEY["payroll_gap"]["undecided"])

    refuted = [d for d in decided if d["outcome"] == REFUTED]
    still_open = [d for d in decided if d["outcome"] == UNDECIDED]
    holding = [d for d in decided if d["outcome"] == HOLDS and not (d["scoped"] and still_open)]
    # an undecided row that rests on this person's own documented breach is not cleared away by another row
    blocked = any(d["outcome"] == UNDECIDED and d["blocks"] for d in decided)
    if blocked:
        holding = []
    outcome = REFUTED if refuted else HOLDS if holding else UNDECIDED if decided else None

    # ---- the steps ------------------------------------------------------------------------------------------------
    steps: list[dict] = []

    def step(level: int, statement: str, used: list[Any]) -> None:
        steps.append({"level": level, "statement": statement, "fact_indexes": list(dict.fromkeys(index[id(f)] for f in used))})

    level = 0
    if breaches:
        level = 1
        step(1, "A control breach is documented: " + "; ".join(sorted({code(f).replace("_", " ") for f in breaches})) + ".", breaches)
    # A message this person sent, by their ID, that asks for the very thing the documents then show (a count raised, a
    # payment redirected) points at them as a role on a form does.
    written = [f for f in my_breaches if code(f) in WRITTEN_REQUEST_CODES]
    if acting or identity or named_subject or name_only or written:
        level = 2
        roles = sorted({_get(f, "label") for f in acting})
        parts = []
        if written:
            parts.append(f"a message sent by {who} asks for it in writing")
        if roles:
            parts.append(f"the documents name {who} under " + ", ".join(f"'{r}'" for r in roles))
        if identity:
            parts.append(f"a document ties the counterparty to {who}")
        if named_subject and not roles:
            labels = sorted({_get(f, "label") for f in named_subject})
            parts.append(f"the documents name {who}, the subject of this case, under " + ", ".join(f"'{r}'" for r in labels[:4]))
        if name_only:
            parts.append(f"an owner entry carries the name of {who}, who appears on no other document of the entry")
        step(2, "A document points at the person: " + " and ".join(parts) + ".",
             acting + identity + named_subject[:6] + name_only[:1] + written[:1])

    claimed_too_much = any(d["key"] == "expense_claims" for d in refuted)   # only ever refuted for the claimant
    pointed_at = bool(my_breaches or identity or (refuted and (is_subject or claimed_too_much)))
    capped = bool(acting) and not (my_breaches or identity) and not is_subject
    if level == 2 and pointed_at and refuted:
        level = 3
        step(3, "The innocent explanation is refuted: " + "; ".join(d["why"].rstrip(".") for d in refuted) + ".",
             [f for d in refuted for f in d["used"]] + my_breaches)

    # Two sources are independent only if they rest on different documents: one fact read twice is one source.
    resting_on = lambda used: {(_get(f, "document_id"), _get(f, "code")) for f in used}
    sources: dict[str, set] = {}
    if my_breaches:
        approval = with_code(SELF_APPROVAL_CODES | {"approval_route_override", "approval_recorded_in_anothers_name"}, my_breaches)
        if approval:
            sources["approval records"] = resting_on(approval)
        for f in my_breaches:
            if f in approval:
                continue
            name = BREACH_SOURCE.get(code(f), "the change records")
            if code(f) == "duplicate_check_overridden":      # two overridden invoices are two documents that agree
                name = f"the override on {(_get(f, 'detail') or {}).get('record') or _get(f, 'document_id')}"
            sources.setdefault(name, set()).update(resting_on([f]))
    if identity:
        sources["the tie between counterparty and person"] = resting_on(identity)
    for d in refuted:
        if d["source"]:
            sources.setdefault(d["source"], set()).update(resting_on(d["used"]))
        for name, rests in d["sources"].items():
            sources.setdefault(name, set()).update(resting_on(rests))
    distinct = {frozenset(doc for doc, _ in rests) for rests in sources.values() if rests}
    if level == 3 and len(sources) >= 2 and len(distinct) >= 2:
        level = 4
        step(4, "Two independent sources agree: " + " and ".join(list(sources)[:3]) + ".",
             identity + my_breaches[:2] + [f for d in refuted for f in d["used"]])

    # ---- what the documents say about the suspicion -------------------------------------------------------------------
    ratios = []
    if my_breaches:
        ratios.append((RATIO_BREACH, my_breaches[0]))
    if identity:
        ratios.append((RATIO_IDENTITY, identity[0]))
    if level >= 3 and refuted:
        ratios.append((RATIO_REFUTED, refuted[0]["used"][0] if refuted[0]["used"] else None))
    if outcome == HOLDS:
        ratios.append((RATIO_INNOCENT, holding[0]["used"][0] if holding[0]["used"] else None))
    if capped and outcome != HOLDS:
        ratios.append((RATIO_ROUTINE, acting[0]))
    if not (acting or identity or my_breaches or named_subject or name_only or outcome == HOLDS):
        ratios.append((RATIO_NOT_NAMED, None))

    note = None
    if outcome == HOLDS:
        note = f"The innocent explanation holds for {who}: {holding[0]['why']}"
    elif capped:
        where = "; ".join(dict.fromkeys(f"'{_get(f, 'label')}' in {_opt(f, 'document_title') or 'a document'}" for f in acting[:3]))
        note = (f"{who} is named only in a routine role: on the lines, and may only be doing their job. Level 2 means no more "
                f"than that a document names them ({where}). Capped at level 2.")
        if in_my_name:
            note += (f" The approval that carries their name was recorded by {_opt(in_my_name[0], 'person_name') or 'somebody else'}: "
                     f"{who} may never have seen the entry.")
        open_rows = list(dict.fromkeys(d["why"].rstrip(".") for d in decided if d["outcome"] == UNDECIDED))
        if open_rows:
            note += " The case itself is undecided: " + "; ".join(open_rows) + "."
    elif level == 2 and outcome == UNDECIDED:
        note = "Undecided, so no higher than level 2: " + "; ".join(dict.fromkeys(d["why"].rstrip(".") for d in decided)) + "."
    hints = [d["follow_up"] for d in decided if d["outcome"] == UNDECIDED]
    follow_up = next((kind for kind in ("paired_entry", "personnel_file", "any") if kind in hints), "none")
    return {"level": level, "steps": steps, "note": note,
            "ratios": [{"name": name, "fact_index": index[id(f)] if f is not None else None} for name, f in ratios],
            "explanation": {"outcome": outcome, "follow_up": follow_up,
                            "free_rules": sorted({d["free_rule"] for d in refuted if d["free_rule"]}),
                            "rows": [{"key": d["key"], "outcome": d["outcome"], "why": d["why"], "scope": d["scope"],
                                      "fact_indexes": [index[id(f)] for f in d["used"]]} for d in decided]}}
