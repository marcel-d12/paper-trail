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

Layer B (``engine.priority``) ranks what to ask for next: every answered request
has an outcome (confirmed, cleared, inconclusive) that updates the belief about
its family of cases, and the other open cases of that family receive the change
as one more named ratio. The queue is ordered by (expected persons per unit +
optimism bonus) x damage weight and carries a stop line.

``build_run`` is pure (no network, no database) so it can be tested with small
synthetic input; ``export`` fetches what it needs from ClickHouse and the files
and keeps those inputs in ``export_inputs.json``, so that ``--offline`` (and
the cockpit after every answer) can rebuild the run file without a database.

Usage: uv run python -m engine.export data/practice [--offline]
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import time
from collections import defaultdict
from pathlib import Path
from typing import Any

from engine import priority, proof, replay
from engine.config import load_config, request_cap

REPO_ROOT = Path(__file__).resolve().parent.parent
SCHEMA_FILE = REPO_ROOT / "contract" / "schema.json"
ON_THE_LINES = "on the ledger lines; may only be doing their job"
KEYBOARD_PROOF = "The system login record or a signed approval form for the posting time."


def ratio_name(rule: str) -> str:
    return re.sub(r"^\d+_", "", rule)


# A case is about a subject. A ledger memo names a supplier, a payee, a customer, an employee or a site; it does not
# name a 'process', so such a case holds only the answers to its own flagged entries.
SUBJECTS_A_MEMO_NAMES = ("supplier", "payee", "customer", "employee", "site")
# Facts that name the person whose personnel file could show a tie to the counterparty of the case.
TIE_SEEKING_CODES = {"payee_account_entered_by", "own_order_accepted_without_stores_log", "approval_recorded_in_anothers_name",
                     # who asked in writing for a payment to go to account details they forwarded
                     "pay_to_forwarded_account", "payment_redirect_requested",
                     # who created or changed an employee's record whose pay goes to an account held by somebody else
                     "acted_on_record_paid_to_another"}


def names_subject(subject: str, text: str) -> bool:
    """Does this text (the ledger memo and document number of an entry) name the subject as a whole word?"""
    return len(subject) >= 4 and re.search(r"(?<![A-Za-z0-9])" + re.escape(subject) + r"(?![A-Za-z0-9])", text, re.I) is not None


def entry_text(answer: dict) -> str:
    entry = answer.get("entry") or {}
    return f"{entry.get('memo') or ''} | {entry.get('document_number') or ''}"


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


def _draft(link: dict, person: dict, info: dict, case: dict, by_id: dict[str, dict], case_documents: dict[str, dict],
           lead: str, tail: str = "", budget: int = 3000) -> dict | None:
    """One accusation in the API's fields, assembled by code: the lead sentence, the proof steps, then quoted evidence."""
    held = set(case_documents.get(link["case_id"], {}).get("entries", []))
    flagged: dict[str, float] = {}
    for s in info["open_sigs"] or info["sigs"]:
        flagged.setdefault(s["entry_number"], s["entry_amount"])
    # first the entries of this subject whose documents we hold (flagged or not), then the other flagged ones by amount
    answered = [n for n in info["draft"].get("answered", []) if n in held]
    # A refuted row may name the rule whose signals are the entries of the scheme (for a diverted bank account: the
    # repeated invoices and their payments, not every entry of the supplier). If the case has such signals, they alone
    # are cited; the documents that prove it may belong to another entry of the case.
    result = (info.get("assessments") or {}).get(link["user_id"]) or {}
    named = {proof.EXPLANATION_BY_KEY[r["key"]].get("entries_of") for r in (result.get("explanation") or {}).get("rows", [])
             if r["outcome"] == proof.REFUTED} - {None}
    scheme = {s["entry_number"]: s["entry_amount"] for s in info["open_sigs"] if ratio_name(s["rule"]) in named}
    if scheme:
        flagged, answered = scheme, [n for n in answered if n in scheme]
    entry_numbers = list(dict.fromkeys(answered + sorted(flagged, key=lambda n: (n not in held, -flagged[n], n))))[:100]
    proof_evidence = [by_id[e] for e in link["proof_evidence_ids"] if e in by_id]
    document_ids = list(dict.fromkeys(e["source"]["id"] for e in proof_evidence
                                      if e["source"]["source_type"] == "requested_document"))[:20]
    if not document_ids or not entry_numbers:
        return None
    text = (f"{lead}{person['name']} (employee number {person['employee_number']}, {link['user_id']}) "
            f"{'is held responsible for' if not tail else 'is the person the documents point at in'} the case "
            f"'{case['title']}': {len(flagged)} flagged ledger entr{'y' if len(flagged) == 1 else 'ies'}, "
            f"{sum(flagged.values()):,.2f} in total.")
    steps = link.get("proof_steps", [])
    for step in steps:
        text += f" ({step['level']}) {step['statement']}"
    text += tail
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
        if len(text) + len(sentence) > budget:
            break
        told.add(e["statement"])
        text += sentence
    return {"case_id": link["case_id"], "person_id": link["person_id"], "name": person["name"],
            "employee_id": person["employee_number"], "transaction_ids": entry_numbers, "document_ids": document_ids,
            "reasoning": text[:4000], "proof_level": link["proof_level"],
            "probability": link["suspicion"]["posterior_probability"]}


def accusation_drafts(links: list[dict], persons: dict[str, dict], cases: list[dict], case_info: dict[str, dict],
                      evidence: list[dict], case_documents: dict[str, dict]) -> list[dict]:
    """For every link that is ready: the accusation as the API wants it, assembled by code from the facts. Nothing sends it."""
    by_id = {e["evidence_id"]: e for e in evidence}
    titles = {c["case_id"]: c for c in cases}
    ready: dict[str, list[dict]] = defaultdict(list)
    for link in links:
        if link["status"] == "ready_to_accuse":
            ready[link["person_id"]].append(link)
    drafts = []
    for person_id, mine in ready.items():
        budget = 3000 if len(mine) == 1 else 3800 // len(mine) - 40      # the API takes 4000 characters in all
        parts = [d for d in (_draft(link, persons[person_id], case_info[link["case_id"]], titles[link["case_id"]], by_id,
                                    case_documents, "", budget=budget) for link in mine) if d]
        if parts:
            drafts.append(parts[0] if len(parts) == 1 else merge_drafts(parts))
    return drafts


def merge_drafts(parts: list[dict]) -> dict:
    """One accusation per person. The API takes one per employee, and every proven case against that person belongs in it.

    Entries and documents are taken in turn from each case, in the case's own order (entries whose documents we hold
    come first), so that the limits of 100 entries and 20 documents cut none of the cases off.
    """
    parts = sorted(parts, key=lambda d: (-d["proof_level"], -d["probability"], d["case_id"]))

    def in_turn(key: str, limit: int) -> list[str]:
        out: list[str] = []
        for position in range(max(len(part[key]) for part in parts)):
            for part in parts:
                if position < len(part[key]) and part[key][position] not in out:
                    out.append(part[key][position])
        return out[:limit]

    reasoning = f"{len(parts)} cases point at the same person. " + " ".join(
        f"[Case {number}] {part['reasoning']}" for number, part in enumerate(parts, start=1))
    return {**parts[0], "transaction_ids": in_turn("transaction_ids", 100), "document_ids": in_turn("document_ids", 20),
            "reasoning": reasoning[:4000], "proof_level": max(part["proof_level"] for part in parts),
            "probability": max(part["probability"] for part in parts), "case_ids": [part["case_id"] for part in parts],
            "parts": [{"case_id": part["case_id"], "proof_level": part["proof_level"], "probability": part["probability"],
                       "entries": len(part["transaction_ids"]), "documents": len(part["document_ids"])} for part in parts]}


