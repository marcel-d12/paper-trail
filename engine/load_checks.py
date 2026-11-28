"""Checks after loading: counts, balance, control totals, references and measured join keys.

Everything here reads from ClickHouse and from the load report; nothing is
taken from column names alone. A check that cannot run is listed under
``not_testable`` with the reason.
"""

from __future__ import annotations

import re
from collections import defaultdict
from decimal import Decimal

from engine.parse import parse_decimal, split_account

ZERO = Decimal("0.00")


def q(loader, sql: str, parameters: dict | None = None) -> list[dict]:
    result = loader.client.query(sql, parameters=parameters, settings={"database": loader.database})
    return [dict(zip(result.column_names, row)) for row in result.result_rows]


def dec(value) -> Decimal:
    return value if isinstance(value, Decimal) else Decimal(str(value))


# ---- basic ----------------------------------------------------------------------------

def row_counts_and_samples(loader) -> tuple[dict, dict]:
    counts, samples = {}, {}
    for table, meta in loader.tables.items():
        in_db = q(loader, f"SELECT count() AS n FROM `{table}`")[0]["n"]
        physical = sum(s["physical_rows"] for s in meta["sources"]) if meta["sources"] else None
        counts[table] = {"in_database": in_db, "sent": meta["rows_sent"], "physical_file_rows": physical,
                         "ok": in_db == meta["rows_sent"] and (physical is None or physical == in_db)}
        samples[table] = q(loader, f"SELECT * FROM `{table}` ORDER BY cityHash64(toString(tuple(*))) LIMIT 5")
    return counts, samples


def ledger_profile(loader, ledger: dict) -> dict:
    role, cols = ledger["roles"], ledger["columns"]
    out: dict = {}
    totals = q(loader, "SELECT count() AS line_count, sum(debit_d) AS debit, sum(credit_d) AS credit, sum(amount) AS net, "
                       "min(posting_date_d) AS first_date, max(posting_date_d) AS last_date FROM ledger")[0]
    out["totals"] = totals
    out["sums_to_zero"] = dec(totals["net"]) == ZERO
    if role["entry_number"]:
        e = role["entry_number"]
        bad = q(loader, f"SELECT `{e}` AS entry_number, sum(amount) AS net, count() AS line_count FROM ledger GROUP BY 1 "
                        "HAVING net != 0 ORDER BY abs(net) DESC LIMIT 200")
        out["unbalanced_entries"] = {
            "count": q(loader, f"SELECT count() AS n FROM (SELECT `{e}` FROM ledger GROUP BY 1 HAVING sum(amount) != 0)")[0]["n"],
            "first_200": bad}
        out["entries_with_more_than_one_date"] = q(
            loader, f"SELECT count() AS n FROM (SELECT `{e}` FROM ledger GROUP BY 1 HAVING uniqExact(posting_date_d) > 1)")[0]["n"]
        out["duplicate_entry_line_pairs"] = q(
            loader, f"SELECT count() AS n FROM (SELECT `{e}`, line_no FROM ledger GROUP BY 1, 2 HAVING count() > 1)")[0]["n"]
    out["lines_per_month"] = q(loader, "SELECT toStartOfMonth(posting_date_d) AS month, count() AS line_count, "
                                       "sum(debit_d) AS debit, sum(credit_d) AS credit FROM ledger GROUP BY 1 ORDER BY 1")
    distinct = q(loader, "SELECT " + ", ".join(f"uniqExact(`{c}`) AS `{c}`" for c in cols) + " FROM ledger")[0]
    out["distinct_values"] = distinct
    out["value_counts"] = {
        c: q(loader, f"SELECT `{c}` AS value, count() AS line_count FROM ledger GROUP BY 1 ORDER BY 2 DESC LIMIT 40")
        for c in cols if distinct[c] <= 40}
    # numbered identifiers: gaps in a sequence are a control total the client's system gives for free
    out["sequences"] = {}
    for c in cols:
        if distinct[c] < 100:
            continue
        shapes = q(loader, f"SELECT replaceRegexpAll(`{c}`, '[0-9]+$', '') AS prefix, count() AS n, uniqExact(`{c}`) AS d, "
                           f"min(toUInt64OrZero(extract(`{c}`, '([0-9]+)$'))) AS lo, max(toUInt64OrZero(extract(`{c}`, '([0-9]+)$'))) AS hi "
                           f"FROM ledger WHERE match(`{c}`, '^[A-Za-z][A-Za-z0-9-]*[-][0-9]+$') GROUP BY 1 ORDER BY 2 DESC LIMIT 20")
        covered = sum(s["n"] for s in shapes)
        if covered < 0.9 * int(totals["line_count"]) or len(shapes) > 12:
            continue
        for s in shapes:
            s["missing_numbers"] = int(s["hi"]) - int(s["lo"]) + 1 - int(s["d"])
            if 0 < s["missing_numbers"] <= 2000:
                present = {r["v"] for r in q(loader, f"SELECT DISTINCT toUInt64OrZero(extract(`{c}`, '([0-9]+)$')) AS v FROM ledger "
                                                     "WHERE startsWith(`" + c + "`, {p:String})", {"p": s["prefix"]})}
                s["first_missing"] = [n for n in range(int(s["lo"]), int(s["hi"]) + 1) if n not in present][:40]
        out["sequences"][c] = shapes
    return out


