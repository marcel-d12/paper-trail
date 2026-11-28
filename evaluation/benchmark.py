"""Benchmark the pipeline on the red team's synthetic companies and write ``evaluation/RESULTS.md``.

    uv run python -m evaluation.benchmark data/synth-1 data/synth-2 data/synth-3
    uv run python -m evaluation.benchmark --no-prepare --seeds 10 data/synth-1      # reuse the loaded data and signals

Our own selection runs through ``engine.simulate`` exactly as the cockpit's budget mode would, against the
company's documents served by a mock transport. The comparison strategies use the same loop, reader and proof
code; only the choice of requests differs:

* ``random``            every ledger entry is equally likely (classical random sampling)
* ``mus``               probability proportional to the entry's amount (monetary unit sampling, ISA 530)
* ``random_flagged``    random among the entries our rules flagged (our rules, no ranking)
* ``mus_flagged``       proportional to amount among the flagged entries
* ``naive``             our requests, but the accusation names whoever stands on the flagged ledger lines

This file is the only place that reads ``truth.json`` (through the red team's scorer and for the gap list).
Nothing here calls a network service other than ClickHouse during ``prepare``.
"""

from __future__ import annotations

import argparse
import csv
import gzip
import json
import random
import statistics
import sys
import time
from pathlib import Path
from typing import Any

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from engine import simulate  # noqa: E402
from engine.config import load_config, request_cap  # noqa: E402
from evaluation import score  # noqa: E402
from evaluation.pbc import load_index, mock_documents  # noqa: E402

HERE = Path(__file__).resolve().parent
SAMPLERS = ("random", "mus", "random_flagged", "mus_flagged")
CURVE_FILE = "baseline_curves.json"  # per dataset; engine.priority reads it for the comparison lines

# Record kinds the practice company has and a synthetic company may lack. A rule that names such a table fails
# on its absence; until the rules tolerate that themselves, the benchmark gives them an empty table to read.
OPTIONAL_TABLES = {
    "rec_tax_filings": ["filed_on", "tax", "period", "tax_authority", "amount", "journal_entry"],
    "rec_share_register": ["holder", "class", "shares", "par_value", "paid_in", "acquired_on"],
}


def ensure_optional_tables(database: str) -> list[str]:
    """Evaluation-side shim: empty stand-ins for optional record tables. Returns the tables it had to create."""
    from engine.db import client, query

    present = {r["name"] for r in query("select name from system.tables where database = %(d)s", {"d": database})}
    created = []
    for table, columns in OPTIONAL_TABLES.items():
        if table in present:
            continue
        cols = ", ".join(f"`{c}` String" for c in columns)
        client().command(f"create table {database}.`{table}` ({cols}, `_file` String, `_line` UInt32) "
                         "engine = MergeTree order by tuple()")
        created.append(table)
    return created


# ---- what the strategies may know: the ledger and our own signals ---------------------------------------------

def ledger_amounts(dataset_dir: Path) -> dict[str, float]:
    """Entry number -> sum of its debits, in file order."""
    path = next(iter(sorted((dataset_dir / "raw").glob("*.csv.gz"))))
    amounts: dict[str, float] = {}
    with gzip.open(path, "rt", encoding="utf-8-sig", newline="") as fh:
        reader = csv.reader(fh)
        header = next(reader)
        number, debit = header.index("Entry number"), header.index("Debit")
        for row in reader:
            if row:
                amounts[row[number]] = amounts.get(row[number], 0.0) + float(row[debit].replace(",", "") or 0)
    return amounts


def flagged_entries(dataset_dir: Path) -> list[str]:
    signals = json.loads((dataset_dir / "signals.json").read_text(encoding="utf-8"))["signals"]
    return list(dict.fromkeys(s["entry_number"] for s in signals if not s["exonerated"]))


def sample_order(entries: list[str], weights: list[float] | None, rng: random.Random) -> list[str]:
    """A random order without replacement; with weights, earlier places go to heavier entries more often."""
    if weights is None:
        order = list(entries)
        rng.shuffle(order)
        return order
    # Efraimidis-Spirakis: weighted sampling without replacement by sorting on u ** (1 / w)
    keyed = [(rng.random() ** (1.0 / max(w, 1e-9)), e) for e, w in zip(entries, weights)]
    return [e for _, e in sorted(keyed, reverse=True)]


