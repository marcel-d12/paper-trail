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

Calibration questions (``--calibration``) are probes built from a spec by ``engine.probes``: one person and one
hypothesis each, so that the practice API's count of matching entries is about one thing. They are the only drafts
that may be sent in one go (``--all``), and the answers are kept in ``calibration_verdicts.json``.

Usage:
    uv run python -m engine.accuse data/practice                      # list the drafts
    uv run python -m engine.accuse data/practice --person 123456      # show one draft
    uv run python -m engine.accuse data/practice --person 123456 --send
    uv run python -m engine.accuse data/practice --probe              # list the calibration probes (practice only)
    uv run python -m engine.accuse data/practice --probe --person 123456
    uv run python -m engine.accuse data/practice --calibration        # list the calibration questions (practice only)
    uv run python -m engine.accuse data/practice --calibration --id <question>
    uv run python -m engine.accuse data/practice --calibration --all --send
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from pathlib import Path

from engine.config import load_config
from engine.env import env
from engine.probes import OUTPUT as CALIBRATION_FILE
from engine.probes import VERDICTS as VERDICTS_FILE


PROBE_DATASET = "practice"
PAUSE_SECONDS = 7.0      # between calibration questions: the practice API refused the eleventh accusation within a minute


def load_drafts(dataset_dir: Path, probe: bool = False, calibration: bool = False) -> list[dict]:
    name = CALIBRATION_FILE if calibration else "probe_drafts.json" if probe else "accusation_drafts.json"
    path = dataset_dir / name
    if not path.exists():
        how = "Run engine.probes with the spec first." if calibration else "Run the exporter first."
        raise SystemExit(f"No drafts yet: {path} is missing. {how}")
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


def make_client(dataset: str):
    from sampling.client import LiveTransport, SampleClient  # imported late: a dry run needs no token

    caps = load_config().get("request_cap", {})
    return SampleClient(LiveTransport(dataset, token=env("CORTEA_TOKEN")), case=dataset,
                        cap=int(caps.get(dataset, caps.get("default", 60))))


def verdict_line(draft: dict, answer: dict) -> str:
    if answer.get("error"):
        return f"{draft['calibration_id']:28} {draft['name']:22} NOT SENT: {answer['error']}"
    if answer.get("http_status", 200) != 200 or "correct" not in answer:   # rejected: no verdict, and it costs no try
        detail = json.dumps({k: v for k, v in answer.items() if k != "http_status"}, ensure_ascii=False)[:240]
        return f"{draft['calibration_id']:28} {draft['name']:22} REJECTED by the API (HTTP {answer.get('http_status')}), no verdict: {detail}"
    if answer.get("correct"):
        result = f"CORRECT  {answer.get('entries_matched')} of {answer.get('entries_cited')} cited entries are part of what this person did"
    else:
        result = "wrong    not responsible, or none of the cited entries is part of what they did"
    return f"{draft['calibration_id']:28} {draft['name']:22} {result}"


def retry_after(answer: dict) -> float | None:
    """Seconds to wait if the API refused for its rate limit; None for every other answer."""
    if answer.get("http_status") != 429:
        return None
    found = re.search(r"(\d+)\s*second", str(answer.get("message", "")))
    return min(float(found.group(1)) + 2.0, 90.0) if found else 62.0


