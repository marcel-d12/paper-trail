"""Turn the signals of a run into one file in the data contract (``contract/schema.json``).

The case is the unit: one case per subject (a supplier, a payee, a customer, an
employee, a site, a process), and rules that hit the same subject are merged.
A person named on the ledger lines gets a link with proof level 0: they are on
the lines and may only be doing their job. Suspicion is an open calculation:
prior odds times named likelihood ratios from ``config/engine.json``, one
``probability_changed`` event per ratio. Nothing here is a verdict.

``build_run`` is pure (no network, no database) so it can be tested with small
synthetic input; ``export`` fetches what it needs from ClickHouse and the files.

Usage: uv run python -m engine.export data/practice
"""

from __future__ import annotations

import json
import re
import sys
import time
from collections import defaultdict
from pathlib import Path
from typing import Any

from engine import replay
from engine.config import load_config, request_cap

REPO_ROOT = Path(__file__).resolve().parent.parent
SCHEMA_FILE = REPO_ROOT / "contract" / "schema.json"
ON_THE_LINES = "on the ledger lines; may only be doing their job"
KEYBOARD_PROOF = "The system login record or a signed approval form for the posting time."


def ratio_name(rule: str) -> str:
    return re.sub(r"^\d+_", "", rule)


def probability(odds: float) -> float:
    return round(odds / (1 + odds), 6)


def split_standards(text: str) -> list[dict]:
    parts = [p.strip() for p in re.split(r",\s*(?=[A-Z]{2,5} \d)", text or "") if p.strip()]
    return [{"standard": p, "url": None} for p in parts]


def ledger_source(signal: dict) -> dict:
    return {"source_type": "ledger", "id": signal["source_file"], "transaction_id": signal["entry_number"],
            "locator": {"unit": "line", "value": str(signal["line"])}, "quote": signal["quote"]}


def calculation(signals: list[dict], signal_ids: dict[int, str], config: dict, cleared: bool) -> tuple[list[dict], float]:
    """Named ratios for one link, strongest rule first, and the resulting probability."""
    ratios_cfg = config["likelihood_ratios"]
    modifiers = config["modifiers"]
    by_rule: dict[str, list[dict]] = defaultdict(list)
    for s in signals:
        by_rule[s["rule"]].append(s)
    ratios = []
    for rule in sorted(by_rule, key=lambda r: (-ratios_cfg.get(r, config["default_likelihood_ratio"]), r)):
        first = max(by_rule[rule], key=lambda s: s["entry_amount"])
        ratios.append({"name": ratio_name(rule), "ratio": float(ratios_cfg.get(rule, config["default_likelihood_ratio"])),
                       "signal_id": signal_ids.get(id(first)), "evidence_id": None})
    if cleared:
        ratios.append({"name": "exoneration_holds", "ratio": float(modifiers["exoneration_holds"]), "signal_id": None, "evidence_id": None})
    else:
        if len(signals) >= config["pattern_repeats_min_signals"]:
            ratios.append({"name": "pattern_repeats", "ratio": float(modifiers["pattern_repeats"]), "signal_id": None, "evidence_id": None})
        if len(by_rule) >= 2 and modifiers.get("several_rules_agree", 1) != 1:
            ratios.append({"name": "several_rules_agree", "ratio": float(modifiers["several_rules_agree"]), "signal_id": None, "evidence_id": None})
    odds = config["prior_odds"]
    for r in ratios:
        odds *= r["ratio"]
    return ratios, probability(odds)