# ---- judging ---------------------------------------------------------------------------------------------

def document_entries(dataset_dir: Path) -> dict[str, set[str]]:
    """Document ID -> the entries behind which it sits (a master record comes with every entry of its party)."""
    out: dict[str, set[str]] = {}
    for number, ready in load_index(dataset_dir)["entries"].items():
        for doc in ready["documents"]:
            out.setdefault(doc["document_id"], set()).add(number)
    return out


def proven_after(accusation: dict, steps: list[dict], doc_entry: dict[str, set[str]]) -> int:
    """Metered requests made when the last cited document had arrived (the moment the accusation became possible)."""
    at = {s["transaction_id"]: s["metered_so_far"] for s in steps}

    def arrived(document: str) -> int:
        return min((at[e] for e in doc_entry.get(document, ()) if e in at), default=0)

    return max((arrived(d) for d in accusation["document_ids"]), default=0)


def judge_run(company: score.Company, result: dict, doc_entry: dict[str, set[str]]) -> dict:
    verdict = score.judge(company, result["submission"]["requests"], result["submission"]["accusations"])
    found_at: dict[str, int] = {}
    false_at: list[int] = []
    for accusation, detail in zip(result["accusations"], [d for d in verdict["details"]]):
        when = proven_after(accusation, result["steps"], doc_entry)
        if detail["verdict"] == "right":
            found_at[detail["person_id"]] = min(when, found_at.get(detail["person_id"], when))
        elif detail["verdict"] == "wrong":
            false_at.append(when)
    verdict["found_at"] = found_at
    verdict["false_at"] = false_at
    verdict["stopped_because"] = result["stopped_because"]
    return verdict


def curve(found_at: dict[str, int], false_at: list[int], upto: int) -> list[dict]:
    return [{"requests": n, "persons_found": sum(1 for at in found_at.values() if at <= n),
             "false_accusations": sum(1 for at in false_at if at <= n)} for n in range(upto + 1)]


# ---- the naive accuser -------------------------------------------------------------------------------------

def naive_accuser(seen: set[tuple[str, str]]):
    """Accuse whoever stands on the flagged ledger lines of the case just asked about, citing what came back."""
    def on_answer(item: dict, answer: dict, state: dict) -> list[dict]:
        documents = [d["document_id"] for d in (answer or {}).get("documents") or []]
        if not documents:
            return []  # the API takes no accusation without a received document
        run = state["run"]
        entry = item["transaction_id"]
        case_ids = {s["case_id"] for s in run["signals"] for src in s["sources"] if src.get("transaction_id") == entry}
        persons = {p["person_id"]: p for p in run["persons"]}
        out = []
        for link in run["person_case_links"]:
            if link["case_id"] not in case_ids or link["person_id"] not in persons or link["status"] == "cleared":
                continue
            key = (link["person_id"], link["case_id"])
            if key in seen:
                continue
            seen.add(key)
            entries = list(dict.fromkeys(src["transaction_id"] for s in run["signals"] if s["case_id"] == link["case_id"]
                                         for src in s["sources"] if src.get("transaction_id")))[:100]
            person = persons[link["person_id"]]
            out.append({"name": person["name"], "employee_id": str(person["employee_number"]),
                        "transaction_ids": entries or [entry], "document_ids": documents[:3],
                        "reasoning": "Named as preparer or approver on the flagged ledger lines of this case; "
                                     "no document was read (naive comparison strategy).",
                        "case_id": link["case_id"], "after_requests": 0})
        return out
    return on_answer


# ---- gaps ---------------------------------------------------------------------------------------------------