# ---- trial balances -------------------------------------------------------------------

def reconcile_trial_balances(loader, ledger: dict) -> dict:
    tables = [t for t in loader.tables if "trial_balance" in t]
    if not tables:
        return {"not_testable": "no trial balance table"}
    table = tables[0]
    cols = loader.tables[table]["columns"]
    need = {"account": ("account",), "opening": ("opening_balance", "opening"), "debits": ("debits", "debit"),
            "credits": ("credits", "credit"), "closing": ("closing_balance", "closing")}
    pick = {k: next((c for c in cols if c in names), None) for k, names in need.items()}
    if not all(pick.values()):
        return {"not_testable": f"trial balance columns not recognised: {cols}"}
    chart = {r["code"]: r["name"] for r in q(loader, "SELECT DISTINCT code, name FROM ledger_account_map")}
    periods: dict[str, str] = {}
    for r in q(loader, "SELECT file, value FROM rec_meta WHERE lower(key) = 'period' ORDER BY file, line"):
        if re.fullmatch(r"\d{4}(-\d{2})?", r["value"].strip()):
            periods.setdefault(r["file"], r["value"].strip())
    entry = ledger["roles"]["entry_number"]
    first_entry = q(loader, f"SELECT min(`{entry}`) AS e FROM ledger")[0]["e"] if entry else None
    monthly = q(loader, "SELECT account_code AS code, formatDateTime(posting_date_d, '%Y-%m') AS month, "
                        + (f"`{entry}` = {{first:String}} AS is_first, " if entry else "0 AS is_first, ")
                        + "sum(debit_d) AS debit, sum(credit_d) AS credit FROM ledger GROUP BY 1, 2, 3",
                {"first": first_entry or ""})
    rows = q(loader, f"SELECT * FROM `{table}` ORDER BY _file, _line")
    footers = q(loader, "SELECT file, line, key, value FROM rec_footer WHERE file IN (SELECT DISTINCT _file FROM `" + table + "`)")

    def compute(first_entry_is_opening: bool) -> tuple[list[dict], dict]:
        diffs: list[dict] = []
        period_totals: dict[str, dict] = defaultdict(lambda: {"debit": ZERO, "credit": ZERO, "closing": ZERO})
        seen: dict[str, set] = defaultdict(set)
        for r in rows:
            file = r["_file"]
            period = periods.get(file)
            if not period:
                continue
            _, code, _ = split_account(r[pick["account"]], chart)
            seen[file].add(code)
            opening = debit = credit = ZERO
            for m in monthly:
                if m["code"] != code or not m["month"]:
                    continue
                before = m["month"] < period if len(period) == 7 else m["month"][:4] < period
                inside = m["month"] == period if len(period) == 7 else m["month"][:4] == period
                if inside and first_entry_is_opening and m["is_first"]:
                    before, inside = True, False
                if before:
                    opening += dec(m["debit"]) - dec(m["credit"])
                elif inside:
                    debit += dec(m["debit"])
                    credit += dec(m["credit"])
            ours = {"opening": opening, "debits": debit, "credits": credit, "closing": opening + debit - credit}
            for k, value in ours.items():
                stated = parse_decimal(r[pick[k]])
                if stated is None or stated != value:
                    diffs.append({"file": file, "line": r["_line"], "period": period, "account": code, "figure": k,
                                  "stated": str(stated), "ledger": str(value),
                                  "difference": str((stated or ZERO) - value)})
            t = period_totals[file]
            t["debit"] += debit
            t["credit"] += credit
            t["closing"] += ours["closing"]
        # accounts with ledger activity up to the period that the trial balance does not list
        for file, period in periods.items():
            if file not in seen:
                continue
            for code in sorted({m["code"] for m in monthly if m["month"] and m["month"][:len(period)] <= period} - seen[file]):
                diffs.append({"file": file, "line": None, "period": period, "account": code, "figure": "account missing",
                              "stated": None, "ledger": "has postings", "difference": None})
        return diffs, period_totals

    plain, totals_plain = compute(False)
    alt, totals_alt = compute(True)
    use_alt = len(alt) < len(plain)
    diffs, totals = (alt, totals_alt) if use_alt else (plain, totals_plain)
    footer_diffs = []
    for f in footers:
        stated = parse_decimal(f["value"])
        key = f["key"].lower()
        t = totals.get(f["file"])
        if stated is None or t is None:
            continue
        ours = t["debit"] if "debit" in key else t["credit"] if "credit" in key else t["closing"] if "closing" in key or "net" in key else None
        if ours is not None and ours != stated:
            footer_diffs.append({"file": f["file"], "line": f["line"], "figure": f["key"], "stated": str(stated), "ledger": str(ours),
                                 "difference": str(stated - ours)})
    return {
        "table": table, "files": len(periods), "rows_compared": len(rows),
        "basis": ("the first journal entry of the ledger (" + str(first_entry) + ") is treated as the opening balance"
                  if use_alt else "every posting inside the period counts as movement"),
        "differences_with_first_entry_as_movement": len(plain), "differences_with_first_entry_as_opening": len(alt),
        "difference_count": len(diffs), "differences": diffs[:300],
        "footer_difference_count": len(footer_diffs), "footer_differences": footer_diffs,
    }


