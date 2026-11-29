"""Layer A: run the free rules (one SQL file per criterion) and collect candidate signals.

A rule produces candidates and priorities, never verdicts. Every rule file is
one SELECT that returns the same columns:

    entry_number, user_id, amount, subject, subject_type, detail, exonerated (0/1), exoneration

``subject`` is what the case is about (a supplier, a payee, a customer, an
employee, a site or a process): the case is the unit, not the person. The
meaning of a rule is in its header comments (``-- criterion:``,
``-- exoneration:``, ``-- kind:``, ``-- expect:``, ``-- standard:``). Numbers a
rule needs come from ``config/engine.json`` as named query parameters.

Nothing in a rule names what one dataset happens to call things. Before the
rules run, the setup measures a mapping from roles to this dataset's words
(``config/roles.json`` holds the generic spellings):

* ledger columns (source, memo, document number, preparer, approver) -> view ``ledger_std``
* record tables (staff, suppliers, customers, authority matrix, delegations,
  disclosures, chart of accounts) -> views ``std_<role>``
* accounts (cash, payables, receivables, inventory, ...) from the account names -> ``account_roles``
* every ledger entry gets a role from the accounts it debits and credits
  (supplier invoice, supplier payment, customer invoice, payroll, ...), so no
  rule depends on what a source is called -> ``entries.role``

A rule lists what it needs in ``-- needs:``; if a role is not mapped the rule is
reported as "not testable: <what is missing>" instead of failing or silently
finding nothing. The mapping and its evidence are part of the report. What only
its exoneration test would need goes under ``-- uses:``: the rule still runs and
says which exoneration source it could not use. A rule that ends in a database
error is a defect of the rule, not a property of the data: it is reported with
``failed`` set, and a test runs the whole rule set against a database that has
only a ledger and a staff list to keep that from happening.

Kinds under ``needs`` and ``uses``: ``account:<role>``, ``record:<role>``,
``field:<record>.<column>`` (an optional column of a record table),
``column:<ledger column>``, ``role:<entry role>``, ``party:``/``inv_ref:``/
``employee:``/``anyparty:<entry role>`` (read from the memo), ``table:<name>``.

Every signal is tied to its source: the physical line of the entry in the
ledger file and that line's text, read from the file by code. A signal whose
line does not resolve is dropped and counted.

Usage: uv run python -m engine.rules data/practice [--profile]
"""

from __future__ import annotations

import json
import time
import re
import sys
from pathlib import Path

from engine.config import load_config
from engine.db import client, database_name, query
from engine.load import find_ledger, open_text

ROOT = Path(__file__).resolve().parent.parent
RULES_DIR = ROOT / "rules"
ROLES_FILE = ROOT / "config" / "roles.json"
COLUMNS = ["entry_number", "user_id", "amount", "subject", "subject_type", "detail", "exonerated", "exoneration"]
SUBJECT_TYPES = {"supplier", "payee", "customer", "employee", "site", "process"}
KINDS = {"cash_out", "profit_overstated", "control_breach"}
PARSE_RATE_MIN = 0.5  # a field parsed from the memo counts as available if at least half the entries of a role carry it
TABLE_REASONS = {  # derived tables and what the data must offer for them to exist
    "doc_text": "this dataset has no text documents among its free records (table 'doc_text')",
    "policy_values": "no figures could be read from policy records (they need the text of the free documents)",
}


# ---- pure helpers (tested without a database) ----------------------------------------

def header(sql: str) -> dict[str, str]:
    return {m.group(1): m.group(2).strip() for m in re.finditer(r"^--\s*(\w+):\s*(.+)$", sql, re.M)}


def body(sql: str) -> str:
    """A rule file is one SELECT; only comment lines are removed (a ';' may occur inside its strings)."""
    return "\n".join(line for line in sql.splitlines() if not line.lstrip().startswith("--")).strip().rstrip(";")


def statements(sql: str) -> list[str]:
    text = "\n".join(line for line in sql.splitlines() if not line.lstrip().startswith("--"))
    return [s.strip() for s in text.split(";") if s.strip()]


