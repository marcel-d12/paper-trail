"""Calibration questions for the practice API. Every name, ID and amount is invented."""

import json

import pytest

from engine import accuse, probes

VOUCHER = """Record,Journal voucher
Journal entry,TX-1
Prepared by,Example Person Alpha (U1)
Approved by,Example Person Beta (U2)
Approval route,override
"""

SIGNALS = [
    {"rule": "50_expense_claims", "entry_number": "TX-1", "user_id": "U1", "amount": 10.0, "subject": "employee 1", "exonerated": 0},
    {"rule": "50_expense_claims", "entry_number": "TX-2", "user_id": "U1", "amount": 30.0, "subject": "employee 1", "exonerated": 0},
    {"rule": "50_expense_claims", "entry_number": "TX-3", "user_id": "U1", "amount": 20.0, "subject": "employee 1", "exonerated": 1},
    {"rule": "50_expense_claims", "entry_number": "TX-4", "user_id": "U3", "amount": 99.0, "subject": "employee 3", "exonerated": 0},
    {"rule": "12_payee_not_in_master", "entry_number": "TX-5", "user_id": "U1", "amount": 5.0, "subject": "Payee A", "exonerated": 0},
    {"rule": "12_payee_not_in_master", "entry_number": "TX-6", "user_id": "U1", "amount": 7.0, "subject": "Payee A", "exonerated": 0},
    {"rule": "12_payee_not_in_master", "entry_number": "TX-7", "user_id": "U1", "amount": 9.0, "subject": "Payee B", "exonerated": 0},
]
STAFF = {
    "U1": {"person_id": "U1", "name": "Example Person Alpha", "employee_no": "1001", "file": "staff.csv", "line": 2},
    "U2": {"person_id": "U2", "name": "Example Person Beta", "employee_no": "1002", "file": "staff.csv", "line": 3},
    "U9": {"person_id": "U9", "name": "Example Person Gamma", "employee_no": "1009", "file": "staff.csv", "line": 9},
}
PROBE = {"id": "alpha-claims", "person_id": "U1", "hypothesis": "Claims above their receipts",
         "select": [{"rules": ["expense_claims"], "subject": "employee 1"}],
         "if_correct": "the rule is right", "if_wrong": "the rule is not enough"}


def dataset(tmp_path, probes_spec, name="practice"):
    folder = tmp_path / name
    cache = tmp_path / "cache"
    folder.mkdir()
    cache.mkdir()
    voucher = cache / "voucher.csv"
    voucher.write_text(VOUCHER, encoding="utf-8")
    document = {"document_id": "d-1", "filename": "journal_voucher-1.csv", "content_type": "text/csv", "local_path": str(voucher)}
    for tid in ("TX-1", "TX-8"):      # the same document comes with two answers
        (cache / f"{tid}.json").write_text(json.dumps({"transaction_id": tid, "payload": {"documents": [document]}}), encoding="utf-8")
    (folder / probes.INPUTS_FILE).write_text(json.dumps({"staff": STAFF}), encoding="utf-8")
    (folder / "signals.json").write_text(json.dumps({"signals": SIGNALS}), encoding="utf-8")
    spec = tmp_path / "spec.json"
    spec.write_text(json.dumps({"dataset": "practice", "probes": probes_spec}), encoding="utf-8")
    return folder, spec, cache


def test_the_inputs_file_is_the_exporters():
    from engine import export

    assert probes.INPUTS_FILE == export.INPUTS_FILE


def test_a_clause_narrows_by_rule_subject_user_and_open_and_sorts_by_amount():
    rows = probes.select_signals(SIGNALS, {"rules": ["expense_claims"], "subject": "employee 1"})
    assert [r["entry_number"] for r in rows] == ["TX-2", "TX-3", "TX-1"]
    rows = probes.select_signals(SIGNALS, {"rules": ["50_expense_claims"], "user_id": "U1", "open_only": True})
    assert [r["entry_number"] for r in rows] == ["TX-2", "TX-1"]
    rows = probes.select_signals(SIGNALS, {"rules": ["payee_not_in_master"], "top_per_subject": 1})
    assert [r["entry_number"] for r in rows] == ["TX-7", "TX-6"]
    assert [r["entry_number"] for r in probes.select_signals(SIGNALS, {"subjects": ["Payee B", "employee 3"]})] == ["TX-4", "TX-7"]


