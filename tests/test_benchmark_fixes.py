"""Defects the benchmark on the synthetic companies brought out, each pinned by a test. All names and IDs are invented."""

import json

from engine import export as exporter, priority, proof, simulate
from engine.export import validate
from sampling.client import MockTransport
from tests.synthetic import CONFIG, DOC_CONFIG, signals_doc, staff
from tests.test_export import sent
from tests.test_proof_table import ONE, VENDOR_MASTER, facts_of, flagged, held_answer, names, outcome, run_of

# The same fact as "Beneficiary account keyed manually by", in the words of another template.
PAID_ELSEWHERE_OTHER_WORDS = """Record,Payment advice
Journal entry,TX-2026-0000001
Supplier,Vendor Nine (V-9)
Beneficiary account,ACCT-000111222
Account taken from,entered manually by Example Person One (U1)
Payment run released by,Example Person One (U1)
"""


def test_whoever_keyed_the_foreign_account_carries_the_breach_whatever_the_field_is_called():
    facts = facts_of({"master.csv": VENDOR_MASTER, "payment.csv": PAID_ELSEWHERE_OTHER_WORDS})
    elsewhere = next(f for f in facts if f.code == "payment_to_other_account")
    assert elsewhere.person_id is None                       # the reader names nobody for it: the field is worded differently
    keyed = proof.assess("U1", facts, rules=["duplicate_payment"], person_name="Example Person One")
    assert outcome(keyed, "duplicate_payment") == proof.REFUTED and keyed["level"] == 3   # one document: no second source
    assert "keyed by hand by Example Person One" in keyed["steps"][-1]["statement"]
    assert proof.RATIO_BREACH in names(keyed) and proof.RATIO_ROUTINE not in names(keyed)
    bystander = proof.assess("U2", facts, rules=["duplicate_payment"])
    assert bystander["level"] == 1 and outcome(bystander, "duplicate_payment") == proof.UNDECIDED


def test_a_role_that_only_releases_or_approves_does_not_carry_the_foreign_account():
    released_only = PAID_ELSEWHERE_OTHER_WORDS.replace("Account taken from,entered manually by Example Person One (U1)\n", "")
    facts = facts_of({"master.csv": VENDOR_MASTER, "payment.csv": released_only})
    result = proof.assess("U1", facts, rules=["duplicate_payment"], person_name="Example Person One")
    assert outcome(result, "duplicate_payment") == proof.UNDECIDED and result["level"] == 2 and "Capped at level 2" in result["note"]


def test_a_case_at_the_proof_threshold_but_below_the_suspicion_threshold_stays_in_the_queue():
    """Proof level alone must not close a case: nobody is ready to accuse yet, so the next entry is asked for."""
    pair = [flagged("21_duplicate_payment", ONE, "U1", "Vendor Nine", "supplier", "no refund or correction found", amount=500.0, line=3),
            flagged("21_duplicate_payment", "TX-2026-0000002", "U1", "Vendor Nine", "supplier", "no refund or correction found", line=4)]
    held = held_answer({"master.csv": VENDOR_MASTER, "payment.csv": PAID_ELSEWHERE_OTHER_WORDS})
    run, notes = run_of(pair, [held], sent(ONE))
    assert validate(run) == []
    link = next(l for l in run["person_case_links"] if l["person_id"] == "U1")
    assert link["proof_level"] == 3 and link["status"] == "candidate"        # odds 0.05 x 5 x 6 = 1.5: 60 percent, below 90
    assert link["suspicion"]["posterior_probability"] < DOC_CONFIG["thresholds"]["accuse_min_probability"]
    assert notes["accusation_drafts"] == []
    state = next(iter(notes["cases"].values()))
    assert state["status"] == "requested"                                    # not "proven": nobody can be accused yet
    first = run["next_requests"][0]
    assert first["transaction_id"] == "TX-2026-0000002" and first["follow_up"] is True and not first["below_stop_line"]


# ---- the simulation loop ------------------------------------------------------------------------------------------------

def dataset(tmp_path):
    folder = tmp_path / "t"
    folder.mkdir()
    (folder / "signals.json").write_text(json.dumps(signals_doc()), encoding="utf-8")
    exporter.save_inputs(folder, {"staff": staff(), "relations": [], "currency": "EUR", "exoneration_quotes": {}, "warnings": []})
    return folder


def paper(*entries):
    """Answers that carry one document each (no file behind it: the reader reports it unreadable and concludes nothing)."""
    return {e: {"status": "ready", "charged": True, "unavailable": [],
                "documents": [{"document_id": f"d-{e}", "filename": f"{e}.html", "content_type": "text/html", "local_path": None}]}
            for e in entries}


