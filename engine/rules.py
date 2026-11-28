"""Layer A: run the free rules (one SQL file per criterion) and collect candidate signals.

A rule produces candidates and priorities, never verdicts. Every rule file
returns the same columns:

    entry_number, user_id, amount, detail, exonerated (0/1), exoneration

and carries its meaning in header comments (``-- criterion:``, ``-- exoneration:``,
``-- standard:``). Files starting with ``00`` are setup scripts. A rule whose
tables are missing is reported as "not testable" instead of failing the run.

Usage: uv run python -m engine.rules data/practice
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

from engine.db import client, database_name, query

RULES_DIR = Path(__file__).resolve().parent.parent / "rules"
COLUMNS = ["entry_number", "user_id", "amount", "detail", "exonerated", "exoneration"]


def header(sql: str) -> dict[str, str]:
    return {m.group(1): m.group(2).strip() for m in re.finditer(r"^--\s*(\w+):\s*(.+)$", sql, re.M)}


def body(sql: str) -> str:
    """A rule file is one SELECT; only comment lines are removed (a ';' may occur inside its strings)."""
    return "\n".join(line for line in sql.splitlines() if not line.lstrip().startswith("--")).strip().rstrip(";")


def statements(sql: str) -> list[str]:
    body = "\n".join(line for line in sql.splitlines() if not line.lstrip().startswith("--"))
    return [s.strip() for s in body.split(";") if s.strip()]


def run(dataset_dir: Path) -> dict:
    database = database_name(dataset_dir.name)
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
                rows = query(body(sql))
                missing = [c for c in COLUMNS if rows and c not in rows[0]]
                if missing:
                    raise ValueError(f"rule must return {COLUMNS}; missing {missing}")
                for row in rows:
                    signals.append({"rule": path.stem, **{c: row[c] for c in COLUMNS}})
                meta.update(status="ok", candidates=len(rows), exonerated=sum(1 for r in rows if r["exonerated"]))
        except Exception as error:  # a missing table or column degrades the rule, it does not stop the run
            meta.update(status="not testable", error=str(error).splitlines()[0][:300])
        report["rules"].append(meta)
    for s in signals:
        s["amount"] = float(s["amount"] or 0)
        s["exonerated"] = int(s["exonerated"])
    out = dataset_dir / "signals.json"
    out.write_text(json.dumps({"report": report, "signals": signals}, indent=1, ensure_ascii=False), encoding="utf-8")
    return {"report": report, "signals": signals}


def summary(result: dict) -> str:
    lines = []
    for rule in result["report"]["rules"]:
        lines.append(f"{rule['rule']:<34} {rule['status']:<13} "
                     f"{rule.get('candidates', ''):>6} candidates, {rule.get('exonerated', ''):>6} exonerated  {rule.get('error', '')}")
    per_user: dict[str, dict] = {}
    for s in result["signals"]:
        if s["exonerated"]:
            continue
        u = per_user.setdefault(s["user_id"], {"n": 0, "amount": 0.0, "rules": set()})
        u["n"] += 1
        u["amount"] += s["amount"]
        u["rules"].add(s["rule"])
    lines.append("")
    for user, u in sorted(per_user.items(), key=lambda kv: (-len(kv[1]["rules"]), -kv[1]["amount"]))[:25]:
        lines.append(f"{user:<10} {u['n']:>5} open signals  {u['amount']:>14,.2f}  {sorted(u['rules'])}")
    return "\n".join(lines)


if __name__ == "__main__":
    print(summary(run(Path(sys.argv[1]))))