def probe_drafts(links: list[dict], persons: dict[str, dict], cases: list[dict], case_info: dict[str, dict],
                 evidence: list[dict], case_documents: dict[str, dict]) -> list[dict]:
    """Calibration probes, for the practice case only: drafts for links that are NOT proven.

    The practice API answers every accusation at once with right or wrong. A probe asks it whether one kind of evidence
    means guilt (for example: is the person who overrode a duplicate check the culprit, or only on the lines?). The
    draft says plainly what is and what is not proven. Whether to send it is the auditor's decision; nothing here sends.
    """
    by_id = {e["evidence_id"]: e for e in evidence}
    titles = {c["case_id"]: c for c in cases}
    probes = []
    for link in links:
        info = case_info[link["case_id"]]
        result = (info.get("assessments") or {}).get(link["user_id"])
        if link["status"] != "candidate" or link["proof_level"] < 2 or not result:
            continue
        if any(other["status"] in ("accused", "ready_to_accuse") for other in info["links"]):
            continue                                   # the case is already proven for somebody: nothing to learn from a probe
        if any(other["status"] == "accused" for other in links if other["person_id"] == link["person_id"]):
            continue                                   # the API only answers "already found" for a person it has confirmed
        open_rows = [r for r in result["explanation"]["rows"] if r["outcome"] == proof.UNDECIDED]
        pointed = (any(r["name"] in (proof.RATIO_BREACH, proof.RATIO_IDENTITY) for r in result["ratios"])
                   or link["user_id"] == info["subject_user"])
        if result["explanation"]["outcome"] != proof.UNDECIDED or not open_rows or not pointed:
            continue
        row = proof.EXPLANATION_BY_KEY[open_rows[0]["key"]]
        why = "; ".join(dict.fromkeys(r["why"] for r in open_rows))
        draft = _draft(link, persons[link["person_id"]], info, titles[link["case_id"]], by_id, case_documents,
                       "Calibration probe on the practice case, not a proven accusation. ",
                       f" Not proven: {why}.")
        if not draft:
            continue
        probes.append({**draft, "probe": True, "kind_of_case": row["key"], "situation": row["situation"],
                       "proven": [st["statement"] for st in link.get("proof_steps", [])], "not_proven": why,
                       "teaches": {"if_correct": row.get("probe_if_correct", "this kind of evidence is enough to hold the person responsible"),
                                   "if_wrong": row.get("probe_if_wrong", "this kind of evidence does not show who is responsible")}})
    return probes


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

    # An answer belongs to the subject its entry belongs to: the supplier, payee, customer, employee or site that the
    # ledger memo of the requested entry names, or the subject one of whose flagged entries it is. Not only to the
    # one entry a rule happened to cite: rules change what they cite, the subject of a paid answer does not.
    answers = list(answers or [])
    answer_by_id = {a["transaction_id"]: a for a in answers}
    asked_about = {tid: entry_text(a) for tid, a in answer_by_id.items()}

    def answers_of(subject: str, sigs: list[dict]) -> list[str]:
        flagged = {x["entry_number"] for x in sigs}
        by_name = sigs[0].get("subject_type") in SUBJECTS_A_MEMO_NAMES
        return [tid for tid, text in asked_about.items() if tid in flagged or (by_name and names_subject(subject, text))]

    def lr(rule: str) -> float:
        return float(config["likelihood_ratios"].get(rule, config["default_likelihood_ratio"]))

    # ---- one draft per case, with its probability, so cases can be ranked before IDs are given
    drafts = []
    for subject, sigs in by_subject.items():
        open_sigs = [s for s in sigs if not s["exonerated"]]
        basis = open_sigs or sigs
        _, case_p = calculation(basis, {}, config, cleared=not open_sigs)
        drafts.append({"subject": subject, "signals": sigs, "open": open_sigs, "p": case_p, "answered": answers_of(subject, sigs),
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
    # a cleared case that holds an answer is always shown: the answer was paid for and must stay visible
    cleared_drafts = cleared_drafts[: limits["max_cleared_cases"]] + [d for d in cleared_drafts[limits["max_cleared_cases"]:] if d["answered"]]
    notes["cleared_cases_left_out"] = sum(1 for d in drafts if not d["open"]) - len(cleared_drafts)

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

    def ratio_events(person_id: str, case_id: str, ratios: list[dict], odds: float, reason: str | None = None,
                     extra_refs: list[str] | None = None, why: str | None = None) -> float:
        """One ``probability_changed`` event per named ratio; returns the odds after the last one."""
        for r in ratios:
            before = probability(odds)
            odds *= r["ratio"]
            if r["name"] == "exoneration_holds":
                add_event("exoneration_tested", person_id, case_id, [], f"Innocent explanation holds: {reason}", {})
            refs = [x for x in (r.get("signal_id"), r.get("evidence_id")) if x] + list(extra_refs or [])
            add_event("probability_changed", person_id, case_id, refs,
                      f"{why + ' ' if why else ''}{r['name']} (x{r['ratio']:g}): {before:.1%} to {probability(odds):.1%}.",
                      {"likelihood_ratio": r["name"], "from": before, "to": probability(odds)})
        return odds

    beliefs: dict[str, priority.Belief] = {}
    cleared_by: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))   # family -> row of the table -> cleared cases
    staff_token: dict[str, str] = {}
    for user_id, row in staff.items():
        for token in (user_id, row.get("person_id"), row.get("employee_no")):
            if token:
                staff_token.setdefault(str(token), user_id)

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

        family = priority.family_of(rules_here, config, len(open_sigs))
        if is_open:
            beliefs.setdefault(family, priority.prior_belief(family, config))
        # the employee the case itself is about (an expense claimant, a person on the payroll), if the subject names one
        subject_user = None
        if sigs[0].get("subject_type") == "employee":
            hits = {staff_token[t] for t in re.findall(r"[A-Za-z0-9-]+", subject) if t in staff_token}
            subject_user = hits.pop() if len(hits) == 1 else None
        case_info[case_id] = {"subject": subject, "draft": draft, "sigs": sigs, "open_sigs": open_sigs, "links": case_links,
                              "signal_ids": signal_ids, "is_open": is_open, "title": cases[-1]["title"],
                              "family": family, "family_ratios": [], "outcome": None, "case_index": len(cases) - 1,
                              "rules": [ratio_name(r) for r in sorted({x["rule"] for x in sigs})], "subject_user": subject_user,
                              "follow_up": "any", "referenced": set()}
        for entry_number in {x["entry_number"] for x in sigs}:
            cases_of_entry[entry_number].append(case_id)

    # ---- the requests, numbered in the order they were made (a voided one never reached the API) ---------------------
    counted: list[str] = []
    for entry in request_ledger:
        if entry.get("event") == "sent":
            counted.append(entry["transaction_id"])
        elif entry.get("event") == "voided" and entry["transaction_id"] in counted:
            counted.remove(entry["transaction_id"])
    request_no = {tid: n for n, tid in enumerate(counted, start=1)}
    announced: set[int] = set()

    def announce(only: set[str] | None, case_id: str | None) -> None:
        """Write ``request_made`` for ledger lines not yet in the log (all of them, or those of one case)."""
        for i, entry in enumerate(request_ledger):
            if entry.get("event") != "sent" or i in announced or (only is not None and entry["transaction_id"] not in only):
                continue
            announced.add(i)
            tid = entry["transaction_id"]
            add_event("request_made", None, case_id or case_of_entry.get(tid) or next(iter(cases_of_entry.get(tid, [])), None),
                      [tid], f"Requested {tid}: {entry.get('reason', '')}"[:300], {"cost": 1})

    # ---- documents that were received: facts, proof level, suspicion ----------------------------------------------
    thresholds = config["thresholds"]
    settings_b = priority.settings(config)
    document_ratios = config.get("document_likelihood_ratios", {})
    case_answers: dict[str, list[dict]] = defaultdict(list)
    attached: dict[str, list[str]] = defaultdict(list)
    for case_id, info in case_info.items():
        for tid in info["draft"]["answered"]:
            case_answers[case_id].append(answer_by_id[tid])
            attached[tid].append(case_id)
    # The personnel file of whoever entered a payee's account, or accepted their own goods past the stores, is the
    # document that can tie the counterparty to that person. It arrives with one of the person's own payroll or
    # expense entries. The answer that holds it supports the counterparty's case too, with that one fact only: what
    # else stands in it (the person's own claims, their payslip) is about another matter and stays out of this case.
    files_of: dict[str, list[dict]] = defaultdict(list)
    for answer in answers:
        for user in dict.fromkeys(f["person_id"] for f in answer["facts"] if f["code"] == "personnel_file_read" and f["person_id"]):
            files_of[user].append(answer)
    support_only: dict[str, set[str]] = defaultdict(set)      # case -> answers that lend it the personnel-file fact only
    for case_id in list(case_answers):
        seekers = dict.fromkeys(f["person_id"] for a in case_answers[case_id] for f in a["facts"]
                                if f["code"] in TIE_SEEKING_CODES and f["person_id"])
        for user in seekers:
            for answer in files_of.get(user, []):
                if all(answer is not held for held in case_answers[case_id]):
                    case_answers[case_id].append(answer)
                    support_only[case_id].add(answer["transaction_id"])
                    attached[answer["transaction_id"]].append(case_id)
    evidence_seen: dict[tuple, str] = {}

    def add_evidence(case_id: str, kind: str, statement: str, user_id: str | None, source: dict,
                     method: str = "copied_from_text") -> str:
        key = (case_id, source["source_type"], source["id"], source["locator"]["value"], source["quote"], statement)
        if key not in evidence_seen:
            evidence_seen[key] = f"E-{len(evidence) + 1:05d}"
            if user_id:
                note_user(user_id)
            evidence.append({"evidence_id": evidence_seen[key], "case_id": case_id, "kind": kind, "statement": statement[:1200],
                             "points_to_user_id": user_id, "source": source,
                             "verification": {"method": method, "usable": method != "unverified"}, "auditor_decision": None})
        return evidence_seen[key]

    def fact_evidence(case_id: str, fact: dict) -> list[str]:
        """The evidence items one fact rests on: its own quote first, then the cited supporting sources."""
        free = fact.get("source_type") == "free_file"   # a register of the free data, cited by path and line
        ids = [add_evidence(case_id, "free_document" if free else "requested_document", fact["statement"], fact["person_id"], {
            "source_type": "free_file" if free else "requested_document", "id": fact["document_id"],
            "transaction_id": None if free else fact["transaction_id"],
            "locator": {"unit": fact["unit"], "value": str(fact["locator"])}, "quote": fact["quote"]},
            fact.get("verification") or "copied_from_text")]
        for extra in fact.get("support", []):
            kind = {"ledger": "ledger_line", "free_file": "free_document"}.get(extra["source_type"], "requested_document")
            ids.append(add_evidence(case_id, kind, extra["statement"], fact["person_id"], {
                "source_type": extra["source_type"], "id": extra["id"], "transaction_id": extra.get("transaction_id"),
                "locator": {"unit": extra["unit"], "value": str(extra["locator"])}, "quote": extra["quote"]}))
        return ids

    case_documents: dict[str, dict] = {}
    proven_at: dict[str, int] = {}     # person -> number of the request with which the proof threshold was reached
    resolved_at: dict[str, int] = {}   # case -> number of the request that confirmed or cleared it
    in_request_order = sorted(case_answers, key=lambda c: (min(request_no.get(a["transaction_id"], 10 ** 9) for a in case_answers[c]), c))
    for case_id in in_request_order:
        held = sorted(case_answers[case_id], key=lambda a: request_no.get(a["transaction_id"], 10 ** 9))
        info = case_info[case_id]
        facts = [f for answer in held for f in answer["facts"]
                 if answer["transaction_id"] not in support_only[case_id] or f["code"] == "personnel_file_read"]
        entries_held = [answer["transaction_id"] for answer in held]
        announce(set(entries_held), case_id)
        by_user = {l["user_id"]: l for l in info["links"]}
        named = [u for u in dict.fromkeys(f["person_id"] for f in facts if f["person_id"]) if u not in by_user]

        def refuted_signals(user_id: str, rule_names: list[str] | None = None) -> list[dict]:
            return [x for x in info["sigs"] if x["user_id"] == user_id and not x["exonerated"]
                    and not x["exoneration"].startswith("not testable")
                    and (rule_names is None or ratio_name(x["rule"]) in rule_names)]

        def free_checks(user_id: str) -> dict[str, str]:
            """Per rule: what that rule's test on the free data said (for this person's signals, else for the case)."""
            out: dict[str, str] = {}
            for name in info["rules"]:
                of_rule = [x for x in info["sigs"] if ratio_name(x["rule"]) == name]
                own = [x for x in of_rule if x["user_id"] == user_id] or of_rule
                if own and all(x["exonerated"] for x in own):
                    out[name] = proof.HOLDS
                elif any(not x["exonerated"] and not x["exoneration"].startswith("not testable") for x in own):
                    out[name] = proof.REFUTED
                else:
                    out[name] = "not_testable"
            return out

        assessments: dict[str, dict] = {}
        for user_id in list(by_user) + named:
            row = staff.get(user_id)
            if not row:
                continue
            result = proof.assess(user_id, facts, rules=info["rules"], free_checks=free_checks(user_id),
                                  person_name=row["name"], subject_user=info["subject_user"])
            pointed_at = any(r["name"] in (proof.RATIO_BREACH, proof.RATIO_IDENTITY) for r in result["ratios"])
            # a new person needs more than a routine role; the employee the case is about is always looked at
            if user_id in by_user or user_id == info["subject_user"] or (result["level"] >= 2 and pointed_at):
                assessments[user_id] = result
        # A case nobody on the staff list stands in is still judged: the rows of the table that rest on the documents alone.
        case_view = None
        if not assessments:
            case_view = proof.assess("", facts, rules=info["rules"], free_checks=free_checks(""), person_name="nobody on the staff list",
                                     subject_user=info["subject_user"])
        hints = [r["explanation"]["follow_up"] for r in assessments.values() if r["explanation"]["outcome"] == proof.UNDECIDED]
        info["follow_up"] = next((kind for kind in ("paired_entry", "personnel_file", "any") if kind in hints), "none")
        info["personnel_entries"] = [fe for answer in held for fe in answer.get("follow_up_entries", [])]
        info["assessments"] = assessments
        info["referenced"] = {f["detail"]["entry"] for f in facts if f["type"] == "entry_ref" and f["detail"].get("entry")}

        # every fact that carries a conclusion becomes an evidence item, and the reading is one event
        views = list(assessments.values()) + ([case_view] if case_view else [])
        used = sorted({i for r in views for st in r["steps"] for i in st["fact_indexes"]}
                      | {i for r in views for row in r["explanation"]["rows"] for i in row["fact_indexes"]}
                      | {r2["fact_index"] for r in assessments.values() for r2 in r["ratios"] if r2["fact_index"] is not None}
                      | {i for i, f in enumerate(facts) if f["type"] in ("control", "weakness", "link", "register")
                         or f["code"] == "person_named_as_owner"})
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
                if step["level"] == 3:   # the signals whose free-data test the refuted explanation rests on
                    signal_refs = [info["signal_ids"][id(x)] for x in refuted_signals(user_id, result["explanation"]["free_rules"])
                                   if id(x) in info["signal_ids"]][:5]
                add_event("proof_level_changed", person_id, case_id, ids + signal_refs,
                          f"Proof level {level} to {step['level']}: {step['statement']}"[:600], {"from": level, "to": step["level"]})
                level = step["level"]
                steps_out.append({"level": level, "statement": step["statement"], "evidence_ids": ids, "signal_ids": signal_refs})
            link["proof_level"] = level
            link["proof_evidence_ids"] = list(dict.fromkeys(e for st in steps_out for e in st["evidence_ids"]))
            link["proof_steps"] = steps_out
            if result["note"]:
                link["proof_note"] = result["note"]
            explanation = result["explanation"]
            if explanation["outcome"] == proof.HOLDS and link["status"] != "cleared":
                # the innocent explanation holds for this person: cleared, with the source it rests on
                held_row = next(r for r in explanation["rows"] if r["outcome"] == proof.HOLDS)
                source_ids = list(dict.fromkeys(e for i in held_row["fact_indexes"] for e in ids_of_fact.get(i, [])))[:4]
                by_evidence = {e["evidence_id"]: e for e in evidence}
                cited = "; ".join(f"{by_evidence[e]['source']['id']} {by_evidence[e]['source']['locator']['unit']} "
                                  f"{by_evidence[e]['source']['locator']['value']}" for e in source_ids)
                reason = (f"The innocent explanation holds ({proof.EXPLANATION_BY_KEY[held_row['key']]['innocent']}): "
                          f"{held_row['why']}{' [' + cited + ']' if cited else ''}")[:600]
                link["status"], link["cleared_reason"] = "cleared", reason
                add_event("exoneration_tested", person_id, case_id, source_ids, f"Innocent explanation holds: {reason}"[:600], {})
                add_event("person_cleared", person_id, case_id, source_ids, f"Cleared: {reason}"[:600], {"reason": reason})
            if (link["status"] == "candidate" and link["suspicion"]["posterior_probability"] >= thresholds["accuse_min_probability"]
                    and level >= thresholds["accuse_min_proof_level"]):
                link["status"] = "ready_to_accuse"
        case_documents[case_id] = {"entries": entries_held, "documents_held": documents_held, "unreadable": unreadable}

        # ---- the outcome of this answer, computed from the proof engine only, and what it says about similar cases
        last_request = max((request_no.get(t, 0) for t in entries_held), default=0)
        live_now = [l for l in info["links"] if l["status"] != "cleared"]
        reached = [l for l in live_now if l["proof_level"] >= thresholds["accuse_min_proof_level"]]
        names_of = {u: {r["name"] for r in res["ratios"]} for u, res in assessments.items()}
        exonerated = [u for u, res in assessments.items() if res["explanation"]["outcome"] == proof.HOLDS]
        still_pointed_at = [u for u, names in names_of.items() if u not in exonerated
                            and names & {proof.RATIO_BREACH, proof.RATIO_IDENTITY}]
        explained = case_view is not None and case_view["explanation"]["outcome"] == proof.HOLDS
        if reached:
            outcome = priority.CONFIRMED
        elif (exonerated and not still_pointed_at) or explained:
            outcome = priority.CLEARED
        else:
            outcome = priority.INCONCLUSIVE
        info["outcome"] = outcome
        for link in reached:
            by_evidence = {e["evidence_id"]: e for e in evidence}
            used_requests = [request_no.get(by_evidence[e]["source"].get("transaction_id"), 0)
                             for st in link.get("proof_steps", []) if st["level"] <= thresholds["accuse_min_proof_level"]
                             for e in st["evidence_ids"] if e in by_evidence and by_evidence[e]["kind"] == "requested_document"]
            at = max(used_requests, default=0) or last_request
            proven_at[link["person_id"]] = min(at, proven_at.get(link["person_id"], at))
        if outcome == priority.CONFIRMED:
            resolved_at[case_id] = min((proven_at[l["person_id"]] for l in reached), default=last_request)
        elif outcome == priority.CLEARED:
            resolved_at[case_id] = last_request
            # the case is explained: everyone still open on it is cleared, with the document's own words
            because = next((r["why"] for res in [assessments[u] for u in exonerated] + ([case_view] if explained else [])
                            for r in res["explanation"]["rows"] if r["outcome"] == proof.HOLDS),
                           "a document shows the innocent explanation")
            reason = f"A document shows the innocent explanation for this case: {because}"[:500]
            for link in live_now:
                link["status"], link["cleared_reason"] = "cleared", reason
                add_event("person_cleared", link["person_id"], case_id, entries_held, f"Cleared: {reason}"[:600], {"reason": reason})
            cases[info["case_index"]]["queue"] = "cleared"

        if info["is_open"]:
            belief = beliefs[info["family"]]
            holding_rows = [r for res in [assessments[u] for u in exonerated] + ([case_view] if explained else [])
                            for r in res["explanation"]["rows"] if r["outcome"] == proof.HOLDS]
            # does this clearing say something about the other cases of the family? (see proof.clearing_scope)
            specific = outcome == priority.CLEARED and all(
                (r.get("scope") or proof.clearing_scope(r["key"], info["family"])) == "case" for r in holding_rows)
            if outcome == priority.CLEARED:
                for key in dict.fromkeys(r["key"] for r in holding_rows):
                    cleared_by[info["family"]][key] += 1
            # Read in full, still undecided, and no further document is proposed for it: for the family that is one
            # flagged case that did not prove real. The case itself stays undecided. "No further document" is what the
            # queue itself applies: no row asks for one, or the personnel file it asks for was sent already, or the
            # limit of follow-ups is reached. A document that could not be read, or was not delivered, is not "read".
            read_in_full = (documents_held > 0 and unreadable == 0 and not any(answer.get("unavailable") for answer in held))
            best_level = max((res["level"] for res in assessments.values()), default=0)
            if info["follow_up"] == "none" or best_level < 1 or len(entries_held) > int(settings_b["max_follow_ups_per_case"]):
                more_proposed = False
            elif info["follow_up"] == "personnel_file":
                more_proposed = any(fe["entry_number"] not in already_sent for fe in info["personnel_entries"])
            else:
                more_proposed = any(x["entry_number"] not in already_sent for x in info["open_sigs"])
            nothing_found = outcome == priority.INCONCLUSIVE and read_in_full and not more_proposed
            info["counted_as"] = priority.READ_WITHOUT_FINDING if nothing_found else outcome
            ratio = priority.observe(belief, info["counted_as"], specific=specific, config=config)
            if ratio is not None:
                named = {"name": priority.evidence_ratio_name(belief), "ratio": round(ratio, 6), "signal_id": None, "evidence_id": None}
                why = (f"Family '{priority.family_label(info['family'])}': the documents behind {', '.join(entries_held)} were read in "
                       f"full without a finding and no further document could decide that case; it counts as one case of this "
                       f"kind that did not prove real ({belief.evidence()})." if nothing_found else
                       f"Family '{priority.family_label(info['family'])}': the answer to {', '.join(entries_held)} "
                       f"{outcome} a case of the same kind ({belief.evidence()}).")
                for other_id, other in case_info.items():
                    if (other_id == case_id or not other["is_open"] or other["family"] != info["family"]
                            or other["outcome"] in (priority.CONFIRMED, priority.CLEARED)):
                        continue
                    if ratio < 1 and case_answers.get(other_id):
                        # What a sibling lacked, or what cleared a sibling, is a reason to ask an unread case later or not
                        # at all. A case with documents of its own is judged by them: ten harmless look-alikes read first
                        # must not pull whoever a tie and an act then prove below the threshold.
                        continue
                    other["family_ratios"].append(named)
                    for link in other["links"]:
                        if link["status"] != "candidate":
                            continue
                        odds = config["prior_odds"]
                        for r in link["suspicion"]["likelihood_ratios"]:
                            odds *= r["ratio"]
                        odds = ratio_events(link["person_id"], other_id, [named], odds, extra_refs=entries_held[-1:], why=why)
                        link["suspicion"]["likelihood_ratios"] = link["suspicion"]["likelihood_ratios"] + [dict(named)]
                        link["suspicion"]["posterior_probability"] = probability(odds)
    announce(None, None)

    # ---- accusations that were sent (by Marcel, never by this code). On the practice case the API answers each one at
    #      once, and that answer is the only labelled data there is: 'correct' makes the link accused and confirmed;
    #      'not established' clears the person on the cases whose entries were cited, counts as one cleared answer for
    #      each family concerned, and takes the priority from the same person's other open cases of that family. An
    #      answer without a verdict (rate limit, no 'correct', "already found") says nothing about the entries cited.
    accused_at: dict[str, int] = {}
    accusations: list[dict] = []
    not_established: list[dict] = []
    requests_so_far, asked = 0, []
    for entry in request_ledger:
        kind = entry.get("event")
        if kind == "sent":
            requests_so_far += 1
        elif kind == "voided":
            requests_so_far = max(0, requests_so_far - 1)
        elif kind == "accusation_sent":
            asked.append({"entry": entry, "requests": requests_so_far, "answer": None})
        elif kind == "accusation_answer":
            waiting = next((a for a in reversed(asked) if a["answer"] is None
                            and str(a["entry"].get("employee_id")) == str(entry.get("employee_id"))), None)
            if waiting is not None:
                waiting["answer"] = entry.get("answer") or {}
    sibling_ratio = document_ratios.get(proof.RATIO_NOT_ESTABLISHED_ELSEWHERE)
    for item in asked:
        user_id = staff_token.get(str(item["entry"].get("employee_id")))
        if not user_id:
            continue
        person_id = staff[user_id]["person_id"]
        cited = set(item["entry"].get("transaction_ids") or [])
        # the entries of a case: what its rules flagged, and what was answered for its subject (a draft cites those first)
        overlap = lambda l: len(cited & ({x["entry_number"] for x in case_info[l["case_id"]]["sigs"]}
                                         | set(case_info[l["case_id"]]["draft"].get("answered", []))))
        answer = item["answer"] or {}
        # An accusation the API answered with an HTTP status from 400 on (rate limit, validation, server error) does
        # not stand: the person is not accused, and the auditor may send it again. One without any answer in the
        # ledger may have arrived (the connection dropped after it left), so it keeps counting as sent.
        if isinstance(answer.get("http_status"), int) and answer["http_status"] >= 400:
            continue
        if dataset != "practice" and answer.get("recorded") is False:     # taken by HTTP, but not recorded: it does not stand
            continue
        labelled = dataset == "practice" and isinstance(answer.get("correct"), bool) and answer.get("http_status") != 429
        record = {"sent_at": item["entry"].get("ts"), "entries_cited": len(cited),
                  "documents_cited": len(item["entry"].get("document_ids") or []), "requests_made_before": item["requests"]}
        if labelled:
            record["practice_api"] = {"correct": answer["correct"], "message": answer.get("message"),
                                      "entries_matched": answer.get("entries_matched")}
        if labelled and answer["correct"] is False:
            reason = (f"practice API: not established (asked on {record['sent_at']} with {len(cited)} ledger entr"
                      f"{'y' if len(cited) == 1 else 'ies'}; its answer: {answer.get('message') or 'not correct'})")[:600]
            touched = [l for l in links if l["person_id"] == person_id and overlap(l) and l["status"] != "accused"]
            by_family: dict[str, list[str]] = defaultdict(list)
            counted_before: set[str] = set()                  # families one of whose cited cases was already answered, without a result
            taken_back: set[str] = set()                      # families in which our own table had called such a case proven
            read_before: set[str] = set()                     # families one of whose cited cases counted as read without a finding
            for link in touched:
                info = case_info[link["case_id"]]
                was = info["outcome"]
                link["accusation"] = record
                if link["status"] != "cleared":
                    link["status"], link["cleared_reason"] = "cleared", reason
                    add_event("person_cleared", person_id, link["case_id"], [], f"Cleared: {reason}"[:600], {"reason": reason})
                nobody_left = all(l["status"] == "cleared" for l in info["links"])
                if was == priority.CLEARED or (was == priority.CONFIRMED and not nobody_left):
                    continue                                          # the documents settled this case: it is not counted twice
                by_family[info["family"]].append(link["case_id"])
                if info.get("counted_as") == priority.READ_WITHOUT_FINDING:
                    read_before.add(info["family"])                   # counted as read without a finding: the verdict takes its place
                    info["counted_as"] = priority.CLEARED
                if was == priority.INCONCLUSIVE:
                    counted_before.add(info["family"])
                if was == priority.CONFIRMED:                         # our table called it proven; the label says otherwise
                    counted_before.add(info["family"])
                    taken_back.add(info["family"])
                if nobody_left:
                    info["outcome"] = priority.CLEARED                # nobody is left on the case: it is answered
                    cases[info["case_index"]]["queue"] = "cleared"
            for family, cleared_cases in by_family.items():
                moved = []
                if family in beliefs:
                    ratio = priority.observe(beliefs[family], priority.CLEARED, counted_before=family in counted_before,
                                             corrects_confirmation=family in taken_back, config=config,
                                             replaces_reading=family in read_before)
                    cleared_by[family]["practice_api"] += 1
                    if abs(ratio - 1.0) > 1e-9:     # a case already counted as read without a finding: the family stays where it was
                        moved.append({"name": priority.evidence_ratio_name(beliefs[family]), "ratio": round(ratio, 6),
                                      "signal_id": None, "evidence_id": None})
                why = (f"Family '{priority.family_label(family)}': the practice API did not establish {staff[user_id]['name']} on "
                       f"{len(cleared_cases)} case(s) of this kind.")
                for other_id, other in case_info.items():
                    if (other_id in cleared_cases or not other["is_open"] or other["family"] != family
                            or other["outcome"] in (priority.CONFIRMED, priority.CLEARED)):
                        continue
                    other["family_ratios"] += moved
                    for link in other["links"]:
                        if link["status"] != "candidate":
                            continue
                        ratios = list(moved)
                        if link["person_id"] == person_id and sibling_ratio is not None:   # the same person, the same kind of case
                            ratios.append({"name": proof.RATIO_NOT_ESTABLISHED_ELSEWHERE, "ratio": float(sibling_ratio),
                                           "signal_id": None, "evidence_id": None})
                        odds = config["prior_odds"]
                        for r in link["suspicion"]["likelihood_ratios"]:
                            odds *= r["ratio"]
                        odds = ratio_events(link["person_id"], other_id, ratios, odds, why=why)
                        link["suspicion"]["likelihood_ratios"] = link["suspicion"]["likelihood_ratios"] + [dict(r) for r in ratios]
                        link["suspicion"]["posterior_probability"] = probability(odds)
            not_established.append({"person_id": person_id, "name": staff[user_id]["name"],
                                    "case_ids": [l["case_id"] for l in touched], **record})
            continue
        if labelled and answer.get("recorded") is False and answer.get("entries_matched") is None:
            continue                          # "you have already found this person": no word about the entries cited this time
        # one accusation may cite the entries of several cases of the person (two suppliers, one scheme): each of them is accused
        targets = sorted((l for l in links if l["person_id"] == person_id and l["status"] not in ("cleared", "accused") and overlap(l)),
                         key=lambda l: (-overlap(l), -l["proof_level"]))
        text = (f"Accused on {record['sent_at']} with {record['entries_cited']} ledger entr{'y' if len(cited) == 1 else 'ies'} and "
                f"{record['documents_cited']} document(s) cited (sent by the auditor).")
        if labelled:
            text += f" Confirmed by the practice API: correct{' (' + str(answer.get('message')) + ')' if answer.get('message') else ''}."
        for target in targets:
            target["status"], target["accusation"] = "accused", record
            add_event("person_accused", person_id, target["case_id"], target["proof_evidence_ids"][:8], text[:600], {})
            accused_at[person_id] = min(item["requests"], accused_at.get(person_id, item["requests"]))
            accusations.append({"person_id": person_id, "name": staff[user_id]["name"], "case_id": target["case_id"], **record})

    # ---- clearings for a reason of their own, settled on the final state of each family: as long as no case of the
    #      family is confirmed, each counts as a part of an observation against it; once one is confirmed they say
    #      nothing about the others. Only cases nobody has read yet are moved: a case with documents of its own is
    #      judged by them.
    for family, belief in beliefs.items():
        ratio = priority.settle_own_reason(belief, config)
        if ratio is None or abs(ratio - 1.0) < 1e-9:
            continue
        named = {"name": priority.own_reason_ratio_name(belief), "ratio": round(ratio, 6), "signal_id": None, "evidence_id": None}
        why = (f"Family '{priority.family_label(family)}': {belief.cleared_for_own_reason} case(s) of this kind were cleared, each for "
               f"a reason of its own, and none is confirmed; each counts as "
               f"{float(settings_b['family_weight_cleared_for_own_reason']):g} of an observation against the kind.")
        for other_id, other in case_info.items():
            if (not other["is_open"] or other["family"] != family or case_answers.get(other_id)
                    or other["outcome"] in (priority.CONFIRMED, priority.CLEARED)):
                continue
            other["family_ratios"].append(named)
            for link in other["links"]:
                if link["status"] != "candidate":
                    continue
                odds = config["prior_odds"]
                for r in link["suspicion"]["likelihood_ratios"]:
                    odds *= r["ratio"]
                odds = ratio_events(link["person_id"], other_id, [named], odds, why=why)
                link["suspicion"]["likelihood_ratios"] = link["suspicion"]["likelihood_ratios"] + [dict(named)]
                link["suspicion"]["posterior_probability"] = probability(odds)

    # ---- the queue: one entry per open case; a proven or cleared case leaves it, a half-proven one comes first ------
    layer_b = priority.settings(config)
    stop_below = float(layer_b["stop_below_expected_persons_per_unit"])
    case_states: dict[str, dict] = {}
    for case_id, info in case_info.items():
        live_links = [l for l in info["links"] if l["status"] != "cleared"]
        best_proof = max((l["proof_level"] for l in live_links), default=0)
        if live_links:
            best_p = max(l["suspicion"]["posterior_probability"] for l in live_links)
        else:  # nobody from the staff records is on the lines: the case's own calculation, with what its family has shown
            odds = info["draft"]["p"] / max(1e-9, 1 - info["draft"]["p"])
            for r in info["family_ratios"]:
                odds *= r["ratio"]
            best_p = probability(odds)
        held = case_documents.get(case_id)
        # A case is done only when somebody is ready to accuse: both thresholds, not the proof level alone. A link at
        # the proof threshold whose suspicion is still below its threshold is half-proven and is asked about again.
        ready = [l for l in live_links if l["status"] in ("ready_to_accuse", "accused")]
        proven = bool(held) and bool(ready)
        at_proof_threshold = bool(held) and not ready and best_proof >= thresholds["accuse_min_proof_level"]
        cleared_by_document = info["outcome"] == priority.CLEARED
        state = ("cleared" if not info["is_open"] or cleared_by_document else "proven" if proven
                 else "requested" if held else "open")
        belief = beliefs.get(info["family"])
        accused_here = [a for a in accusations if a["case_id"] == case_id]
        case_states[case_id] = {"status": state, "proof_level": best_proof, "probability": best_p,
                                "accused": [a["name"] for a in accused_here],
                                "practice_api_correct": next((a["practice_api"]["correct"] for a in accused_here if "practice_api" in a), None),
                                "documents_held": held["documents_held"] if held else 0,
                                "requested_entries": held["entries"] if held else [], "title": info["title"],
                                "family": priority.family_label(info["family"]), "outcome": info["outcome"],
                                "family_evidence": belief.evidence() if belief else None}
        if not info["is_open"] or proven or cleared_by_document:
            continue
        answers_held = len(held["entries"]) if held else 0
        follow_up = (bool(held) and 1 <= best_proof and answers_held <= int(layer_b["max_follow_ups_per_case"])
                     and (at_proof_threshold or info["follow_up"] != "none"))
        draft = info["draft"]
        # The document that would decide a payee case is the personnel file of whoever set up the payee's account; it
        # comes with that person's own payroll or expense entries. Asked once; if it shows no tie, the case is not chased.
        special = None
        if follow_up and info["follow_up"] == "personnel_file":
            wanted = info.get("personnel_entries", [])
            special = next((fe for fe in wanted if fe["entry_number"] not in already_sent and fe["entry_number"] not in queued), None)
            if special is None:
                follow_up = False
        # a half-proven case is finished first and is not discounted; any other answered case is worth less per further unit
        expected = best_p if follow_up else priority.expected_persons(best_p, answers_held, config)
        bonus = priority.optimism_bonus(belief, config) if belief and not held else 0.0
        below = not follow_up and expected < stop_below
        if special:
            who = (staff.get(special["user_id"]) or {}).get("name", special["user_id"])
            queued.add(special["entry_number"])
            flagged_of[special["entry_number"]] = draft["flagged"]
            next_requests.append({
                "transaction_id": special["entry_number"],
                "reason": (f"{case_id} {info['subject']}: follow-up, proof level {best_proof} of {thresholds['accuse_min_proof_level']}. "
                           f"The documents point at {who}; nothing ties the counterparty to an employee yet. The personnel file of {who} "
                           f"(home address, accounts, household) would decide, and it comes with that person's own entries: "
                           f"{special.get('memo', '')}")[:600],
                "expected": "the personnel file of the person who set up the payee: home address, pay accounts and household members, "
                            "to compare with the payee's owner, address and account",
                "expected_gain": priority.score(expected, 0.0, draft["weight"]), "cost": 1.0,
                "moves_person_ids": [l["person_id"] for l in live_links],
                "probability": best_p, "flagged_amount": draft["damage"] or draft["flagged"], "damage_weight": draft["weight"],
                "expected_persons": expected, "optimism_bonus": 0.0, "below_stop_line": False,
                "family": priority.family_label(info["family"]), "family_evidence": belief.evidence() if belief else "untested",
                "answers_held": answers_held, "follow_up": True, "follow_up_kind": "personnel_file",
            })
            continue
        # the entry the documents refer to (the other half of a pair) comes first; among the signals of one rule the
        # payment of an invoice comes before the invoice (its answer carries the payment instruction, the bank details
        # on file and the bank notices); then the larger amount. Entries that tie in all of this are taken by entry
        # number, so that the same data proposes the same entry however the database happened to order the signals.
        for s in sorted(info["open_sigs"], key=lambda s: (s["entry_number"] not in info["referenced"], -lr(s["rule"]),
                                                          not str(s.get("detail", "")).lower().startswith("payment of"),
                                                          -s["entry_amount"], str(s["entry_number"]))):
            if s["entry_number"] in already_sent or s["entry_number"] in queued:
                continue
            queued.add(s["entry_number"])
            flagged_of[s["entry_number"]] = draft["flagged"]
            asked = f" Asked {answers_held} time(s) without a result so far." if answers_held and not follow_up else ""
            item = {
                "transaction_id": s["entry_number"],
                "reason": (f"{case_id} {info['subject']}: {s['detail']}{asked}" if not follow_up else
                           f"{case_id} {info['subject']}: follow-up, proof level {best_proof} of {thresholds['accuse_min_proof_level']} "
                           f"after {len(held['entries'])} request(s). {s['detail']}")[:600],
                "expected": rules_meta.get(s["rule"], {}).get("expect", "the documents behind this entry"),
                "expected_gain": priority.score(expected, bonus, draft["weight"]), "cost": 1.0,
                "moves_person_ids": [l["person_id"] for l in live_links],
                "probability": best_p, "flagged_amount": draft["damage"] or draft["flagged"], "damage_weight": draft["weight"],
                "expected_persons": expected, "optimism_bonus": bonus, "below_stop_line": below,
                "family": priority.family_label(info["family"]), "family_evidence": belief.evidence() if belief else "untested",
                "answers_held": answers_held,
            }
            if follow_up:
                item["follow_up"] = True
            next_requests.append(item)
            break

    # One probe per kind of case before the stop line may cut it. A family of which no entry was ever asked has shown
    # nothing: its low expectation is an assumption, not a measurement. Its best request stays above the line, once: as
    # soon as one entry of the family is sent, or the family has an answer of any kind, the stop line applies to it again.
    tested = {priority.family_label(f) for f, b in beliefs.items() if b.answered}
    tested |= {priority.family_label(info["family"]) for info in case_info.values()
               if any(x["entry_number"] in already_sent for x in info["sigs"])}
    by_family: dict[str, list[dict]] = defaultdict(list)
    for item in next_requests:
        by_family[item["family"]].append(item)
    family_probes = []
    for family, items in by_family.items():
        if family in tested or not all(i["below_stop_line"] for i in items):
            continue
        probe = max(items, key=lambda i: (i["expected_gain"], flagged_of.get(i["transaction_id"], 0.0), i["transaction_id"]))
        probe["below_stop_line"] = False
        probe["reason"] = (probe["reason"][:440].rstrip() + " Probe: no entry of this kind of case was asked yet, so the stop "
                           "line does not cut it before one answer.")
        family_probes.append({"family": family, "transaction_id": probe["transaction_id"], "expected_persons": probe["expected_persons"]})
    notes["family_probes"] = family_probes

    # provability before request count: a half-proven case is finished first; what no longer pays its unit comes last
    next_requests.sort(key=lambda r: (not r.get("follow_up", False), r["below_stop_line"], -r["expected_gain"],
                                      -flagged_of.get(r["transaction_id"], 0.0), r["transaction_id"]))
    notes["stop"] = priority.stop_summary(next_requests, config)
    family_cases: dict[str, int] = defaultdict(int)
    for info in case_info.values():
        if info["is_open"] and info["outcome"] not in (priority.CONFIRMED, priority.CLEARED):
            family_cases[info["family"]] += 1
    notes["families"] = [{**b.as_dict(), "family": priority.family_label(f), "prior_mean": round(priority.prior_belief(f, config).mean, 6),
                          "open_cases": family_cases.get(f, 0), "optimism_bonus": priority.optimism_bonus(b, config),
                          "cleared_by": {(proof.EXPLANATION_BY_KEY[k]["innocent"] if k in proof.EXPLANATION_BY_KEY
                                          else "the practice API did not establish the person asked about"): n
                                         for k, n in cleared_by.get(f, {}).items()}}
                         for f, b in sorted(beliefs.items(), key=lambda kv: (-kv[1].answered, -kv[1].mean, kv[0]))]
    notes["accusations"] = accusations
    notes["not_established"] = not_established     # practice only: what the API did not confirm, the labelled negatives
    notes["curve"] = {"points": priority.curve_points(counted, proven_at, resolved_at, accused_at),
                      "proof_threshold": thresholds["accuse_min_proof_level"],
                      "baselines": priority.baseline_curves(dataset),
                      "baselines_note": ("Comparison lines as measured by evaluation/benchmark.py on this dataset, whose truth is "
                                         "known: persons rightly accused against metered requests; sampling strategies are means "
                                         "over several seeds." if priority.baseline_curves(dataset) else
                                         "Comparison lines (random sampling, monetary unit sampling) can only be measured where the "
                                         "truth is known: evaluation/benchmark.py writes them for the synthetic companies. None is "
                                         "drawn for this dataset.")}
    notes["cases"] = case_states
    notes["answer_cases"] = {tid: attached.get(tid, []) for tid in answer_by_id}
    notes["answers_without_case"] = []
    for tid, answer in answer_by_id.items():
        if attached.get(tid):
            continue
        alone = proof.assess("", answer["facts"], person_name="nobody")["explanation"]
        notes["answers_without_case"].append({
            "transaction_id": tid, "entry": (answer.get("entry") or {}).get("memo"),
            "why": "no rule flagged the subject of this entry, so no case holds the answer",
            "documents_say": alone["outcome"], "rows": [{"key": r["key"], "outcome": r["outcome"], "why": r["why"]} for r in alone["rows"]]})
    notes["innocent_explanations"] = proof.explanation_table()   # the one table level 3 is decided from, for the UI
    notes["accusation_drafts"] = accusation_drafts(links, persons, cases, case_info, evidence, case_documents)
    # probes exist on the practice case only: its API answers right or wrong at once, the final never does
    notes["probe_drafts"] = (probe_drafts(links, persons, cases, case_info, evidence, case_documents)
                             if dataset == "practice" else [])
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


