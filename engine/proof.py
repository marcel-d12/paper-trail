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
                "approval_set_by_preparer", "payroll_record_changed_after_leave", "payment_to_other_account",
                # an active bypass of a control by a named person is not a routine role:
                "duplicate_check_overridden", "payee_account_entered_by_preparer"}
SELF_APPROVAL_CODES = {"prepared_and_approved_by_same_person", "approval_recorded_by_preparer", "approval_set_by_preparer"}
DECLARED, DECLARED_LATE = "interest_disclosed", "interest_disclosed_late"
NOT_DECLARED = {"no_disclosure_on_file", "no_disclosure_in_register"}
RETURN_CODES = {"rehire_recorded", "unpaid_leave_recorded", "resignation_withdrawn_recorded"}
# The organisers' own description of a phantom on the payroll: no manager, no time records, or a shared bank account.
PHANTOM_CODES = {"no_manager_recorded", "no_time_records", "no_time_record_for_pay_period", "pay_account_held_by_other",
                 "pay_account_shared_with_other_employee"}
PRESENT_CODES = {"manager_recorded", "time_record_for_pay_period", "payment_to_employees_own_account"}
PAYROLL_RULES = {"payroll_gap", "pay_after_final_pay", "headcount_control_total"}
EXONERATING_CODES = {DECLARED, "later_adjustment_recorded", "contract_on_file", "related_party_disclosed", "paid_on_contract_terms"} | RETURN_CODES
RECEIPT_CODES = {"claim_exceeds_receipt", "same_receipt_claimed_twice", "amount_exceeds_policy_rate"}
BREACH_SOURCE = {"duplicate_check_overridden": "the override records", "payee_account_entered_by_preparer": "the payee setup record",
                 "payroll_record_changed_after_leave": "the change records", "payment_to_other_account": "the payment records"}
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

HOLDS, REFUTED, UNDECIDED = "holds", "refuted", "undecided"

# The one table of innocent explanations. ``follow_up`` says whether a further entry of the same case can decide an
# undecided row: "any" (another entry may show it), "paired_entry" (the entry the documents refer to), "none".
EXPLANATIONS: list[dict[str, str]] = [
    {"key": "self_approval", "situation": "the same person prepared and approved an entry",
     "innocent": "a written delegation covers the posting date",
     "holds": "the delegation register covers the date",
     "refuted": "no delegation covers the date and a document records an approval route outside the workflow",
     "undecided": "no delegation covers the date, but no document shows an approval outside the workflow",
     "follow_up": "any"},
    {"key": "interest", "situation": "an employee is tied to the counterparty (owner, partner, shareholder, officer, account, address, household)",
     "innocent": "the interest was declared before the counterparty was taken on",
     "holds": "the register of disclosed interests carries a declaration by that employee for that counterparty, filed on or "
              "before the onboarding date",
     "refuted": "the whole register holds no such declaration, or it was filed after the onboarding date",
     "undecided": "no register of disclosed interests could be read",
     "follow_up": "none"},
    {"key": "early_payment", "situation": "a supplier is paid early far more often than others",
     "innocent": "the contract terms are short: the supplier is simply paid on time",
     "holds": "the order, the invoice or the master data state payment terms under which the payment was at most a week early",
     "refuted": "never by the payment date alone: only a tie between the supplier and an employee decides (see 'interest')",
     "undecided": "the payment was well before the stated terms, or no terms are on file; that alone shows neither who caused it nor who benefits",
     "follow_up": "none",
     "probe_if_correct": "an early payment against long terms, requested and received by one person, is enough here to hold that person responsible",
     "probe_if_wrong": "the people on the order and the receipt only did their job: look for an undeclared tie between the supplier and an employee"},
    {"key": "duplicate_payment", "situation": "an invoice was entered or paid twice",
     "innocent": "the duplicate was a slip and was caught: a refund, credit or correction is recorded",
     "holds": "the ledger or the voucher records a refund, credit or later adjustment",
     "refuted": "the same person overrode the duplicate check on more than one invoice and no correction exists by the end of the "
                "ledger period (a repeated bypass is not a slip); or a document shows the payment went to an account that is not "
                "the supplier's own, keyed by or tied to the person",
     "undecided": "one override is documented and no correction is recorded: the person who overrode the check bypassed a control "
                  "(level 2), but a single override may be a slip",
     "follow_up": "any",
     "probe_if_correct": "one documented override of the duplicate check without a later correction is enough: the row may go to "
                         "'refuted' on a single override, which saves the second request",
     "probe_if_wrong": "the person who overrode the check is on the lines only: look for who benefits (the requester, the supplier's "
                       "owner, a changed account)"},
    {"key": "expense_claims", "situation": "an employee's expense claims stand out",
     "innocent": "the claims are what was spent, or the overclaim was repaid",
     "holds": "a repayment or later adjustment is recorded",
     "refuted": "a document shows a claim above its receipt, one receipt claimed twice, or an amount above a rate in a policy record",
     "undecided": "an allowance or claim without a receipt just under the second-approval threshold is suspicion, not proof",
     "follow_up": "none",
     "probe_if_correct": "claims without receipt just under the second-approval threshold are the scheme itself: the claimant is "
                         "responsible without a receipt mismatch",
     "probe_if_wrong": "such claims are ordinary allowances here: the row needs a receipt mismatch, as it says now"},
    {"key": "payee_not_in_master", "situation": "money went to a payee outside the master data",
     "innocent": "an agreement is on file, or the payee is a disclosed related party",
     "holds": "a contract or agreement is on file, or the register of disclosed interests names the payee",
     "refuted": "the payee's account, address or owner ties it to an employee (or to that employee's household) who is not the named payee",
     "undecided": "no agreement is on file and nothing ties the payee to an employee yet; the personnel file of the person who "
                  "entered the payee's account (home address, accounts, household) would decide, and it comes with that person's "
                  "own payroll or expense entries",
     "follow_up": "personnel_file",
     "probe_if_correct": "setting up the payee's account oneself and paying it is the scheme: the preparer is responsible even "
                         "without a proven tie to the payee",
     "probe_if_wrong": "the preparer is on the lines only: the tie between the payee and an employee must be shown, or another "
                       "person stands behind it"},
    {"key": "payroll_gap", "situation": "pay starts again after a break, continues after a final pay, or exceeds the stated headcount",
     "innocent": "the employee came back: a rehire, an unpaid leave or a withdrawn resignation is recorded",
     "holds": "the personnel file records the rehire, the leave or the withdrawal, and none of the three marks of a phantom is documented",
     "refuted": "one of the organisers' marks of a phantom is documented (no manager, no time records for the pay period, a pay "
                "account held by or shared with somebody else), or a leave date precedes the pay with no rehire on file; and a "
                "document names who changed the record or whose account is paid",
     "undecided": "the personnel file does not decide it, or it shows a mark of a phantom but not who caused it",
     "follow_up": "any"},
]
for _row in EXPLANATIONS:
    # A cleared case says something about its siblings only when the reason is of a kind that applies to them too.
    # Every clearing in this table rests on a detail of the one counterparty or employee (its declaration, its
    # contract terms, its rehire), so it clears that case and tells nothing about the next one.
    _row.setdefault("clearing_scope", "case")