def used_parameters(sql: str, parameters: dict) -> dict:
    """Only the parameters a rule names are sent with it."""
    names = set(re.findall(r"\{(\w+):\w+", sql))
    return {k: v for k, v in parameters.items() if k in names}


def load_roles(path: Path = ROLES_FILE) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def pick_column(available: list[str], spellings: list[str]) -> str | None:
    """The first accepted spelling that exists; column names are compared lower-case."""
    lowered = {c.lower(): c for c in available}
    for spelling in spellings:
        if spelling in lowered:
            return lowered[spelling]
    return None


def map_ledger_columns(available: list[str], spec: dict[str, list[str]]) -> dict[str, str | None]:
    return {role: pick_column(available, spellings) for role, spellings in spec.items()}


def map_record_tables(tables: dict[str, dict], spec: dict[str, dict]) -> dict[str, dict | None]:
    """For each record role the table whose columns fit, with the column mapping.

    ``tables`` is ``{table: {"columns": [...], "rows": n}}``. A table fits if every
    required column has an accepted spelling. Of several fitting tables the one
    with the most optional columns, then the most rows, is taken; the others are
    listed as alternatives so a wrong pick is visible.
    """
    out: dict[str, dict | None] = {}
    for role, want in spec.items():
        fits = []
        for table, info in tables.items():
            required = {r: pick_column(info["columns"], s) for r, s in want["required"].items()}
            if any(v is None for v in required.values()):
                continue
            optional = {r: pick_column(info["columns"], s) for r, s in want.get("optional", {}).items()}
            fits.append((sum(v is not None for v in optional.values()), info.get("rows", 0), table, {**required, **optional}))
        if not fits:
            out[role] = None
            continue
        fits.sort(key=lambda f: (-f[0], -f[1], f[2]))
        best = fits[0]
        out[role] = {"table": best[2], "columns": best[3], "rows": best[1], "alternatives": [f[2] for f in fits[1:]]}
    return out


def map_account_roles(accounts: list[dict], spec: dict[str, dict]) -> tuple[list[dict], list[str]]:
    """Accounts per role from their names, with the usage as evidence.

    ``accounts`` rows carry ``account_code``, ``name``, ``entries``, ``debit_lines``
    and ``credit_lines``. An account takes the first role whose pattern its name
    matches (roles are tried in the order of the spec); several accounts may share
    a role. Returns the mapping rows and the roles nothing matched.
    """
    rows: list[dict] = []
    taken: set[str] = set()
    unmapped: list[str] = []
    for role, pattern in spec.items():
        include = re.compile(pattern["include"], re.I)
        exclude = re.compile(pattern["exclude"], re.I) if pattern.get("exclude") else None
        found = []
        for a in accounts:
            name = (a.get("name") or "").strip()
            if a["account_code"] in taken or not name or not include.search(name) or (exclude and exclude.search(name)):
                continue
            found.append(a)
        if not found:
            if not pattern.get("optional"):
                unmapped.append(role)
            continue
        for a in sorted(found, key=lambda a: -int(a.get("entries") or 0)):
            taken.add(a["account_code"])
            note = "" if len(found) == 1 else f"; one of {len(found)} accounts with this role"
            rows.append({
                "role": role, "account_code": a["account_code"], "name": a["name"], "entries": int(a.get("entries") or 0),
                "evidence": f"name '{a['name']}' fits the role; used in {int(a.get('entries') or 0)} entries "
                            f"({int(a.get('debit_lines') or 0)} debit lines, {int(a.get('credit_lines') or 0)} credit lines){note}",
            })
    return rows, unmapped


def entry_number_regex(shape: str) -> str:
    """A regular expression for entry numbers from their shape ('#' stands for a run of digits)."""
    return "".join("[0-9]+" if part == "#" else re.escape(part) for part in re.split(r"(#)", shape) if part)


