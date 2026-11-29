from engine import replay
from engine.export import validate
from engine.rules import body, header, read_physical_lines, used_parameters
from tests.synthetic import run_file


def test_synthetic_run_meets_the_contract_and_replays():
    run, _ = run_file()
    assert validate(run) == []


def test_case_is_the_unit_and_ledger_persons_stay_at_proof_level_zero():
    run, notes = run_file()
    titles = {c["title"].split(" (")[0]: c for c in run["cases"]}
    assert set(titles) == {"Vendor One", "Vendor Two", "Vendor Three"}
    assert titles["Vendor One"]["queue"] == "fraud_candidate" and titles["Vendor Two"]["queue"] == "cleared"
    assert "may only be doing their job" in titles["Vendor One"]["summary"]
    assert all(link["proof_level"] == 0 and link["proof_evidence_ids"] == [] for link in run["person_case_links"])
    # a user ID the staff records do not resolve gets no link, but the case and its signal stay
    assert notes["links_without_person"] == 1
    assert {u["user_id"]: u["person_id"] for u in run["users"]}["U9"] is None
    assert any(e["person_id"] is None and e["type"] == "signal_found" for e in run["events"])


def test_suspicion_is_prior_odds_times_named_ratios():
    run, _ = run_file()
    links = {link["person_id"]: link for link in run["person_case_links"]}
    one = links["U1"]["suspicion"]
    assert [r["name"] for r in one["likelihood_ratios"]] == ["duplicate_payment", "pattern_repeats"]
    assert abs(one["posterior_probability"] - (0.05 * 5 * 2) / (1 + 0.05 * 5 * 2)) < 1e-6
    two = links["U2"]
    assert two["status"] == "cleared" and [r["name"] for r in two["suspicion"]["likelihood_ratios"]] == ["self_approval", "exoneration_holds"]
    assert "delegation covers" in two["cleared_reason"]
    changes = [e for e in run["events"] if e["type"] == "probability_changed" and e["person_id"] == "U1"]
    assert len(changes) == 2 and abs(changes[0]["data"]["from"] - 0.05 / 1.05) < 1e-5


def test_amount_is_a_formula_over_all_open_entries_even_when_signals_are_capped():
    run, notes = run_file()
    case = next(c for c in run["cases"] if c["title"].startswith("Vendor One"))
    assert case["amount"]["net"] == 600.0 and len(case["amount"]["terms"]) == 3
    assert sum(1 for s in run["signals"] if s["case_id"] == case["case_id"]) == 2  # capped at two in the test config
    assert notes["signals_left_out"] == 1
    assert all(t["source"]["quote"].startswith(t["label"].split(" ")[0]) for t in case["amount"]["terms"])


def test_queue_has_one_entry_per_open_case_ranked_and_skips_what_was_sent():
    run, _ = run_file()
    assert [r["transaction_id"] for r in run["next_requests"]] == ["TX-0001", "TX-0005"]
    assert run["next_requests"][0]["expected"] == "who overrode the duplicate check"
    sent = [{"ts": "2026-01-01T10:00:00+0100", "case": "t", "event": "sent", "transaction_id": "TX-0001", "reason": "r", "expected": None},
            {"ts": "2026-01-01T10:00:00+0100", "case": "t", "event": "received", "transaction_id": "TX-0001", "empty": True}]
    run, _ = run_file(request_ledger=sent)
    assert validate(run) == []
    assert [r["transaction_id"] for r in run["next_requests"]] == ["TX-0002", "TX-0005"]
    assert any(e["type"] == "request_made" and e["refs"] == ["TX-0001"] for e in run["events"])


def test_the_proposed_entry_does_not_depend_on_the_order_in_which_the_signals_arrive():
    """A database returns rows in no promised order. Entries of one case that tie in rule and amount are taken by
    entry number, so two runs over the same data propose the same entries."""
    from engine.export import build_run
    from tests.synthetic import CONFIG, signal, signals_doc, staff

    def proposed(doc):
        run, _ = build_run(
            dataset="t", signals_doc=doc, config=CONFIG, staff=staff(), relations=[], request_ledger=[],
            exoneration_quotes={("delegations.csv", 3): "Person A (U0),Person Two (U2),2026-01-01,2026-01-31,close"},
            currency="EUR", generated_at="2026-01-01T10:00:00+0100", synthetic=True)
        return {r["transaction_id"] for r in run["next_requests"]}

    doc = signals_doc()
    # twelve payments of the same amount to one payee, as a monthly wire or a monthly pay produces them
    same = [signal("21_duplicate_payment", f"TX-01{month:02d}", "U1", "Vendor Monthly", amount=250.0, line=10 + month) for month in (7, 3, 11, 1, 9)]
    one_way = {**doc, "signals": doc["signals"] + same}
    other_way = {**doc, "signals": list(reversed(same)) + list(reversed(doc["signals"]))}
    assert proposed(one_way) == proposed(other_way) == {"TX-0001", "TX-0005", "TX-0101"}


