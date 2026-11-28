"""The replay rule of the data contract, as code.

The UI renders the state after step n from the event log alone, so the log has
to carry the whole state. ``replay`` rebuilds the person-case links from the
events; ``check`` compares the result with the stored links and looks for
references that do not resolve. Both the fixture test and the exporter use it.
"""

from __future__ import annotations

from typing import Any

TOLERANCE = 1e-4


def replay(run: dict[str, Any], upto: int | None = None) -> tuple[dict[tuple[str, str], dict], list[str]]:
    """State of every person-case link after the events with seq <= ``upto`` (default: all)."""
    links = {(l["person_id"], l["case_id"]): l for l in run["person_case_links"]}
    state: dict[tuple[str, str], dict] = {}
    problems: list[str] = []
    for e in run["events"]:
        if upto is not None and e["seq"] > upto:
            break
        key = (e["person_id"], e["case_id"])
        if key not in links:
            continue
        prior = links[key]["suspicion"]["prior_odds"]
        s = state.setdefault(key, {"p": prior / (1 + prior), "proof": 0, "status": "candidate", "ratios": []})
        if e["type"] == "probability_changed":
            if abs(e["data"]["from"] - s["p"]) > TOLERANCE:
                problems.append(f"event {e['seq']}: 'from' is {e['data']['from']}, the value before was {s['p']}")
            s["p"] = e["data"]["to"]
            s["ratios"].append(e["data"]["likelihood_ratio"])
        elif e["type"] == "proof_level_changed":
            if e["data"]["from"] != s["proof"]:
                problems.append(f"event {e['seq']}: proof 'from' is {e['data']['from']}, the level before was {s['proof']}")
            s["proof"] = e["data"]["to"]
        elif e["type"] == "person_cleared":
            s["status"] = "cleared"
        elif e["type"] == "person_accused":
            s["status"] = "accused"
    thresholds = run["thresholds"]
    for s in state.values():
        if (s["status"] == "candidate" and s["p"] >= thresholds["accuse_min_probability"]
                and s["proof"] >= thresholds["accuse_min_proof_level"]):
            s["status"] = "ready_to_accuse"
    return state, problems


def check(run: dict[str, Any], require_all_referenced: bool = True) -> list[str]:
    """Everything that makes the event log disagree with the stored state. Empty means consistent."""
    state, problems = replay(run)
    links = {(l["person_id"], l["case_id"]): l for l in run["person_case_links"]}
    for key in links.keys() - state.keys():
        problems.append(f"link {key} is named by no event")
    for key, s in state.items():
        link = links[key]
        if abs(s["p"] - link["suspicion"]["posterior_probability"]) > TOLERANCE:
            problems.append(f"link {key}: replayed probability {s['p']} != stored {link['suspicion']['posterior_probability']}")
        if s["proof"] != link["proof_level"]:
            problems.append(f"link {key}: replayed proof level {s['proof']} != stored {link['proof_level']}")
        if s["status"] != link["status"]:
            problems.append(f"link {key}: replayed status {s['status']} != stored {link['status']}")
        if s["ratios"] != [r["name"] for r in link["suspicion"]["likelihood_ratios"]]:
            problems.append(f"link {key}: replayed ratios {s['ratios']} differ from the stored ones")
        odds = link["suspicion"]["prior_odds"]
        for r in link["suspicion"]["likelihood_ratios"]:
            odds *= r["ratio"]
        if abs(odds / (1 + odds) - link["suspicion"]["posterior_probability"]) > TOLERANCE:
            problems.append(f"link {key}: prior odds times the ratios do not give the stored probability")
    if [e["seq"] for e in run["events"]] != list(range(len(run["events"]))):
        problems.append("event seq is not 0..n-1")
    signals = {x["signal_id"] for x in run["signals"]}
    evidence = {x["evidence_id"] for x in run["evidence"]}
    known = signals | evidence | {x["transaction_id"] for x in run["request_ledger"] if "transaction_id" in x}
    referenced = {r for e in run["events"] for r in e["refs"]}
    for ref in sorted(referenced - known)[:10]:
        problems.append(f"event reference {ref} resolves to nothing")
    if require_all_referenced:
        for ref in sorted((signals | evidence) - referenced)[:10]:
            problems.append(f"{ref} is referenced by no event, so the replay would never show it")
    return problems
