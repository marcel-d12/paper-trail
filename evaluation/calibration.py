"""How well calibrated are the suspicion values the engine states? An EVALUATION tool.

It reads the hidden truth of the red team's synthetic companies (``truth.json``), which the
detection side never does, and compares it with the run files the benchmark wrote
(``<dataset>/sim/<strategy>/run.json``). It reports numbers and changes nothing: no ratio,
no threshold and no file of the engine is touched.

A forecast is the stated suspicion of one person-case link. It counts as "came true" when the
person is responsible according to the truth AND the case holds at least one ledger entry that is
part of what that person did (the organisers' rule for a correct accusation). A second, looser
label asks only whether the person is responsible for anything.

Usage:
    uv run python -m evaluation.calibration                              # <repository>/data/synth-*
    uv run python -m evaluation.calibration --data /path/to/data --strategy ours --json report.json
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from collections import defaultdict
from pathlib import Path

from engine import inference

REPO_ROOT = Path(__file__).resolve().parent.parent


def staff_count(dataset_dir: Path) -> int | None:
    """Rows of the staff directory (lines after the first blank line, minus the header), if the file is there."""
    path = dataset_dir / "records" / "company" / "staff-directory.csv"
    if not path.exists():
        return None
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    try:
        start = next(i for i, line in enumerate(lines) if not line.strip())
    except StopIteration:
        start = -1
    rows = [line for line in lines[start + 1:] if line.strip()]
    return max(0, len(rows) - 1)


def collect(dataset_dir: Path, strategy: str) -> list[dict]:
    """One record per person-case link of the run file, labelled from the truth."""
    truth = json.loads((dataset_dir / "truth.json").read_text(encoding="utf-8"))
    run = json.loads((dataset_dir / "sim" / strategy / "run.json").read_text(encoding="utf-8"))
    guilty_entries: dict[str, set[str]] = defaultdict(set)
    for person in truth.get("guilty", []):
        guilty_entries[person["person_id"]].update(person.get("entries", []))
    case_entries: dict[str, set[str]] = defaultdict(set)
    for signal in run.get("signals", []):
        for source in signal.get("sources", []):
            if source.get("transaction_id"):
                case_entries[signal["case_id"]].add(source["transaction_id"])
    for item in run.get("evidence", []):
        transaction = (item.get("source") or {}).get("transaction_id")
        if transaction and item.get("case_id"):
            case_entries[item["case_id"]].add(transaction)
    records = []
    for link in run.get("person_case_links", []):
        person = link["person_id"]
        suspicion = link["suspicion"]
        evidence = 1.0
        for ratio in suspicion.get("likelihood_ratios", []):
            evidence *= float(ratio["ratio"])
        records.append({
            "dataset": dataset_dir.name, "person_id": person, "case_id": link["case_id"],
            "probability": float(suspicion["posterior_probability"]), "evidence": evidence,
            "proof_level": int(link.get("proof_level", 0)), "status": link.get("status", ""),
            "responsible_for_this_case": int(bool(guilty_entries.get(person) and case_entries[link["case_id"]] & guilty_entries[person])),
            "responsible_at_all": int(person in guilty_entries),
        })
    return records


def scores(probabilities: list[float], labels: list[int], bins: int = 10) -> dict:
    base = sum(labels) / len(labels)
    reference = base * (1.0 - base)  # Brier score of always stating the base rate
    brier = inference.brier_score(probabilities, labels)
    return {
        "forecasts": len(labels), "came_true": sum(labels), "base_rate": round(base, 4),
        "brier": round(brier, 5), "brier_of_base_rate": round(reference, 5),
        "skill": round(1.0 - brier / reference, 4) if reference > 0 else None,
        "log_loss": round(inference.log_loss(probabilities, labels), 5),
        "log_loss_of_base_rate": round(inference.log_loss([base] * len(labels), labels), 5) if 0 < base < 1 else None,
        "expected_calibration_error": round(inference.expected_calibration_error(probabilities, labels, bins), 5),
        "reliability": inference.reliability_bins(probabilities, labels, bins),
    }


def leave_one_dataset_out(records: list[dict], label: str) -> tuple[list[float], list[int]]:
    """Recalibrated forecasts where the map for each company was fitted on the other companies only."""
    datasets = sorted({r["dataset"] for r in records})
    forecasts: list[float] = []
    labels: list[int] = []
    for held_out in datasets:
        train = [r for r in records if r["dataset"] != held_out]
        test = [r for r in records if r["dataset"] == held_out]
        if not train or not test:
            continue
        fit = inference.isotonic_regression([r["probability"] for r in train], [r[label] for r in train])
        forecasts += [fit.predict(r["probability"]) for r in test]
        labels += [r[label] for r in test]
    return forecasts, labels


def analyse(records: list[dict], threshold: float, staff: dict[str, int | None], alpha: float) -> dict:
    report: dict = {"links": len(records), "datasets": sorted({r["dataset"] for r in records})}
    probabilities = [r["probability"] for r in records]
    for label in ("responsible_for_this_case", "responsible_at_all"):
        labels = [r[label] for r in records]
        block: dict = {"stated": scores(probabilities, labels)}
        fit = inference.isotonic_regression(probabilities, labels)
        in_sample = [fit.predict(p) for p in probabilities]
        block["recalibrated_in_sample"] = {k: v for k, v in scores(in_sample, labels).items() if k != "reliability"}
        held_out_forecasts, held_out_labels = leave_one_dataset_out(records, label)
        if held_out_labels and 0 < sum(held_out_labels) < len(held_out_labels):
            block["recalibrated_leave_one_company_out"] = {
                k: v for k, v in scores(held_out_forecasts, held_out_labels).items() if k != "reliability"}
        stated_values: dict[float, list[int]] = defaultdict(list)
        for p, y in zip(probabilities, labels):
            stated_values[round(p, 3)].append(y)
        block["map"] = [{"stated": value, "links": len(ys), "came_true": sum(ys), "recalibrated": round(fit.predict(value), 4)}
                        for value, ys in sorted(stated_values.items())]
        block["at_or_above_threshold"] = {
            "threshold": threshold,
            "stated": sum(1 for p in probabilities if p >= threshold),
            "stated_came_true": sum(y for p, y in zip(probabilities, labels) if p >= threshold),
            "recalibrated": sum(1 for p in in_sample if p >= threshold),
        }
        report[label] = block
    by_level: dict[int, list[dict]] = defaultdict(list)
    for r in records:
        by_level[r["proof_level"]].append(r)
    report["by_proof_level"] = [{
        "proof_level": level, "links": len(rows), "responsible_for_this_case": sum(r["responsible_for_this_case"] for r in rows),
        "mean_stated": round(sum(r["probability"] for r in rows) / len(rows), 4),
    } for level, rows in sorted(by_level.items())]
    by_status: dict[str, list[dict]] = defaultdict(list)
    for r in records:
        by_status[r["status"]].append(r)
    report["by_status"] = [{
        "status": status, "links": len(rows), "responsible_for_this_case": sum(r["responsible_for_this_case"] for r in rows),
    } for status, rows in sorted(by_status.items())]
    # What-if, with no guarantee attached: the hand-set ratios are not valid e-values. It shows what the e-BH rule
    # would do today if the product of a link's ratios were taken as its evidence.
    what_if = []
    for dataset in report["datasets"]:
        rows = [r for r in records if r["dataset"] == dataset]
        m = staff.get(dataset) or len({r["person_id"] for r in rows})
        best: dict[str, dict] = {}
        for r in rows:  # one candidate per person: the link with the most evidence
            if r["person_id"] not in best or r["evidence"] > best[r["person_id"]]["evidence"]:
                best[r["person_id"]] = r
        people = list(best.values())
        chosen = inference.e_bh([r["evidence"] for r in people], alpha, m=max(m, len(people)))
        picked = [people[i] for i in chosen.selected]
        what_if.append({"dataset": dataset, "candidates_m": m, "selected": len(picked),
                        "responsible": sum(r["responsible_at_all"] for r in picked),
                        "not_responsible": sum(1 - r["responsible_at_all"] for r in picked),
                        "selected_with_proof_level_3": sum(1 for r in picked if r["proof_level"] >= 3),
                        "evidence_needed": None if chosen.threshold is None else round(chosen.threshold, 1)})
    report["what_if_e_bh"] = {"alpha": alpha, "note": "hand-set ratios are not valid e-values: a what-if, no guarantee", "per_dataset": what_if}
    return report


def render(report: dict) -> str:
    lines = [f"{report['links']} person-case links from {len(report['datasets'])} companies ({', '.join(report['datasets'])})", ""]
    for label, title in (("responsible_for_this_case", "Label: responsible, and the case holds one of their entries (the organisers' rule)"),
                         ("responsible_at_all", "Label: responsible for anything")):
        block = report[label]
        stated = block["stated"]
        lines.append(title)
        lines.append(f"  came true: {stated['came_true']} of {stated['forecasts']} (base rate {stated['base_rate']:.1%})")
        lines.append(f"  {'':<34}{'Brier':>9}{'skill':>9}{'log loss':>10}{'ECE':>8}")
        lines.append(f"  {'always the base rate':<34}{stated['brier_of_base_rate']:>9.4f}{0.0:>9.3f}"
                     f"{(stated['log_loss_of_base_rate'] or float('nan')):>10.4f}{'':>8}")
        rows = [("stated suspicion", stated), ("isotonic, fitted on all (in sample)", block["recalibrated_in_sample"])]
        if "recalibrated_leave_one_company_out" in block:
            rows.append(("isotonic, leave one company out", block["recalibrated_leave_one_company_out"]))
        for name, s in rows:
            lines.append(f"  {name:<34}{s['brier']:>9.4f}{(s['skill'] if s['skill'] is not None else float('nan')):>9.3f}"
                         f"{s['log_loss']:>10.4f}{s['expected_calibration_error']:>8.4f}")
        lines.append("  reliability of the stated suspicion (bin, links, mean stated, observed):")
        for row in stated["reliability"]:
            lines.append(f"    {row['low']:.1f}-{row['high']:.1f}  {row['count']:>4}  {row['mean_forecast']:>7.3f}  {row['observed']:>7.3f}")
        lines.append("  what recalibration would do to each stated value (stated, links, came true, recalibrated):")
        for row in block["map"]:
            lines.append(f"    {row['stated']:>6.3f}  {row['links']:>4}  {row['came_true']:>3}  {row['recalibrated']:>7.3f}")
        above = block["at_or_above_threshold"]
        lines.append(f"  links at or above the suspicion threshold {above['threshold']}: {above['stated']} stated "
                     f"({above['stated_came_true']} came true), {above['recalibrated']} after recalibration")
        lines.append("")
    lines.append("By proof level (links, of which responsible for this case, mean stated suspicion):")
    for row in report["by_proof_level"]:
        lines.append(f"  level {row['proof_level']}: {row['links']:>4}  {row['responsible_for_this_case']:>3}  {row['mean_stated']:.3f}")
    lines.append("By status (links, of which responsible for this case):")
    for row in report["by_status"]:
        lines.append(f"  {row['status']:<16} {row['links']:>4}  {row['responsible_for_this_case']:>3}")
    what_if = report["what_if_e_bh"]
    lines.append("")
    lines.append(f"What-if: e-BH at alpha {what_if['alpha']} with the product of today's ratios as evidence ({what_if['note']})")
    for row in what_if["per_dataset"]:
        lines.append(f"  {row['dataset']}: m={row['candidates_m']}, selected {row['selected']} "
                     f"(responsible {row['responsible']}, not responsible {row['not_responsible']}, with proof level 3 or more {row['selected_with_proof_level_3']}), "
                     f"evidence needed {row['evidence_needed']}")
    return "\n".join(lines)


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--data", type=Path, default=REPO_ROOT / "data", help="folder that holds the synth-* datasets")
    parser.add_argument("--strategy", default="ours", help="which simulation's run file to read (folder under sim/)")
    parser.add_argument("--alpha", type=float, default=0.1, help="level of the e-BH what-if")
    parser.add_argument("--json", type=Path, help="also write the report as JSON")
    args = parser.parse_args(argv)

    datasets = [d for d in sorted(args.data.glob("synth-*"))
                if (d / "truth.json").exists() and (d / "sim" / args.strategy / "run.json").exists()]
    if not datasets:
        print(f"No synthetic company with truth.json and sim/{args.strategy}/run.json under {args.data}. "
              "Run the benchmark first.", file=sys.stderr)
        return 2
    records: list[dict] = []
    threshold = 0.9
    for dataset in datasets:
        records += collect(dataset, args.strategy)
        run = json.loads((dataset / "sim" / args.strategy / "run.json").read_text(encoding="utf-8"))
        threshold = float(run.get("thresholds", {}).get("accuse_min_probability", threshold))
    if not records:
        print("The run files hold no person-case links.", file=sys.stderr)
        return 2
    if not any(math.isfinite(r["probability"]) for r in records):
        print("No finite suspicion values.", file=sys.stderr)
        return 2
    report = analyse(records, threshold, {d.name: staff_count(d) for d in datasets}, args.alpha)
    print(render(report))
    if args.json:
        args.json.write_text(json.dumps(report, indent=1), encoding="utf-8")
        print(f"\nReport written to {args.json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