def explain_misses(dataset_dir: Path, company: score.Company, ours: dict, verdict: dict, doc_entry: dict[str, set[str]]) -> list[dict]:
    """For every culprit our run did not find: at which stage it broke. Reads the truth; evaluation only."""
    signals = json.loads((dataset_dir / "signals.json").read_text(encoding="utf-8"))["signals"]
    by_entry: dict[str, list[dict]] = {}
    for s in signals:
        by_entry.setdefault(s["entry_number"], []).append(s)
    work = Path(ours["work_dir"])
    run = json.loads((work / "run.json").read_text(encoding="utf-8"))
    answers = json.loads((work / "documents.json").read_text(encoding="utf-8"))
    requested = set(ours["submission"]["requests"])
    first_queue = json.loads((dataset_dir / "sim" / "_empty" / "run.json").read_text(encoding="utf-8"))["next_requests"]
    rank_of_case: dict[str, int] = {}
    case_of_entry = {src["transaction_id"]: s["case_id"] for s in run["signals"] for src in s["sources"] if src.get("transaction_id")}
    first_case_of_entry = dict(case_of_entry)
    for rank, item in enumerate(first_queue, start=1):
        case_id = first_case_of_entry.get(item["transaction_id"])
        if case_id:
            rank_of_case.setdefault(case_id, rank)
    received = {d for d, entries in doc_entry.items() if entries & requested}
    links = {(link["person_id"], link["case_id"]): link for link in run["person_case_links"]}
    gaps = []
    for scheme in company.truth["schemes"]:
        scheme_entries = set(scheme["entries"]) | set(scheme.get("context_entries") or [])
        for part in scheme["guilty"]:
            person = part["person"]
            if person["person_id"] in verdict["found_at"]:
                continue
            own = set(part["entries"])
            fired = sorted({s["rule"] for e in own | scheme_entries for s in by_entry.get(e, [])})
            open_rules = sorted({s["rule"] for e in own | scheme_entries for s in by_entry.get(e, []) if not s["exonerated"]})
            cases = sorted({case_of_entry[e] for e in own | scheme_entries if e in case_of_entry})
            asked = sorted(e for e in requested if e in own | scheme_entries)
            proof_sets = [set(p) for p in part["proof_sets"]]
            have_proof = any(p <= received for p in proof_sets)
            person_links = [links[k] for k in links if k[0] == person["person_id"] and k[1] in cases]
            named = sum(1 for a in answers.get("answers", []) for f in a.get("facts", [])
                        if person["person_id"] in json.dumps(f) or person["name"] in json.dumps(f))
            if not fired:
                stage = "no rule fired"
            elif not open_rules:
                stage = "rule fired, cleared at rule level"
            elif not asked:
                stage = "rule fired, never asked (ranked too low or stopped before)"
            elif not have_proof:
                stage = "asked, but the proving documents sit behind another entry"
            elif not named:
                stage = "proving documents received, reader found no fact naming the person"
            elif not person_links:
                stage = "person named in the facts, but no link to the case"
            else:
                best = max(person_links, key=lambda link: link["proof_level"])
                stage = f"facts present, proof level {best['proof_level']} ({best['status']})"
            gaps.append({
                "dataset": dataset_dir.name, "scheme": scheme["id"], "pattern": scheme["pattern"],
                "person": person["name"], "role": part["role"], "stage": stage,
                "rules_fired": fired, "rules_open": open_rules, "cases": cases,
                "first_rank": min((rank_of_case[c] for c in cases if c in rank_of_case), default=None),
                "entries_asked": asked, "proof_documents_received": have_proof, "facts_naming_person": named,
                "links": [{"case_id": link["case_id"], "proof_level": link["proof_level"], "status": link["status"],
                           "note": link.get("proof_note"),
                           "suspicion": round(link["suspicion"]["posterior_probability"], 3)} for link in person_links],
                "hint": scheme["hint"], "min_requests": scheme["min_requests"],
            })
    return gaps


# ---- one company -------------------------------------------------------------------------------------------