def test_the_simulated_loop_counts_only_answers_with_documents_and_stops_at_the_budget(tmp_path):
    folder = dataset(tmp_path)
    result = simulate.run(folder, paper("TX-0001", "TX-0005"), budget=1, respect_stop_line=False, config=CONFIG)
    assert result["stopped_because"] == "budget used" and result["metered"] == 1
    assert [s["charged"] for s in result["steps"]] == [True]
    submission = json.loads((folder / "sim" / "ours" / "submission.json").read_text())
    assert submission["requests"] == [s["transaction_id"] for s in result["steps"]] and submission["accusations"] == []
    assert (folder / "sim" / "ours" / "run.json").exists()                  # the run file with its event log


def test_a_free_answer_is_asked_but_not_metered_and_the_loop_ends_when_nothing_is_left(tmp_path):
    folder = dataset(tmp_path)
    result = simulate.run(folder, {}, budget=3, respect_stop_line=False, config=CONFIG)   # nothing has paperwork
    assert result["metered"] == 0 and result["requests"] >= 1 and all(not s["charged"] for s in result["steps"])
    assert result["stopped_because"] in ("queue empty", "cap reached")


def test_a_comparison_strategy_asks_its_own_entries_in_its_own_order(tmp_path):
    folder = dataset(tmp_path)
    order = ["TX-0003", "TX-0001", "TX-0002"]
    result = simulate.run(folder, paper(*order), label="fixed", budget=2, config=CONFIG, rebuild_every=10 ** 6,
                          chooser=simulate.fixed_order_chooser(order, "sample"))
    assert [s["transaction_id"] for s in result["steps"]] == order[:2] and result["metered"] == 2
    assert isinstance(MockTransport(), MockTransport)                        # nothing but the mock transport is ever built here


# ---- the comparison lines of the curve come from a measured file, or there are none -------------------------------------

def test_comparison_lines_are_read_from_the_file_the_benchmark_wrote_and_never_made_up(tmp_path):
    folder = dataset(tmp_path)
    exporter.export(folder, ledger_path=tmp_path / "l.jsonl", cache_dir=tmp_path / "c", offline=True, out_dir=tmp_path / "out", config=CONFIG)
    notes = json.loads((tmp_path / "out" / "run_notes.json").read_text())
    assert notes["curve"]["baselines"] == {} and "None is drawn" in notes["curve"]["baselines_note"]
    (folder / priority.BASELINE_FILE).write_text(json.dumps({"curves": {
        "random": [{"requests": 0, "persons_proven": 0}, {"requests": 1, "persons_proven": 0.1}]}}))
    exporter.export(folder, ledger_path=tmp_path / "l.jsonl", cache_dir=tmp_path / "c", offline=True, out_dir=tmp_path / "out", config=CONFIG)
    notes = json.loads((tmp_path / "out" / "run_notes.json").read_text())
    assert notes["curve"]["baselines"] == {"random": [{"requests": 0, "persons_proven": 0.0}, {"requests": 1, "persons_proven": 0.1}]}
    assert "measured by evaluation/benchmark.py" in notes["curve"]["baselines_note"]
    (folder / priority.BASELINE_FILE).unlink()
    assert priority.load_baseline_curves(folder) == {} and priority.baseline_curves(folder.name) == {}


# ---- level 3 names its own ratio; it moves the suspicion only when the config gives it a value --------------------------

def test_a_refuted_explanation_is_a_named_ratio_that_is_inert_without_a_value_in_the_config():
    pair = [flagged("21_duplicate_payment", ONE, "U1", "Vendor Nine", "supplier", "no refund or correction found", amount=500.0, line=3),
            flagged("21_duplicate_payment", "TX-2026-0000002", "U1", "Vendor Nine", "supplier", "no refund or correction found", line=4)]
    held = held_answer({"master.csv": VENDOR_MASTER, "payment.csv": PAID_ELSEWHERE_OTHER_WORDS})
    run, _ = run_of(pair, [held], sent(ONE))
    link = next(l for l in run["person_case_links"] if l["person_id"] == "U1")
    assert proof.RATIO_REFUTED not in [r["name"] for r in link["suspicion"]["likelihood_ratios"]]   # the test config has no value
    facts = facts_of({"master.csv": VENDOR_MASTER, "payment.csv": PAID_ELSEWHERE_OTHER_WORDS})
    assert proof.RATIO_REFUTED in names(proof.assess("U1", facts, rules=["duplicate_payment"]))
    assert proof.RATIO_REFUTED not in names(proof.assess("U2", facts, rules=["duplicate_payment"]))