def fill_standard_sources(cases: list[dict], cache_dir: Path | None = None) -> dict:
    """Set ``standard_refs[].url`` to the public source of the standard, wherever one is already on disk.

    The sources were found by ``partners.tavily_standards`` (one Tavily search per reference, each after Marcel's go)
    and are kept in ``cache/tavily``. Here they are only read: nothing is sent, so neither a key nor an approval is
    needed, and the switch ``TAVILY_ENABLED`` does not apply (it governs sending; an answer on disk is used, as in
    ``StandardsSearch.find``). A reference with a topic falls back to the source of its standard without the topic.
    A reference that was never looked up keeps ``url`` null. If the partner module cannot be used, no reference is
    touched and the report says why: the run file is written either way.
    """
    wanted = dict.fromkeys(str(ref.get("standard") or "") for case in cases for ref in case.get("standard_refs") or []
                           if not ref.get("url"))
    report: dict[str, Any] = {"references": sum(len(case.get("standard_refs") or []) for case in cases)}
    try:
        from partners.tavily_standards import StandardsSearch   # imported here: that module imports this one

        search = StandardsSearch(cache_dir=cache_dir)
        found = {standard: (search.cached(standard) or [{}])[0].get("url") for standard in wanted}
    except Exception as error:   # the partner module is missing or broken: the run file does not depend on it
        report["not_available"] = f"{type(error).__name__}: {error}"
        found = {}
    for case in cases:
        for ref in case.get("standard_refs") or []:
            url = found.get(str(ref.get("standard") or ""))
            if not ref.get("url") and isinstance(url, str) and url:
                ref["url"] = url
    refs = [ref for case in cases for ref in case.get("standard_refs") or []]
    report["with_source"] = sum(1 for ref in refs if ref.get("url"))
    report["standards_without_source"] = sorted({str(ref.get("standard") or "") for ref in refs if not ref.get("url")})
    return report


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