def run_company(dataset_dir: Path, *, prepare: bool, load: bool, seeds: int, config: dict, strategies: set[str]) -> dict:
    dataset_dir = dataset_dir.resolve()
    started = time.time()
    timings: dict[str, Any] = {}
    shim: list[str] = []
    rule_report = None
    if prepare:
        def before(database: str) -> None:
            shim.extend(ensure_optional_tables(database))
        prepared = simulate.prepare(dataset_dir, load=load, before_rules=before)
        timings.update(prepared["timings"])
        rule_report = [{k: r.get(k) for k in ("rule", "status", "candidates", "exonerated", "open", "cases", "error")}
                       for r in prepared["rules"] if not r["rule"].startswith("00")]
    documents = mock_documents(dataset_dir)
    company = score.Company(dataset_dir)
    doc_entry = document_entries(dataset_dir)
    cap = request_cap(dataset_dir.name, config)
    out: dict[str, Any] = {"dataset": dataset_dir.name, "guilty": len(company.guilty), "cap": cap, "shim_tables": shim,
                           "rules": rule_report, "runs": {}, "curves": {}}

    t = time.time()
    ours = simulate.run(dataset_dir, documents, label="ours", config=config)
    timings["ours_loop"] = round(time.time() - t, 1)
    verdict = judge_run(company, ours, doc_entry)
    out["runs"]["ours"] = verdict
    out["stop"] = ours["stop"]
    out["steps"] = ours["steps"]
    out["gaps"] = explain_misses(dataset_dir, company, ours, verdict, doc_entry)
    out["curves"]["ours"] = curve(verdict["found_at"], verdict["false_at"], cap)

    full = ours
    if "ours_to_cap" in strategies and ours["stopped_because"] == "stop line reached":
        full = simulate.run(dataset_dir, documents, label="ours_to_cap", respect_stop_line=False, config=config)
        full_verdict = judge_run(company, full, doc_entry)
        out["runs"]["ours_to_cap"] = full_verdict
        out["curves"]["ours_to_cap"] = curve(full_verdict["found_at"], full_verdict["false_at"], cap)

    if "naive" in strategies:
        order = ours["submission"]["requests"]
        naive = simulate.run(dataset_dir, documents, label="naive", config=config, rebuild_every=10 ** 6,
                             chooser=simulate.fixed_order_chooser(order, "same requests as our selection"),
                             on_answer=naive_accuser(set()), accuse_from_drafts=False)
        naive_verdict = judge_run(company, naive, doc_entry)
        out["runs"]["naive"] = naive_verdict
        out["curves"]["naive"] = curve(naive_verdict["found_at"], naive_verdict["false_at"], cap)

    amounts = ledger_amounts(dataset_dir)
    flagged = flagged_entries(dataset_dir)
    pools = {"random": (list(amounts), None), "mus": (list(amounts), [amounts[e] for e in amounts]),
             "random_flagged": (flagged, None), "mus_flagged": (flagged, [amounts.get(e, 0.0) for e in flagged])}
    t = time.time()
    for name in SAMPLERS:
        if name not in strategies:
            continue
        entries, weights = pools[name]
        runs = []
        for seed in range(seeds):
            rng = random.Random(f"{dataset_dir.name}-{name}-{seed}")
            order = sample_order(entries, weights, rng)
            result = simulate.run(dataset_dir, documents, label=f"{name}-{seed}", budget=cap, config=config,
                                  rebuild_every=10 ** 6, chooser=simulate.fixed_order_chooser(order, f"{name} sample"))
            runs.append(judge_run(company, result, doc_entry))
        out["runs"][name] = summarise(runs)
        curves = [curve(r["found_at"], r["false_at"], cap) for r in runs]
        out["curves"][name] = [{"requests": n,
                                "persons_found": round(statistics.fmean(c[n]["persons_found"] for c in curves), 3),
                                "false_accusations": round(statistics.fmean(c[n]["false_accusations"] for c in curves), 3)}
                               for n in range(cap + 1)]
    timings["baselines"] = round(time.time() - t, 1)
    timings["total"] = round(time.time() - started, 1)
    out["timings"] = timings
    write_curves(dataset_dir, out)
    return out


def summarise(runs: list[dict]) -> dict:
    """Mean and spread over the random seeds of one sampling strategy."""
    keys = ("found", "false_accusations", "unsupported", "requests_metered", "rejected")
    summary: dict[str, Any] = {"seeds": len(runs), "guilty": runs[0]["guilty"]}
    for key in keys:
        values = [r[key] for r in runs]
        summary[key] = round(statistics.fmean(values), 2)
        summary[key + "_min"], summary[key + "_max"] = min(values), max(values)
        summary[key + "_sd"] = round(statistics.pstdev(values), 2)
    return summary


