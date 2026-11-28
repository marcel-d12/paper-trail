"""Load the free data of one dataset folder into ClickHouse and check it.

    uv run python -m engine.load data/practice
    uv run python -m engine.load data/practice --checks-only   # rerun the checks on the loaded tables

The dataset name is the folder name. Nothing here talks to the counted API.
Files are resolved tolerantly; a missing file turns its checks into
"not testable" instead of stopping the run.
"""

from __future__ import annotations

import csv
import gzip
import io
import itertools
import json
import lzma
import sys
import time
import zipfile
from collections import defaultdict
from decimal import Decimal
from pathlib import Path

from engine import db
from engine.parse import (
    html_text_lines, parse_date, parse_decimal, parse_record_csv, pick_date_format, snake, split_account, unique_names,
    open_text,
)

BATCH = 100_000  # rows buffered per table before a flush
UPLOAD_ROWS = 15_000  # rows per HTTP request
LEDGER_ROLES = {  # logical role -> accepted header spellings (normalised)
    "entry_number": ("entry_number", "entry_no", "journal_entry", "transaction_id"),
    "line": ("line", "line_number", "line_no"),
    "posting_date": ("posting_date", "date", "post_date"),
    "account": ("account", "gl_account"),
    "debit": ("debit", "debits", "dr"),
    "credit": ("credit", "credits", "cr"),
    # a ledger that carries the account in two columns instead of one label
    "account_number": ("account_number", "account_no", "account_code", "account_id", "gl_account_number", "gl_code"),
    "account_label": ("account_name", "account_description", "account_text", "gl_account_name"),
}
TEXT_SUFFIXES = (".txt", ".md", ".markdown", ".text", ".rst", ".log")   # plain text records: read line by line
# columns the loader derives; a ledger column of the same name keeps its content under "<name>_src"
TYPED_COLUMNS = ("posting_date_d", "debit_d", "credit_d", "amount", "line_no", "account_prefix", "account_code", "account_name")


# ---- locating files -------------------------------------------------------------------

def find_ledger(folder: Path) -> Path | None:
    """The ledger is the largest .csv / .csv.gz outside the records folder."""
    candidates = [p for p in folder.rglob("*") if p.is_file() and "records" not in p.relative_to(folder).parts
                  and (p.name.endswith(".csv") or p.name.endswith(".csv.gz"))]
    named = [p for p in candidates if "ledger" in p.name.lower() or "journal" in p.name.lower()]
    pool = named or candidates
    return max(pool, key=lambda p: p.stat().st_size) if pool else None


def find_records(folder: Path) -> Path | None:
    """The unpacked records folder; a zip found in the dataset folder is unpacked first."""
    target = folder / "records"
    if not (target.is_dir() and any(target.iterdir())):
        zips = [p for p in folder.rglob("*.zip")]
        if not zips:
            return None
        target.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(max(zips, key=lambda p: p.stat().st_size)) as zf:
            for member in zf.infolist():  # refuse paths that leave the target folder
                dest = (target / member.filename).resolve()
                if target.resolve() in dest.parents or dest == target.resolve():
                    zf.extract(member, target)
    return target


def read_text(path: Path) -> str:
    raw = path.read_bytes()
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw.decode("cp1252", errors="replace")


# ---- ClickHouse -----------------------------------------------------------------------

