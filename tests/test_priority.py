"""Layer B: learning across cases of one family, the ranking score, the stop line and the curve.

Every name, ID and amount is invented.
"""

import math

from engine import priority
from engine.export import build_run, validate
from tests.synthetic import CONFIG, DOC_CONFIG, answer, run_with_documents, signal, signals_doc, staff
from tests.test_documents import ENTRIES, FILLED_REGISTER, HISTORY, HTML, REGISTRY, VOUCHER, WIRE
from tests.test_export import NOT_COVERED, ONE, TWO, self_approvals, sent

SEVEN = "TX-2026-0000017"
SIX = "TX-2026-0000016"
ROUTINE = "Record,Journal voucher\nEntered by,Example Person One (U1)\nApproved by,Example Person Two (U2)\n\nA,B\n1,2\n"


def sibling():
    """A second self-approval case, by another person at another payee: the same family as ``self_approvals()``."""
    return [signal("10_self_approval", SEVEN, "U2", "Vendor Seven", exoneration=NOT_COVERED, amount=20.0, line=7)]


def duplicates():
    """Another family (three signals, so it repeats)."""
    return [signal("21_duplicate_payment", f"TX-2026-000002{i}", "U2", "Vendor Eight", amount=900.0, line=10 + i) for i in range(3)]


def proving_answer():
    return answer(ONE, {"voucher.csv": VOUCHER, "history.csv": HISTORY, "wire.csv": WIRE, "payee.html": HTML}, ENTRIES)


def build(signals, answers=None, ledger=None, config=None):
    doc = signals_doc()
    doc["signals"] = signals
    return build_run(dataset="t", signals_doc=doc, config=config or DOC_CONFIG, staff=staff(), relations=[],
                     request_ledger=ledger or [], currency="EUR", generated_at="2026-01-01T10:00:00+0100",
                     synthetic=True, answers=answers or [])


def item_for(run, subject):
    return next(r for r in run["next_requests"] if f" {subject}:" in r["reason"])


def link_of(run, person, subject):
    case = next(c for c in run["cases"] if c["title"].startswith(subject))
    return next(l for l in run["person_case_links"] if l["person_id"] == person and l["case_id"] == case["case_id"])


def test_family_is_the_strongest_rule_and_whether_the_pattern_repeats():
    rules = ["21_duplicate_payment", "10_self_approval"]
    assert priority.family_of(rules, CONFIG, 1) == "10_self_approval"
    assert priority.family_of(rules, CONFIG, 3) == "10_self_approval+repeats"
    assert priority.family_label("10_self_approval+repeats") == "self approval, repeating"
    assert priority.family_label("21_duplicate_payment") == "duplicate payment"
    single, repeating = priority.prior_belief("10_self_approval", CONFIG), priority.prior_belief("10_self_approval+repeats", CONFIG)
    assert abs(single.mean - 0.4 / 1.4) < 1e-9 and abs(repeating.mean - 0.8 / 1.8) < 1e-9   # prior odds x ratio (x repeats)
    assert abs(single.alpha + single.beta - 4) < 1e-9                                       # the default pseudo-count


def test_beta_update_returns_the_ratio_of_the_family_mean():
    belief = priority.prior_belief("10_self_approval", CONFIG)
    assert priority.observe(belief, priority.INCONCLUSIVE) is None and belief.answered == 1 and abs(belief.odds - 0.4) < 1e-9
    up = priority.observe(belief, priority.CONFIRMED)
    assert abs(up - 0.75 / 0.4) < 1e-9 and belief.confirmed == 1 and abs(belief.mean - (0.4 / 1.4 * 4 + 1) / 5) < 1e-9
    down = priority.observe(belief, priority.CLEARED)
    assert down < 1 and belief.cleared == 1 and belief.answered == 3
    assert priority.evidence_ratio_name(belief) == "family_evidence_1_confirmed_1_cleared"
    assert belief.evidence() == "1 confirmed, 1 cleared, 1 inconclusive"
    # a case read in full without a finding counts against the family, and is named apart from the other two kinds
    read = priority.observe(belief, priority.READ_WITHOUT_FINDING, config=CONFIG)
    assert read < 1 and belief.read_without_finding == 1 and belief.answered == 4
    assert belief.evidence() == "1 confirmed, 1 cleared, 1 read without a finding, 1 inconclusive"
    assert priority.evidence_ratio_name(belief) == "family_evidence_1_confirmed_1_cleared_1_read_without_finding"
    # a verdict on that very case takes the count's place: one case stays one observation
    same = priority.observe(belief, priority.CLEARED, counted_before=True, replaces_reading=True, config=CONFIG)
    assert abs(same - 1) < 1e-9 and belief.read_without_finding == 0 and belief.cleared == 2 and belief.answered == 4
    off = priority.prior_belief("10_self_approval", CONFIG)
    assert priority.observe(off, priority.READ_WITHOUT_FINDING, config={"layer_b": {"family_weight_read_without_finding": 0}}) is None