def missing_needs(needs: str, available: dict) -> list[str]:
    """What a rule lists under ``-- needs:`` and this dataset does not offer, in plain words."""
    missing = []
    for token in [t.strip() for t in needs.split(",") if t.strip()]:
        kind, _, name = token.partition(":")
        if kind == "account" and name not in available["accounts"]:
            missing.append(f"no account is mapped to the role '{name}'")
        elif kind == "record" and name not in available["records"]:
            missing.append(f"no record table fits the role '{name}'")
        elif kind == "column" and name not in available["columns"]:
            missing.append(f"the ledger has no column for '{name}'")
        elif kind == "role" and not available["entry_roles"].get(name, {}).get("entries"):
            missing.append(f"no ledger entry has the shape of a '{name}'")
        elif kind in ("party", "inv_ref", "employee", "anyparty"):
            field = "party" if kind == "anyparty" else kind
            stats = available["entry_roles"].get(name, {})
            share = (stats.get(field, 0) / stats["entries"]) if stats.get("entries") else 0.0
            if share < (0.05 if kind == "anyparty" else PARSE_RATE_MIN):
                kind = field
                missing.append(f"'{kind}' could be read from the memo of only {stats.get(kind, 0)} of "
                               f"{stats.get('entries', 0)} '{name}' entries")
        elif kind == "field":
            record, _, column = name.partition(".")
            if column not in available.get("record_fields", {}).get(record, set()):
                missing.append(f"the record table for '{record}' has no column for '{column}'"
                               if record in available["records"] else f"no record table fits the role '{record}'")
        elif kind == "table" and name not in available["tables"]:
            missing.append(TABLE_REASONS.get(name, f"this dataset has no table '{name}'"))
    return missing


def deliberate(error: str) -> bool:
    """True if a rule stopped itself with a stated reason (``throwIf``), false for any other database error."""
    return "Code: 395" in error or "FUNCTION_THROW_IF_VALUE_IS_NON_ZERO" in error


def plain_error(error: str) -> str:
    """The first line of an error; for a rule's own ``throwIf`` only the stated reason."""
    first = str(error).splitlines()[0] if str(error) else ""
    if deliberate(first):
        match = re.search(r"DB::Exception: (.+?)(?:: while |: In scope |\. \(FUNCTION_THROW_IF|$)", first)
        if match:
            return match.group(1).strip()
    return first[:300]


# ---- ledger lines as sources ---------------------------------------------------------

def read_physical_lines(path: Path, wanted: set[int]) -> dict[int, str]:
    """The text of the wanted physical lines (1-based, as the CSV reader counted them)."""
    found: dict[int, str] = {}
    if not wanted:
        return found
    last = max(wanted)
    with open_text(path) as fh:
        for number, line in enumerate(fh, start=1):
            if number in wanted:
                found[number] = line.rstrip("\r\n")
            if number >= last:
                break
    return found


def attach_sources(signals: list[dict], dataset_dir: Path) -> tuple[list[dict], int]:
    """Give every signal its ledger line and verbatim text; drop the ones that do not resolve."""
    ledger = find_ledger(dataset_dir)
    if ledger is None:
        return [], len(signals)
    lines = read_physical_lines(ledger, {int(s["line"]) for s in signals if s.get("line")})
    kept, dropped = [], 0
    for s in signals:
        text = lines.get(int(s["line"] or 0))
        if text is None or s["entry_number"] not in text:
            dropped += 1
            continue
        kept.append({**s, "line": int(s["line"]), "quote": text, "source_file": str(ledger.relative_to(dataset_dir))})
    return kept, dropped


# ---- setup: measure what this dataset calls things -----------------------------------

def _q(name: str) -> str:
    return "`" + name.replace("`", "") + "`"


