"""The files look like the organisers' practice dataset and are consistent in themselves."""

from __future__ import annotations

import csv
import gzip
import io
import re
from collections import defaultdict
from datetime import datetime

import pytest

from evaluation.tests.helpers import cents, practice_dir, read_record
from evaluation.world import CHART, COLUMNS


def test_ledger_columns_and_formats(ds):
    assert ds.header == COLUMNS
    line_ids = set()
    for row in ds.rows:
        assert re.fullmatch(r"GJ-\d{4}-\d{7}", row["Entry number"])
        assert re.fullmatch(r"JEL-\d{8}", row["Line ID"]) and row["Parent line ID"] == row["Line ID"]
        assert row["Line ID"] not in line_ids
        line_ids.add(row["Line ID"])
        when = datetime.strptime(row["Posting date"], "%m/%d/%Y")
        assert row["Entry number"][3:7] == str(when.year)
        assert bool(row["Debit"]) != bool(row["Credit"])
        assert re.fullmatch(r"\d+\.\d{2}", row["Debit"] or row["Credit"])
        prefix, _, account = row["Account"].partition("Source account ")
        code = next(c for c in CHART if account.startswith(c + " "))
        assert prefix == "" and account == f"{code} {CHART[code]}"
        assert row["Status"] == "posted" and row["Company"] and re.fullmatch(r"[A-Z]{2}\d{2}", row["Company code"])
        assert (row["Preparer"] == "SYSTEM") == (row["Preparer ID"] == "")
        assert bool(row["Approver"]) == bool(row["Approver ID"])
    for lines in ds.entries.values():
        assert [line["Line"] for line in lines] == [str(i + 1) for i in range(len(lines))]
        assert len({(l["Posting date"], l["Source"], l["Document number"], l["Memo"], l["Preparer"], l["Approver"]) for l in lines}) == 1


def test_ledger_header_is_the_practice_header(ds):
    practice = practice_dir()
    if practice is None:
        pytest.skip("practice dataset not on this machine")
    path = next((practice / "raw").glob("*.csv.gz"))
    with gzip.open(path, "rt", encoding="utf-8-sig", newline="") as fh:
        assert next(csv.reader(fh)) == ds.header


def test_every_entry_balances(ds):
    for number, lines in ds.entries.items():
        assert sum(cents(l["Debit"]) for l in lines) == sum(cents(l["Credit"]) for l in lines), number


def test_size_of_the_company(ds):
    assert 3000 <= len(ds.entries) <= 6000
    assert len({(r["Posting date"][6:], r["Posting date"][:2]) for r in ds.rows}) == 13
    assert 40 <= len(ds.staff) <= 60


def test_entry_numbers_run_in_date_order_without_gaps(ds):
    numbers = list(ds.entries)
    assert [int(n[-7:]) for n in numbers] == list(range(1, len(numbers) + 1))
    dates = [ds.posting_date(n) for n in numbers]
    assert dates == sorted(dates)


def test_people_on_the_ledger_are_in_the_staff_directory(ds):
    names = {p["Person ID"]: p["Name"] for p in ds.staff}
    for row in ds.rows:
        for name, pid in ((row["Preparer"], row["Preparer ID"]), (row["Approver"], row["Approver ID"])):
            if pid:
                assert names.get(pid) == name


def test_trial_balances_reconcile_to_the_ledger(ds):
    first = next(iter(ds.entries))
    opening: dict[str, int] = defaultdict(int)
    moves: dict[str, dict[str, list[int]]] = defaultdict(lambda: defaultdict(lambda: [0, 0]))
    for row in ds.rows:
        account = row["Account"].removeprefix("Source account ")
        if row["Entry number"] == first:
            opening[account] += cents(row["Debit"]) - cents(row["Credit"])
        else:
            cell = moves[row["Posting date"][6:] + "-" + row["Posting date"][:2]][account]
            cell[0] += cents(row["Debit"])
            cell[1] += cents(row["Credit"])
    files = sorted((ds.dir / "records" / "trial_balance").glob("*.csv"))
    assert len(files) == 14
    for path in files:
        meta, header, rows, footer = read_record(path)
        assert header == ["Account", "Opening balance", "Debits", "Credits", "Closing balance"]
        tag = next(value for key, value in meta if key == "Period")
        months = sorted(m for m in moves if m.startswith(tag))
        before = sorted(m for m in moves if m < tag and not m.startswith(tag))
        expected: dict[str, list[int]] = defaultdict(lambda: [0, 0, 0])
        for account, value in opening.items():
            expected[account][0] += value
        for month in before:
            for account, (debit, credit) in moves[month].items():
                expected[account][0] += debit - credit
        for month in months:
            for account, (debit, credit) in moves[month].items():
                expected[account][1] += debit
                expected[account][2] += credit
        assert {r[0] for r in rows} == set(expected), path.name
        for account, start, debit, credit, closing in rows:
            want = expected[account]
            assert [cents(start), cents(debit), cents(credit)] == want, (path.name, account)
            assert cents(closing) == want[0] + want[1] - want[2], (path.name, account)
        totals = {key: cents(value) for key, value in footer}
        assert totals["Total debits"] == totals["Total credits"] == sum(v[1] for v in expected.values())
        assert totals["Net of closing balances"] == 0


def test_index_lists_every_record_file(ds):
    records = ds.dir / "records"
    rows = list(csv.DictReader(io.StringIO((records / "index.csv").read_text(encoding="utf-8"), newline="")))
    on_disk = {p.relative_to(records).as_posix() for p in records.rglob("*") if p.is_file()} - {"index.csv"}
    assert {r["path"] for r in rows} == on_disk
    assert list(rows[0]) == ["path", "kind", "subject ids", "title"]
    for kind in ("access_rights", "authority_matrix", "chart_of_accounts", "delegations", "disclosures", "policy",
                 "trial_balance", "company"):
        assert any(r["kind"] == kind for r in rows), kind


def test_record_headers_are_the_practice_headers(ds):
    practice = practice_dir()
    if practice is None:
        pytest.skip("practice dataset not on this machine")
    for relative in ("company/staff-directory.csv", "company/supplier-list.csv", "company/customer-list.csv",
                     "authority_matrix/all.csv", "access_rights/all.csv", "delegations/all.csv", "disclosures/all.csv",
                     "chart_of_accounts/all.csv", "opening_items/all.csv", "trial_balance/2025-01.csv"):
        ours, theirs = read_record(ds.dir / "records" / relative), read_record(practice / "records" / relative)
        assert ours[1] == theirs[1], relative
        assert [key for key, *_ in ours[0]][:2] == [key for key, *_ in theirs[0]][:2] == ["Record", "Source"], relative


def test_records_parse_with_the_pipeline_parser(ds):
    parse = pytest.importorskip("engine.parse")
    for path in sorted((ds.dir / "records").rglob("*.csv")):
        if path.name == "index.csv":
            continue
        parsed = parse.parse_record_csv(path.read_text(encoding="utf-8-sig"))
        assert parsed.meta and parsed.header and parsed.rows, path
    chart = {code: name for code, name in CHART.items()}
    for row in ds.rows[:400]:
        prefix, code, name = parse.split_account(row["Account"], chart)
        assert prefix == "Source account" and chart[code] == name