class Loader:
    def __init__(self, dataset: str) -> None:
        self.database = db.database_name(dataset)
        self.client = db.client()
        self.client.command(f"CREATE DATABASE IF NOT EXISTS {self.database}")
        self.tables: dict[str, dict] = {}
        self.buffers: dict[str, list[list]] = {}
        self.uploaded_bytes = 0

    def create(self, table: str, columns: list[tuple[str, str]], order_by: str = "tuple()") -> None:
        cols = ", ".join(f"`{n}` {t}" for n, t in columns)
        self.client.command(f"DROP TABLE IF EXISTS {self.database}.`{table}`")
        self.client.command(f"CREATE TABLE {self.database}.`{table}` ({cols}) ENGINE = MergeTree ORDER BY {order_by}")
        self.tables[table] = {"columns": [n for n, _ in columns], "rows_sent": 0, "sources": []}

    def insert(self, table: str, rows: list[list]) -> None:
        """Buffer rows and send them in large batches: one round trip per table instead of one per file."""
        buffer = self.buffers.setdefault(table, [])
        buffer.extend(rows)
        if len(buffer) >= BATCH:
            self.flush(table)

    def flush(self, table: str | None = None) -> None:
        """Send buffered rows as xz-compressed CSV in small requests.

        Measured on site: the uplink carries about 25 KB/s, so the payload size
        decides the run time. Small requests stay below every timeout; a failed
        request is retried (an identical block is deduplicated by the server,
        and the row-count check afterwards would show a duplicate).
        """
        for name in [table] if table else list(self.buffers):
            rows = self.buffers.get(name) or []
            for start in range(0, len(rows), UPLOAD_ROWS):
                chunk = rows[start:start + UPLOAD_ROWS]
                text = io.StringIO()
                writer = csv.writer(text, lineterminator="\n")
                for row in chunk:
                    writer.writerow(["\\N" if v is None else v for v in row])
                payload = lzma.compress(text.getvalue().encode("utf-8"), preset=6)
                for attempt in range(4):
                    try:
                        self.client.raw_insert(
                            f"{self.database}.`{name}`", column_names=self.tables[name]["columns"],
                            insert_block=payload, fmt="CSV", compression="xz",
                        )
                        break
                    except Exception as exc:  # noqa: BLE001 - network errors come in many types
                        if attempt == 3:
                            raise
                        print(f"  upload of {name} failed ({type(exc).__name__}), retrying", flush=True)
                        time.sleep(2 * (attempt + 1))
                self.uploaded_bytes += len(payload)
                self.tables[name]["rows_sent"] += len(chunk)
            self.buffers[name] = []

    def drop_stale(self) -> None:
        """Remove tables of an earlier run that this run did not create."""
        existing = [r[0] for r in self.client.query(f"SHOW TABLES FROM {self.database}").result_rows]
        for name in existing:
            if name not in self.tables:
                self.client.command(f"DROP TABLE IF EXISTS {self.database}.`{name}`")


# ---- records --------------------------------------------------------------------------