def setup(config: dict) -> dict:
    """Build the standard views, the role tables and ``entries``. Returns the mapping with its evidence."""
    spec = load_roles()
    db = client()
    roles: dict = {"unmapped": [], "setup_errors": []}

    columns: dict[str, list[str]] = {}
    for r in query("select table, name from system.columns where database = currentDatabase() order by table, position"):
        columns.setdefault(r["table"], []).append(r["name"])
    rows = {r["name"]: int(r["total_rows"] or 0)
            for r in query("select name, total_rows from system.tables where database = currentDatabase()")}

    # 1. ledger columns
    ledger_map = map_ledger_columns(columns.get("ledger", []), spec["ledger_columns"])
    roles["ledger_columns"] = ledger_map
    typed = ["posting_date_d", "debit_d", "credit_d", "amount", "account_code", "account_name", "_line"]
    select = [f"{_q(col)} as {role}" if col else f"'' as {role}" for role, col in ledger_map.items()]
    select += [f"{_q(c)} as {c}" for c in typed if c in columns.get("ledger", [])]
    db.command("drop view if exists ledger_std")
    db.command(f"create view ledger_std as select {', '.join(select)} from ledger")
    optional = set(spec.get("optional_ledger_columns", []))   # e.g. a counterparty column: most ledgers carry it in the memo
    roles["unmapped"] += [f"ledger column '{role}'" for role, col in ledger_map.items() if col is None and role not in optional]

    # 2. record tables
    record_tables = {t: {"columns": c, "rows": rows.get(t, 0)} for t, c in columns.items() if t.startswith("rec_")}
    record_map = map_record_tables(record_tables, spec["record_tables"])
    roles["records"] = record_map
    for role, found in record_map.items():
        db.command(f"drop view if exists std_{role}")
        if not found:  # an empty stand-in keeps the dependent tables buildable; the role still counts as missing
            roles["unmapped"].append(f"record table '{role}'")
            names = list(spec["record_tables"][role]["required"]) + list(spec["record_tables"][role].get("optional", {}))
            db.command(f"create view std_{role} as select {', '.join(chr(39) * 2 + ' as ' + n for n in names)}, "
                       "'' as _file, toUInt32(0) as _line where 0")
            continue
        cols = [f"{_q(col)} as {name}" if col else f"'' as {name}" for name, col in found["columns"].items()]
        for extra in ("_file", "_line"):
            cols.append(f"{_q(extra)} as {extra}" if extra in columns[found["table"]] else f"{'0' if extra == '_line' else chr(39) * 2} as {extra}")
        db.command(f"create view std_{role} as select {', '.join(cols)} from {_q(found['table'])}")

    # 3a. the text of the free documents under one name, empty if this dataset has none
    db.command("drop view if exists free_docs")
    if {"file", "line_no", "text"} <= set(columns.get("doc_text", [])):
        db.command("create view free_docs as select file, toUInt32(line_no) as line_no, text from doc_text")
    else:
        roles["unmapped"].append("text of free documents (doc_text)")
        db.command("create view free_docs as select '' as file, toUInt32(0) as line_no, '' as text where 0")

    # 3. every free record as searchable text (for "is this payee named anywhere in the company's own records")
    db.command("drop table if exists free_text")
    db.command("create table free_text (file String, line UInt32, text String) engine = MergeTree order by (file, line)")
    skip = {(record_map.get("disclosures") or {}).get("table")}
    db.command("insert into free_text select file, line_no, text from free_docs")
    if "rec_meta" in columns:
        db.command("insert into free_text select file, toUInt32(line), concat(key, ' ', value) from rec_meta")
    for table, info in record_tables.items():
        cols = info["columns"]
        if table in skip or table in ("rec_meta", "rec_footer", "rec_index") or "_file" not in cols or "_line" not in cols:
            continue
        text = ", ' ', ".join(f"toString({_q(c)})" for c in cols if not c.startswith("_"))
        db.command(f"insert into free_text select _file, toUInt32(_line), concat({text}) from {_q(table)}")

    # 4. base tables (00 scripts), 5. account roles, 6. entry roles (01 scripts)
    shape = query("select replaceRegexpAll(entry_number, '[0-9]+', '#') as s, count() as n from ledger_std group by s order by n desc limit 1")
    substitutions = {"entry_number_regex": entry_number_regex(shape[0]["s"]).replace("\\", "\\\\") if shape else "[0-9]+",
                     **{k: str(v) for k, v in config["rule_parameters"].items()}}

    def run_scripts(prefix: str) -> None:
        for path in sorted(RULES_DIR.glob(f"{prefix}_*.sql")):
            text = path.read_text(encoding="utf-8")
            for key, value in substitutions.items():
                text = text.replace("{" + key + "}", value)
            for statement in statements(text):
                try:
                    db.command(statement)
                except Exception as error:  # one missing record must not stop the others
                    roles["setup_errors"].append(f"{path.name}: {str(error).splitlines()[0][:220]}")

    run_scripts("00")
    accounts = query(
        "select l.account_code as account_code, any(l.account_name) as name, uniqExact(l.entry_number) as entries, "
        "countIf(l.amount > 0) as debit_lines, countIf(l.amount < 0) as credit_lines from ledger_std l group by l.account_code")
    if record_map.get("chart"):  # the chart's own name wins over the name split from the ledger label
        chart = {r["account"]: r["name"] for r in query("select account, name from std_chart")}
        for a in accounts:
            a["name"] = chart.get(a["account_code"], a["name"])
    account_rows, unmapped = map_account_roles(accounts, spec["account_roles"])
    roles["accounts"] = account_rows
    roles["unmapped"] += [f"account role '{r}'" for r in unmapped]
    db.command("drop table if exists account_roles")
    db.command("create table account_roles (role String, account_code String, name String, entries UInt64, evidence String) "
               "engine = MergeTree order by (role, account_code)")
    if account_rows:
        db.insert("account_roles", [[r["role"], r["account_code"], r["name"], r["entries"], r["evidence"]] for r in account_rows],
                  column_names=["role", "account_code", "name", "entries", "evidence"])
    run_scripts("01")
    run_scripts("02")  # statistics over the shaped entries that several rules share

    try:
        roles["entry_roles"] = query(
            "select role, count() as entries, countIf(party != '') as party, countIf(inv_ref != '') as inv_ref, "
            "countIf(employee_no != '') as employee, uniqExact(src) as sources, any(memo) as example "
            "from entries group by role order by entries desc")
        roles["sources"] = query("select * from source_roles order by entries desc")
    except Exception as error:
        roles["entry_roles"], roles["sources"] = [], []
        roles["setup_errors"].append(f"entries: {str(error).splitlines()[0][:220]}")
    roles["tables"] = sorted(r["name"] for r in query("select name from system.tables where database = currentDatabase()"))
    return roles