def build_run(
    *,
    dataset: str,
    signals_doc: dict,
    config: dict,
    staff: dict[str, dict],
    relations: list[dict],
    request_ledger: list[dict],
    exoneration_quotes: dict[tuple[str, int], str] | None = None,
    currency: str = "",
    generated_at: str | None = None,
    synthetic: bool = False,
) -> tuple[dict, dict]:
    """Return (run, notes). ``staff`` maps user ID to a row with person_id, name, employee_no, title, department, file, line, quote."""
    now = generated_at or time.strftime("%Y-%m-%dT%H:%M:%S%z")
    exoneration_quotes = exoneration_quotes or {}
    rules_meta = {r["rule"]: r for r in signals_doc["report"]["rules"]}
    limits = config["export"]
    notes: dict[str, Any] = {"cases_total": 0, "cleared_cases_left_out": 0, "signals_left_out": 0, "links_without_person": 0}

    by_subject: dict[str, list[dict]] = defaultdict(list)
    for s in signals_doc["signals"]:
        by_subject[s["subject"]].append(s)
    notes["cases_total"] = len(by_subject)

    def lr(rule: str) -> float:
        return float(config["likelihood_ratios"].get(rule, config["default_likelihood_ratio"]))

    # ---- one draft per case, with its probability, so cases can be ranked before IDs are given
    drafts = []
    for subject, sigs in by_subject.items():
        open_sigs = [s for s in sigs if not s["exonerated"]]
        basis = open_sigs or sigs
        _, case_p = calculation(basis, {}, config, cleared=not open_sigs)
        drafts.append({"subject": subject, "signals": sigs, "open": open_sigs, "p": case_p,
                       "flagged": round(sum({s["entry_number"]: s["entry_amount"] for s in open_sigs}.values()), 2)})
    # Damage weight (Marcel's decision): suspicion first, financial damage as a damped second factor.
    # Only entries flagged by a cash-out or profit rule count as damage; a pure control breach has no measured loss.
    dw = config.get("damage_weight", {})
    exponent = float(dw.get("exponent", 0.0))
    for d in drafts:
        monetary = {s["entry_number"]: s["entry_amount"] for s in d["open"]
                    if rules_meta.get(s["rule"], {}).get("kind") in ("cash_out", "profit_overstated")}
        d["damage"] = round(sum(monetary.values()), 2)
    damages = sorted(d["damage"] for d in drafts if d["open"] and d["damage"] > 0)
    reference = damages[len(damages) // 2] if damages else 1.0

    def damage_weight(damage: float) -> float:
        if not exponent or damage <= 0:
            return 1.0
        return round(min(float(dw.get("max", 1e9)), max(float(dw.get("min", 0.0)), (damage / reference) ** exponent)), 4)

    for d in drafts:
        d["weight"] = damage_weight(d["damage"])
    open_drafts = sorted((d for d in drafts if d["open"]), key=lambda d: (-d["p"] * d["weight"], -d["flagged"], d["subject"]))
    cleared_drafts = sorted((d for d in drafts if not d["open"]), key=lambda d: (-len(d["signals"]), d["subject"]))
    notes["cleared_cases_left_out"] = max(0, len(cleared_drafts) - limits["max_cleared_cases"])
    cleared_drafts = cleared_drafts[: limits["max_cleared_cases"]]

    persons: dict[str, dict] = {}
    users: dict[str, dict] = {}
    cases, signals_out, evidence, links, events, next_requests = [], [], [], [], [], []
    case_of_entry: dict[str, str] = {}

    def staff_source(row: dict) -> dict:
        return {"source_type": "free_file", "id": row["file"], "transaction_id": None,
                "locator": {"unit": "line", "value": str(row["line"])}, "quote": row["quote"]}

    def note_user(user_id: str) -> str | None:
        """Register a user ID; return the person ID if the staff records resolve it."""
        row = staff.get(user_id)
        if user_id not in users:
            users[user_id] = {"user_id": user_id, "person_id": row["person_id"] if row else None,
                              "mapping_source": staff_source(row) if row else None,
                              "keyboard_proof_needed": KEYBOARD_PROOF if row else None}
        if row and row["person_id"] not in persons:
            persons[row["person_id"]] = {"person_id": row["person_id"], "name": row["name"], "employee_number": row["employee_no"],
                                         "role": row.get("title") or None, "department": row.get("department") or None,
                                         "source": staff_source(row)}
        return row["person_id"] if row else None

    def add_event(kind: str, person_id: str | None, case_id: str | None, refs: list[str], summary: str, data: dict) -> None:
        events.append({"seq": len(events), "ts": now, "type": kind, "person_id": person_id, "case_id": case_id,
                       "refs": refs, "summary": summary, "data": data})

    already_sent = set()
    for entry in request_ledger:
        if entry.get("event") == "sent":
            already_sent.add(entry["transaction_id"])
        elif entry.get("event") == "voided":
            already_sent.discard(entry["transaction_id"])
    queued: set[str] = set()
    flagged_of: dict[str, float] = {}

    for number, draft in enumerate(open_drafts + cleared_drafts, start=1):
        case_id = f"C-{number:03d}"
        subject, sigs, open_sigs = draft["subject"], draft["signals"], draft["open"]
        is_open = bool(open_sigs)
        rules_here = sorted({s["rule"] for s in (open_sigs or sigs)}, key=lambda r: (-lr(r), r))
        top_rule = rules_here[0]
        shown = sorted(open_sigs, key=lambda s: (-lr(s["rule"]), -s["entry_amount"]))[: limits["max_signals_per_case"]]
        if not is_open:
            shown = sorted(sigs, key=lambda s: -s["entry_amount"])[:3]
        elif len(shown) < limits["max_signals_per_case"]:
            shown += sorted((s for s in sigs if s["exonerated"]), key=lambda s: -s["entry_amount"])[:3]
        notes["signals_left_out"] += len(sigs) - len(shown)

        signal_ids: dict[int, str] = {}
        for s in shown:
            signal_id = f"S-{len(signals_out) + 1:05d}"
            signal_ids[id(s)] = signal_id
            note_user(s["user_id"])
            meta = rules_meta.get(s["rule"], {})
            if s["exonerated"]:
                result = "innocent_explanation_holds"
            elif s["exoneration"].startswith("not testable"):
                result = "not_testable"
            else:
                result = "innocent_explanation_refuted"
            test_sources = []
            found = re.search(r"\((\S+) line (\d+)\)", s["exoneration"])
            if found and (found.group(1), int(found.group(2))) in exoneration_quotes:
                test_sources.append({"source_type": "free_file", "id": found.group(1), "transaction_id": None,
                                     "locator": {"unit": "line", "value": found.group(2)},
                                     "quote": exoneration_quotes[(found.group(1), int(found.group(2)))]})
            signals_out.append({
                "signal_id": signal_id, "case_id": case_id, "rule": s["rule"], "statement": s["detail"],
                "user_ids": [s["user_id"]] if s["user_id"] else [],
                "sources": [ledger_source(s)],
                "exoneration_test": {"name": meta.get("exoneration", "exoneration test"), "result": result,
                                     "reason": s["exoneration"], "sources": test_sources},
            })
            case_of_entry.setdefault(s["entry_number"], case_id)

        # ---- the amount as a formula over the cited ledger lines (all open entries, each once)
        amount = None
        if is_open:
            unique: dict[str, dict] = {}
            for s in sorted(open_sigs, key=lambda s: -lr(s["rule"])):
                unique.setdefault(s["entry_number"], s)
            terms = [{"label": f"{s['entry_number']} ({ratio_name(s['rule'])})", "amount": round(s["entry_amount"], 2), "sign": 1,
                      "source": ledger_source(s)} for s in unique.values()]
            net = round(sum(t["amount"] for t in terms), 2)
            amount = {"currency": currency, "net": net, "vat": 0.0, "gross": net,
                      "expression": "sum of the flagged entries, each counted once (debit side of the entry)", "terms": terms}

        # ---- links: one per person named on the lines of this case
        per_user: dict[str, list[dict]] = defaultdict(list)
        for s in sigs:
            per_user[s["user_id"]].append(s)
        names_on_lines = []
        case_links = []
        for user_id, user_sigs in sorted(per_user.items(), key=lambda kv: -len(kv[1])):
            person_id = note_user(user_id)
            if not person_id:
                notes["links_without_person"] += 1
                continue
            mine_open = [s for s in user_sigs if not s["exonerated"]]
            cleared = not mine_open
            basis = mine_open or user_sigs
            ratios, posterior = calculation(basis, signal_ids, config, cleared=cleared)
            top = max(basis, key=lambda s: (lr(s["rule"]), s["entry_amount"]))
            evidence_id = f"E-{len(evidence) + 1:05d}"
            evidence.append({"evidence_id": evidence_id, "case_id": case_id, "kind": "ledger_line",
                             "statement": top["detail"], "points_to_user_id": user_id, "source": ledger_source(top),
                             "verification": {"method": "copied_from_text", "usable": True}, "auditor_decision": None})
            reason = None
            if cleared:
                reason = max((s["exoneration"] for s in user_sigs), key=[s["exoneration"] for s in user_sigs].count)
            link = {"person_id": person_id, "case_id": case_id, "user_id": user_id,
                    "suspicion": {"prior_odds": config["prior_odds"], "likelihood_ratios": ratios, "posterior_probability": posterior},
                    "proof_level": 0, "proof_evidence_ids": [],
                    "status": "cleared" if cleared else "candidate", "cleared_reason": reason, "auditor_decision": None}
            links.append(link)
            case_links.append(link)
            names_on_lines.append(persons[person_id]["name"])

            refs = [signal_ids[id(s)] for s in user_sigs if id(s) in signal_ids] + [evidence_id]
            add_event("signal_found", person_id, case_id, refs,
                      f"{len(user_sigs)} signal(s) on {subject} name {persons[person_id]['name']} ({ON_THE_LINES}).", {})
            odds = config["prior_odds"]
            for r in ratios:
                before = probability(odds)
                odds *= r["ratio"]
                if r["name"] == "exoneration_holds":
                    add_event("exoneration_tested", person_id, case_id, [], f"Innocent explanation holds: {reason}", {})
                add_event("probability_changed", person_id, case_id, [r["signal_id"]] if r["signal_id"] else [],
                          f"{r['name']} (x{r['ratio']:g}): {before:.1%} to {probability(odds):.1%}.",
                          {"likelihood_ratio": r["name"], "from": before, "to": probability(odds)})
            if cleared:
                add_event("person_cleared", person_id, case_id, [], f"Cleared: {reason}", {"reason": reason})

        unreferenced = [sid for sid in signal_ids.values() if not any(sid in e["refs"] for e in events if e["case_id"] == case_id)]
        if unreferenced:
            add_event("signal_found", None, case_id, unreferenced, f"{len(unreferenced)} signal(s) on {subject} with no person in the staff records.", {})

        counts = f"{len(open_sigs)} open and {len(sigs) - len(open_sigs)} exonerated signal(s) from {len({s['rule'] for s in sigs})} rule(s)"
        shown_note = f" Showing {len(shown)} of {len(sigs)}." if len(shown) < len(sigs) else ""
        people = f" Named {ON_THE_LINES}: {', '.join(sorted(set(names_on_lines)))}." if names_on_lines else ""
        criteria = " ".join(f"[{ratio_name(r)}] {rules_meta.get(r, {}).get('criterion', '')}" for r in rules_here)
        cases.append({
            "case_id": case_id,
            "title": f"{subject} ({sigs[0]['subject_type']}): {', '.join(ratio_name(r).replace('_', ' ') for r in rules_here)}",
            "kind": rules_meta.get(top_rule, {}).get("kind", "control_breach"),
            "queue": "fraud_candidate" if is_open else "cleared",
            "summary": f"{counts}.{shown_note}{people} {criteria}".strip(),
            "amount": amount, "materiality_ratio": None,
            "standard_refs": [x for r in rules_here for x in split_standards(rules_meta.get(r, {}).get("standard", ""))][:6],
        })

        # ---- the one entry worth asking for in this case
        if is_open:
            for s in sorted(open_sigs, key=lambda s: (-lr(s["rule"]), -s["entry_amount"])):
                if s["entry_number"] in already_sent or s["entry_number"] in queued:
                    continue
                queued.add(s["entry_number"])
                flagged_of[s["entry_number"]] = draft["flagged"]
                open_links = [l for l in case_links if l["status"] != "cleared"]
                gain = max((l["suspicion"]["posterior_probability"] for l in open_links), default=draft["p"])
                next_requests.append({
                    "transaction_id": s["entry_number"],
                    "reason": f"{case_id} {subject}: {s['detail']}"[:600],
                    "expected": rules_meta.get(s["rule"], {}).get("expect", "the documents behind this entry"),
                    "expected_gain": round(gain * draft["weight"], 4), "cost": 1.0,
                    "moves_person_ids": [l["person_id"] for l in open_links],
                    "probability": gain, "flagged_amount": draft["damage"] or draft["flagged"], "damage_weight": draft["weight"],
                })
                break

    for entry in request_ledger:
        if entry.get("event") == "sent":
            add_event("request_made", None, case_of_entry.get(entry["transaction_id"]), [entry["transaction_id"]],
                      f"Requested {entry['transaction_id']}: {entry.get('reason', '')}"[:300], {"cost": 1})

    next_requests.sort(key=lambda r: (-r["expected_gain"], -flagged_of.get(r["transaction_id"], 0.0), r["transaction_id"]))
    for relation in relations:
        for key in ("from_user_id",) + (("to_id",) if relation["to_type"] == "user" else ()):
            note_user(relation[key])

    run = {
        "contract_version": "0",
        "dataset": {"name": dataset, "synthetic": synthetic, "generated_at": now},
        "materiality": None,
        "thresholds": {"accuse_min_probability": config["thresholds"]["accuse_min_probability"],
                       "accuse_min_proof_level": config["thresholds"]["accuse_min_proof_level"]},
        "persons": sorted(persons.values(), key=lambda p: p["person_id"]),
        "users": sorted(users.values(), key=lambda u: u["user_id"]),
        "cases": cases, "signals": signals_out, "evidence": evidence, "person_case_links": links,
        "relations": relations, "request_ledger": request_ledger,
        "request_cap": request_cap(dataset, config), "next_requests": next_requests, "events": events,
    }
    return run, notes


def validate(run: dict) -> list[str]:
    """Schema errors plus replay inconsistencies. Empty means the file may be written."""
    from jsonschema import Draft202012Validator

    schema = json.loads(SCHEMA_FILE.read_text(encoding="utf-8"))
    errors = [f"schema {list(e.absolute_path)}: {e.message}" for e in Draft202012Validator(schema).iter_errors(run)]
    return errors[:20] + replay.check(run)[:20]


def read_request_ledger(path: Path, dataset: str) -> list[dict]:
    if not path.exists():
        return []
    with path.open(encoding="utf-8") as fh:
        return [e for e in (json.loads(line) for line in fh if line.strip()) if e.get("case") == dataset]


def physical_lines(path: Path, wanted: set[int]) -> dict[int, str]:
    if not path.exists() or not wanted:
        return {}
    text = path.read_bytes().decode("utf-8-sig", errors="replace")
    lines = text.split("\n")
    return {n: lines[n - 1].rstrip("\r") for n in wanted if 0 < n <= len(lines)}


def fetch_inputs(dataset_dir: Path, signals_doc: dict) -> dict:
    """Everything the run file needs from ClickHouse and from the record files."""
    from engine.db import client, database_name, query

    client().command(f"use {database_name(dataset_dir.name)}")
    records = dataset_dir / "records"
    warnings: list[str] = []

    staff: dict[str, dict] = {}
    try:
        rows = query("select person_id, name, employee_no, title, department, file, line from person_limits")
        wanted: dict[str, set[int]] = defaultdict(set)
        for r in rows:
            wanted[r["file"]].add(int(r["line"]))
        texts = {f: physical_lines(records / f, lines) for f, lines in wanted.items()}
        for r in rows:
            quote = texts.get(r["file"], {}).get(int(r["line"]))
            if not quote or r["person_id"] not in quote:  # a person whose staff row does not resolve is not cited
                warnings.append(f"staff row of {r['person_id']} does not resolve")
                continue
            staff[r["person_id"]] = {**r, "line": int(r["line"]), "quote": quote}
    except Exception as error:
        warnings.append(f"staff records not testable: {str(error).splitlines()[0][:200]}")

    subjects = sorted({s["subject"] for s in signals_doc["signals"] if not s["exonerated"] and s["subject_type"] in ("supplier", "payee", "customer")})
    users = sorted({s["user_id"] for s in signals_doc["signals"] if not s["exonerated"] and s["user_id"]})
    relations: list[dict] = []
    try:
        for r in query("select appr_id, prep_id, count() as n from entries where appr_id != '' and prep_id != '' "
                       "and (appr_id in {users:Array(String)} or prep_id in {users:Array(String)}) group by appr_id, prep_id "
                       "order by n desc limit 300", parameters={"users": users}):
            relations.append({"from_user_id": r["appr_id"], "to_type": "user", "to_id": r["prep_id"],
                              "kind": "approves_postings_of", "count": int(r["n"]), "source": None})
        type_of = {s["subject"]: s["subject_type"] for s in signals_doc["signals"]}
        for r in query("select prep_id, appr_id, party, count() as n from entries where party in {subjects:Array(String)} "
                       "group by prep_id, appr_id, party", parameters={"subjects": subjects}):
            to_type = "customer" if type_of.get(r["party"]) == "customer" else "vendor"
            if r["prep_id"]:
                relations.append({"from_user_id": r["prep_id"], "to_type": to_type, "to_id": r["party"],
                                  "kind": "posts", "count": int(r["n"]), "source": None})
            if r["appr_id"]:
                relations.append({"from_user_id": r["appr_id"], "to_type": to_type, "to_id": r["party"],
                                  "kind": "approves", "count": int(r["n"]), "source": None})
        merged: dict[tuple, dict] = {}
        for rel in relations:
            key = (rel["from_user_id"], rel["to_type"], rel["to_id"], rel["kind"])
            if key in merged:
                merged[key]["count"] += rel["count"]
            else:
                merged[key] = rel
        relations = list(merged.values())
    except Exception as error:
        warnings.append(f"relations not testable: {str(error).splitlines()[0][:200]}")
        relations = []

    currency = ""
    try:
        found = query("select extract(quote, '^[A-Z]{3}') as c from policy_values where match(quote, '^[A-Z]{3} ') limit 1")
        currency = found[0]["c"] if found else ""
    except Exception:
        pass

    wanted_lines: dict[str, set[int]] = defaultdict(set)
    for s in signals_doc["signals"]:
        found = re.search(r"\((\S+) line (\d+)\)", s["exoneration"])
        if found:
            wanted_lines[found.group(1)].add(int(found.group(2)))
    exoneration_quotes = {(f, n): text for f, lines in wanted_lines.items()
                          for n, text in physical_lines(records / f, lines).items() if text.strip()}
    return {"staff": staff, "relations": relations, "currency": currency,
            "exoneration_quotes": exoneration_quotes, "warnings": warnings}


def export(dataset_dir: Path, ledger_path: Path | None = None) -> dict:
    config = load_config()
    signals_doc = json.loads((dataset_dir / "signals.json").read_text(encoding="utf-8"))
    inputs = fetch_inputs(dataset_dir, signals_doc)
    ledger = read_request_ledger(ledger_path or REPO_ROOT / "ledger" / "requests-live.jsonl", dataset_dir.name)
    run, notes = build_run(dataset=dataset_dir.name, signals_doc=signals_doc, config=config, staff=inputs["staff"],
                           relations=inputs["relations"], request_ledger=ledger,
                           exoneration_quotes=inputs["exoneration_quotes"], currency=inputs["currency"])
    problems = validate(run)
    if problems:
        raise ValueError("run file does not meet the contract:\n  " + "\n  ".join(problems))
    (dataset_dir / "run.json").write_text(json.dumps(run, indent=1, ensure_ascii=False), encoding="utf-8")
    notes["warnings"] = inputs["warnings"]
    (dataset_dir / "run_notes.json").write_text(json.dumps(notes, indent=1, ensure_ascii=False), encoding="utf-8")
    return {"run": run, "notes": notes}


if __name__ == "__main__":
    result = export(Path(sys.argv[1]))
    run, notes = result["run"], result["notes"]
    print(f"cases {len(run['cases'])} (open {sum(c['queue'] == 'fraud_candidate' for c in run['cases'])}), "
          f"signals {len(run['signals'])}, links {len(run['person_case_links'])}, persons {len(run['persons'])}, "
          f"relations {len(run['relations'])}, events {len(run['events'])}, queue {len(run['next_requests'])}")
    print("notes:", json.dumps(notes, ensure_ascii=False)[:600])
    for i, r in enumerate(run["next_requests"][:12], start=1):
        print(f"{i:>2}. priority {r['expected_gain']:.2f} = suspicion {r['probability']:.0%} x weight {r['damage_weight']:.2f}"
              f"  {r['transaction_id']}  {r['reason'][:110]}")