def load_records(loader: Loader, records: Path) -> dict:
    """Record CSVs into one table per (kind, header); HTML and PDF text into ``doc_text``."""
    info: dict = {"files": 0, "csv_files": {}, "documents": {}, "not_in_index": [], "index_missing_on_disk": []}
    files = sorted(p for p in records.rglob("*") if p.is_file())
    info["files"] = len(files)
    rel = lambda p: p.relative_to(records).as_posix()

    index_rows: dict[str, dict] = {}
    index_path = next((p for p in files if p.name.lower() == "index.csv" and p.parent == records), None)
    loader.create("rec_index", [("path", "String"), ("kind", "String"), ("subject_ids", "String"), ("title", "String"),
                                ("_file", "String"), ("_line", "UInt32")])
    if index_path:
        parsed = parse_record_csv(read_text(index_path))
        cols = unique_names(parsed.header)
        rows = []
        for line, cells in parsed.rows:
            row = dict(zip(cols, cells))
            index_rows[row.get("path", "")] = row
            rows.append([row.get("path", ""), row.get("kind", ""), row.get("subject_ids", ""), row.get("title", ""),
                         rel(index_path), line])
        loader.insert("rec_index", rows)
        loader.tables["rec_index"]["sources"].append({"file": rel(index_path), "physical_rows": len(parsed.rows)})
        on_disk = {rel(p) for p in files}
        info["not_in_index"] = sorted(on_disk - set(index_rows) - {rel(index_path)})
        info["index_missing_on_disk"] = sorted(set(index_rows) - on_disk)

    # group CSVs by (kind, header) so that files with the same shape share a table
    parsed_csv: dict[str, tuple] = {}
    groups: dict[tuple, list[str]] = defaultdict(list)
    for path in files:
        if path.suffix.lower() != ".csv" or path == index_path:
            continue
        name = rel(path)
        kind = index_rows.get(name, {}).get("kind") or (path.parent.name if path.parent != records else path.stem)
        parsed = parse_record_csv(read_text(path))
        parsed_csv[name] = (kind, parsed)
        groups[(kind, tuple(parsed.header))].append(name)
    headers_per_kind: dict[str, int] = defaultdict(int)
    for kind, _ in groups:
        headers_per_kind[kind] += 1

    loader.create("rec_meta", [("file", "String"), ("line", "UInt32"), ("key", "String"), ("value", "String")])
    loader.create("rec_footer", [("file", "String"), ("line", "UInt32"), ("key", "String"), ("value", "String"),
                                 ("cells_json", "String")])
    used: set[str] = set()
    for (kind, header), names in sorted(groups.items()):
        table = "rec_" + snake(kind)
        if headers_per_kind[kind] > 1:
            table += "_" + snake(Path(names[0]).stem)
        while table in used:
            table += "_x"
        used.add(table)
        cols = unique_names(header)
        loader.create(table, [(c, "String") for c in cols] + [("_file", "String"), ("_line", "UInt32")])
        for name in names:
            _, parsed = parsed_csv[name]
            loader.insert(table, [cells + [name, line] for line, cells in parsed.rows])
            loader.insert("rec_meta", [[name, line, key, value] for line, key, value in parsed.meta])
            loader.insert("rec_footer", [[name, line, cells[0] if cells else "", cells[1] if len(cells) > 1 else "",
                                          json.dumps(cells, ensure_ascii=False)]
                                         for line, cells in parsed.footer])
            loader.tables[table]["sources"].append({"file": name, "physical_rows": len(parsed.rows)})
            info["csv_files"][name] = {"table": table, "header": header, "rows": len(parsed.rows),
                                       "meta_lines": len(parsed.meta), "footer_rows": len(parsed.footer)}

    loader.create("doc_text", [("file", "String"), ("unit", "LowCardinality(String)"), ("loc", "String"),
                               ("line_no", "UInt32"), ("text", "String")], order_by="(file, line_no)")
    loader.create("doc_files", [("file", "String"), ("kind", "String"), ("title", "String"), ("type", "String"),
                                ("pages", "UInt32"), ("text_lines", "UInt32"), ("chars", "UInt32"),
                                ("has_text", "UInt8"), ("pages_without_text", "String"), ("note", "String")])
    doc_rows, file_rows = [], []
    for path in files:
        suffix = path.suffix.lower()
        if suffix not in (".html", ".htm", ".pdf", *TEXT_SUFFIXES):
            if suffix not in (".csv",):
                file_rows.append([rel(path), index_rows.get(rel(path), {}).get("kind", ""),
                                  index_rows.get(rel(path), {}).get("title", ""), suffix.lstrip("."), 0, 0, 0, 0, "",
                                  "no text extraction for this file type"])
            continue
        name, lines, pages, empty_pages, note = rel(path), [], 0, [], ""
        try:
            if suffix == ".pdf":
                from pypdf import PdfReader

                reader = PdfReader(str(path))
                pages = len(reader.pages)
                for page_no, page in enumerate(reader.pages, start=1):
                    text = page.extract_text() or ""
                    page_lines = [" ".join(t.split()) for t in text.split("\n") if t.strip()]
                    if not page_lines:
                        empty_pages.append(page_no)
                    lines += [("page", str(page_no), t) for t in page_lines]
            elif suffix in TEXT_SUFFIXES:
                lines = [("line", str(i), t.strip()) for i, t in enumerate(read_text(path).split("\n"), start=1) if t.strip()]
            else:
                lines = [("line", str(line), t) for line, t in html_text_lines(read_text(path))]
        except Exception as exc:  # an unreadable file is reported, never guessed
            note = f"unreadable: {type(exc).__name__}: {exc}"[:300]
        if not lines and not note:
            note = "no extractable text (scan or image): needs a reader, nothing is invented here"
        per_unit: dict[str, int] = defaultdict(int)
        for seq, (unit, loc, text) in enumerate(lines, start=1):
            per_unit[loc] += 1
            doc_rows.append([name, unit, loc, per_unit[loc] if unit == "page" else seq, text])
        chars = sum(len(t) for _, _, t in lines)
        file_rows.append([name, index_rows.get(name, {}).get("kind", ""), index_rows.get(name, {}).get("title", ""),
                          suffix.lstrip("."), pages, len(lines), chars, int(bool(lines)),
                          ",".join(map(str, empty_pages)), note])
        info["documents"][name] = {"type": suffix.lstrip("."), "pages": pages, "text_lines": len(lines), "chars": chars,
                                   "pages_without_text": empty_pages, "note": note}
    loader.insert("doc_text", doc_rows)
    loader.insert("doc_files", file_rows)
    return info


def read_chart(records: Path | None) -> tuple[dict[str, str], str | None]:
    """Chart of accounts as {code: name}, found by file name, tolerant of renames."""
    if not records:
        return {}, None
    for path in sorted(records.rglob("*.csv")):
        if "chart" in path.as_posix().lower() and "account" in path.as_posix().lower():
            parsed = parse_record_csv(read_text(path))
            if len(parsed.header) >= 2:
                return {cells[0].strip(): cells[1].strip() for _, cells in parsed.rows if cells[0].strip()}, \
                    path.relative_to(records).as_posix()
    return {}, None


# ---- ledger ---------------------------------------------------------------------------

def count_csv_records(path: Path) -> int:
    """Independent second pass: non-blank CSV records in the file, header included."""
    with open_text(path) as fh:
        return sum(1 for row in csv.reader(fh) if any(cell.strip() for cell in row))


