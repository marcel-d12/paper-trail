"""The free-data sanity screen: what the load and the rules already checked, plus what the night showed to matter."""

import gzip
import json

from engine import sanity

GOOD_LOAD = {"checks": {
    "row_counts": {"ledger": {"ok": True}, "rec_staff": {"ok": True}},
    "ledger": {"sums_to_zero": True, "unbalanced_entries": {"count": 0}, "duplicate_entry_line_pairs": 0, "entries_with_more_than_one_date": 0,
               "totals": {"line_count": 4, "first_date": "2026-01-01", "last_date": "2026-01-31"}},
    "trial_balances": {"files": 1, "rows_compared": 3, "difference_count": 0, "footer_difference_count": 0},
    "entry_references": {"documents": [{"distinct_refs": 2, "not_found": []}]}}, "not_testable": [], "load_not_testable": []}
GOOD_RULES = {"signals": [{}], "report": {"dropped_unresolved": 0, "rules": [{"rule": "10_x", "status": "ok", "candidates": 1}],
                                         "roles": {"setup_errors": [], "unmapped": [], "ledger_columns": {"preparer_id": "preparer_id", "approver_id": "approver_id"},
                                                   "entry_roles": [{"role": "supplier_invoice", "entries": 10, "party": 10}, {"role": "payroll", "entries": 10, "party": 0}]}}}


def statuses(rows):
    return {check: status for status, check, _ in rows}


def test_a_clean_load_and_a_clean_rule_run_are_all_ok():
    assert set(statuses(sanity.load_checks(GOOD_LOAD)).values()) == {sanity.OK}
    assert set(statuses(sanity.rule_checks(GOOD_RULES)).values()) == {sanity.OK}


def test_what_is_wrong_is_named():
    load = json.loads(json.dumps(GOOD_LOAD))
    load["checks"]["ledger"]["sums_to_zero"] = False
    load["checks"]["trial_balances"]["difference_count"] = 2
    load["checks"]["row_counts"]["rec_staff"]["ok"] = False
    found = statuses(sanity.load_checks(load))
    assert found["Ledger"] == found["Trial balances"] == found["Row counts"] == sanity.FAIL
    rules = json.loads(json.dumps(GOOD_RULES))
    rules["report"]["rules"] = [{"rule": "10_x", "status": "not testable", "failed": True}, {"rule": "11_y", "status": "not testable"}]
    rules["report"]["roles"]["unmapped"] = ["account role 'inventory'"]
    rules["report"]["roles"]["entry_roles"][0]["party"] = 3
    found = statuses(sanity.rule_checks(rules))
    assert found["Rules that ran"] == sanity.FAIL and found["Role mapping"] == sanity.WARN
    assert found["Rules not testable on this dataset"] == sanity.WARN and found["Counterparty read from the memo"] == sanity.WARN
    assert statuses(sanity.load_checks(None))["Load report"] == sanity.UNTESTED and statuses(sanity.rule_checks(None))["Rules"] == sanity.UNTESTED


def test_shared_names_and_unknown_users_are_counted_from_files(tmp_path):
    staff = {"U1": {"person_id": "U1", "employee_no": "1001", "name": "Example Person One"},
             "U2": {"person_id": "U2", "employee_no": "1002", "name": "Example  person one"},        # the same name, written a little differently
             "U3": {"person_id": "U3", "employee_no": "1003", "name": "Example Person Three"}}
    (tmp_path / "export_inputs.json").write_text(json.dumps({"staff": staff}), encoding="utf-8")
    (tmp_path / "raw").mkdir()
    with gzip.open(tmp_path / "raw" / "ledger__ledger.csv.gz", "wt", encoding="utf-8") as fh:
        fh.write("Entry number,Preparer ID,Approver ID\nTX-1,U1,U3\nTX-2,U9,SYSTEM\nTX-3,U9,\n")
    rows = {check: (status, detail) for status, check, detail in sanity.staff_checks(tmp_path, GOOD_RULES)}
    assert rows["Employees who share a name"][0] == sanity.WARN and "1 name(s) held by 2 employees" in rows["Employees who share a name"][1]
    assert rows["Users on ledger lines"][0] == sanity.WARN and "1 of 3 user IDs" in rows["Users on ledger lines"][1] and "(2 lines)" in rows["Users on ledger lines"][1]
    assert rows["Register of interests"][0] == sanity.UNTESTED


def test_the_whole_screen_runs_on_an_empty_folder_and_says_what_cannot_be_tested(tmp_path):
    results = sanity.run(tmp_path)
    assert {r["status"] for r in results} <= {sanity.OK, sanity.WARN, sanity.UNTESTED}
    assert any(r["check"] == "Load report" and r["status"] == sanity.UNTESTED for r in results)
