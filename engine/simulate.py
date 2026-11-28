"""Run the whole pipeline offline on one dataset folder: a simulation, nothing leaves the machine.

The request loop is the cockpit's budget mode without the cockpit: take the top of the queue, request it through
``SampleClient`` (here always with a mock transport and a ledger and cache of its own), let the reader and the
proof engine work on the answer, re-rank, repeat. It ends at the stop line, at a unit budget, at the cap or when
the queue is empty. Every link that becomes ready to accuse is recorded as an accusation with the draft the
exporter assembled; in a simulation that record is the "accusation", nothing is sent anywhere.

The same loop runs the comparison strategies: a ``chooser`` decides which entry is asked next, everything behind
the request (reader, facts, proof, drafts) is identical. So a comparison differs only in the choice of requests.

Usage (needs the documents of a synthetic company, see ``evaluation/benchmark.py``):

    from engine import simulate
    simulate.prepare(dataset_dir)                              # load into ClickHouse, rules, first export
    result = simulate.run(dataset_dir, documents, budget=40)   # offline from here on
"""

from __future__ import annotations

import json
import shutil
import time
from pathlib import Path
from typing import Any, Callable

from engine import export as exporter
from engine.config import load_config, request_cap
from sampling.client import MockTransport, SampleClient

Chooser = Callable[[dict, SampleClient], dict | None]

STOPS = ("budget used", "stop line reached", "cap reached", "queue empty")


def prepare(dataset_dir: Path, *, load: bool = True, before_rules: Callable[[str], None] | None = None) -> dict:
    """Load the free data, run the rules and write the first run file (this is the only part that needs ClickHouse)."""
    from engine import db, load as loader, rules  # imported here: the loop below must run without a database

    dataset_dir = Path(dataset_dir)
    timings: dict[str, float] = {}
    started = time.time()
    if load:
        loader.run(dataset_dir)
    timings["load"] = round(time.time() - started, 1)
    started = time.time()
    if before_rules:
        before_rules(db.database_name(dataset_dir.name))
    rule_result = rules.run(dataset_dir)
    timings["rules"] = round(time.time() - started, 1)
    started = time.time()
    empty = dataset_dir / "sim" / "_empty"
    empty.mkdir(parents=True, exist_ok=True)
    exporter.export(dataset_dir, ledger_path=empty / "requests.jsonl", cache_dir=empty / "cache", out_dir=empty)
    timings["first_export"] = round(time.time() - started, 1)
    return {"timings": timings, "rules": rule_result["report"]["rules"]}


def queue_chooser(respect_stop_line: bool = True) -> Chooser:
    """Our own selection: the top of the ranked queue, as the cockpit's budget mode takes it."""
    def choose(state: dict, client: SampleClient) -> dict | None:
        counted = set(client.counted_ids())
        item = next((r for r in state["run"]["next_requests"] if r["transaction_id"] not in counted), None)
        if item is None:
            return None
        if respect_stop_line and item.get("below_stop_line"):
            return {"stop": "stop line reached"}
        return item
    return choose


def fixed_order_chooser(entries: list[str], reason: str) -> Chooser:
    """A comparison strategy: ask the given entries in the given order, whatever the answers say."""
    def choose(state: dict, client: SampleClient) -> dict | None:
        counted = set(client.counted_ids())
        entry = next((e for e in entries if e not in counted), None)
        return None if entry is None else {"transaction_id": entry, "reason": reason, "expected": "whatever the documents show"}
    return choose


def _new_accusations(state: dict, seen: set[tuple[str, str]], step: int) -> list[dict]:
    fresh = []
    for draft in state["drafts"]:
        key = (str(draft["employee_id"]), str(draft.get("case_id")))
        if key in seen:
            continue
        seen.add(key)
        fresh.append({"name": draft["name"], "employee_id": str(draft["employee_id"]),
                      "transaction_ids": list(draft["transaction_ids"])[:100],
                      "document_ids": list(draft["document_ids"])[:20], "reasoning": draft["reasoning"][:4000],
                      "case_id": draft.get("case_id"), "after_requests": step})
    return fresh