# ---- references and join keys ---------------------------------------------------------

def entry_number_pattern(loader, entry: str) -> str | None:
    shapes = q(loader, f"SELECT replaceRegexpAll(replaceRegexpAll(`{entry}`, '[0-9]', '9'), '[A-Za-z]', 'A') AS shape, count() AS n "
                       "FROM ledger GROUP BY 1 ORDER BY 2 DESC LIMIT 5")
    parts = []
    for s in shapes:
        regex = ""
        for run in re.finditer(r"9+|A+|[^9A]", s["shape"]):
            t = run.group(0)
            regex += f"[0-9]{{{len(t)}}}" if t[0] == "9" else f"[A-Za-z]{{{len(t)}}}" if t[0] == "A" else re.escape(t)
        parts.append(regex)
    return "(?:" + "|".join(parts) + ")" if parts else None


def entry_references(loader, ledger: dict) -> dict:
    entry = ledger["roles"]["entry_number"]
    if not entry:
        return {"not_testable": "no entry number column recognised"}
    pattern = entry_number_pattern(loader, entry)
    out: dict = {"pattern": pattern, "columns": [], "documents": []}
    for table, meta in loader.tables.items():
        if not table.startswith("rec_") or table in ("rec_index",):
            continue
        cols = [c for c in meta["columns"] if c not in ("_file", "_line", "line")]
        pairs = ", ".join(f"('{c}', toString(`{c}`))" for c in cols)
        rows = q(loader, f"SELECT kv.1 AS column, count() AS refs, uniqExact(ref) AS distinct_refs, "
                         f"uniqExactIf(ref, ref IN (SELECT DISTINCT `{entry}` FROM ledger)) AS found_in_ledger, "
                         f"arraySlice(groupUniqArrayIf(ref, ref NOT IN (SELECT DISTINCT `{entry}` FROM ledger)), 1, 30) AS not_found "
                         f"FROM (SELECT arrayJoin([{pairs}]) AS kv, arrayJoin(extractAll(kv.2, {{p:String}})) AS ref FROM `{table}`) "
                         "GROUP BY 1 ORDER BY 2 DESC", {"p": pattern})
        for r in rows:
            r["table"] = table
            r["hit_rate"] = round(r["found_in_ledger"] / r["distinct_refs"], 4) if r["distinct_refs"] else None
            out["columns"].append(r)
    out["documents"] = q(
        loader, f"SELECT file, count() AS refs, uniqExact(ref) AS distinct_refs, "
                f"uniqExactIf(ref, ref IN (SELECT DISTINCT `{entry}` FROM ledger)) AS found_in_ledger, "
                f"arraySlice(groupUniqArrayIf(ref, ref NOT IN (SELECT DISTINCT `{entry}` FROM ledger)), 1, 30) AS not_found "
                "FROM (SELECT file, arrayJoin(extractAll(text, {p:String})) AS ref FROM doc_text) GROUP BY 1 ORDER BY 1",
        {"p": pattern})
    return out


