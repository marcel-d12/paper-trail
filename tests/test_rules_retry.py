"""A passing fault of the database must not turn into "nothing found".

Seen once in the night before the final: for one run of thirty the shaped entries were not there, every rule
answered "unknown table", and an empty signals file replaced a good one. No database is needed for these tests.
"""

import json

import pytest

from engine import rules

GOOD = {"report": {"rules": [{"rule": "10_x", "status": "ok"}, {"rule": "11_y", "status": "not testable", "error": "not testable: no staff record"}]},
        "signals": [{"rule": "10_x", "entry_number": "TX-1"}]}
BROKEN = {"report": {"rules": [{"rule": "10_x", "status": "not testable", "failed": True,
                                "error": "not testable: Unknown table expression identifier 'entries'"},
                               {"rule": "11_y", "status": "not testable", "error": "not testable: no staff record"}]},
          "signals": []}
NOTHING_TESTABLE = {"report": {"rules": [{"rule": "10_x", "status": "not testable", "error": "not testable: no ledger entry has that shape"}]},
                    "signals": []}


def runs(monkeypatch, *results):
    """Let ``_run_once`` hand out the given results in turn and count the pauses."""
    queue, pauses = list(results), []
    monkeypatch.setattr(rules, "_run_once", lambda dataset_dir: queue.pop(0))
    monkeypatch.setattr(rules.time, "sleep", lambda seconds: pauses.append(seconds))
    return pauses


def test_a_good_run_is_written_without_a_second_try(tmp_path, monkeypatch):
    pauses = runs(monkeypatch, GOOD)
    assert rules.run(tmp_path) == GOOD and pauses == []
    assert json.loads((tmp_path / "signals.json").read_text(encoding="utf-8"))["signals"] == GOOD["signals"]


def test_when_the_database_lets_every_rule_down_the_run_is_tried_once_more(tmp_path, monkeypatch):
    pauses = runs(monkeypatch, BROKEN, GOOD)
    assert rules.run(tmp_path) == GOOD and len(pauses) == 1
    assert json.loads((tmp_path / "signals.json").read_text(encoding="utf-8"))["signals"] == GOOD["signals"]


def test_a_second_failure_raises_and_leaves_the_earlier_signals_file_as_it_was(tmp_path, monkeypatch):
    (tmp_path / "signals.json").write_text(json.dumps(GOOD), encoding="utf-8")
    runs(monkeypatch, BROKEN, BROKEN)
    with pytest.raises(RuntimeError, match="left as it was"):
        rules.run(tmp_path)
    assert json.loads((tmp_path / "signals.json").read_text(encoding="utf-8")) == GOOD


def test_a_dataset_on_which_no_rule_is_testable_for_its_own_reasons_is_not_a_database_fault(tmp_path, monkeypatch):
    pauses = runs(monkeypatch, NOTHING_TESTABLE)
    assert rules.run(tmp_path) == NOTHING_TESTABLE and pauses == []
    assert (tmp_path / "signals.json").exists()