def calibration(dataset_dir: Path, drafts: list[dict], *, question: str | None, everything: bool, send: bool,
                client_factory=make_client, pause: float = PAUSE_SECONDS, sleep=time.sleep) -> int:
    """List, show or send calibration questions. Sending is Marcel's step, for the practice case only."""
    if question:
        chosen = [d for d in drafts if d.get("calibration_id") == question]
        if len(chosen) != 1:
            print(f"Expected exactly one calibration question with the id {question}, found {len(chosen)}.", file=sys.stderr)
            return 2
        print(describe(chosen[0]))
    else:
        chosen = drafts if everything else []
        if not drafts:
            print("No calibration question is available.")
        for draft in drafts:
            control = "  [control: the tool does not hold this person responsible]" if draft.get("control") else ""
            print(f"{draft['calibration_id']:28} {draft['name']:22} {draft['employee_id']:>7}  "
                  f"{len(draft['transaction_ids']):3} entries, {len(draft['document_ids']):2} documents{control}")
            print(f"{'':28} {draft.get('situation', '')}")
    if not send:
        print("\nDry run: nothing was sent. Add --send to send (Marcel only): --id <question> for one, --all for every question.")
        return 0
    if not chosen:
        print("Nothing chosen: --send needs --id <question> or --all.", file=sys.stderr)
        return 2

    client = client_factory(dataset_dir.name)
    verdicts_path = dataset_dir / VERDICTS_FILE
    verdicts = json.loads(verdicts_path.read_text(encoding="utf-8")) if verdicts_path.exists() else []
    print("\nAnswers of the practice API:")
    def ask(draft: dict) -> dict:
        try:
            return client.accuse(
                name=draft["name"], employee_id=str(draft["employee_id"]), transaction_ids=draft["transaction_ids"],
                document_ids=draft["document_ids"], reasoning=draft["reasoning"], approved_by_marcel=True,
                replace=True)   # one person may be asked about several hypotheses
        except Exception as error:   # one refused question must not stop the others
            return {"error": f"{type(error).__name__}: {str(error)[:300]}"}

    for number, draft in enumerate(chosen):
        if number:
            sleep(pause)
        answer = ask(draft)
        wait = retry_after(answer)
        if wait is not None:      # refused for the rate limit: no verdict and no try; wait as told and ask once more
            print(f"{draft['calibration_id']:28} rate limit of the API, waiting {wait:.0f} s and asking once more", flush=True)
            sleep(wait)
            answer = ask(draft)
        print(verdict_line(draft, answer), flush=True)
        verdicts.append({"ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "calibration_id": draft["calibration_id"],
                         "person_id": draft.get("person_id"), "name": draft["name"], "employee_id": draft["employee_id"],
                         "transaction_ids": draft["transaction_ids"], "hypothesis": draft.get("situation"),
                         "control": bool(draft.get("control")), "answer": answer})
        verdicts_path.write_text(json.dumps(verdicts, indent=1, ensure_ascii=False), encoding="utf-8")
    last = next((v["answer"] for v in reversed(verdicts) if "found" in v["answer"]), {})
    if last:
        print(f"\nPractice case now: {last.get('found')} of {last.get('culprits')} found, {last.get('wrong')} wrong accusation(s).")
    print(f"Answers kept in {verdicts_path} and in the request ledger.")
    return 0


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("dataset_dir", type=Path)
    parser.add_argument("--person", help="employee number of the draft to show or send")
    parser.add_argument("--send", action="store_true", help="send the accusation (Marcel only)")
    parser.add_argument("--probe", action="store_true",
                        help="calibration probes: drafts for links that are not proven (practice only)")
    parser.add_argument("--calibration", action="store_true",
                        help="calibration questions built by engine.probes from a spec (practice only)")
    parser.add_argument("--id", help="with --calibration: the question to show or send")
    parser.add_argument("--all", action="store_true", help="with --calibration: every question")
    args = parser.parse_args(argv)

    unproven = args.probe or args.calibration
    if unproven and args.dataset_dir.name != PROBE_DATASET:
        print(f"Refused: calibration probes exist only for the '{PROBE_DATASET}' case, whose API answers right or wrong at once. "
              f"On '{args.dataset_dir.name}' an unproven accusation would count against us.", file=sys.stderr)
        return 2
    if (args.id or args.all) and not args.calibration:
        print("Refused: --id and --all belong to --calibration. A real accusation is sent one person at a time.", file=sys.stderr)
        return 2
    drafts = load_drafts(args.dataset_dir, probe=args.probe, calibration=args.calibration)
    if args.calibration:
        return calibration(args.dataset_dir, drafts, question=args.id, everything=args.all, send=args.send)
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

    client = make_client(args.dataset_dir.name)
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
