"""The whole rule set against a database that holds only a ledger and a staff list.

Sunday's data "can contain many things": a record the practice case had may be missing. A rule may then say that it
cannot be tested, with the reason in plain words, or that it cannot use one exoneration source. It must never end in
a database error, and the run must never stop.

This test talks to ClickHouse (it creates and drops its own small database) and to nothing else. It is skipped when
no ClickHouse is configured or reachable, or when PT_OFFLINE=1 is set. All values are invented.
"""

from __future__ import annotations

import os
import uuid

import pytest

from engine import rules
from engine.env import env

HEADER = ["entry_number", "line", "posting_date", "source", "document_number", "memo", "account", "debit", "credit",
          "preparer", "approver", "preparer_id", "approver_id"]
ACCOUNTS = {"1000": "Cash", "2000": "Accounts payable", "1200": "Accounts receivable", "4000": "Product sales",
            "6000": "Wages and salaries", "6100": "Repairs and maintenance", "1500": "Property and equipment",
            "1300": "Inventory"}


def entries() -> list[tuple]:
    """A few months of an invented company: supplier invoices and payments, payroll, a sale, a journal."""
    out: list[tuple] = []
    number = 0

    def post(date, source, document, memo, debit_account, credit_account, amount, preparer="U1", approver=""):
        nonlocal number
        number += 1
        entry = f"JE-{number:05d}"
        out.append((entry, 1, date, source, document, memo, debit_account, amount, 0.0, preparer, approver))
        out.append((entry, 2, date, source, document, memo, credit_account, 0.0, amount, preparer, approver))

    for month in range(1, 7):
        for k in range(1, 5):
            ref = f"R{month}{k}"
            post(f"2031-{month:02d}-0{k}", "Purchases", ref, f"Supplier Alpha inv {ref}", "6100", "2000", 100.0 * k + month)
            post(f"2031-{month:02d}-2{k}", "Payments", f"P{ref}", f"AP pymt - Supplier Alpha inv {ref}", "2000", "1000", 100.0 * k + month)
        for employee in ("9001", "9002", "9003"):
            post(f"2031-{month:02d}-25", "Pay", f"PS-{month}-{employee}", f"Payroll 2031-{month:02d} employee {employee}", "6000", "1000",
                 2000.0, preparer="SYSTEM")
        post(f"2031-{month:02d}-15", "Billing", f"INV-{month}", f"Customer Beta inv INV-{month}", "1200", "4000", 900.0 + month)
        post(f"2031-{month:02d}-28", "Receipts", f"RC-{month}", "Deposit - Customer Beta", "1000", "1200", 900.0 + month)
    post("2031-06-30", "Journal", "none", "Reclass per review", "1500", "6100", 5000.0, approver="U2")
    return out


@pytest.fixture(scope="module")
def minimal(tmp_path_factory):
    if os.environ.get("PT_OFFLINE") == "1" or not env("CLICKHOUSE_HOST"):
        pytest.skip("no ClickHouse configured (or PT_OFFLINE=1)")
    try:
        from engine.db import client, database_name

        db = client()
        db.query("select 1")
    except Exception as error:  # no network at the venue must not fail the suite
        pytest.skip(f"ClickHouse not reachable: {type(error).__name__}")
    name = f"ptest_minimal_{uuid.uuid4().hex[:8]}"
    folder = tmp_path_factory.mktemp("data") / name
    (folder / "raw").mkdir(parents=True)
    database = database_name(name)
    rows = entries()
    lines = [",".join(HEADER)]
    table = []
    for i, (entry, line, date, source, document, memo, account, debit, credit, preparer, approver) in enumerate(rows, start=2):
        label = f"{account} {ACCOUNTS[account]}"
        lines.append(",".join([entry, str(line), date, source, document, memo, label, f"{debit:.2f}", f"{credit:.2f}",
                               preparer, approver, preparer, approver]))
        table.append([entry, str(line), date, source, document, memo, label, f"{debit:.2f}", f"{credit:.2f}", preparer, approver,
                      preparer, approver, date, debit, credit, debit - credit, line, account, ACCOUNTS[account], i])
    (folder / "raw" / "ledger.csv").write_text("\n".join(lines) + "\n", encoding="utf-8")
    db.command(f"create database {database}")
    try:
        strings = ", ".join(f"`{c}` String" for c in HEADER)
        db.command(f"create table {database}.ledger ({strings}, posting_date_d Nullable(Date), debit_d Decimal(18,2), credit_d Decimal(18,2), "
                   "amount Decimal(18,2), line_no UInt32, account_code String, account_name String, _line UInt32) "
                   "engine = MergeTree order by (entry_number, line_no)")
        from datetime import date as day
        from decimal import Decimal

        db.insert(f"{database}.ledger",
                  [r[:13] + [day.fromisoformat(r[13]), Decimal(str(r[14])), Decimal(str(r[15])), Decimal(str(r[16])), r[17], r[18], r[19], r[20]]
                   for r in table],
                  column_names=HEADER + ["posting_date_d", "debit_d", "credit_d", "amount", "line_no", "account_code", "account_name", "_line"])
        db.command(f"create table {database}.rec_staff (person_id String, name String, _file String, _line UInt32) engine = MergeTree order by person_id")
        db.insert(f"{database}.rec_staff", [["U1", "Example Person One", "staff.csv", 2], ["U2", "Example Person Two", "staff.csv", 3]],
                  column_names=["person_id", "name", "_file", "_line"])
        yield rules.run(folder)
    finally:
        db.command(f"drop database if exists {database}")


def test_no_rule_ends_in_a_database_error(minimal):
    report = minimal["report"]
    assert report["roles"]["setup_errors"] == []
    failed = {r["rule"]: r.get("error") for r in report["rules"] if r.get("failed")}
    assert failed == {}, f"rules that failed instead of degrading: {failed}"
    assert {r["status"] for r in report["rules"]} <= {"ok", "not testable"}
    assert len(report["rules"]) == len(list(rules.RULES_DIR.glob("[1-9]*.sql")))


def test_a_missing_record_is_named_in_plain_words(minimal):
    by_rule = {r["rule"]: r for r in minimal["report"]["rules"]}
    for rule in by_rule.values():
        if rule["status"] == "not testable":
            assert rule["error"].startswith("not testable: ") and "DB::Exception" not in rule["error"] and "Code:" not in rule["error"], rule
    assert "no record table fits the role 'suppliers'" in by_rule["12_payee_not_in_master"]["error"]
    assert "authority" in by_rule["27_split_orders_cluster"]["error"]
    assert "no column for 'manager'" in by_rule["54_payroll_without_reporting_line"]["error"]
    assert "text of free documents" in " ".join(minimal["report"]["roles"]["unmapped"])


def test_rules_that_need_only_the_ledger_still_run(minimal):
    by_rule = {r["rule"]: r for r in minimal["report"]["rules"]}
    for rule in ("21_duplicate_payment", "25_supplier_paid_within_days", "51_payroll_gap", "61_expense_moved_to_fixed_assets"):
        assert by_rule[rule]["status"] == "ok", by_rule[rule]
    moved = [s for s in minimal["signals"] if s["rule"] == "61_expense_moved_to_fixed_assets"]
    assert len(moved) == 1 and moved[0]["amount"] == 5000.0 and moved[0]["user_id"] == "U1"
    assert "JE-" in moved[0]["quote"] and moved[0]["line"] > 1          # the signal cites its ledger line