def load_ledger(loader: Loader, path: Path, chart: dict[str, str]) -> dict:
    fh = open_text(path)
    reader = csv.reader(fh)
    header = next(reader)
    cols = [c + "_src" if c in TYPED_COLUMNS else c for c in unique_names(header)]
    plain = lambda c: c[:-4] if c.endswith("_src") and c[:-4] in TYPED_COLUMNS else c
    role = {r: next((c for c in cols if plain(c) in names), None) for r, names in LEDGER_ROLES.items()}
    if not role["account"]:      # no single label: the account number is the key, the name column its text
        role["account"] = role["account_number"]
    idx = {c: i for i, c in enumerate(cols)}

    def stream():
        for row in reader:
            if any(cell.strip() for cell in row):
                yield reader.line_num, row

    rows = stream()
    head = list(itertools.islice(rows, 20_000))  # enough to measure the date format
    date_fmt, date_rate = (None, 0.0)
    if role["posting_date"]:
        date_fmt, date_rate = pick_date_format(row[idx[role["posting_date"]]] for _, row in head if len(row) == len(cols))
    split_cache: dict[str, tuple[str, str, str]] = {}
    # The original columns are uploaded once (staging table); the typed columns are derived on the
    # server and then compared with the local parse, so a format the server reads differently shows up.
    loader.create("ledger_raw", [(c, "String") for c in cols] + [("_line", "UInt32")])
    zero = Decimal("0.00")
    local = {"debit": zero, "credit": zero, "dates": 0}
    unparsed_dates = unparsed_amounts = data_rows = physical_lines = 0
    bad_width: list[int] = []
    for line, row in itertools.chain(head, rows):
        physical_lines = line
        if len(row) != len(cols):
            bad_width.append(line)
            continue
        data_rows += 1
        d = parse_date(row[idx[role["posting_date"]]], date_fmt) if role["posting_date"] else None
        unparsed_dates += d is None
        local["dates"] += d is not None
        raw_debit = row[idx[role["debit"]]] if role["debit"] else ""
        raw_credit = row[idx[role["credit"]]] if role["credit"] else ""
        debit, credit = parse_decimal(raw_debit), parse_decimal(raw_credit)
        unparsed_amounts += (debit is None and bool(raw_debit.strip())) + (credit is None and bool(raw_credit.strip()))
        local["debit"] += debit or zero
        local["credit"] += credit or zero
        label = row[idx[role["account"]]] if role["account"] else ""
        if label not in split_cache:
            if role["account"] == role["account_number"] and role["account_number"]:
                name = row[idx[role["account_label"]]].strip() if role["account_label"] else chart.get(label.strip(), "")
                split_cache[label] = ("", label.strip(), name)
            else:
                split_cache[label] = split_account(label, chart)
        loader.insert("ledger_raw", [row + [line]])
    fh.close()
    loader.flush("ledger_raw")

    loader.create("ledger_account_map", [("label", "String"), ("prefix", "String"), ("code", "String"), ("name", "String")])
    loader.insert("ledger_account_map", [[label, *parts] for label, parts in split_cache.items()])
    loader.flush("ledger_account_map")
    typed = [("posting_date_d", "Nullable(Date)"), ("debit_d", "Decimal(18,2)"), ("credit_d", "Decimal(18,2)"),
             ("amount", "Decimal(18,2)"), ("line_no", "UInt32"), ("account_prefix", "LowCardinality(String)"),
             ("account_code", "LowCardinality(String)"), ("account_name", "LowCardinality(String)"), ("_line", "UInt32")]
    order = f"(`{role['entry_number']}`, line_no)" if role["entry_number"] else "tuple()"
    loader.create("ledger", [(c, "String") for c in cols] + typed, order_by=order)
    col = lambda r: f"r.`{role[r]}`" if role[r] else "''"
    dec = lambda r: f"ifNull(toDecimal64OrNull(replaceAll(trim({col(r)}), ',', ''), 2), 0)"
    date_sql = (f"toDate(parseDateTimeOrNull(trim({col('posting_date')}), '{date_fmt}'))" if date_fmt else "CAST(NULL AS Nullable(Date))")
    loader.client.command(
        f"INSERT INTO {loader.database}.ledger SELECT " + ", ".join(f"r.`{c}`" for c in cols) +
        f", {date_sql}, {dec('debit')}, {dec('credit')}, {dec('debit')} - {dec('credit')}, "
        f"toUInt32OrZero(trim({col('line')})), m.prefix, m.code, m.name, r._line "
        f"FROM {loader.database}.ledger_raw AS r LEFT JOIN {loader.database}.ledger_account_map AS m "
        f"ON m.label = {col('account')}"
    )
    server = loader.client.query(
        f"SELECT count(), sum(debit_d), sum(credit_d), countIf(posting_date_d IS NOT NULL) FROM {loader.database}.ledger"
    ).result_rows[0]
    typed_ok = (server[0] == data_rows and Decimal(server[1]) == local["debit"] and Decimal(server[2]) == local["credit"]
                and server[3] == local["dates"])
    loader.tables["ledger"]["rows_sent"] = server[0]
    loader.client.command(f"DROP TABLE IF EXISTS {loader.database}.ledger_raw")
    del loader.tables["ledger_raw"]
    loader.tables["ledger"]["sources"].append({"file": path.name, "physical_rows": count_csv_records(path) - 1})
    matched = [label for label, (_, code, _) in split_cache.items() if code in chart]
    return {
        "file": path.name, "header": header, "columns": cols, "roles": role, "physical_lines": physical_lines,
        "data_rows": data_rows, "rows_with_wrong_width": bad_width[:50],
        "date_format": date_fmt, "date_format_parse_rate": date_rate, "unparsed_dates": unparsed_dates,
        "unparsed_amounts": unparsed_amounts,
        "typed_columns_match_local_parse": typed_ok,
        "local_totals": {"debit": str(local["debit"]), "credit": str(local["credit"]), "dates_parsed": local["dates"]},
        "server_totals": {"rows": server[0], "debit": str(server[1]), "credit": str(server[2]), "dates_parsed": server[3]},
        "account_split": {
            "distinct_labels": len(split_cache), "labels_matched_to_chart": len(matched),
            "prefixes": sorted({p for p, _, _ in split_cache.values()}),
            "unmatched_labels": sorted(set(split_cache) - set(matched))[:50],
            "name_differs_from_chart": sorted(f"{label} | chart: {chart[code]}" for label, (_, code, name) in split_cache.items()
                                              if code in chart and name != chart[code])[:50],
            "chart_accounts_never_posted": sorted(set(chart) - {c for _, c, _ in split_cache.values()}),
        },
    }