def run(
    dataset_dir: Path,
    documents: dict[str, Any],
    *,
    label: str = "ours",
    budget: int | None = None,
    chooser: Chooser | None = None,
    respect_stop_line: bool = True,
    config: dict | None = None,
    work_dir: Path | None = None,
    rebuild_every: int = 1,
    on_answer: Callable[[dict, dict, dict], list[dict]] | None = None,
    accuse_from_drafts: bool = True,
) -> dict:
    """One simulated investigation. Returns the submission, the steps and where the files are.

    ``budget`` counts metered units (answers that carried documents), as the organisers meter them; an entry
    without paperwork is free. ``rebuild_every`` lets a strategy whose choices do not depend on the answers skip the
    re-ranking between requests (the result is the same, the run is faster). ``on_answer`` lets a comparison
    strategy accuse by its own rule after an answer; our own accusations always come from the proof engine.
    """
    dataset_dir = Path(dataset_dir)
    config = config or load_config()
    work = Path(work_dir) if work_dir else dataset_dir / "sim" / label
    if work.exists():
        shutil.rmtree(work)
    (work / "cache").mkdir(parents=True)
    cap = request_cap(dataset_dir.name, config)
    client = SampleClient(MockTransport(documents=documents), case=dataset_dir.name, cap=cap,
                          cache_dir=work / "cache", ledger_path=work / "requests.jsonl")
    chooser = chooser or queue_chooser(respect_stop_line)

    def rebuild() -> dict:
        return exporter.export(dataset_dir, ledger_path=client.ledger_path, cache_dir=client.cache_dir,
                               offline=True, out_dir=work, config=config)

    started = time.time()
    state = rebuild()
    accusations: list[dict] = []
    seen: set[tuple[str, str]] = set()
    steps: list[dict] = []
    metered = 0
    stopped = "budget used"
    stale = 0
    while True:
        if budget is not None and metered >= budget:
            break
        if client.remaining() <= 0:
            stopped = "cap reached"
            break
        item = chooser(state, client)
        if item is None:
            stopped = "queue empty"
            break
        if "stop" in item:
            stopped = item["stop"]
            break
        entry = item["transaction_id"]
        answer = client.request([entry], reason=item.get("reason", ""), expected=item.get("expected"))[entry]
        charged = bool(isinstance(answer, dict) and answer.get("documents"))
        metered += charged
        steps.append({"n": len(steps) + 1, "transaction_id": entry, "charged": charged, "metered_so_far": metered,
                      "family": item.get("family"), "score": item.get("expected_gain"),
                      "follow_up": bool(item.get("follow_up"))})
        stale += 1
        if stale >= rebuild_every:
            state = rebuild()
            stale = 0
            if accuse_from_drafts:
                accusations += _new_accusations(state, seen, metered)
        if on_answer:
            accusations += on_answer(item, answer, state)
    if stale and accuse_from_drafts:
        state = rebuild()
        accusations += _new_accusations(state, seen, metered)
    submission = {"requests": [s["transaction_id"] for s in steps],
                  "accusations": [{k: a[k] for k in ("name", "employee_id", "transaction_ids", "document_ids", "reasoning")}
                                  for a in accusations]}
    (work / "submission.json").write_text(json.dumps(submission, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    result = {"dataset": dataset_dir.name, "label": label, "stopped_because": stopped, "requests": len(steps),
              "metered": metered, "seconds": round(time.time() - started, 1), "steps": steps,
              "accusations": accusations, "submission": submission, "work_dir": str(work),
              "stop": state["notes"].get("stop"), "cases": state["cases"]}
    (work / "simulation.json").write_text(json.dumps({k: v for k, v in result.items() if k not in ("submission", "cases")},
                                                     indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    return result
