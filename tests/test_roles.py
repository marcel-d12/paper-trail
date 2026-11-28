"""The mapping from roles to what a dataset calls things, and what a rule does when a role is missing.

Tiny synthetic inputs only: no dataset values, no database, no network.
"""

import re
from pathlib import Path

from engine import rules

SPEC = rules.load_roles()
RULES = sorted(p for p in rules.RULES_DIR.glob("*.sql") if p.name[:2] not in ("00", "01", "02"))


def account(code, name, entries=10, debit=5, credit=5):
    return {"account_code": code, "name": name, "entries": entries, "debit_lines": debit, "credit_lines": credit}


def test_accounts_are_mapped_by_name_whatever_their_codes_are():
    accounts = [account("1000", "Cash", 900), account("1010", "Payroll bank account", 50), account("2000", "Accounts payable"),
                account("1200", "Accounts receivable"), account("1300", "Inventory"), account("5000", "Cost of goods sold"),
                account("4000", "Product sales"), account("4100", "Service revenue"), account("2100", "Sales tax payable"),
                account("6000", "Wages and salaries"), account("1310", "Stock count variance"), account("2200", "Accrued expenses"),
                account("1500", "Property and equipment"), account("6900", "Bank charges"), account("2300", "Accrued interest payable")]
    rows, unmapped = rules.map_account_roles(accounts, SPEC["account_roles"])
    by_role: dict[str, list[str]] = {}
    for r in rows:
        by_role.setdefault(r["role"], []).append(r["account_code"])
    assert by_role["cash"] == ["1000", "1010"]            # both, the more used one first
    assert by_role["payables"] == ["2000"]                # not the tax or interest payable
    assert by_role["revenue"] == ["4000", "4100"] and by_role["sales_tax"] == ["2100"]
    assert by_role["inventory"] == ["1300"] and by_role["inventory_adjustment"] == ["1310"]
    assert by_role["accrued"] == ["2200"] and by_role["payroll_expense"] == ["6000"]
    assert unmapped == []
    assert "6900" not in {r["account_code"] for r in rows}  # bank charges are no cash account
    assert all("fits the role" in r["evidence"] and "entries" in r["evidence"] for r in rows)


def test_two_accounts_for_one_role_are_both_kept_and_said_so():
    rows, _ = rules.map_account_roles([account("A", "Accounts payable", 5), account("B", "Trade payables", 9)], SPEC["account_roles"])
    payables = [r for r in rows if r["role"] == "payables"]
    assert [r["account_code"] for r in payables] == ["B", "A"]
    assert all("one of 2 accounts" in r["evidence"] for r in payables)


def test_a_role_nothing_fits_is_reported_as_unmapped():
    rows, unmapped = rules.map_account_roles([account("X1", "Zahlungsmittel"), account("X2", "Sonstiges")], SPEC["account_roles"])
    assert rows == [] and "cash" in unmapped and "payables" in unmapped


def test_ledger_columns_are_found_under_other_spellings_and_missing_ones_are_none():
    mapping = rules.map_ledger_columns(["entry_number", "Journal", "description", "created_by_id", "posting_date"], SPEC["ledger_columns"])
    assert mapping["source"] == "Journal" and mapping["memo"] == "description" and mapping["preparer_id"] == "created_by_id"
    assert mapping["approver_id"] is None and mapping["document_number"] is None


def test_record_tables_are_recognised_by_their_columns_not_their_names():
    tables = {
        "rec_people_2025": {"columns": ["person_id", "name", "employee_no", "title", "department", "_file", "_line"], "rows": 40},
        "rec_people_short": {"columns": ["person_id", "name", "_file", "_line"], "rows": 99},
        "rec_vendors": {"columns": ["vendor_id", "vendor_name", "category", "_file", "_line"], "rows": 12},
        "rec_misc": {"columns": ["a", "b"], "rows": 3},
    }
    found = rules.map_record_tables(tables, SPEC["record_tables"])
    assert found["staff"]["table"] == "rec_people_2025"          # more of the wanted columns beats more rows
    assert found["staff"]["alternatives"] == ["rec_people_short"]
    assert found["suppliers"]["table"] == "rec_vendors" and found["suppliers"]["columns"]["name"] == "vendor_name"
    assert found["delegations"] is None and found["disclosures"] is None


def test_entry_number_shape_becomes_a_regular_expression():
    pattern = rules.entry_number_regex("XY-#-#")
    assert re.fullmatch(pattern, "XY-2031-0000042") and not re.fullmatch(pattern, "XY-2031")
    assert re.search(rules.entry_number_regex("#/J"), "see 778/J for the original")


AVAILABLE = {
    "accounts": {"cash", "payables"},
    "records": {"staff"},
    "columns": {"preparer_id"},
    "entry_roles": {"supplier_invoice": {"entries": 100, "party": 97, "inv_ref": 20, "employee": 0},
                    "cash_out": {"entries": 200, "party": 30, "inv_ref": 0, "employee": 0}},
    "tables": {"doc_text"},
}