def availability(roles: dict) -> dict:
    return {
        "accounts": {r["role"] for r in roles.get("accounts", [])},
        "records": {role for role, found in roles.get("records", {}).items() if found},
        "record_fields": {role: {name for name, col in found["columns"].items() if col}
                          for role, found in roles.get("records", {}).items() if found},
        "columns": {role for role, col in roles.get("ledger_columns", {}).items() if col},
        "entry_roles": {r["role"]: r for r in roles.get("entry_roles", [])},
        "tables": set(roles.get("tables", [])),
    }


# ---- running the rules ---------------------------------------------------------------

RETRY_PAUSE_SECONDS = 5


def database_failed(report: dict) -> bool:
    """True if not one rule ran and at least one of them broke on the database itself (not on a missing input). That is
    what a passing fault of the database looks like: seen once in the night before the final, when the shaped entries
    were not there for one run of thirty and every rule answered "unknown table". It is no finding about the data."""
    rules = report.get("rules") or []
    return bool(rules) and not any(r.get("status") == "ok" for r in rules) and any(r.get("failed") for r in rules)


def run(dataset_dir: Path) -> dict:
    """Run every rule and write ``signals.json``. If the database lets every rule down, the run is tried once more after a
    short pause; if it fails again, nothing is written: a signals file from an earlier good run is worth more than an
    empty one, and an empty queue must never be mistaken for "nothing found"."""
    result = _run_once(dataset_dir)
    if database_failed(result["report"]):
        time.sleep(RETRY_PAUSE_SECONDS)
        result = _run_once(dataset_dir)
        if database_failed(result["report"]):
            first = next((r.get("error") for r in result["report"]["rules"] if r.get("failed")), "")
            raise RuntimeError("no rule could run on the database, twice in a row; signals.json was left as it was. "
                               f"First error: {str(first)[:300]}")
    out = dataset_dir / "signals.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, indent=1, ensure_ascii=False, default=str), encoding="utf-8")
    return result