def test_a_confirmed_answer_moves_the_other_cases_of_its_family_and_only_them():
    signals = self_approvals() + sibling() + duplicates()
    before, _ = build(signals)
    run, notes = build(signals, [proving_answer()], sent(ONE))
    assert validate(run) == []

    moved = link_of(run, "U2", "Vendor Seven")["suspicion"]
    assert [r["name"] for r in moved["likelihood_ratios"]] == ["self_approval", "family_evidence_1_confirmed_0_cleared"]
    assert abs(moved["likelihood_ratios"][-1]["ratio"] - 1.875) < 1e-6          # odds of the family mean: 0.4 -> 0.75
    assert abs(moved["posterior_probability"] - 0.75 / 1.75) < 1e-5
    assert abs(link_of(before, "U2", "Vendor Seven")["suspicion"]["posterior_probability"] - 0.4 / 1.4) < 1e-5

    case = next(c for c in run["cases"] if c["title"].startswith("Vendor Seven"))
    change = next(e for e in run["events"] if e["type"] == "probability_changed" and e["case_id"] == case["case_id"]
                  and e["data"]["likelihood_ratio"].startswith("family_evidence"))
    assert ONE in change["refs"] and "confirmed a case of the same kind" in change["summary"]
    order = [e["type"] for e in run["events"]]
    assert order.index("request_made") < order.index("document_read") < run["events"].index(change)

    # the confirmed case does not learn from itself, and another family does not move
    proven = link_of(run, "U1", "Vendor Nine")["suspicion"]["likelihood_ratios"]
    assert not any(r["name"].startswith("family_evidence") for r in proven)
    other = link_of(run, "U2", "Vendor Eight")["suspicion"]
    assert other == link_of(before, "U2", "Vendor Eight")["suspicion"]
    families = {f["family"]: f for f in notes["families"]}
    assert families["self approval"]["evidence"] == "1 confirmed, 0 cleared" and families["self approval"]["open_cases"] == 1
    assert families["duplicate payment, repeating"]["evidence"] == "untested"
    assert item_for(run, "Vendor Seven")["family_evidence"] == "1 confirmed, 0 cleared"


def test_the_optimism_bonus_is_gone_after_the_first_answer_in_the_family():
    signals = self_approvals() + sibling() + duplicates()
    before, _ = build(signals)
    after, _ = build(signals, [proving_answer()], sent(ONE))
    sd = math.sqrt((0.4 / 1.4) * (1 - 0.4 / 1.4) / 5)
    untested = item_for(before, "Vendor Seven")
    assert abs(untested["optimism_bonus"] - 0.5 * sd) < 1e-5 and untested["family_evidence"] == "untested"
    assert item_for(after, "Vendor Seven")["optimism_bonus"] == 0.0
    assert item_for(after, "Vendor Eight")["optimism_bonus"] > 0          # nobody asked about that family yet
    for item in before["next_requests"] + after["next_requests"]:
        assert item["expected_gain"] == round((item["expected_persons"] + item["optimism_bonus"]) * item["damage_weight"], 4)