def write_curves(dataset_dir: Path, company_result: dict) -> None:
    """The comparison lines for the UI, measured here; ``engine.priority.baseline_curves`` reads this file."""
    data = {"dataset": dataset_dir.name, "measured_by": "evaluation/benchmark.py on a synthetic company with known truth",
            "x": "metered requests", "y": "persons rightly accused (judged against the hidden truth)",
            "curves": {name: [{"requests": p["requests"], "persons_proven": p["persons_found"]} for p in points]
                       for name, points in company_result["curves"].items()}}
    (dataset_dir / CURVE_FILE).write_text(json.dumps(data, indent=1) + "\n", encoding="utf-8")


# ---- report --------------------------------------------------------------------------------------------------

LABELS = {"ours": "Paper Trail (rules, ranking, stop line)", "ours_to_cap": "Paper Trail, ignoring the stop line (to the cap)",
          "naive": "same requests, accuse the name on the ledger lines",
          "random": "random sampling of the ledger", "mus": "monetary unit sampling of the ledger (ISA 530)",
          "random_flagged": "random among the flagged entries", "mus_flagged": "by amount among the flagged entries"}


def number(value: Any) -> str:
    if value is None:
        return "-"
    return f"{value:g}" if isinstance(value, float) else str(value)


def overall(results: list[dict], name: str) -> dict | None:
    rows = [r["runs"][name] for r in results if name in r["runs"]]
    if not rows:
        return None
    keys = ("found", "false_accusations", "unsupported", "requests_metered")
    total = {k: round(sum(r[k] for r in rows), 2) for k in keys}
    total["guilty"] = sum(r["guilty"] for r in rows)
    total["per_person"] = round(total["requests_metered"] / total["found"], 1) if total["found"] else None
    return total


def at(results: list[dict], name: str, n: int) -> float | None:
    values = [r["curves"][name][min(n, len(r["curves"][name]) - 1)]["persons_found"] for r in results if name in r["curves"]]
    return round(sum(values), 2) if values else None