def _run_once(dataset_dir: Path) -> dict:
    database = database_name(dataset_dir.name)
    config = load_config()
    client().command(f"use {database}")
    roles = setup(config)
    available = availability(roles)
    report: dict = {"dataset": dataset_dir.name, "roles": {k: v for k, v in roles.items() if k != "tables"}, "rules": []}
    signals: list[dict] = []
    for path in sorted(RULES_DIR.glob("*.sql")):
        if path.name[:2] in ("00", "01", "02"):
            continue
        sql = path.read_text(encoding="utf-8")
        meta = {"rule": path.stem, **header(sql)}
        try:
            if meta.get("kind") not in KINDS:
                raise ValueError(f"rule needs a '-- kind:' header out of {sorted(KINDS)}")
            missing = missing_needs(meta.get("needs", ""), available)
            if missing:
                meta.update(status="not testable", error="not testable: " + "; ".join(missing))
                report["rules"].append(meta)
                continue
            wrapped = (f"select r.*, e.first_line as line, e.amt as entry_amount from ({body(sql)}) as r "
                       "left join entries as e on e.entry_number = r.entry_number")
            rows = query(wrapped, parameters=used_parameters(sql, config["rule_parameters"]))
            lacking = [c for c in COLUMNS if rows and c not in rows[0]]
            if lacking:
                raise ValueError(f"rule must return {COLUMNS}; missing {lacking}")
            bad = {r["subject_type"] for r in rows} - SUBJECT_TYPES
            if bad:
                raise ValueError(f"unknown subject_type {sorted(bad)}")
            limit = int(config.get("export", {}).get("max_signals_per_rule", 0) or 0)
            if limit and len(rows) > limit:     # a rule that flags this much does not discriminate here: keep the largest open ones
                meta["capped"] = f"{len(rows)} rows returned, the {limit} largest kept (open ones first)"
                rows = sorted(rows, key=lambda r: (int(r["exonerated"] or 0), -abs(float(r["amount"] or 0)), str(r["entry_number"])))[:limit]
            untested = missing_needs(meta.get("uses", ""), available)  # records the exoneration test would need
            if untested:
                meta["exoneration_limited"] = "; ".join(untested)
            for row in rows:
                for text in ("detail", "exoneration", "subject"):   # a NULL from an empty base must not break the run file
                    if row[text] is None:
                        row[text] = "" if text == "subject" else "not stated by the rule (a figure it needs is missing in this dataset)"
                        meta["null_text"] = meta.get("null_text", 0) + 1
                if untested and not row["exonerated"]:
                    row["exoneration"] = f"{row['exoneration']} (exoneration not fully testable: {'; '.join(untested)})"
                signals.append({"rule": path.stem, **{c: row[c] for c in COLUMNS}, "line": row["line"],
                                "entry_amount": row["entry_amount"]})
            if any(r["exonerated"] is None for r in rows):
                raise ValueError("rule returned an undefined exoneration flag (NULL)")
            meta.update(status="ok", candidates=len(rows), exonerated=sum(1 for r in rows if r["exonerated"]))
        except Exception as error:  # the run goes on; a database error that the rule did not raise itself is a defect
            meta.update(status="not testable", error="not testable: " + plain_error(str(error)))
            if not deliberate(str(error)):
                meta["failed"] = True
        report["rules"].append(meta)
    for s in signals:
        s["amount"] = float(s["amount"] or 0)
        s["entry_amount"] = float(s["entry_amount"] or 0)
        s["exonerated"] = int(s["exonerated"] or 0)
    signals, dropped = attach_sources(signals, dataset_dir)
    report["dropped_unresolved"] = dropped
    for rule in report["rules"]:
        if rule.get("status") == "ok":
            mine = [s for s in signals if s["rule"] == rule["rule"]]
            rule.update(candidates=len(mine), exonerated=sum(s["exonerated"] for s in mine),
                        open=sum(1 for s in mine if not s["exonerated"]),
                        cases=len({s["subject"] for s in mine}),
                        open_cases=len({s["subject"] for s in mine if not s["exonerated"]}))
    return {"report": report, "signals": signals}