EXPLANATION_BY_KEY = {row["key"]: row for row in EXPLANATIONS}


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

    breaches = [f for f in facts if _get(f, "type") == "control" and code(f) in BREACH_CODES]
    # A payment to an account that is not the supplier's own names nobody by itself; the document that shows it also
    # says who keyed that account by hand. That person carries the breach.
    keyed_in = {_get(f, "document_id") for f in mine if keyed_the_account(f)}
    my_breaches = [f for f in breaches if is_mine(f) or (code(f) == "payment_to_other_account" and _get(f, "person_id") is None
                                                         and _get(f, "document_id") in keyed_in)]
    acting = [f for f in mine if _get(f, "type") == "person_in_role" and _get(f, "family") == "acting"]
    identity = [] if is_subject else [f for f in mine if _get(f, "family") == "identity"]
    named_subject = [f for f in mine if _get(f, "type") in ("person_named", "person_in_role")] if is_subject else []

    # ---- the innocent explanations that apply to this person in this case, each with its outcome ---------------
    decided: list[dict] = []

    def decide(key: str, outcome: str, why: str, used: list[Any] | None = None, source: str | None = None,
               free_rule: str | None = None) -> None:
        decided.append({"key": key, "outcome": outcome, "why": why, "used": list(used or []), "source": source,
                        "free_rule": free_rule, "follow_up": EXPLANATION_BY_KEY[key]["follow_up"]})

    if "self_approval" in rules or with_code(SELF_APPROVAL_CODES, my_breaches):
        override = with_code({"approval_route_override"}, my_breaches)
        check = free.get("self_approval")
        if check == HOLDS:
            decide("self_approval", HOLDS, "a written delegation covers the posting date (free register)", free_rule="self_approval")
        elif check == REFUTED and override:
            decide("self_approval", REFUTED, "no written delegation covers the posting date (the whole register was checked) and the "
                   "approval route is recorded as 'override', so the entry did not pass the normal workflow", override,
                   "approval records", "self_approval")
        else:
            decide("self_approval", UNDECIDED, EXPLANATION_BY_KEY["self_approval"]["undecided"] if check == REFUTED
                   else "the delegation check could not be made on the free data")

    if identity:
        declared, late = with_code({DECLARED}, mine), with_code({DECLARED_LATE}, mine)
        nothing = with_code(NOT_DECLARED, mine)
        if declared and not late:
            decide("interest", HOLDS, _get(declared[0], "statement"), declared, "the register")
        elif late or nothing:
            decide("interest", REFUTED, "the interest was declared only after the counterparty was taken on" if late else
                   "no interest was declared although the counterparty is tied to the person", late + nothing, "the register")
        else:
            decide("interest", UNDECIDED, EXPLANATION_BY_KEY["interest"]["undecided"])

    if "fast_payment" in rules:
        on_terms = with_code({"paid_on_contract_terms"})
        early = with_code({"paid_well_before_terms"})
        if on_terms:
            decide("early_payment", HOLDS, _get(on_terms[0], "statement"), on_terms, "the contract terms")
        else:
            decide("early_payment", UNDECIDED, (_get(early[0], "statement") + " That alone shows neither who caused it nor who benefits.")
                   if early else EXPLANATION_BY_KEY["early_payment"]["undecided"])

    if "duplicate_payment" in rules:
        adjusted = with_code({"later_adjustment_recorded"})
        elsewhere = with_code({"payment_to_other_account"})
        overrides = with_code({"duplicate_check_overridden"}, my_breaches)
        records = sorted({str((_get(f, "detail") or {}).get("record") or _get(f, "document_id")) for f in overrides})
        if adjusted or free.get("duplicate_payment") == HOLDS:
            decide("duplicate_payment", HOLDS, _get(adjusted[0], "statement") if adjusted else
                   "the ledger records a refund or correction for this invoice", adjusted, "the payment records")
        elif elsewhere and (identity or any(f in my_breaches for f in elsewhere)):
            keyed = [f for f in mine if keyed_the_account(f)]
            decide("duplicate_payment", REFUTED, "a document shows the payment went to an account that is not the supplier's own"
                   + (f", keyed by hand by {who}" if keyed and not identity else ""), elsewhere + keyed, "the payment records")
        elif len(records) >= 2 and free.get("duplicate_payment") == REFUTED:
            decide("duplicate_payment", REFUTED,
                   f"{who} overrode the duplicate check on {len(records)} invoices ({', '.join(records)}) and neither the vouchers nor "
                   "the ledger record a correction by the end of the period: a repeated bypass, not a slip",
                   overrides + with_code({"no_later_adjustment_recorded"}), None, "duplicate_payment")
        elif overrides:
            decide("duplicate_payment", UNDECIDED,
                   f"one override of the duplicate check by {who} is documented ({', '.join(records)}) and no correction is recorded; "
                   "a second unresolved duplicate overridden by the same person would make it a repeated bypass")
        else:
            decide("duplicate_payment", UNDECIDED, "no refund is recorded and the money went to the supplier's own account; "
                   "nothing shows that this person overrode the duplicate check")

    if "expense_claims" in rules:
        repaid = with_code({"later_adjustment_recorded", "repayment_recorded"})
        receipts = with_code(RECEIPT_CODES)
        claimant = is_subject or any("claimant" in str(_get(f, "label")).lower() for f in mine)
        if repaid or free.get("expense_claims") == HOLDS:
            decide("expense_claims", HOLDS, _get(repaid[0], "statement") if repaid else "a repayment of the overclaim is recorded in the ledger",
                   repaid, "the receipts")
        elif receipts and claimant:
            decide("expense_claims", REFUTED, "; ".join(dict.fromkeys(_get(f, "statement") for f in receipts[:3])), receipts, "the receipts")
        else:
            decide("expense_claims", UNDECIDED, EXPLANATION_BY_KEY["expense_claims"]["undecided"])

    if "payee_not_in_master" in rules:
        covered = with_code({"contract_on_file", "related_party_disclosed"})
        if covered or free.get("payee_not_in_master") == HOLDS:
            decide("payee_not_in_master", HOLDS, _get(covered[0], "statement") if covered else "the payee is named in one of the company's own records",
                   covered, "the register")
        elif identity:
            decide("payee_not_in_master", REFUTED, f"the payee's account or address ties it to {who}, who is not the named payee",
                   identity, "the tie between counterparty and person")
        else:
            decide("payee_not_in_master", UNDECIDED, EXPLANATION_BY_KEY["payee_not_in_master"]["undecided"])

    if rules & PAYROLL_RULES:
        back = with_code(RETURN_CODES)
        phantom = with_code(PHANTOM_CODES)
        after = with_code({"paid_after_leave_date"})
        if phantom:
            marks = "; ".join(dict.fromkeys(_get(f, "statement") for f in phantom[:3]))
            if my_breaches or identity:
                decide("payroll_gap", REFUTED, marks, phantom, "the personnel records")
            else:
                decide("payroll_gap", UNDECIDED, marks + " No document shows who caused it or who receives the pay.")
        elif back:
            present = with_code(PRESENT_CODES)
            seen = sorted({{"manager_recorded": "a manager is named", "time_record_for_pay_period": "hours are recorded for the pay period",
                            "payment_to_employees_own_account": "the pay goes to the employee's own account"}[code(f)] for f in present})
            decide("payroll_gap", HOLDS, _get(back[0], "statement") + (f" None of the marks of a phantom is documented: {', '.join(seen)}."
                                                                      if seen else ""), back + present[:4], "the personnel file")
        elif after and (my_breaches or identity):
            decide("payroll_gap", REFUTED, "a leave date precedes the pay and no rehire is recorded", after, "the personnel file")
        else:
            decide("payroll_gap", UNDECIDED, "a leave date precedes the pay and no rehire is recorded, but no document shows who "
                   "caused it" if after else EXPLANATION_BY_KEY["payroll_gap"]["undecided"])

    refuted = [d for d in decided if d["outcome"] == REFUTED]
    holding = [d for d in decided if d["outcome"] == HOLDS]
    outcome = REFUTED if refuted else HOLDS if holding else UNDECIDED if decided else None

    # ---- the steps ------------------------------------------------------------------------------------------------
    steps: list[dict] = []

    def step(level: int, statement: str, used: list[Any]) -> None:
        steps.append({"level": level, "statement": statement, "fact_indexes": list(dict.fromkeys(index[id(f)] for f in used))})

    level = 0
    if breaches:
        level = 1
        step(1, "A control breach is documented: " + "; ".join(sorted({code(f).replace("_", " ") for f in breaches})) + ".", breaches)
    if acting or identity or named_subject:
        level = 2
        roles = sorted({_get(f, "label") for f in acting})
        parts = []
        if roles:
            parts.append(f"the documents name {who} under " + ", ".join(f"'{r}'" for r in roles))
        if identity:
            parts.append(f"a document ties the counterparty to {who}")
        if named_subject and not roles:
            labels = sorted({_get(f, "label") for f in named_subject})
            parts.append(f"the documents name {who}, the subject of this case, under " + ", ".join(f"'{r}'" for r in labels[:4]))
        step(2, "A document points at the person: " + " and ".join(parts) + ".", acting + identity + named_subject[:6])

    claimed_too_much = any(d["key"] == "expense_claims" for d in refuted)   # only ever refuted for the claimant
    pointed_at = bool(my_breaches or identity or (refuted and (is_subject or claimed_too_much)))
    capped = bool(acting) and not (my_breaches or identity) and not is_subject
    if level == 2 and pointed_at and refuted:
        level = 3
        step(3, "The innocent explanation is refuted: " + "; ".join(d["why"] for d in refuted) + ".",
             [f for d in refuted for f in d["used"]] + my_breaches)

    # Two sources are independent only if they rest on different documents: one fact read twice is one source.
    resting_on = lambda used: {(_get(f, "document_id"), _get(f, "code")) for f in used}
    sources: dict[str, set] = {}
    if my_breaches:
        approval = with_code(SELF_APPROVAL_CODES | {"approval_route_override"}, my_breaches)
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
    if not (acting or identity or my_breaches or named_subject or outcome == HOLDS):
        ratios.append((RATIO_NOT_NAMED, None))

    note = None
    if outcome == HOLDS:
        note = f"The innocent explanation holds for {who}: {holding[0]['why']}"
    elif capped:
        note = f"{who} is named only in a routine role: on the lines, and may only be doing their job. Capped at level 2."
    elif level == 2 and outcome == UNDECIDED:
        note = "Undecided, so no higher than level 2: " + "; ".join(dict.fromkeys(d["why"] for d in decided)) + "."
    hints = [d["follow_up"] for d in decided if d["outcome"] == UNDECIDED]
    follow_up = next((kind for kind in ("paired_entry", "personnel_file", "any") if kind in hints), "none")
    return {"level": level, "steps": steps, "note": note,
            "ratios": [{"name": name, "fact_index": index[id(f)] if f is not None else None} for name, f in ratios],
            "explanation": {"outcome": outcome, "follow_up": follow_up,
                            "free_rules": sorted({d["free_rule"] for d in refuted if d["free_rule"]}),
                            "rows": [{"key": d["key"], "outcome": d["outcome"], "why": d["why"],
                                      "fact_indexes": [index[id(f)] for f in d["used"]]} for d in decided]}}