def test_exoneration_cites_the_record_line_pulled_by_code():
    run, _ = run_file()
    cleared = next(s for s in run["signals"] if s["exoneration_test"]["result"] == "innocent_explanation_holds")
    source = cleared["exoneration_test"]["sources"][0]
    assert source["id"] == "delegations.csv" and source["locator"] == {"unit": "line", "value": "3"} and "U2" in source["quote"]


def test_replay_check_reports_a_log_that_disagrees_with_the_state():
    run, _ = run_file()
    run["person_case_links"][0]["suspicion"]["posterior_probability"] = 0.99
    assert any("probability" in p for p in replay.check(run))


def test_rule_file_helpers(tmp_path):
    sql = "-- criterion: A; with a semicolon\n-- kind: cash_out\nselect 'x; y' as detail, {tail:Float64} as t\n"
    assert header(sql)["kind"] == "cash_out" and body(sql).startswith("select 'x; y'")
    assert used_parameters(sql, {"tail": 0.1, "other": 1}) == {"tail": 0.1}
    path = tmp_path / "ledger.csv"
    path.write_text("header\nA-1,first\nA-2,second\n", encoding="utf-8")
    assert read_physical_lines(path, {3}) == {3: "A-2,second"}


# ---- requested documents: facts, proof level, queue and accusation draft ------------------------------------

from tests.synthetic import answer, run_with_documents, signal  # noqa: E402
from tests.test_documents import EMPTY_REGISTER, ENTRIES, HISTORY, HTML, REGISTRY, VOUCHER, WIRE  # noqa: E402

ONE, TWO = "TX-2026-0000001", "TX-2026-0000002"
NOT_COVERED = "no delegation covers the posting date"


def sent(*ids):
    out = []
    for tid in ids:
        out += [{"ts": "2026-01-01T10:00:00+0100", "case": "t", "event": "sent", "transaction_id": tid, "reason": "r", "expected": None},
                {"ts": "2026-01-01T10:00:00+0100", "case": "t", "event": "received", "transaction_id": tid, "empty": False}]
    return out


def self_approvals():
    return [signal("10_self_approval", ONE, "U1", "Vendor Nine", exoneration=NOT_COVERED, amount=10.0, line=3),
            signal("10_self_approval", TWO, "U1", "Vendor Nine", exoneration=NOT_COVERED, amount=5.0, line=4)]


def test_documents_raise_proof_and_suspicion_and_the_proven_case_leaves_the_queue():
    held = answer(ONE, {"voucher.csv": VOUCHER, "history.csv": HISTORY, "wire.csv": WIRE, "payee.html": HTML}, ENTRIES)
    run, notes = run_with_documents(self_approvals(), [held], sent(ONE))
    assert validate(run) == []
    link = next(l for l in run["person_case_links"] if l["person_id"] == "U1")
    assert link["proof_level"] == 4 and link["status"] == "ready_to_accuse"
    assert [s["level"] for s in link["proof_steps"]] == [1, 2, 3, 4] and link["proof_steps"][2]["signal_ids"]
    names = [r["name"] for r in link["suspicion"]["likelihood_ratios"]]
    assert names == ["self_approval", "document_control_breach_by_person", "document_links_counterparty_to_person"]
    assert abs(link["suspicion"]["posterior_probability"] - (0.05 * 8 * 6 * 30) / (1 + 0.05 * 8 * 6 * 30)) < 1e-6
    kinds = {e["kind"] for e in run["evidence"] if e["evidence_id"] in link["proof_evidence_ids"]}
    assert kinds == {"requested_document", "ledger_line", "free_document"}     # the document, the payroll line, the staff row
    assert all(e["source"]["quote"] for e in run["evidence"])
    types = [e["type"] for e in run["events"]]
    assert types.index("request_made") < types.index("document_read") < types.index("proof_level_changed")
    assert [e["data"] for e in run["events"] if e["type"] == "proof_level_changed" and e["person_id"] == "U1"] == [
        {"from": 0, "to": 1}, {"from": 1, "to": 2}, {"from": 2, "to": 3}, {"from": 3, "to": 4}]
    assert run["next_requests"] == [] and notes["cases"]["C-001"]["status"] == "proven"

    draft = notes["accusation_drafts"][0]
    assert draft["name"] == "Example Person One" and draft["employee_id"] == "1001"
    assert draft["transaction_ids"] == [ONE, TWO] and 50 <= len(draft["reasoning"]) <= 4000
    assert set(draft["document_ids"]) <= {d["document_id"] for d in held["documents"]} and len(draft["document_ids"]) >= 3
    assert "Approval route,override" in draft["reasoning"] and "employee 1001" in draft["reasoning"]