def roles_text(roles: dict) -> str:
    lines = ["ledger columns: " + ", ".join(f"{role}={col or 'MISSING'}" for role, col in roles.get("ledger_columns", {}).items())]
    lines.append("record tables:")
    for role, found in roles.get("records", {}).items():
        lines.append(f"  {role:<12} " + (f"{found['table']} ({found['rows']} rows)" + (f"; also fits: {', '.join(found['alternatives'])}" if found["alternatives"] else "")
                                         if found else "MISSING"))
    lines.append("account roles:")
    for r in roles.get("accounts", []):
        lines.append(f"  {r['role']:<21} {r['account_code']:<22} {r['evidence']}")
    lines.append("entry roles (from the accounts an entry debits and credits):")
    for r in roles.get("entry_roles", []):
        lines.append(f"  {r['role']:<18} {r['entries']:>8} entries  party {r['party']:>8}  invoice ref {r['inv_ref']:>8}  employee {r['employee']:>8}  e.g. {str(r['example'])[:60]}")
    lines.append("sources and what they mostly carry:")
    for r in roles.get("sources", []):
        lines.append(f"  {str(r.get('src')):<22} {r.get('entries'):>8} entries  mostly {r.get('main_role')} ({r.get('main_share')})  preparers {r.get('preparers')}"
                     + ("  -> expense claims" if r.get("is_claims") else ""))
    lines.append("could not be mapped: " + ("; ".join(roles.get("unmapped", [])) or "nothing"))
    if roles.get("setup_errors"):
        lines.append("setup errors: " + " | ".join(roles["setup_errors"]))
    return "\n".join(lines)


def profile(dataset_dir: Path) -> str:
    """What this dataset calls things, without running a rule: for the first minutes with new data."""
    client().command(f"use {database_name(dataset_dir.name)}")
    roles = setup(load_config())
    lines = [roles_text(roles), "memo shapes per source (names and numbers blanked):"]
    for r in query(
            "select src, shape, count() as n, any(memo) as example from (select src, memo, "
            "replaceRegexpAll(replaceRegexpAll(memo, '[0-9]+', '#'), '([A-Z][A-Za-z&.\\'-]*[ ]?)+', 'Name ') as shape from entries) "
            "group by src, shape order by src, n desc limit 4 by src"):
        lines.append(f"  {str(r['src']):<22} {r['n']:>8}  {r['shape'][:60]:<60}  e.g. {r['example'][:70]}")
    lines.append("document number shapes per source:")
    for r in query(
            "select src, replaceRegexpAll(doc, '[0-9]+', '#') as shape, count() as n, any(doc) as example from entries "
            "group by src, shape order by src, n desc limit 3 by src"):
        lines.append(f"  {str(r['src']):<22} {r['n']:>8}  {r['shape'][:40]:<40}  e.g. {r['example'][:40]}")
    return "\n".join(lines)


def summary(result: dict) -> str:
    lines = [roles_text(result["report"].get("roles", {})), ""]
    for rule in result["report"]["rules"]:
        lines.append(f"{rule['rule']:<30} {rule['status']:<13} {rule.get('candidates', ''):>6} candidates "
                     f"{rule.get('exonerated', ''):>6} exonerated {rule.get('open', ''):>6} open "
                     f"in {rule.get('open_cases', ''):>4} cases  {'RULE FAILED: ' if rule.get('failed') else ''}{rule.get('error', '')}"
                     f"{'  CAPPED: ' + rule['capped'] if rule.get('capped') else ''}")
    lines.append(f"dropped (ledger line did not resolve): {result['report'].get('dropped_unresolved', 0)}")
    return "\n".join(lines)


if __name__ == "__main__":
    arguments = [a for a in sys.argv[1:] if not a.startswith("--")]
    if "--profile" in sys.argv:
        print(profile(Path(arguments[0])))
    else:
        print(summary(run(Path(arguments[0]))))