def test_a_case_cleared_for_a_reason_of_its_own_leaves_the_queue_and_counts_half_against_its_unread_siblings():
    fast = [signal("20_fast_payment", ONE, "U1", "Vendor Nine", exoneration="faster than the supplier norm", amount=50.0, line=3),
            signal("20_fast_payment", SEVEN, "U1", "Vendor Six", exoneration="faster than the supplier norm", amount=40.0, line=7)]
    declared = answer(ONE, {"registry.html": REGISTRY, "register.csv": FILLED_REGISTER})
    run, notes = build(fast, [declared], sent(ONE))
    assert validate(run) == []
    case = next(c for c in run["cases"] if c["title"].startswith("Vendor Nine"))
    assert case["queue"] == "cleared" and notes["cases"][case["case_id"]]["status"] == "cleared"
    assert notes["cases"][case["case_id"]]["outcome"] == "cleared"
    links = [l for l in run["person_case_links"] if l["case_id"] == case["case_id"]]
    assert {l["person_id"] for l in links} == {"U1", "U2"} and all(l["status"] == "cleared" for l in links)
    assert all("innocent explanation" in l["cleared_reason"] and "on file" in l["cleared_reason"] for l in links)
    assert [r["transaction_id"] for r in run["next_requests"]] == [SEVEN]          # only the sibling is left to ask
    # the declaration cleared this one supplier for a reason of its own. No case of the kind is confirmed, so it counts as
    # half an observation against the kind, for the sibling nobody has read yet; the event says why
    sibling_ratios = [r["name"] for r in link_of(run, "U1", "Vendor Six")["suspicion"]["likelihood_ratios"]]
    assert [n for n in sibling_ratios if n.startswith("family_evidence")] == ["family_evidence_1_cleared_for_own_reason_none_confirmed"]
    family = next(f for f in notes["families"] if f["family"].startswith("fast payment"))
    assert family["cleared"] == 1 and family["cleared_for_own_reason"] == 1 and family["own_reason_weight"] == 0.5
    assert family["mean"] < family["prior_mean"] and "for a reason of its own" in family["evidence"]
    told = [e["summary"] for e in run["events"] if e["type"] == "probability_changed" and "for own_reason" in e["summary"].replace("_for_own", " for own")]
    assert told and "each for a reason of its own, and none is confirmed" in told[0] and "0.5 of an observation" in told[0]
    assert item_for(run, "Vendor Six")["optimism_bonus"] == 0.0                     # but the family is no longer untested
    assert notes["curve"]["points"][-1] == {"requests": 1, "persons_proven": 0, "persons_accused": 0, "cases_resolved": 1}
    assert notes["accusation_drafts"] == []


def test_an_answer_without_result_makes_the_next_unit_on_that_case_worth_less():
    held = {"transaction_id": ONE, "status": "ready", "unavailable": [], "facts": [], "documents": []}   # nothing behind the ID
    signals = self_approvals() + duplicates()
    run, notes = build(signals, [held], sent(ONE))
    assert validate(run) == []
    again = item_for(run, "Vendor Nine")
    assert again["transaction_id"] == TWO and again["answers_held"] == 1 and "follow_up" not in again
    assert abs(again["expected_persons"] - again["probability"] * 0.5) < 1e-6 and again["optimism_bonus"] == 0.0
    assert "Asked 1 time(s) without a result" in again["reason"]
    asked = next(c for c in run["cases"] if c["title"].startswith("Vendor Nine"))["case_id"]
    assert notes["cases"][asked]["outcome"] == "inconclusive" and notes["cases"][asked]["status"] == "requested"
    assert run["next_requests"][0] is item_for(run, "Vendor Eight")               # the untouched family comes first