def test_listed_entries_come_first_a_party_needs_the_ledger_and_the_cut_is_counted():
    probe = {"id": "q", "entries": ["TX-9"], "select": [{"rules": ["expense_claims"], "subject": "employee 1"}]}
    assert probes.select_entries(SIGNALS, probe) == (["TX-9", "TX-2", "TX-3", "TX-1"], 4)
    with pytest.raises(probes.SpecError):
        probes.select_entries(SIGNALS, {"id": "q", "select": [{"party": "Supplier A"}]})
    many = [{"entry_number": f"TX-{n:04d}", "amount": n} for n in range(1, 131)]
    entries, selected = probes.select_entries([], {"id": "q", "select": [{"party": "Supplier A", "roles": ["supplier_invoice"]}]},
                                              lambda party, roles: many)
    assert selected == 130 and len(entries) == probes.MAX_ENTRIES and entries[0] == "TX-0130"


def test_a_question_cites_the_received_document_that_names_the_person_once(tmp_path):
    folder, spec, cache = dataset(tmp_path, [PROBE])
    result = probes.build(folder, spec, cache_dir=cache)
    assert result["not_built"] == []
    draft = result["drafts"][0]
    assert draft["name"] == "Example Person Alpha" and draft["employee_id"] == "1001" and draft["probe"] is True
    assert draft["transaction_ids"] == ["TX-2", "TX-3", "TX-1"]
    assert draft["document_ids"] == ["d-1"]                      # two answers carried it; cited once
    assert draft["reasoning"].startswith(probes.OPENING)
    assert 50 <= len(draft["reasoning"]) <= probes.MAX_REASONING
    assert 'line 3: "Prepared by,Example Person Alpha (U1)"' in draft["reasoning"]   # the quote is the file's own line
    assert json.loads((folder / probes.OUTPUT).read_text(encoding="utf-8"))["drafts"][0]["calibration_id"] == "alpha-claims"


def test_no_question_for_a_person_no_received_document_names(tmp_path):
    unnamed = {**PROBE, "id": "gamma", "person_id": "U9"}
    unknown = {**PROBE, "id": "nobody", "person_id": "U404"}
    empty = {**PROBE, "id": "empty", "select": [{"rules": ["no_such_rule"]}]}
    folder, spec, cache = dataset(tmp_path, [unnamed, unknown, empty, PROBE])
    result = probes.build(folder, spec, cache_dir=cache)
    assert [d["calibration_id"] for d in result["drafts"]] == ["alpha-claims"]
    reasons = {item["id"]: item["reason"] for item in result["not_built"]}
    assert "no received document names Example Person Gamma" in reasons["gamma"]
    assert "not in the staff records" in reasons["nobody"] and "no ledger entry" in reasons["empty"]


def test_a_spec_for_another_dataset_is_refused(tmp_path):
    folder, spec, cache = dataset(tmp_path, [PROBE], name="final")
    with pytest.raises(probes.SpecError):
        probes.build(folder, spec, cache_dir=cache)


# ---- sending: Marcel's step, practice only ---------------------------------------------------------------------------

class FakeClient:
    def __init__(self, fail_for=()):
        self.calls, self.fail_for = [], set(fail_for)

    def accuse(self, **kwargs):
        self.calls.append(kwargs)
        if kwargs["employee_id"] in self.fail_for:
            raise RuntimeError("refused by the service")
        return {"correct": kwargs["employee_id"] == "1001", "entries_matched": 2, "entries_cited": len(kwargs["transaction_ids"]),
                "found": 1, "culprits": 6, "wrong": 0}


def built(tmp_path):
    beta = {**PROBE, "id": "beta-claims", "person_id": "U2", "control": True}
    folder, spec, cache = dataset(tmp_path, [PROBE, beta])
    probes.build(folder, spec, cache_dir=cache)
    return folder


def test_calibration_questions_are_refused_outside_the_practice_case(tmp_path, capsys):
    other = tmp_path / "final"
    other.mkdir()
    assert accuse.main([str(other), "--calibration"]) == 2
    assert accuse.main([str(other), "--calibration", "--all", "--send"]) == 2
    assert "only for the 'practice' case" in capsys.readouterr().err


def test_all_and_id_belong_to_calibration_only(tmp_path, capsys):
    folder = built(tmp_path)
    (folder / "accusation_drafts.json").write_text(json.dumps({"drafts": []}), encoding="utf-8")
    assert accuse.main([str(folder), "--all", "--send"]) == 2
    assert accuse.main([str(folder), "--id", "alpha-claims"]) == 2


