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