def test_follow_ups_come_first_but_not_for_ever():
    # a duplicate payment is followed up while its payment record is missing; the other family is a self approval
    four = [signal("21_duplicate_payment", f"TX-2026-000003{i}", "U1", "Vendor Nine", amount=10.0, line=20 + i) for i in range(4)]
    ids = [s["entry_number"] for s in four]
    others = [signal("10_self_approval", f"TX-2026-000002{i}", "U2", "Vendor Eight", exoneration=NOT_COVERED, amount=900.0, line=10 + i)
              for i in range(3)]
    routine = lambda tid: answer(tid, {"voucher.csv": ROUTINE})
    run, _ = build(four + others, [routine(t) for t in ids[:2]], sent(*ids[:2]))
    first = run["next_requests"][0]
    assert first["follow_up"] is True and first["transaction_id"] == ids[2] and first["below_stop_line"] is False
    assert first["expected_persons"] == first["probability"]                      # a half-proven case is not discounted
    run, _ = build(four + others, [routine(t) for t in ids[:3]], sent(*ids[:3]))
    assert validate(run) == []
    last = item_for(run, "Vendor Nine")
    assert "follow_up" not in last and last["answers_held"] == 3
    assert abs(last["expected_persons"] - last["probability"] * 0.5 ** 3) < 1e-6 and last["below_stop_line"] is True
    assert run["next_requests"][-1] is last and run["next_requests"][0] is item_for(run, "Vendor Eight")


def test_the_stop_line_splits_the_queue_and_says_what_is_left():
    signals = duplicates() + sibling()        # 33 percent with a person, 29 percent for the single self-approval
    high = {**DOC_CONFIG, "layer_b": {"stop_below_expected_persons_per_unit": 0.3}}
    # one probe per kind of case: no self-approval entry was ever asked, so its best request stays above the line, once
    run, notes = build(signals, config=high)
    assert [r["below_stop_line"] for r in run["next_requests"]] == [False, False]
    probe = run["next_requests"][1]
    assert "Probe: no entry of this kind of case was asked yet" in probe["reason"] and probe["expected_persons"] < 0.3
    assert notes["family_probes"] == [{"family": probe["family"], "transaction_id": SEVEN, "expected_persons": probe["expected_persons"]}]
    assert validate(run) == []
    # as soon as one entry of that family is sent (here: another case of it, still unanswered) the stop line cuts the family
    asked = [signal("10_self_approval", SIX, "U1", "Vendor Six", exoneration=NOT_COVERED, amount=10.0, line=6)]
    signals = signals + asked
    run, notes = build(signals, ledger=sent(SIX), config=high)
    assert [r["below_stop_line"] for r in run["next_requests"]] == [False, True] and notes["family_probes"] == []
    stop = notes["stop"]
    assert stop["position"] == 1 and stop["requests_above"] == 1 and stop["cases_below"] == 1
    assert abs(stop["expected_persons_below"] - 0.29) < 0.005
    assert "would stop after 1 more request(s)" in stop["sentence"] and "fewer than 0.3 persons per unit" in stop["sentence"]
    assert "Residual risk: 1 open case(s) stay unasked" in stop["sentence"]

    low = {**DOC_CONFIG, "layer_b": {"stop_below_expected_persons_per_unit": 0.01}}
    _, notes = build(signals, ledger=sent(SIX), config=low)
    assert notes["stop"]["cases_below"] == 0 and notes["stop"]["sentence"].startswith("No stop yet")
    assert priority.stop_summary([], DOC_CONFIG)["sentence"].startswith("The queue is empty")

    # what no longer pays its unit goes behind everything that does, whatever its damage weight
    weighted = {**high, "damage_weight": {"exponent": 1.0, "min": 1.0, "max": 50.0}}
    big = [signal("10_self_approval", SEVEN, "U2", "Vendor Seven", exoneration=NOT_COVERED, amount=9e6, line=7)]
    run, _ = build(duplicates() + big + asked, ledger=sent(SIX), config=weighted)
    assert [r["below_stop_line"] for r in run["next_requests"]] == [False, True]