def markdown(results: list[dict], seeds: int) -> str:
    names = [n for n in LABELS if any(n in r["runs"] for r in results)]
    guilty = sum(r["guilty"] for r in results)
    lines = ["# Benchmark on synthetic companies with known truth", "",
             f"{len(results)} companies written by a red-team session that never saw the detection code "
             f"(`evaluation/generate.py`), {guilty} culprits in total. Every strategy uses the same reader and proof code; "
             "only the choice of requests differs. An accusation is right when the person is responsible and at least "
             f"one cited entry is part of what they did (the organisers' rule). Sampling strategies: mean over {seeds} seeds, "
             "each spending the full cap. All weights are still preliminary; nothing was tuned on these companies.", "",
             "## Overall", "",
             "| Strategy | Culprits found | False accusations | Unsupported | Requests | Requests per culprit found |",
             "|---|---|---|---|---|---|"]
    for name in names:
        total = overall(results, name)
        lines.append(f"| {LABELS[name]} | {number(total['found'])} of {total['guilty']} | {number(total['false_accusations'])} | "
                     f"{number(total['unsupported'])} | {number(total['requests_metered'])} | {number(total['per_person'])} |")
    lines += ["", "## Culprits found after n requests (all companies together)", "",
              "| Strategy | " + " | ".join(f"n = {n}" for n in (5, 10, 20, 40, 60)) + " |", "|---|" + "---|" * 5]
    for name in names:
        lines.append(f"| {LABELS[name]} | " + " | ".join(number(at(results, name, n)) for n in (5, 10, 20, 40, 60)) + " |")
    lines += ["", "## Per company", "",
              "| Company | Strategy | Found | False | Unsupported | Requests | Stopped because |", "|---|---|---|---|---|---|---|"]
    for r in results:
        for name in names:
            run = r["runs"].get(name)
            if run:
                lines.append(f"| {r['dataset']} | {name} | {number(run['found'])} of {run['guilty']} | "
                             f"{number(run['false_accusations'])} | {number(run['unsupported'])} | "
                             f"{number(run['requests_metered'])} | {run.get('stopped_because', 'cap')} |")
    gaps = [g for r in results for g in r["gaps"]]
    lines += ["", "## Where our run lost culprits", ""]
    if not gaps:
        lines.append("No culprit was missed.")
    else:
        stages: dict[str, list[dict]] = {}
        for g in gaps:
            stages.setdefault(g["stage"], []).append(g)
        lines += ["| Stage where it broke | Culprits lost | Patterns |", "|---|---|---|"]
        for stage, items in sorted(stages.items(), key=lambda kv: -len(kv[1])):
            patterns = sorted({g["pattern"] for g in items})
            lines.append(f"| {stage} | {len(items)} | {'; '.join(patterns)} |")
        lines += ["", "| Company | Pattern | Role | Stage | Rules that fired | First rank | Asked |", "|---|---|---|---|---|---|---|"]
        for g in gaps:
            lines.append(f"| {g['dataset']} | {g['pattern']} | {g['role']} | {g['stage']} | "
                         f"{', '.join(g['rules_fired']) or '-'} | {number(g['first_rank'])} | {len(g['entries_asked'])} |")
    wrong = [(r["dataset"], d) for r in results for d in r["runs"]["ours"]["details"] if d["verdict"] != "right"]
    lines += ["", "## Our wrong or rejected accusations", ""]
    if not wrong:
        lines.append("None.")
    for dataset, d in wrong:
        lines.append(f"- {dataset}: {d['verdict']}: {d.get('why') or '; '.join(d.get('problems', []))} "
                     f"({d['entries_cited']} entries, {d['documents_cited']} documents cited)")
    lines += ["", "## Timings (seconds)", "", "| Company | Load | Rules | First export | Our loop | Baselines | Total |", "|---|---|---|---|---|---|---|"]
    for r in results:
        t = r["timings"]
        lines.append(f"| {r['dataset']} | {number(t.get('load'))} | {number(t.get('rules'))} | {number(t.get('first_export'))} | "
                     f"{number(t.get('ours_loop'))} | {number(t.get('baselines'))} | {number(t.get('total'))} |")
    shims = sorted({t for r in results for t in r["shim_tables"]})
    if shims:
        lines += ["", f"Note: the synthetic companies lack the record tables {', '.join(shims)}; the benchmark created empty "
                      "stand-ins so that the rules naming them could run."]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Benchmark the pipeline on synthetic companies.")
    parser.add_argument("datasets", nargs="+", type=Path)
    parser.add_argument("--no-prepare", action="store_true", help="reuse signals.json and the cached exporter inputs")
    parser.add_argument("--no-load", action="store_true", help="prepare, but do not load into ClickHouse again")
    parser.add_argument("--seeds", type=int, default=10)
    parser.add_argument("--only", default="ours_to_cap,naive," + ",".join(SAMPLERS), help="comparison strategies to run")
    parser.add_argument("--out", type=Path, default=HERE / "RESULTS.md")
    parser.add_argument("--json", type=Path, default=HERE / "results.json")
    args = parser.parse_args(argv)
    config = load_config()
    strategies = {s for s in args.only.split(",") if s}
    results = []
    for dataset in args.datasets:
        result = run_company(dataset, prepare=not args.no_prepare, load=not args.no_load, seeds=args.seeds,
                             config=config, strategies=strategies)
        ours = result["runs"]["ours"]
        print(f"{result['dataset']}: found {ours['found']} of {ours['guilty']}, false {ours['false_accusations']}, "
              f"requests {ours['requests_metered']}, stopped: {ours['stopped_because']}, {result['timings']}", flush=True)
        results.append(result)
    args.out.write_text(markdown(results, args.seeds), encoding="utf-8")
    args.json.write_text(json.dumps(results, indent=1, ensure_ascii=False, default=str) + "\n", encoding="utf-8")
    print(f"written: {args.out} and {args.json}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
