"""The benchmark's own arithmetic, tested without any dataset. All names and IDs are invented."""

import random

from evaluation import benchmark


def test_a_sample_order_is_reproducible_and_weights_pull_heavy_entries_forward():
    entries = [f"E{i}" for i in range(200)]
    weights = [1000.0 if i < 5 else 1.0 for i in range(200)]
    first = benchmark.sample_order(entries, weights, random.Random("seed"))
    again = benchmark.sample_order(entries, weights, random.Random("seed"))
    assert first == again and sorted(first) == sorted(entries)          # a permutation, the same for the same seed
    assert len({"E0", "E1", "E2", "E3", "E4"} & set(first[:10])) >= 4   # the heavy entries come early
    plain = benchmark.sample_order(entries, None, random.Random("seed"))
    assert sorted(plain) == sorted(entries) and plain != entries


def test_an_accusation_becomes_possible_when_its_last_document_has_arrived():
    steps = [{"transaction_id": "A", "metered_so_far": 1}, {"transaction_id": "B", "metered_so_far": 2},
             {"transaction_id": "C", "metered_so_far": 3}]
    behind = {"d-1": {"A"}, "d-2": {"C", "Z"}, "d-master": {"B", "C"}}     # a master record sits behind several entries
    assert benchmark.proven_after({"document_ids": ["d-1"]}, steps, behind) == 1
    assert benchmark.proven_after({"document_ids": ["d-1", "d-2"]}, steps, behind) == 3
    assert benchmark.proven_after({"document_ids": ["d-master"]}, steps, behind) == 2    # the first time it arrived
    assert benchmark.proven_after({"document_ids": ["d-unknown"]}, steps, behind) == 0


def test_the_curve_counts_right_and_wrong_accusations_per_request():
    points = benchmark.curve({"p1": 2, "p2": 4}, [1, 3], 4)
    assert [p["persons_found"] for p in points] == [0, 0, 1, 1, 2]
    assert [p["false_accusations"] for p in points] == [0, 1, 1, 2, 2]


def test_sampling_runs_are_summarised_with_mean_and_spread():
    runs = [{"guilty": 5, "found": f, "false_accusations": 0, "unsupported": 0, "requests_metered": 60, "rejected": 0} for f in (0, 1, 2)]
    summary = benchmark.summarise(runs)
    assert summary["found"] == 1.0 and summary["found_min"] == 0 and summary["found_max"] == 2 and summary["seeds"] == 3


def test_the_report_is_written_from_results_and_says_what_was_lost_where():
    run = {"guilty": 2, "found": 1, "false_accusations": 0, "unsupported": 0, "requests_metered": 7, "stopped_because": "stop line reached",
           "details": [{"verdict": "right", "name": "Example Person One", "employee_id": "1001", "entries_cited": 1, "documents_cited": 1}]}
    company = {"dataset": "synth-x", "guilty": 2, "cap": 3, "shim_tables": ["rec_tax_filings"], "runs": {"ours": run},
               "curves": {"ours": benchmark.curve({"p1": 2}, [], 3)},
               "gaps": [{"dataset": "synth-x", "pattern": "An invoice paid twice", "role": "released the second payment",
                         "stage": "no rule fired", "rules_fired": [], "first_rank": None, "entries_asked": []}],
               "timings": {"load": 1.0, "rules": 2.0, "first_export": 0.1, "ours_loop": 0.5, "baselines": 0.0, "total": 3.6}}
    text = benchmark.markdown([company], seeds=10)
    assert "| Paper Trail (rules, ranking, stop line) | 1 of 2 | 0 | 0 | 7 | 7 |" in text
    assert "| no rule fired | 1 | An invoice paid twice |" in text and "None." in text
    assert "rec_tax_filings" in text and "random sampling of the ledger" not in text    # a strategy that did not run has no row