def test_the_curve_counts_persons_and_cases_per_request_and_invents_no_baseline():
    signals = self_approvals() + sibling()
    run, notes = build(signals, [proving_answer()], sent(ONE))
    curve = notes["curve"]
    assert curve["points"] == [{"requests": 0, "persons_proven": 0, "persons_accused": 0, "cases_resolved": 0},
                               {"requests": 1, "persons_proven": 1, "persons_accused": 0, "cases_resolved": 1}]
    assert curve["baselines"] == {} and "None is drawn for this dataset" in curve["baselines_note"]
    assert priority.curve_points(["a", "b", "c"], {"p1": 2, "p2": 3}, {"c1": 1}, {"p1": 3})[2] == {
        "requests": 2, "persons_proven": 1, "persons_accused": 0, "cases_resolved": 1}
    assert priority.curve_points(["a", "b", "c"], {"p1": 2}, {}, {"p1": 3})[3]["persons_accused"] == 1
    # a clearing whose reason applies to the siblings too does lower the family; one for a reason of its own does not
    general, own = priority.prior_belief("21_duplicate_payment", DOC_CONFIG), priority.prior_belief("21_duplicate_payment", DOC_CONFIG)
    assert priority.observe(general, priority.CLEARED) < 1 and priority.observe(own, priority.CLEARED, specific=True) is None
    assert own.cleared == 1 and own.cleared_for_own_reason == 1 and own.mean > general.mean
    # what the own-reason clearing says about the family is settled on the family's final state, in any order of reading:
    # half an observation while nothing is confirmed, nothing once a case of the kind is confirmed
    half = priority.settle_own_reason(own, DOC_CONFIG)
    assert half < 1 and own.own_reason_weight == 0.5 and own.mean > general.mean and priority.settle_own_reason(own, DOC_CONFIG) is None
    priority.observe(own, priority.CONFIRMED)
    back = priority.settle_own_reason(own, DOC_CONFIG)
    assert back > 1 and own.own_reason_weight == 0.0 and abs(own.as_dict()["pseudo_count"] - 4.0) < 1e-9
    assert priority.settle_own_reason(own, {"layer_b": {"family_weight_cleared_for_own_reason": 0}}) is None
    # a request that was voided never reached the API and is not a point on the curve
    voided = sent(ONE) + [{"ts": "2026-01-01T10:00:00+0100", "case": "t", "event": "sent", "transaction_id": TWO, "reason": "r", "expected": None},
                          {"ts": "2026-01-01T10:00:00+0100", "case": "t", "event": "voided", "transaction_id": TWO, "reason": "never left",
                           "leaderboard_count": 1, "counted_cases": ["t"]}]
    _, notes = build(signals, [proving_answer()], voided)
    assert [p["requests"] for p in notes["curve"]["points"]] == [0, 1]


def test_cached_inputs_rebuild_the_run_file_offline_and_say_when_they_are_stale(tmp_path):
    import json

    import pytest

    from engine import export as exporter

    folder = tmp_path / "t"
    folder.mkdir()
    with pytest.raises(FileNotFoundError, match="once with the database"):
        exporter.load_inputs(folder)
    doc = signals_doc()
    (folder / "signals.json").write_text(json.dumps(doc), encoding="utf-8")
    exporter.save_inputs(folder, {"staff": staff(), "relations": [], "currency": "EUR", "warnings": [],
                                  "exoneration_quotes": {("delegations.csv", 3): "Person A (U0),Person Two (U2),2026-01-01,2026-01-31,close"}})
    loaded = exporter.load_inputs(folder)
    assert loaded["staff"] == staff() and loaded["warnings"] == [] and loaded["currency"] == "EUR"
    assert loaded["exoneration_quotes"] == {("delegations.csv", 3): "Person A (U0),Person Two (U2),2026-01-01,2026-01-31,close"}

    out = exporter.export(folder, ledger_path=tmp_path / "ledger.jsonl", cache_dir=tmp_path / "cache", offline=True,
                          out_dir=tmp_path / "out", config=DOC_CONFIG)
    assert out["notes"]["offline"] is True and {"stop", "families", "curve"} <= set(out["notes"])
    written = json.loads((tmp_path / "out" / "run.json").read_text())
    assert validate(written) == [] and not (folder / "run.json").exists()                 # written where it was told to
    cleared = next(s for s in written["signals"] if s["exoneration_test"]["result"] == "innocent_explanation_holds")
    assert cleared["exoneration_test"]["sources"][0]["quote"].startswith("Person A (U0)")  # the cached register line is cited
    assert not list((tmp_path / "out").glob("*.tmp"))

    doc["signals"] = doc["signals"][:2]                                                    # the rules ran again
    (folder / "signals.json").write_text(json.dumps(doc), encoding="utf-8")
    assert any("older signals file" in w for w in exporter.load_inputs(folder)["warnings"])
