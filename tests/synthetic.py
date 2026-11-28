"""Tiny synthetic inputs for the exporter and the cockpit tests. Every name, ID and amount is invented."""

from __future__ import annotations

from engine.export import build_run

CONFIG = {
    "calibrated": False,
    "_note": "test",
    "prior_odds": 0.05,
    "likelihood_ratios": {"10_self_approval": 8, "21_duplicate_payment": 5},
    "default_likelihood_ratio": 2,
    "modifiers": {"pattern_repeats": 2, "several_rules_agree": 1, "exoneration_holds": 0.05},
    "pattern_repeats_min_signals": 3,
    "thresholds": {"accuse_min_probability": 0.9, "accuse_min_proof_level": 3},
    "request_cap": {"default": 5},
    "rule_parameters": {},
    "export": {"max_signals_per_case": 2, "max_cleared_cases": 10},
}


def signal(rule, entry, user, subject, *, exonerated=0, exoneration="no refund or correction found", amount=100.0, line=2):
    return {"rule": rule, "entry_number": entry, "user_id": user, "amount": amount, "entry_amount": amount,
            "subject": subject, "subject_type": "supplier", "detail": f"{rule} on {entry}",
            "exonerated": exonerated, "exoneration": exoneration, "line": line,
            "quote": f"{entry},1,line text,{user}", "source_file": "raw/ledger.csv"}


def signals_doc():
    return {
        "report": {"rules": [
            {"rule": "10_self_approval", "criterion": "Same person prepared and approved.", "exoneration": "A delegation covers the date.",
             "kind": "control_breach", "expect": "the approval record", "standard": "ISA 240 (override), ISA 315 (duties)", "status": "ok"},
            {"rule": "21_duplicate_payment", "criterion": "Paid twice.", "exoneration": "A refund exists.",
             "kind": "cash_out", "expect": "who overrode the duplicate check", "standard": "ISA 240", "status": "ok"},
        ]},
        "signals": [
            signal("21_duplicate_payment", "TX-0001", "U1", "Vendor One", amount=300.0, line=2),
            signal("21_duplicate_payment", "TX-0002", "U1", "Vendor One", amount=200.0, line=3),
            signal("21_duplicate_payment", "TX-0003", "U1", "Vendor One", amount=100.0, line=4),
            signal("10_self_approval", "TX-0004", "U2", "Vendor Two", exonerated=1,
                   exoneration="delegation covers 2026-01-05: close (delegations.csv line 3)", line=5),
            signal("10_self_approval", "TX-0005", "U9", "Vendor Three", exoneration="no delegation covers the posting date", line=6),
        ],
    }


def staff():
    def row(person, number, name, line):
        return {"person_id": person, "employee_no": number, "name": name, "title": "Clerk", "department": "Finance",
                "file": "staff.csv", "line": line, "quote": f"{person},{number},{name},Clerk,Finance"}
    return {"U1": row("U1", "1001", "Example Person One", 2), "U2": row("U2", "1002", "Example Person Two", 3)}


def run_file(request_ledger=None):
    run, notes = build_run(
        dataset="t", signals_doc=signals_doc(), config=CONFIG, staff=staff(),
        relations=[{"from_user_id": "U2", "to_type": "user", "to_id": "U1", "kind": "approves_postings_of", "count": 3, "source": None}],
        request_ledger=request_ledger or [], exoneration_quotes={("delegations.csv", 3): "Person A (U0),Person Two (U2),2026-01-01,2026-01-31,close"},
        currency="EUR", generated_at="2026-01-01T10:00:00+0100", synthetic=True,
    )
    return run, notes
