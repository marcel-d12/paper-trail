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


# ---- documents behind a requested entry (for the reader, the proof levels and the queue) -----------------------

DOC_CONFIG = {**CONFIG, "document_likelihood_ratios": {
    "document_control_breach_by_person": 6, "document_links_counterparty_to_person": 30,
    "document_names_person_in_routine_role": 0.5, "document_shows_innocent_explanation": 0.05, "documents_do_not_name_person": 0.3}}


def answer(transaction_id, texts, entries=None):
    """One stored answer as the exporter reads it: ``texts`` maps a file name to the document's text."""
    from engine.documents import read_bytes
    from engine.facts import Context, answer_facts, entry_pattern_from

    documents = [(f"d-{transaction_id}-{i}", read_bytes(text.encode(), name)) for i, (name, text) in enumerate(texts.items(), start=1)]
    context = Context(staff(), entries or {}, entry_pattern_from(transaction_id))
    return {"transaction_id": transaction_id, "status": "ready", "unavailable": [],
            "documents": [{"document_id": i, "filename": d.filename, "content_type": d.content_type, "read_status": d.status,
                           "title": d.title, "fields": len(d.fields)} for i, d in documents],
            "facts": [f.as_dict() for f in answer_facts(documents, transaction_id, context)]}


def run_with_documents(signals, answers, request_ledger=None):
    doc = signals_doc()
    doc["signals"] = signals
    return build_run(dataset="t", signals_doc=doc, config=DOC_CONFIG, staff=staff(), relations=[],
                     request_ledger=request_ledger or [], currency="EUR", generated_at="2026-01-01T10:00:00+0100",
                     synthetic=True, answers=answers)