INPUTS_FILE = "export_inputs.json"
LOOKUP_FILE = "entry_lookup.json"


def signals_fingerprint(dataset_dir: Path) -> str:
    path = Path(dataset_dir) / "signals.json"
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else ""


def write_json(path: Path, data: Any) -> None:
    """Write through a temporary file, so a reader never sees half a file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


def save_inputs(dataset_dir: Path, inputs: dict) -> None:
    """Keep what the exporter asked ClickHouse for, so the run file can be rebuilt without a database."""
    write_json(Path(dataset_dir) / INPUTS_FILE, {
        "saved_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "signals_sha256": signals_fingerprint(dataset_dir),
        "staff": inputs["staff"], "relations": inputs["relations"], "currency": inputs["currency"],
        "exoneration_quotes": [[f, n, text] for (f, n), text in sorted(inputs["exoneration_quotes"].items())],
        "warnings": inputs["warnings"]})


def load_inputs(dataset_dir: Path) -> dict:
    """The cached inputs. Raises FileNotFoundError when the exporter has never run against the database."""
    path = Path(dataset_dir) / INPUTS_FILE
    if not path.exists():
        raise FileNotFoundError(f"{path} is missing: run 'python -m engine.export {dataset_dir}' once with the database.")
    stored = json.loads(path.read_text(encoding="utf-8"))
    warnings = list(stored.get("warnings", []))
    if stored.get("signals_sha256") != signals_fingerprint(dataset_dir):
        warnings.append("the cached exporter inputs belong to an older signals file: relations and quoted register lines "
                        "may be stale until the exporter runs against the database again")
    return {"staff": stored["staff"], "relations": stored["relations"], "currency": stored.get("currency", ""),
            "exoneration_quotes": {(f, int(n)): text for f, n, text in stored.get("exoneration_quotes", [])},
            "warnings": warnings}


def find_ledger_file(dataset_dir: Path) -> Path | None:
    """The ledger is the largest .csv / .csv.gz outside the records folder (same rule as the loader, without its imports)."""
    folder = Path(dataset_dir)
    candidates = [q for q in folder.rglob("*") if q.is_file() and "records" not in q.relative_to(folder).parts
                  and (q.name.endswith(".csv") or q.name.endswith(".csv.gz"))]
    named = [q for q in candidates if "ledger" in q.name.lower() or "journal" in q.name.lower()]
    pool = named or candidates
    return max(pool, key=lambda q: q.stat().st_size) if pool else None


def cached_lookup(dataset_dir: Path, wanted: set[str]) -> dict[str, dict]:
    """Ledger lines for the wanted entries; the ledger file is scanned only for entries not looked up before."""
    from engine.facts import lookup_entries

    path = Path(dataset_dir) / LOOKUP_FILE
    ledger = find_ledger_file(dataset_dir)
    stored: dict[str, Any] = {"ledger": None, "found": {}, "missing": []}
    if path.exists():
        stored = json.loads(path.read_text(encoding="utf-8"))
    stamp = f"{ledger.name}:{ledger.stat().st_size}:with-lines" if ledger else None   # entries carry their lines since 28 Nov
    if stored.get("ledger") != stamp:
        stored = {"ledger": stamp, "found": {}, "missing": []}
    todo = wanted - set(stored["found"]) - set(stored["missing"])
    if todo and ledger:
        found = lookup_entries(ledger, todo, Path(dataset_dir))
        stored["found"].update(found)
        stored["missing"] = sorted(set(stored["missing"]) | (todo - set(found)))
        write_json(path, stored)
    return {k: v for k, v in stored["found"].items() if k in wanted}


def read_answers(cache_dir: Path, dataset_dir: Path, staff: dict[str, dict], sample_entry: str | None = None,
                 checks: dict | None = None) -> list[dict]:
    """Every stored answer of the document API, read by code into documents and facts. No network, no model.

    ``checks`` (a dict the caller owns) receives what was checked against free tables as a whole: whether order prices
    could be set against an item master, and how many order lines were."""
    from engine.documents import read_document
    from engine.facts import Context, answer_facts, entry_pattern_from, load_item_master, referenced_entries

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
    from engine.facts import load_disclosures
    item_master = load_item_master(Path(dataset_dir) / "records")
    context = Context(staff, cached_lookup(dataset_dir, wanted), pattern, load_disclosures(Path(dataset_dir) / "records", staff),
                      item_master)
    from engine.facts import entity_ties, latest_personal_entries
    trusted = [(tid, [(d["document_id"], doc.trusted()) for d, doc in documents]) for tid, _, documents in stored]
    ties = entity_ties(trusted, context)
    from engine.facts import notice_accounts_across_answers
    shared = notice_accounts_across_answers(trusted, context)      # one account on the bank notices of two suppliers
    answers = []
    for tid, payload, documents in stored:
        facts = answer_facts([(d["document_id"], doc) for d, doc in documents], tid, context,
                             extra=(ties.get(tid) or []) + (shared.get(tid) or []))
        entry = context.entries.get(tid) or {}
        answers.append({
            "transaction_id": tid, "status": payload.get("status", "stored"), "unavailable": payload.get("unavailable") or [],
            "entry": {k: entry.get(k) for k in ("memo", "document_number", "source", "posting_date")} if entry else None,
            "documents": [{"document_id": d["document_id"], "filename": d.get("filename"), "content_type": d.get("content_type"),
                           "read_status": doc.status, "title": doc.title, "fields": len(doc.fields)} for d, doc in documents],
            "facts": [f.as_dict() for f in facts],
        })
    # A written request to pay to forwarded account details stands in the correspondence of one entry, and the same
    # account was paid behind other entries too (three suppliers, one account, one message on the final). The request
    # counts wherever that account was paid: for whoever keyed it there, and as the requester's own act.
    paid_elsewhere = lambda a: {f["detail"].get("account") for f in a["facts"]
                                if f["code"] == "payment_to_other_account" and f["detail"].get("account")}
    for source in list(answers):
        for request in [f for f in source["facts"] if f["code"] == "payment_redirect_requested"
                        and not f["detail"].get("from_answer")]:
            for other in answers:
                if other is source or not (paid_elsewhere(other) & paid_elsewhere(source)):
                    continue
                if not any(f["code"] == "payment_redirect_requested" and f["person_id"] == request["person_id"] for f in other["facts"]):
                    other["facts"].append({**request, "detail": {**request["detail"], "from_answer": source["transaction_id"]}})
    # Who set up a payee's account: their personnel file (home address, accounts, household) would decide a tie, and it
    # comes with their own payroll or expense entries. Name that entry, so the queue can propose it.
    setters = {f["person_id"] for a in answers for f in a["facts"] if f["code"] in TIE_SEEKING_CODES and f["person_id"]}
    latest = latest_personal_entries(find_ledger_file(dataset_dir), staff, setters) if setters else {}
    for a in answers:
        # whoever asked for the payment to be redirected comes before whoever keyed it
        seeking = sorted((f for f in a["facts"] if f["code"] in TIE_SEEKING_CODES and f["person_id"]),
                         key=lambda f: f["code"] not in ("pay_to_forwarded_account", "payment_redirect_requested"))
        named = dict.fromkeys(f["person_id"] for f in seeking)
        a["follow_up_entries"] = [{"entry_number": latest[u]["entry_number"], "user_id": u, "kind": "personnel_file",
                                   "memo": latest[u]["memo"]} for u in named if u in latest]
    if checks is not None:
        checks["price_check"] = ({"status": "tested", "item_master": item_master["file"], "items": len(item_master["items"]),
                                  "price_column": item_master["price_column"],
                                  "order_lines_compared": context.order_lines["compared"],
                                  "order_lines_that_differ": context.order_lines["differ"]} if item_master else
                                 {"status": "not testable", "reason": "no free table with an item column and a cost or price column "
                                                                      "is among the records, so order prices cannot be set against "
                                                                      "a standard"})
    return answers


def export(dataset_dir: Path, ledger_path: Path | None = None, cache_dir: Path | None = None, *,
           offline: bool = False, out_dir: Path | None = None, config: dict | None = None,
           standards_cache: Path | None = None) -> dict:
    """Build and write the run file and its companions.

    Online (the default) the inputs come from ClickHouse and are saved to ``export_inputs.json``; ``offline`` rebuilds
    everything from that file, the signals file, the request ledger and the document cache: no database, no network.
    ``out_dir`` is where the results go (default: the dataset folder); the cockpit's mock mode writes to its own folder.
    ``standards_cache`` is where the public sources of the cited standards are read from (default: ``cache/tavily``).
    """
    dataset_dir = Path(dataset_dir)
    out_dir = Path(out_dir) if out_dir else dataset_dir
    config = config or load_config()
    signals_doc = json.loads((dataset_dir / "signals.json").read_text(encoding="utf-8"))
    if offline:
        inputs = load_inputs(dataset_dir)
    else:
        inputs = fetch_inputs(dataset_dir, signals_doc)
        save_inputs(dataset_dir, inputs)
    ledger = read_request_ledger(ledger_path or REPO_ROOT / "ledger" / "requests-live.jsonl", dataset_dir.name)
    sample = next((s["entry_number"] for s in signals_doc["signals"]), None)
    checks: dict = {}
    answers = read_answers(cache_dir or REPO_ROOT / "cache" / "documents" / "live" / dataset_dir.name, dataset_dir,
                           inputs["staff"], sample, checks)
    priority.load_baseline_curves(dataset_dir)   # comparison lines, if the benchmark measured them for this dataset
    run, notes = build_run(dataset=dataset_dir.name, signals_doc=signals_doc, config=config, staff=inputs["staff"],
                           relations=inputs["relations"], request_ledger=ledger,
                           exoneration_quotes=inputs["exoneration_quotes"], currency=inputs["currency"], answers=answers)
    # the public source of each cited standard, from the answers Tavily gave earlier: read from disk, nothing is sent
    notes["standard_sources"] = fill_standard_sources(run["cases"], standards_cache)
    problems = validate(run)
    if problems:
        raise ValueError("run file does not meet the contract:\n  " + "\n  ".join(problems))
    notes.update(checks)                       # what was checked against free tables as a whole (order prices)
    drafts, case_states = notes.pop("accusation_drafts"), notes.pop("cases")
    answer_cases = notes.pop("answer_cases", {})
    probes = notes.pop("probe_drafts", [])
    write = lambda name, data: write_json(out_dir / name, data)
    write("run.json", run)
    # what the reader found, for the cockpit: reference facts (entry and account numbers) are counted, not listed
    shown = ("control", "weakness", "link", "register", "person_in_role", "person_named", "message", "unconfirmed")
    write("documents.json", {
        "generated_at": run["dataset"]["generated_at"],
        "answers": [{**a, "case_ids": answer_cases.get(a["transaction_id"], []), "facts_total": len(a["facts"]),
                     "facts": [f for f in a["facts"] if f["type"] in shown]} for a in answers],
        "cases": case_states})
    write("accusation_drafts.json", {
        "generated_at": run["dataset"]["generated_at"],
        "note": "Assembled by code from the facts. Nothing sends these; an accusation needs Marcel's explicit go.",
        "drafts": drafts})
    write("probe_drafts.json", {
        "generated_at": run["dataset"]["generated_at"],
        "note": "Calibration probes for the practice case only: drafts for links that are NOT proven, to learn from the practice "
                "API whether a kind of evidence means guilt. Empty on every other dataset. Nothing sends these.",
        "drafts": probes})
    notes["warnings"] = inputs["warnings"]
    notes["answers_read"] = len(answers)
    notes["offline"] = offline
    write("run_notes.json", notes)
    return {"run": run, "notes": notes, "drafts": drafts, "probes": probes, "cases": case_states, "answers": answers}


if __name__ == "__main__":
    arguments = [a for a in sys.argv[1:] if not a.startswith("--")]
    result = export(Path(arguments[0]), offline="--offline" in sys.argv[1:])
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
    for orphan in notes.get("answers_without_case", []):
        print(f"answer without a case: {orphan['transaction_id']} ({orphan['entry']}): the documents by themselves say "
              f"{orphan['documents_say'] or 'nothing the table decides'}")
    for a in notes.get("not_established", []):
        print(f"practice API, not established: {a['name']}  {', '.join(a['case_ids']) or 'no case of ours'}  "
              f"asked {a['sent_at']} with {a['entries_cited']} entries")
    for a in notes.get("accusations", []):
        verdict = a.get("practice_api", {}).get("correct")
        print(f"accused: {a['name']}  {a['case_id']}  sent {a['sent_at']}  practice API: "
              f"{'correct' if verdict else 'not correct' if verdict is False else 'no answer on file'}")
    for probe in result["probes"]:
        print(f"probe (practice only, not sent): {probe['name']} / {probe['employee_id']}  {probe['kind_of_case']}  "
              f"entries {len(probe['transaction_ids'])}  documents {len(probe['document_ids'])}")
    for b in notes["families"]:
        print(f"family {b['family']:<24} {b['evidence']:<28} mean {b['prior_mean']:.1%} -> {b['mean']:.1%}  "
              f"open cases {b['open_cases']:>3}  bonus {b['optimism_bonus']:.3f}")
    print("stop:", notes["stop"]["sentence"])
    for i, r in enumerate(run["next_requests"][:15], start=1):
        print(f"{i:>2}. score {r['expected_gain']:.2f} = ({r['expected_persons']:.0%} + bonus {r['optimism_bonus']:.0%}) x {r['damage_weight']:.2f}"
              f"  suspicion {r['probability']:.0%}{' FOLLOW-UP' if r.get('follow_up') else ''}{' BELOW STOP LINE' if r['below_stop_line'] else ''}"
              f"  {r['transaction_id']}  [{r['family']}: {r['family_evidence']}]  {r['reason'][:70]}")