def test_a_rule_says_what_is_missing_instead_of_finding_nothing():
    assert rules.missing_needs("account:cash, record:staff, role:supplier_invoice, party:supplier_invoice, table:doc_text", AVAILABLE) == []
    missing = rules.missing_needs("account:revenue, record:disclosures, column:approver_id, role:payroll, inv_ref:supplier_invoice, table:nope", AVAILABLE)
    assert len(missing) == 6
    text = "; ".join(missing)
    for words in ("role 'revenue'", "record table fits the role 'disclosures'", "no column for 'approver_id'", "shape of a 'payroll'",
                  "only 20 of 100 'supplier_invoice' entries", "no table 'nope'"):
        assert words in text


def test_a_low_bar_for_payees_among_all_cash_payments():
    assert rules.missing_needs("anyparty:cash_out", AVAILABLE) == []       # 30 of 200 is enough to say payees can be read
    assert rules.missing_needs("party:cash_out", AVAILABLE) != []          # but not enough where every entry must carry one


def test_every_rule_file_declares_its_meaning_and_its_needs_in_known_words():
    known = {"account", "record", "field", "column", "role", "party", "inv_ref", "employee", "anyparty", "table"}
    account_roles, record_roles, column_roles = set(SPEC["account_roles"]), set(SPEC["record_tables"]), set(SPEC["ledger_columns"])
    assert len(RULES) >= 12
    for path in RULES:
        head = rules.header(path.read_text(encoding="utf-8"))
        for field in ("criterion", "exoneration", "kind", "expect", "standard"):
            assert head.get(field), f"{path.name} lacks -- {field}:"
        assert head["kind"] in rules.KINDS
        for token in (head.get("needs", "") + "," + head.get("uses", "")).split(","):
            token = token.strip()
            if not token:
                continue
            kind, _, name = token.partition(":")
            assert kind in known, f"{path.name}: unknown need '{token}'"
            if kind == "account":
                assert name in account_roles, f"{path.name}: unknown account role '{name}'"
            if kind == "record":
                assert name in record_roles, f"{path.name}: unknown record role '{name}'"
            if kind == "column":
                assert name in column_roles, f"{path.name}: unknown ledger column role '{name}'"
            if kind == "field":
                record, _, column = name.partition(".")
                spec = SPEC["record_tables"].get(record, {})
                assert column in {**spec.get("required", {}), **spec.get("optional", {})}, f"{path.name}: unknown record column '{name}'"


def test_no_rule_names_a_source_or_an_account_code_of_one_dataset():
    """Rules speak in roles. A quoted word that looks like a source name or an account code would tie them to one ledger."""
    for path in RULES:
        sql = rules.body(path.read_text(encoding="utf-8"))
        assert not re.search(r"\bsrc\s*(=|in)\s*\(?\s*'", sql), f"{path.name} compares the source with a literal"
        assert not re.search(r"has\((e\.|i\.|b\.)?(dr|cr),\s*'", sql), f"{path.name} names an account code"
        assert "rec_" not in sql, f"{path.name} reads a record table by its dataset name instead of a std_ view"


def test_setup_scripts_read_the_standard_views_only():
    for path in sorted(Path(rules.RULES_DIR).glob("0[012]_*.sql")):
        text = "\n".join(l for l in path.read_text(encoding="utf-8").splitlines() if not l.lstrip().startswith("--"))
        assert "rec_" not in text and " ledger " not in text, f"{path.name} bypasses the standard views"


def test_an_optional_column_of_a_record_table_can_be_required_by_a_rule():
    available = {**AVAILABLE, "record_fields": {"staff": {"person_id", "name", "employee_no"}}}
    assert rules.missing_needs("field:staff.employee_no", available) == []
    assert "no column for 'manager'" in rules.missing_needs("field:staff.manager", available)[0]
    assert "no record table fits the role 'authority'" in rules.missing_needs("field:authority.role", {**available, "records": {"staff"}})[0]
    assert "text documents" in rules.missing_needs("table:doc_text", {**available, "tables": set()})[0]


def test_a_rule_that_stops_itself_is_not_a_failed_rule_but_any_other_database_error_is():
    own = ("Received ClickHouse exception, code: 395, server response: Code: 395. DB::Exception: no second-approval threshold "
           "found in the policy records: while executing 'FUNCTION throwIf(...)'. (FUNCTION_THROW_IF_VALUE_IS_NON_ZERO)")
    foreign = "Received ClickHouse exception, code: 60, server response: Code: 60. DB::Exception: Unknown table expression identifier 'x'. (UNKNOWN_TABLE)"
    assert rules.deliberate(own) and not rules.deliberate(foreign)
    assert rules.plain_error(own) == "no second-approval threshold found in the policy records"
    assert "Unknown table" in rules.plain_error(foreign)


def test_every_rule_has_a_likelihood_ratio_and_every_parameter_it_names_exists():
    from engine.config import load_config

    config = load_config()
    for path in RULES:
        assert path.stem in config["likelihood_ratios"], f"{path.name} has no likelihood ratio in config/engine.json"
    for path in sorted(rules.RULES_DIR.glob("*.sql")):
        text = path.read_text(encoding="utf-8")
        named = set(re.findall(r"\{(\w+):\w+", text))
        if path.name[:2] in ("00", "01", "02"):
            named |= set(re.findall(r"\{([a-z_][a-z0-9_]*)\}", text)) - {"entry_number_regex"}
        assert named <= set(config["rule_parameters"]), f"{path.name} names unknown parameters {sorted(named - set(config['rule_parameters']))}"