def measured_joins(loader, ledger: dict) -> dict:
    """Which record columns join to which ledger columns, by measured hit rate.

    For every record column three value sets are tried: the raw value, the
    text inside parentheses ("Name (id)") and the text before them. Exact
    matches are measured against every ledger column; values that look like
    names or identifiers are also searched as substrings in the free-text
    ledger columns.
    """
    cols = ledger["columns"]
    stats = q(loader, "SELECT " + ", ".join(f"uniqExact(`{c}`) AS `{c}`" for c in cols) + " FROM ledger")[0]
    ledger_sets: dict[str, set] = {}
    free_text: list[str] = []
    for c in cols:
        if 1 < stats[c] <= 300_000:
            ledger_sets[c] = {r["v"] for r in q(loader, f"SELECT DISTINCT `{c}` AS v FROM ledger WHERE `{c}` != ''")}
        avg_len = q(loader, f"SELECT avg(length(`{c}`)) AS a FROM ledger")[0]["a"]
        if stats[c] > 1000 and avg_len and avg_len > 12:
            free_text.append(c)
    exact, substring = [], []
    paren = re.compile(r"^(.*?)\s*\(([^()]+)\)\s*$")
    for table, meta in loader.tables.items():
        if not table.startswith("rec_") or table in ("rec_index", "rec_meta", "rec_footer"):
            continue
        for c in meta["columns"]:
            if c in ("_file", "_line"):
                continue
            raw = {r["v"] for r in q(loader, f"SELECT DISTINCT `{c}` AS v FROM `{table}` WHERE `{c}` NOT IN ('', '-')")}
            if len(raw) < 3:
                continue
            variants = {"value": raw}
            matches = [paren.match(v) for v in raw]
            if sum(m is not None for m in matches) >= 0.5 * len(raw):
                variants["text in parentheses"] = {m.group(2) for m in matches if m}
                variants["text before parentheses"] = {m.group(1) for m in matches if m and m.group(1)}
            for variant, values in variants.items():
                for lc, lset in ledger_sets.items():
                    hits = len(values & lset)
                    if hits >= 3 and hits / len(values) >= 0.2:
                        exact.append({"record_table": table, "record_column": c, "form": variant, "ledger_column": lc,
                                      "record_values": len(values), "found_in_ledger": hits,
                                      "hit_rate": round(hits / len(values), 4),
                                      "ledger_values": len(lset), "ledger_values_covered": round(hits / len(lset), 4)})
                needles = sorted(v for v in values if len(v) >= 5 and not re.fullmatch(r"-?[\d,]*[.,]\d{1,2}|\d{1,4}[-/.]\d{1,2}([-/.]\d{1,4})?", v))
                if len(needles) < 10 or len(needles) > 5000:
                    continue
                for lc in free_text:
                    found = rows_hit = 0
                    for start in range(0, len(needles), 200):
                        chunk = needles[start:start + 200]
                        per = q(loader, f"SELECT sumForEach(arrayMap(x -> toUInt64(x > 0), multiSearchAllPositions(`{lc}`, {{n:Array(String)}}))) AS c "
                                        "FROM ledger", {"n": chunk})[0]["c"]
                        found += sum(1 for x in per if x)
                        rows_hit += sum(per)
                    if found >= 3 and found / len(needles) >= 0.2:
                        substring.append({"record_table": table, "record_column": c, "form": variant, "ledger_column": lc,
                                          "record_values": len(needles), "found_in_ledger": found,
                                          "hit_rate": round(found / len(needles), 4), "ledger_lines_hit": rows_hit})
    exact.sort(key=lambda r: (-r["hit_rate"], -r["found_in_ledger"]))
    substring.sort(key=lambda r: (-r["hit_rate"], -r["found_in_ledger"]))
    return {"free_text_ledger_columns": free_text, "exact": exact, "substring": substring}


# ---- entry points ---------------------------------------------------------------------

