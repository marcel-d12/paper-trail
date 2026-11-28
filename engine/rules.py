"""Layer A: run the free rules (one SQL file per criterion) and collect candidate signals.

A rule produces candidates and priorities, never verdicts. Every rule file is
one SELECT that returns the same columns:

    entry_number, user_id, amount, subject, subject_type, detail, exonerated (0/1), exoneration

``subject`` is what the case is about (a supplier, a payee, a customer, an
employee, a site or a process): the case is the unit, not the person. The
meaning of a rule is in its header comments (``-- criterion:``,
``-- exoneration:``, ``-- kind:``, ``-- expect:``, ``-- standard:``). Numbers a
rule needs come from ``config/engine.json`` as named query parameters. Files
starting with ``00`` are setup scripts. A rule whose tables are missing is
reported as "not testable" instead of failing the run.

Every signal is tied to its source: the physical line of the entry in the
ledger file and that line's text, read from the file by code. A signal whose
line does not resolve is dropped and counted.

Usage: uv run python -m engine.rules data/practice
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

from engine.config import load_config
from engine.db import client, database_name, query
from engine.load import find_ledger, open_text

RULES_DIR = Path(__file__).resolve().parent.parent / "rules"
COLUMNS = ["entry_number", "user_id", "amount", "subject", "subject_type", "detail", "exonerated", "exoneration"]
SUBJECT_TYPES = {"supplier", "payee", "customer", "employee", "site", "process"}
KINDS = {"cash_out", "profit_overstated", "control_breach"}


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


def run(dataset_dir: Path) -> dict:
    database = database_name(dataset_dir.name)
    config = load_config()
    client().command(f"use {database}")
    report: dict = {"dataset": dataset_dir.name, "rules": []}
    signals: list[dict] = []
    for path in sorted(RULES_DIR.glob("*.sql")):
        sql = path.read_text(encoding="utf-8")
        meta = {"rule": path.stem, **header(sql)}
        try:
            if path.name.startswith("00"):
                for statement in statements(sql):
                    client().command(statement)
                meta["status"] = "setup done"
            else:
                if meta.get("kind") not in KINDS:
                    raise ValueError(f"rule needs a '-- kind:' header out of {sorted(KINDS)}")
                wrapped = (f"select r.*, e.first_line as line, e.amt as entry_amount from ({body(sql)}) as r "
                           "left join entries as e on e.entry_number = r.entry_number")
                rows = query(wrapped, parameters=used_parameters(sql, config["rule_parameters"]))
                missing = [c for c in COLUMNS if rows and c not in rows[0]]
                if missing:
                    raise ValueError(f"rule must return {COLUMNS}; missing {missing}")
                bad = {r["subject_type"] for r in rows} - SUBJECT_TYPES
                if bad:
                    raise ValueError(f"unknown subject_type {sorted(bad)}")
                for row in rows:
                    signals.append({"rule": path.stem, **{c: row[c] for c in COLUMNS}, "line": row["line"],
                                    "entry_amount": row["entry_amount"]})
                meta.update(status="ok", candidates=len(rows), exonerated=sum(1 for r in rows if r["exonerated"]))
        except Exception as error:  # a missing table or column degrades the rule, it does not stop the run
            meta.update(status="not testable", error=str(error).splitlines()[0][:300])
        report["rules"].append(meta)
    for s in signals:
        s["amount"] = float(s["amount"] or 0)
        s["entry_amount"] = float(s["entry_amount"] or 0)
        s["exonerated"] = int(s["exonerated"])
    signals, dropped = attach_sources(signals, dataset_dir)
    report["dropped_unresolved"] = dropped
    for rule in report["rules"]:
        if rule.get("status") == "ok":
            mine = [s for s in signals if s["rule"] == rule["rule"]]
            rule.update(candidates=len(mine), exonerated=sum(s["exonerated"] for s in mine),
                        open=sum(1 for s in mine if not s["exonerated"]),
                        cases=len({s["subject"] for s in mine}),
                        open_cases=len({s["subject"] for s in mine if not s["exonerated"]}))
    out = dataset_dir / "signals.json"
    out.write_text(json.dumps({"report": report, "signals": signals}, indent=1, ensure_ascii=False), encoding="utf-8")
    return {"report": report, "signals": signals}


def summary(result: dict) -> str:
    lines = []
    for rule in result["report"]["rules"]:
        lines.append(f"{rule['rule']:<28} {rule['status']:<13} {rule.get('candidates', ''):>5} candidates "
                     f"{rule.get('exonerated', ''):>5} exonerated {rule.get('open', ''):>5} open "
                     f"in {rule.get('open_cases', ''):>4} cases  {rule.get('error', '')}")
    lines.append(f"dropped (ledger line did not resolve): {result['report'].get('dropped_unresolved', 0)}")
    return "\n".join(lines)


if __name__ == "__main__":
    print(summary(run(Path(sys.argv[1]))))
