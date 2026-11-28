"""Turn the signals of a run into one file in the data contract (``contract/schema.json``).

The case is the unit: one case per subject (a supplier, a payee, a customer, an
employee, a site, a process), and rules that hit the same subject are merged.
A person named on the ledger lines gets a link with proof level 0: they are on
the lines and may only be doing their job. Suspicion is an open calculation:
prior odds times named likelihood ratios from ``config/engine.json``, one
``probability_changed`` event per ratio. Nothing here is a verdict.

Documents that were requested are read by code (``engine.documents``), turned
into facts (``engine.facts``) and into a proof level per person and case
(``engine.proof``). A person the documents point at gets a link even when the
ledger lines never named them. When both thresholds are met the link is
``ready_to_accuse`` and an accusation draft is assembled by code; nothing here
sends it.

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

from engine import proof, replay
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


def accusation_drafts(links: list[dict], persons: dict[str, dict], cases: list[dict], case_info: dict[str, dict],
                      evidence: list[dict], case_documents: dict[str, dict]) -> list[dict]:
    """For every link that is ready: the accusation as the API wants it, assembled by code from the facts. Nothing sends it."""
    by_id = {e["evidence_id"]: e for e in evidence}
    titles = {c["case_id"]: c for c in cases}
    drafts = []
    for link in links:
        if link["status"] != "ready_to_accuse":
            continue
        person, info, case = persons[link["person_id"]], case_info[link["case_id"]], titles[link["case_id"]]
        held = set(case_documents.get(link["case_id"], {}).get("entries", []))
        flagged: dict[str, float] = {}
        for s in info["open_sigs"] or info["sigs"]:
            flagged.setdefault(s["entry_number"], s["entry_amount"])
        entry_numbers = sorted(flagged, key=lambda n: (n not in held, -flagged[n], n))[:100]
        proof_evidence = [by_id[e] for e in link["proof_evidence_ids"] if e in by_id]
        document_ids = list(dict.fromkeys(e["source"]["id"] for e in proof_evidence
                                          if e["source"]["source_type"] == "requested_document"))[:20]
        if not document_ids or not entry_numbers:
            continue
        text = (f"{person['name']} (employee number {person['employee_number']}, {link['user_id']}) is held responsible for the case "
                f"'{case['title']}': {len(flagged)} flagged ledger entr{'y' if len(flagged) == 1 else 'ies'}, "
                f"{sum(flagged.values()):,.2f} in total.")
        steps = link.get("proof_steps", [])
        for step in steps:
            text += f" ({step['level']}) {step['statement']}"
        # the strongest step first: what ties the person to the case, then the breaches, then the plain roles
        ordered = list(dict.fromkeys(e for step in reversed(steps) for e in step["evidence_ids"] if e in by_id))
        text += " Evidence:"
        told: set[str] = set()
        for evidence_id in ordered:
            e = by_id[evidence_id]
            if e["statement"] in told:
                continue
            where = f"{e['source']['id']}, {e['source']['locator']['unit']} {e['source']['locator']['value']}"
            sentence = f" {e['statement']} [{where}: \"{e['source']['quote'][:140]}\"]"
            if len(text) + len(sentence) > 3000:
                break
            told.add(e["statement"])
            text += sentence
        drafts.append({"case_id": link["case_id"], "person_id": link["person_id"], "name": person["name"],
                       "employee_id": person["employee_number"], "transaction_ids": entry_numbers, "document_ids": document_ids,
                       "reasoning": text[:4000], "proof_level": link["proof_level"],
                       "probability": link["suspicion"]["posterior_probability"]})
    return drafts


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
    answers: list[dict] | None = None,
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
    case_info: dict[str, dict] = {}
    cases_of_entry: dict[str, list[str]] = defaultdict(list)

    def ratio_events(person_id: str, case_id: str, ratios: list[dict], odds: float, reason: str | None = None) -> float:
        """One ``probability_changed`` event per named ratio; returns the odds after the last one."""
        for r in ratios:
            before = probability(odds)
            odds *= r["ratio"]
            if r["name"] == "exoneration_holds":
                add_event("exoneration_tested", person_id, case_id, [], f"Innocent explanation holds: {reason}", {})
            refs = [x for x in (r.get("signal_id"), r.get("evidence_id")) if x]
            add_event("probability_changed", person_id, case_id, refs,
                      f"{r['name']} (x{r['ratio']:g}): {before:.1%} to {probability(odds):.1%}.",
                      {"likelihood_ratio": r["name"], "from": before, "to": probability(odds)})
        return odds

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
            ratio_events(person_id, case_id, ratios, config["prior_odds"], reason)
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

        case_info[case_id] = {"subject": subject, "draft": draft, "sigs": sigs, "open_sigs": open_sigs, "links": case_links,
                              "signal_ids": signal_ids, "is_open": is_open, "title": cases[-1]["title"]}
        for entry_number in {x["entry_number"] for x in sigs}:
            cases_of_entry[entry_number].append(case_id)

    for entry in request_ledger:
        if entry.get("event") == "sent":
            add_event("request_made", None, case_of_entry.get(entry["transaction_id"]) or next(iter(cases_of_entry.get(entry["transaction_id"], [])), None),
                      [entry["transaction_id"]], f"Requested {entry['transaction_id']}: {entry.get('reason', '')}"[:300], {"cost": 1})

    # ---- documents that were received: facts, proof level, suspicion ----------------------------------------------
    thresholds = config["thresholds"]
    document_ratios = config.get("document_likelihood_ratios", {})
    case_answers: dict[str, list[dict]] = defaultdict(list)
    for answer in answers or []:
        for case_id in cases_of_entry.get(answer["transaction_id"], []):
            case_answers[case_id].append(answer)
    evidence_seen: dict[tuple, str] = {}

    def add_evidence(case_id: str, kind: str, statement: str, user_id: str | None, source: dict) -> str:
        key = (case_id, source["source_type"], source["id"], source["locator"]["value"], source["quote"], statement)
        if key not in evidence_seen:
            evidence_seen[key] = f"E-{len(evidence) + 1:05d}"
            if user_id:
                note_user(user_id)
            evidence.append({"evidence_id": evidence_seen[key], "case_id": case_id, "kind": kind, "statement": statement[:1200],
                             "points_to_user_id": user_id, "source": source,
                             "verification": {"method": "copied_from_text", "usable": True}, "auditor_decision": None})
        return evidence_seen[key]

    def fact_evidence(case_id: str, fact: dict) -> list[str]:
        """The evidence items one fact rests on: its own quote first, then the cited supporting sources."""
        ids = [add_evidence(case_id, "requested_document", fact["statement"], fact["person_id"], {
            "source_type": "requested_document", "id": fact["document_id"], "transaction_id": fact["transaction_id"],
            "locator": {"unit": fact["unit"], "value": str(fact["locator"])}, "quote": fact["quote"]})]
        for extra in fact.get("support", []):
            kind = {"ledger": "ledger_line", "free_file": "free_document"}.get(extra["source_type"], "requested_document")
            ids.append(add_evidence(case_id, kind, extra["statement"], fact["person_id"], {
                "source_type": extra["source_type"], "id": extra["id"], "transaction_id": extra.get("transaction_id"),
                "locator": {"unit": extra["unit"], "value": str(extra["locator"])}, "quote": extra["quote"]}))
        return ids

    case_documents: dict[str, dict] = {}
    for case_id, held in case_answers.items():
        info = case_info[case_id]
        facts = [f for answer in held for f in answer["facts"]]
        entries_held = [answer["transaction_id"] for answer in held]
        by_user = {l["user_id"]: l for l in info["links"]}
        named = [u for u in dict.fromkeys(f["person_id"] for f in facts if f["person_id"]) if u not in by_user]

        def refuted_signals(user_id: str) -> list[dict]:
            return [x for x in info["sigs"] if x["user_id"] == user_id and not x["exonerated"]
                    and not x["exoneration"].startswith("not testable")]

        assessments: dict[str, dict] = {}
        for user_id in list(by_user) + named:
            row = staff.get(user_id)
            if not row:
                continue
            result = proof.assess(user_id, facts, exoneration_refuted=bool(refuted_signals(user_id)), person_name=row["name"])
            pointed_at = any(r["name"] in (proof.RATIO_BREACH, proof.RATIO_IDENTITY) for r in result["ratios"])
            if user_id in by_user or (result["level"] >= 2 and pointed_at):  # a new person needs more than a routine role
                assessments[user_id] = result

        # every fact that carries a conclusion becomes an evidence item, and the reading is one event
        used = sorted({i for r in assessments.values() for st in r["steps"] for i in st["fact_indexes"]}
                      | {r2["fact_index"] for r in assessments.values() for r2 in r["ratios"] if r2["fact_index"] is not None}
                      | {i for i, f in enumerate(facts) if f["type"] in ("control", "weakness", "link", "register")})
        ids_of_fact = {i: fact_evidence(case_id, facts[i]) for i in used}
        documents_held = sum(len(answer["documents"]) for answer in held)
        unreadable = sum(1 for answer in held for d in answer["documents"] if d["read_status"] != "read")
        add_event("document_read", None, case_id, entries_held + [e for i in used for e in ids_of_fact[i]],
                  f"{documents_held} document(s) behind {', '.join(entries_held)} read by code: {len(facts)} fact(s), "
                  f"{len(used)} of them carry a conclusion; {unreadable} document(s) unreadable by code.", {})

        for user_id, result in assessments.items():
            person_id = note_user(user_id)
            link = by_user.get(user_id)
            if link is None:
                ratios, posterior = calculation(info["open_sigs"] or info["sigs"], info["signal_ids"], config, cleared=False)
                link = {"person_id": person_id, "case_id": case_id, "user_id": user_id,
                        "suspicion": {"prior_odds": config["prior_odds"], "likelihood_ratios": ratios, "posterior_probability": posterior},
                        "proof_level": 0, "proof_evidence_ids": [], "status": "candidate", "cleared_reason": None,
                        "auditor_decision": None}
                links.append(link)
                info["links"].append(link)
                add_event("document_read", person_id, case_id, entries_held,
                          f"The documents behind {', '.join(entries_held)} name {persons[person_id]['name']}, "
                          "who is not on the ledger lines of this case.", {})
                ratio_events(person_id, case_id, ratios, config["prior_odds"])
            odds = config["prior_odds"]
            for r in link["suspicion"]["likelihood_ratios"]:
                odds *= r["ratio"]
            new_ratios = []
            for r in result["ratios"]:
                if r["name"] not in document_ratios:
                    continue
                ids = ids_of_fact.get(r["fact_index"], []) if r["fact_index"] is not None else []
                new_ratios.append({"name": r["name"], "ratio": float(document_ratios[r["name"]]), "signal_id": None,
                                   "evidence_id": ids[0] if ids else None})
            odds = ratio_events(person_id, case_id, new_ratios, odds)
            link["suspicion"]["likelihood_ratios"] = link["suspicion"]["likelihood_ratios"] + new_ratios
            link["suspicion"]["posterior_probability"] = probability(odds)

            level, steps_out = 0, []
            for step in result["steps"]:
                ids = list(dict.fromkeys(e for i in step["fact_indexes"] for e in ids_of_fact.get(i, [])))[:16]
                signal_refs = []
                if step["level"] == 3:
                    signal_refs = [info["signal_ids"][id(x)] for x in refuted_signals(user_id) if id(x) in info["signal_ids"]][:5]
                add_event("proof_level_changed", person_id, case_id, ids + signal_refs,
                          f"Proof level {level} to {step['level']}: {step['statement']}"[:600], {"from": level, "to": step["level"]})
                level = step["level"]
                steps_out.append({"level": level, "statement": step["statement"], "evidence_ids": ids, "signal_ids": signal_refs})
            link["proof_level"] = level
            link["proof_evidence_ids"] = list(dict.fromkeys(e for st in steps_out for e in st["evidence_ids"]))
            link["proof_steps"] = steps_out
            if result["note"]:
                link["proof_note"] = result["note"]
            if (link["status"] == "candidate" and link["suspicion"]["posterior_probability"] >= thresholds["accuse_min_probability"]
                    and level >= thresholds["accuse_min_proof_level"]):
                link["status"] = "ready_to_accuse"
        case_documents[case_id] = {"entries": entries_held, "documents_held": documents_held, "unreadable": unreadable}

    # ---- the queue: one entry per open case; a proven case leaves it, a half-proven one comes first -----------------
    case_states: dict[str, dict] = {}
    for case_id, info in case_info.items():
        live_links = [l for l in info["links"] if l["status"] != "cleared"]
        best_proof = max((l["proof_level"] for l in live_links), default=0)
        best_p = max((l["suspicion"]["posterior_probability"] for l in live_links), default=info["draft"]["p"])
        held = case_documents.get(case_id)
        proven = bool(held) and best_proof >= thresholds["accuse_min_proof_level"]
        state = "cleared" if not info["is_open"] else "proven" if proven else "requested" if held else "open"
        case_states[case_id] = {"status": state, "proof_level": best_proof, "probability": best_p,
                                "documents_held": held["documents_held"] if held else 0,
                                "requested_entries": held["entries"] if held else [], "title": info["title"]}
        if not info["is_open"] or proven:
            continue
        follow_up = bool(held) and 1 <= best_proof < thresholds["accuse_min_proof_level"]
        draft = info["draft"]
        for s in sorted(info["open_sigs"], key=lambda s: (-lr(s["rule"]), -s["entry_amount"])):
            if s["entry_number"] in already_sent or s["entry_number"] in queued:
                continue
            queued.add(s["entry_number"])
            flagged_of[s["entry_number"]] = draft["flagged"]
            item = {
                "transaction_id": s["entry_number"],
                "reason": (f"{case_id} {info['subject']}: {s['detail']}" if not follow_up else
                           f"{case_id} {info['subject']}: follow-up, proof level {best_proof} of {thresholds['accuse_min_proof_level']} "
                           f"after {len(held['entries'])} request(s). {s['detail']}")[:600],
                "expected": rules_meta.get(s["rule"], {}).get("expect", "the documents behind this entry"),
                "expected_gain": round(best_p * draft["weight"], 4), "cost": 1.0,
                "moves_person_ids": [l["person_id"] for l in live_links],
                "probability": best_p, "flagged_amount": draft["damage"] or draft["flagged"], "damage_weight": draft["weight"],
            }
            if follow_up:
                item["follow_up"] = True
            next_requests.append(item)
            break

    # provability before request count: a case that is half proven is finished first
    next_requests.sort(key=lambda r: (not r.get("follow_up", False), -r["expected_gain"],
                                      -flagged_of.get(r["transaction_id"], 0.0), r["transaction_id"]))
    notes["cases"] = case_states
    notes["accusation_drafts"] = accusation_drafts(links, persons, cases, case_info, evidence, case_documents)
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


def read_answers(cache_dir: Path, dataset_dir: Path, staff: dict[str, dict], sample_entry: str | None = None) -> list[dict]:
    """Every stored answer of the document API, read by code into documents and facts. No network, no model."""
    from engine.documents import read_document
    from engine.facts import Context, answer_facts, entry_pattern_from, lookup_entries, referenced_entries
    from engine.load import find_ledger

    stored = []
    for path in sorted(Path(cache_dir).glob("*.json")):
        item = json.loads(path.read_text(encoding="utf-8"))
        payload = item.get("payload")
        if not isinstance(payload, dict) or not item.get("transaction_id"):
            continue
        documents = []
        for d in payload.get("documents") or []:
            if not isinstance(d, dict) or not d.get("document_id"):
                continue
            local = d.get("local_path")
            if not local or not Path(local).is_file():  # the cache may have moved with the repository
                name = re.sub(r"[^A-Za-z0-9._-]", "_", f"{d['document_id']}__{d.get('filename', '')}")
                local = Path(cache_dir) / "files" / name
            documents.append((d, read_document(local, d.get("filename"), d.get("content_type") or "")))
        stored.append((item["transaction_id"], payload, documents))
    if not stored:
        return []
    pattern = entry_pattern_from(sample_entry or stored[0][0])
    wanted = {tid for tid, _, _ in stored} | referenced_entries([doc for _, _, docs in stored for _, doc in docs], pattern)
    ledger = find_ledger(dataset_dir)
    context = Context(staff, lookup_entries(ledger, wanted, dataset_dir) if ledger else {}, pattern)
    answers = []
    for tid, payload, documents in stored:
        facts = answer_facts([(d["document_id"], doc) for d, doc in documents], tid, context)
        answers.append({
            "transaction_id": tid, "status": payload.get("status", "stored"), "unavailable": payload.get("unavailable") or [],
            "documents": [{"document_id": d["document_id"], "filename": d.get("filename"), "content_type": d.get("content_type"),
                           "read_status": doc.status, "title": doc.title, "fields": len(doc.fields)} for d, doc in documents],
            "facts": [f.as_dict() for f in facts],
        })
    return answers


def export(dataset_dir: Path, ledger_path: Path | None = None, cache_dir: Path | None = None) -> dict:
    config = load_config()
    signals_doc = json.loads((dataset_dir / "signals.json").read_text(encoding="utf-8"))
    inputs = fetch_inputs(dataset_dir, signals_doc)
    ledger = read_request_ledger(ledger_path or REPO_ROOT / "ledger" / "requests-live.jsonl", dataset_dir.name)
    sample = next((s["entry_number"] for s in signals_doc["signals"]), None)
    answers = read_answers(cache_dir or REPO_ROOT / "cache" / "documents" / "live" / dataset_dir.name, dataset_dir,
                           inputs["staff"], sample)
    run, notes = build_run(dataset=dataset_dir.name, signals_doc=signals_doc, config=config, staff=inputs["staff"],
                           relations=inputs["relations"], request_ledger=ledger,
                           exoneration_quotes=inputs["exoneration_quotes"], currency=inputs["currency"], answers=answers)
    problems = validate(run)
    if problems:
        raise ValueError("run file does not meet the contract:\n  " + "\n  ".join(problems))
    drafts, case_states = notes.pop("accusation_drafts"), notes.pop("cases")
    write = lambda name, data: (dataset_dir / name).write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
    write("run.json", run)
    # what the reader found, for the cockpit: reference facts (entry and account numbers) are counted, not listed
    shown = ("control", "weakness", "link", "register", "person_in_role", "person_named", "message")
    write("documents.json", {
        "generated_at": run["dataset"]["generated_at"],
        "answers": [{**a, "facts_total": len(a["facts"]), "facts": [f for f in a["facts"] if f["type"] in shown]} for a in answers],
        "cases": case_states})
    write("accusation_drafts.json", {
        "generated_at": run["dataset"]["generated_at"],
        "note": "Assembled by code from the facts. Nothing sends these; an accusation needs Marcel's explicit go.",
        "drafts": drafts})
    notes["warnings"] = inputs["warnings"]
    notes["answers_read"] = len(answers)
    write("run_notes.json", notes)
    return {"run": run, "notes": notes, "drafts": drafts, "cases": case_states, "answers": answers}


if __name__ == "__main__":
    result = export(Path(sys.argv[1]))
    run, notes = result["run"], result["notes"]
    print(f"cases {len(run['cases'])} (open {sum(c['queue'] == 'fraud_candidate' for c in run['cases'])}), "
          f"signals {len(run['signals'])}, links {len(run['person_case_links'])}, persons {len(run['persons'])}, "
          f"relations {len(run['relations'])}, events {len(run['events'])}, queue {len(run['next_requests'])}")
    print("notes:", json.dumps(notes, ensure_ascii=False)[:600])
    for answer in result["answers"]:
        unread = sum(1 for d in answer["documents"] if d["read_status"] != "read")
        print(f"answer {answer['transaction_id']}: {len(answer['documents'])} documents ({unread} unreadable by code), "
              f"{sum(d['fields'] for d in answer['documents'])} fields, {len(answer['facts'])} facts")
    persons = {p["person_id"]: p for p in run["persons"]}
    for link in sorted(run["person_case_links"], key=lambda l: (-l["proof_level"], -l["suspicion"]["posterior_probability"])):
        if link["proof_level"] or link.get("proof_note"):
            print(f"proof {link['proof_level']}  suspicion {link['suspicion']['posterior_probability']:.1%}  {link['status']:<16} "
                  f"{persons[link['person_id']]['name']}  {link['case_id']}  {link.get('proof_note') or ''}")
    for draft in result["drafts"]:
        print(f"draft (not sent): {draft['name']} / {draft['employee_id']}  entries {len(draft['transaction_ids'])}  "
              f"documents {len(draft['document_ids'])}  reasoning {len(draft['reasoning'])} characters")
    for i, r in enumerate(run["next_requests"][:12], start=1):
        print(f"{i:>2}. priority {r['expected_gain']:.2f} = suspicion {r['probability']:.0%} x weight {r['damage_weight']:.2f}"
              f"{' FOLLOW-UP' if r.get('follow_up') else ''}  {r['transaction_id']}  {r['reason'][:110]}")