# ---- entry point ----------------------------------------------------------------------

def run(folder: Path, checks_only: bool = False) -> dict:
    from engine.load_checks import run_checks

    started = time.time()
    dataset = folder.resolve().name
    report_path = folder / "load_report.json"
    if checks_only:  # reuse the tables of the last load; nothing is uploaded again
        report = json.loads(report_path.read_text(encoding="utf-8"))
        loader = Loader(dataset)
        loader.tables = {name: {"columns": t["columns"], "rows_sent": t["rows_sent"], "sources": t["sources"]}
                         for name, t in report["tables"].items()}
        report["not_testable"] = list(report.get("load_not_testable", []))
        report["checks"] = run_checks(loader, report)
        report["checks_seconds"] = round(time.time() - started, 1)
        report_path.write_text(json.dumps(report, indent=1, ensure_ascii=False, default=str) + "\n", encoding="utf-8")
        return report
    report: dict = {"dataset": dataset, "database": db.database_name(dataset), "not_testable": []}
    loader = Loader(dataset)

    records = find_records(folder)
    if records:
        report["records"] = load_records(loader, records)
    else:
        report["not_testable"].append("records: no records folder or zip found")
    chart, chart_file = read_chart(records)
    report["chart_of_accounts_file"] = chart_file
    if not chart:
        report["not_testable"].append("account split against the chart of accounts: no chart found")

    ledger = find_ledger(folder)
    if ledger:
        report["ledger"] = load_ledger(loader, ledger, chart)
    else:
        report["not_testable"].append("ledger: no ledger file found")
    report["load_not_testable"] = list(report["not_testable"])  # kept apart so a checks-only rerun starts clean
    loader.flush()
    loader.drop_stale()
    report["uploaded_bytes"] = loader.uploaded_bytes
    report["tables"] = {name: {"rows_sent": t["rows_sent"], "sources": t["sources"], "columns": t["columns"]}
                        for name, t in loader.tables.items()}
    report["load_seconds"] = round(time.time() - started, 1)
    report["checks"] = run_checks(loader, report)
    report["total_seconds"] = round(time.time() - started, 1)
    (folder / "load_report.json").write_text(json.dumps(report, indent=1, ensure_ascii=False, default=str) + "\n",
                                             encoding="utf-8")
    return report


def main(argv: list[str]) -> int:
    args = [a for a in argv[1:] if not a.startswith("--")]
    if len(args) != 1:
        print(__doc__)
        return 2
    from engine.load_checks import print_summary

    report = run(Path(args[0]), checks_only="--checks-only" in argv)
    print_summary(report)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
