"""Show an accusation draft, and send it only when Marcel runs this himself.

An accusation is scored and names a person. It is therefore the one step no
agent takes: the guard hook blocks every agent shell command that combines this
module with ``--send``. Marcel runs it from his own prompt (``! uv run python -m
engine.accuse data/practice --person <employee number> --send``).

Without ``--send`` nothing leaves the machine: the draft is printed as it would
be sent. The draft itself is assembled by the exporter from facts with their
quotes (``data/<dataset>/accusation_drafts.json``); this module adds nothing.

Calibration probes (``--probe``) exist for the practice case only. The practice API answers every accusation at
once with right or wrong, so a probe can ask it whether one kind of evidence means guilt: a draft for a link that
is NOT proven, labelled as such, with what a "correct" and a "wrong" answer would teach. On any other dataset an
unproven accusation would simply count against us, so this module refuses probes there.

Usage:
    uv run python -m engine.accuse data/practice                      # list the drafts
    uv run python -m engine.accuse data/practice --person 123456      # show one draft
    uv run python -m engine.accuse data/practice --person 123456 --send
    uv run python -m engine.accuse data/practice --probe              # list the calibration probes (practice only)
    uv run python -m engine.accuse data/practice --probe --person 123456
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from engine.config import load_config
from engine.env import env


PROBE_DATASET = "practice"


def load_drafts(dataset_dir: Path, probe: bool = False) -> list[dict]:
    path = dataset_dir / ("probe_drafts.json" if probe else "accusation_drafts.json")
    if not path.exists():
        raise SystemExit(f"No drafts yet: {path} is missing. Run the exporter first.")
    return json.loads(path.read_text(encoding="utf-8")).get("drafts", [])


def describe(draft: dict) -> str:
    head = []
    if draft.get("probe"):
        head = ["CALIBRATION PROBE (practice case only): this is NOT a proven accusation.",
                f"Kind of case   {draft.get('kind_of_case', '')}: {draft.get('situation', '')}",
                "Proven so far  " + (" | ".join(draft.get("proven") or []) or "nothing beyond the ledger lines"),
                f"Not proven     {draft.get('not_proven', '')}",
                f"If the practice API says correct: {draft.get('teaches', {}).get('if_correct', '')}",
                f"If it says wrong:                 {draft.get('teaches', {}).get('if_wrong', '')}", ""]
    return "\n".join(head + [
        f"Person        {draft['name']} (employee number {draft['employee_id']})",
        f"Case          {draft.get('case_id', '')}",
        f"Ledger entries ({len(draft['transaction_ids'])}): {', '.join(draft['transaction_ids'][:8])}"
        + (" ..." if len(draft["transaction_ids"]) > 8 else ""),
        f"Documents ({len(draft['document_ids'])}): {', '.join(draft['document_ids'])}",
        f"Reasoning ({len(draft['reasoning'])} characters):",
        draft["reasoning"],
    ])


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("dataset_dir", type=Path)
    parser.add_argument("--person", help="employee number of the draft to show or send")
    parser.add_argument("--send", action="store_true", help="send the accusation (Marcel only)")
    parser.add_argument("--probe", action="store_true",
                        help="calibration probes: drafts for links that are not proven (practice only)")
    args = parser.parse_args(argv)

    if args.probe and args.dataset_dir.name != PROBE_DATASET:
        print(f"Refused: calibration probes exist only for the '{PROBE_DATASET}' case, whose API answers right or wrong at once. "
              f"On '{args.dataset_dir.name}' an unproven accusation would count against us.", file=sys.stderr)
        return 2
    drafts = load_drafts(args.dataset_dir, probe=args.probe)
    if not args.person:
        if not drafts:
            print("No calibration probe is available." if args.probe else "No link is ready to accuse.")
        for draft in drafts:
            print(f"{draft['employee_id']}  {draft['name']}  {draft.get('case_id', '')}  "
                  f"{len(draft['transaction_ids'])} entries, {len(draft['document_ids'])} documents")
        return 0
    matching = [d for d in drafts if str(d["employee_id"]) == args.person]
    if len(matching) != 1:
        print(f"Expected exactly one draft for employee number {args.person}, found {len(matching)}.", file=sys.stderr)
        return 2
    draft = matching[0]
    if draft.get("probe") and args.dataset_dir.name != PROBE_DATASET:     # a probe may never go anywhere but the practice API
        print("Refused: this draft is a calibration probe and may only go to the practice API.", file=sys.stderr)
        return 2
    print(describe(draft))
    if not args.send:
        print("\nDry run: nothing was sent. Add --send to send it (Marcel only).")
        return 0

    from sampling.client import LiveTransport, SampleClient  # imported late: a dry run needs no token

    dataset = args.dataset_dir.name
    config = load_config()
    caps = config.get("request_cap", {})
    client = SampleClient(LiveTransport(dataset, token=env("CORTEA_TOKEN")), case=dataset,
                          cap=int(caps.get(dataset, caps.get("default", 60))))
    answer = client.accuse(
        name=draft["name"], employee_id=str(draft["employee_id"]),
        transaction_ids=draft["transaction_ids"], document_ids=draft["document_ids"],
        reasoning=draft["reasoning"], approved_by_marcel=True,
    )
    print("\nAnswer of the API:")
    print(json.dumps(answer, indent=1, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