def run_checks(loader, report: dict) -> dict:
    checks: dict = {}
    checks["row_counts"], checks["samples"] = row_counts_and_samples(loader)
    ledger = report.get("ledger")
    steps = {"ledger": ledger_profile, "trial_balances": reconcile_trial_balances,
             "entry_references": entry_references, "joins": measured_joins}
    for name, fn in steps.items():
        if not ledger:
            checks[name] = {"not_testable": "no ledger loaded"}
            continue
        try:
            checks[name] = fn(loader, ledger)
        except Exception as exc:  # noqa: BLE001 - a failing check must not hide the others
            checks[name] = {"not_testable": f"{type(exc).__name__}: {str(exc)[:400]}"}
        if isinstance(checks[name], dict) and "not_testable" in checks[name]:
            report["not_testable"].append(f"{name}: {checks[name]['not_testable']}")
    return checks


def print_summary(report: dict) -> None:
    c = report["checks"]
    print(f"dataset {report['dataset']} -> database {report['database']} "
          f"({report.get('total_seconds')} s, {report.get('uploaded_bytes', 0) // 1024} KB uploaded)")
    for table, r in c["row_counts"].items():
        print(f"  {'ok  ' if r['ok'] else 'DIFF'} {table}: {r['in_database']} rows (file: {r['physical_file_rows']})")
    led = c.get("ledger", {})
    if "totals" in led:
        t = led["totals"]
        print(f"ledger: {t['line_count']} lines, {t['first_date']} to {t['last_date']}, debit {t['debit']}, credit {t['credit']}, "
              f"net {t['net']} ({'sums to zero' if led['sums_to_zero'] else 'DOES NOT SUM TO ZERO'})")
        if "unbalanced_entries" in led:
            print(f"  unbalanced entries: {led['unbalanced_entries']['count']}; entries with more than one date: "
                  f"{led['entries_with_more_than_one_date']}; duplicate entry/line pairs: {led['duplicate_entry_line_pairs']}")
        print("  distinct values:", ", ".join(f"{k} {v}" for k, v in led["distinct_values"].items()))
        for col, shapes in led["sequences"].items():
            for s in shapes:
                print(f"  sequence {col} {s['prefix']}: {s['lo']}..{s['hi']}, {s['d']} distinct, {s['missing_numbers']} missing"
                      + (f", first missing {s['first_missing'][:10]}" if s.get("first_missing") else ""))
    if report.get("ledger"):
        print("  typed columns match the local parse:", report["ledger"]["typed_columns_match_local_parse"],
              "| account split:", report["ledger"]["account_split"]["labels_matched_to_chart"], "of",
              report["ledger"]["account_split"]["distinct_labels"], "labels matched")
    tb = c.get("trial_balances", {})
    if "difference_count" in tb:
        print(f"trial balances: {tb['files']} files, {tb['rows_compared']} rows, basis: {tb['basis']}")
        print(f"  differences: {tb['difference_count']} (first entry as movement: {tb['differences_with_first_entry_as_movement']}, "
              f"as opening: {tb['differences_with_first_entry_as_opening']}), footer differences: {tb['footer_difference_count']}")
        for d in tb["differences"][:25]:
            print("   ", d)
        for d in tb["footer_differences"][:10]:
            print("   ", d)
    refs = c.get("entry_references", {})
    for r in refs.get("columns", []):
        print(f"refs {r['table']}.{r['column']}: {r['distinct_refs']} distinct, {r['found_in_ledger']} in ledger"
              + (f", NOT FOUND {r['not_found']}" if r["not_found"] else ""))
    for r in refs.get("documents", []):
        print(f"refs in {r['file']}: {r['distinct_refs']} distinct, {r['found_in_ledger']} in ledger"
              + (f", NOT FOUND {r['not_found']}" if r["not_found"] else ""))
    joins = c.get("joins", {})
    for kind in ("exact", "substring"):
        for j in joins.get(kind, [])[:40]:
            print(f"join {kind}: {j['record_table']}.{j['record_column']} [{j['form']}] -> ledger.{j['ledger_column']}: "
                  f"{j['found_in_ledger']}/{j['record_values']} = {j['hit_rate']}"
                  + (f", covers {j['ledger_values_covered']} of ledger values" if kind == "exact" else f", {j['ledger_lines_hit']} lines"))
    docs = report.get("records", {}).get("documents", {})
    no_text = [f for f, d in docs.items() if d["note"] or d["pages_without_text"]]
    print(f"documents: {len(docs)} with text extraction, {len(no_text)} without usable text or with empty pages: {no_text}")
    for item in report["not_testable"]:
        print("  not testable:", item)