def test_listing_and_showing_calibration_questions_send_nothing(tmp_path, capsys, monkeypatch):
    def explode(*args, **kwargs):
        raise AssertionError("a dry run must not build a client")

    monkeypatch.setattr(accuse, "make_client", explode)
    folder = built(tmp_path)
    assert accuse.main([str(folder), "--calibration"]) == 0
    assert accuse.main([str(folder), "--calibration", "--all"]) == 0
    assert accuse.main([str(folder), "--calibration", "--id", "alpha-claims"]) == 0
    out = capsys.readouterr().out
    assert "Dry run: nothing was sent" in out and "alpha-claims" in out and "control" in out
    assert not (folder / probes.VERDICTS).exists()


def test_send_needs_a_choice_and_one_failure_does_not_stop_the_rest(tmp_path, capsys):
    folder = built(tmp_path)
    drafts = accuse.load_drafts(folder, calibration=True)
    client = FakeClient(fail_for={"1001"})
    assert accuse.calibration(folder, drafts, question=None, everything=False, send=True, client_factory=lambda d: client) == 2
    assert client.calls == []
    assert accuse.calibration(folder, drafts, question="no-such-id", everything=False, send=True, client_factory=lambda d: client) == 2
    waits = []
    assert accuse.calibration(folder, drafts, question=None, everything=True, send=True, client_factory=lambda d: client,
                              sleep=waits.append) == 0
    assert waits == [accuse.PAUSE_SECONDS]                       # one pause between two questions
    assert [c["employee_id"] for c in client.calls] == ["1001", "1002"]
    assert all(c["approved_by_marcel"] is True and c["replace"] is True for c in client.calls)
    verdicts = json.loads((folder / probes.VERDICTS).read_text(encoding="utf-8"))
    assert [v["calibration_id"] for v in verdicts] == ["alpha-claims", "beta-claims"]
    assert "error" in verdicts[0]["answer"] and verdicts[1]["answer"]["correct"] is False and verdicts[1]["control"] is True
    out = capsys.readouterr().out
    assert "NOT SENT" in out and "wrong" in out


def test_a_correct_answer_states_the_matching_entries(tmp_path, capsys):
    folder = built(tmp_path)
    drafts = accuse.load_drafts(folder, calibration=True)
    client = FakeClient()
    assert accuse.calibration(folder, drafts, question="alpha-claims", everything=False, send=True, client_factory=lambda d: client) == 0
    assert len(client.calls) == 1
    assert "CORRECT  2 of 3 cited entries" in capsys.readouterr().out


def test_a_rejected_question_is_not_reported_as_a_verdict():
    draft = {"calibration_id": "q", "name": "Example Person Alpha"}
    line = accuse.verdict_line(draft, {"http_status": 422, "error_code": "DOCUMENTS_NOT_HELD"})
    assert "REJECTED" in line and "no verdict" in line and "wrong" not in line
    assert "wrong" in accuse.verdict_line(draft, {"http_status": 200, "correct": False})
    assert "CORRECT  3 of 4" in accuse.verdict_line(draft, {"http_status": 200, "correct": True, "entries_matched": 3, "entries_cited": 4})


class LimitedOnce(FakeClient):
    def accuse(self, **kwargs):
        if not self.calls:
            self.calls.append(kwargs)
            return {"http_status": 429, "code": "LIMITED", "message": "Per-minute request limit reached; retry in 57 seconds."}
        return super().accuse(**kwargs)


def test_a_rate_limit_answer_is_waited_out_and_asked_once_more(tmp_path, capsys):
    folder = built(tmp_path)
    drafts = accuse.load_drafts(folder, calibration=True)
    client, waits = LimitedOnce(), []
    assert accuse.calibration(folder, drafts, question="alpha-claims", everything=False, send=True,
                              client_factory=lambda d: client, sleep=waits.append) == 0
    assert waits == [59.0] and len(client.calls) == 2
    verdicts = json.loads((folder / probes.VERDICTS).read_text(encoding="utf-8"))
    assert len(verdicts) == 1 and verdicts[0]["answer"]["correct"] is True
    assert accuse.retry_after({"http_status": 200, "correct": False}) is None
    assert accuse.retry_after({"http_status": 429, "message": "slow down"}) == 62.0