def test_a_half_proven_case_is_asked_again_first_and_a_routine_name_stays_at_two():
    routine = "Record,Journal voucher\nEntered by,Example Person One (U1)\nApproved by,Example Person Two (U2)\n\nA,B\n1,2\n"
    # A duplicate payment whose payment record is not on file yet: another entry of the case can still show where the
    # money went, so the case is asked again first. (Rows that no further entry can decide are not chased.)
    asked = [signal("21_duplicate_payment", ONE, "U1", "Vendor Nine", amount=10.0, line=3),
             signal("21_duplicate_payment", TWO, "U1", "Vendor Nine", amount=5.0, line=4)]
    other = [signal("10_self_approval", f"TX-2026-000001{i}", "U2", "Vendor Eight", exoneration=NOT_COVERED, amount=900.0, line=10 + i)
             for i in range(3)]
    run, notes = run_with_documents(asked + other, [answer(ONE, {"voucher.csv": routine})], sent(ONE))
    assert validate(run) == []
    clerk = next(l for l in run["person_case_links"] if l["person_id"] == "U1")
    assert clerk["proof_level"] == 2 and clerk["status"] == "candidate" and "Capped at level 2" in clerk["proof_note"]
    assert clerk["suspicion"]["likelihood_ratios"][-1] == {"name": "document_names_person_in_routine_role", "ratio": 0.5,
                                                           "signal_id": None, "evidence_id": clerk["proof_evidence_ids"][0]}
    first, second = run["next_requests"]
    assert first["transaction_id"] == TWO and first["follow_up"] is True and "follow-up" in first["reason"]
    assert second["expected_gain"] > first["expected_gain"] and "follow_up" not in second   # provability before priority
    assert notes["cases"]["C-002"]["status"] == "requested" and notes["accusation_drafts"] == []
    assert not [l for l in run["person_case_links"] if l["person_id"] == "U2" and l["case_id"] == clerk["case_id"]]


def test_a_person_the_ledger_never_named_gets_a_link_from_the_documents():
    signals = [signal("20_fast_payment", ONE, "U1", "Vendor Nine", exoneration="faster than the supplier norm", amount=50.0, line=3)]
    # a name in the registry alone ties nobody: an owner who appears on no document of the entry gets no link
    held = answer(ONE, {"registry.html": REGISTRY, "register.csv": EMPTY_REGISTER})
    run, notes = run_with_documents(signals, [held], sent(ONE))
    assert validate(run) == [] and not [l for l in run["person_case_links"] if l["person_id"] == "U2"]
    assert notes["accusation_drafts"] == []
    # the same owner who also requested the order: tied to the supplier and acting on its entries
    held = answer(ONE, {"registry.html": REGISTRY, "register.csv": EMPTY_REGISTER,
                        "order.csv": "Record,Purchase order\nRequested by,Example Person Two (U2)\n"})
    run, notes = run_with_documents(signals, [held], sent(ONE))
    assert validate(run) == []
    owner = next(l for l in run["person_case_links"] if l["person_id"] == "U2")
    assert owner["proof_level"] == 4 and [r["name"] for r in owner["suspicion"]["likelihood_ratios"]] == [
        "fast_payment", "document_links_counterparty_to_person"]
    first = next(e for e in run["events"] if e["person_id"] == "U2")
    assert first["type"] == "document_read" and "not on the ledger lines" in first["summary"]
    on_the_lines = next(l for l in run["person_case_links"] if l["person_id"] == "U1")
    assert on_the_lines["proof_level"] == 0 and on_the_lines["suspicion"]["likelihood_ratios"][-1]["name"] == "documents_do_not_name_person"


def test_documents_code_cannot_read_change_nothing_but_are_counted():
    from engine.documents import read_bytes
    scan = read_bytes(b"\xff\xd8\xff\xe0" + b"\x00" * 32, "scan.jpg", "image/jpeg")
    held = {"transaction_id": ONE, "status": "ready", "unavailable": [], "facts": [],
            "documents": [{"document_id": "d-1", "filename": "scan.jpg", "content_type": "image/jpeg", "read_status": scan.status,
                           "title": "", "fields": 0}]}
    run, notes = run_with_documents(self_approvals(), [held], sent(ONE))
    assert validate(run) == []
    link = next(l for l in run["person_case_links"] if l["person_id"] == "U1")
    assert link["proof_level"] == 0 and link["proof_evidence_ids"] == []
    reading = next(e for e in run["events"] if e["type"] == "document_read")
    assert "1 document(s) unreadable by code" in reading["summary"]
    assert [r["transaction_id"] for r in run["next_requests"]] == [TWO] and notes["cases"]["C-001"]["status"] == "requested"
