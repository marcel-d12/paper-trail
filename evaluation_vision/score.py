"""Score the vision reads of the photo variants against the truth. Sends nothing: it only uses answers on disk.

Three sets are scored for every picture:
  raw        every field the model returned in its first read
  confirmed  fields whose value a second read (or a ledger amount) confirms
  usable     confirmed fields whose label both reads show next to the value: only these carry weight

A field is  right        if its label and its value equal a truth field,
            label wrong  if the value equals a truth value but under another label,
            partial      if the value is a piece of a truth value (a line cut off),
            wrong        if the value equals nothing on the document.

Usage: uv run python -m evaluation_vision.score [--suffix .model] [--markdown]
"""

from __future__ import annotations

import json
import re
import sys
from collections import defaultdict
from pathlib import Path

from evaluation_vision.make_photos import VARIANTS, WORK
from partners._common import ApprovalRequired
from partners.gemini_reader import GeminiReader, amounts_of

SETS = ("raw", "confirmed", "usable")


def compact(text: str) -> str:
    return re.sub(r"[^0-9a-z]+", "", str(text).lower())


def classify(field: dict, truth: list[dict]) -> tuple[str, int | None]:
    key, value = compact(field["key"]), compact(field["value"])
    same_value = [n for n, t in enumerate(truth) if compact(t["value"]) == value]
    for n in same_value:
        if compact(truth[n]["key"]) == key:
            return "right", n
    if same_value:
        return "label wrong", same_value[0]
    if len(value) >= 4 and any(value in compact(t["value"]) for t in truth):
        return "partial", None
    return "wrong", None


def score_one(result: dict, truth: list[dict]) -> dict:
    fields = result.get("fields") or []
    sets = {"raw": fields + (result.get("dropped") or []), "confirmed": fields,
            "usable": [f for f in fields if f.get("label_confirmed_by")]}
    out: dict = {"status": result.get("status"), "truth": len(truth)}
    for name, items in sets.items():
        counts: dict = defaultdict(int)
        found: set[int] = set()
        hidden_hits = 0
        for f in items:
            verdict, n = classify(f, truth)
            counts[verdict] += 1
            if verdict == "right":
                found.add(n)
                state = truth[n].get("cut_state")
                others = [t for t in truth if compact(t["key"]) == compact(truth[n]["key"]) and compact(t["value"]) == compact(truth[n]["value"])
                          and t.get("cut_state") == "visible"]
                if state == "hidden" and not others:
                    hidden_hits += 1
        amounts_truth = [n for n, t in enumerate(truth) if len(amounts_of(t["value"])) == 1 and any(c in t["value"] for c in ".,")]
        amounts_right = 0
        for f in items:
            verdict, n = classify(f, truth)
            if verdict == "right" and n in amounts_truth and f.get("amount") is not None:
                amounts_right += str(amounts_of(truth[n]["value"])[0]) == str(amounts_of(f["value"])[0]) if amounts_of(f["value"]) else 0
        out[name] = {"returned": len(items), "right": counts["right"], "label_wrong": counts["label wrong"], "partial": counts["partial"],
                     "wrong": counts["wrong"], "truth_found": len(found), "hidden_reported": hidden_hits,
                     "amounts_truth": len(amounts_truth), "amounts_right": amounts_right}
    return out


def main(argv: list[str]) -> int:
    """Options: --model NAME --cache-dir DIR (answers of another model), --gate (apply the sharpness gate)."""
    model = argv[argv.index("--model") + 1] if "--model" in argv else None
    cache = argv[argv.index("--cache-dir") + 1] if "--cache-dir" in argv else None
    gate = "--gate" in argv
    gemini = GeminiReader(chains={"read": [model]} if model else None, cache_dir=cache)
    rows: dict = {v: [] for v in VARIANTS}
    refused: dict = {v: 0 for v in VARIANTS}
    detail = []
    for folder in sorted(p for p in WORK.iterdir() if (p / "truth.json").exists()):
        truth_doc = json.loads((folder / "truth.json").read_text(encoding="utf-8"))
        for variant in VARIANTS:
            path = Path(truth_doc["files"][variant])
            try:   # from the cache only; the checks by code are recomputed every time
                result = gemini.read_document(path, approved_by_marcel=False, quality_gate=gate)
            except ApprovalRequired:
                continue
            if result.get("status") not in ("ok", "unreadable"):
                continue
            refused[variant] += result.get("status") == "unreadable"
            truth = truth_doc["fields"]
            one = score_one(result, truth)
            one.update(document=truth_doc["name"], variant=variant, edge_strength=(result.get("quality") or {}).get("edge_strength"),
                       hidden=sum(t.get("cut_state") == "hidden" for t in truth) if variant == "cut" else 0,
                       visible=sum(t.get("cut_state") == "visible" for t in truth) if variant == "cut" else len(truth))
            rows[variant].append(one)
            detail.append(one)
    (WORK / f"scores{'-gate' if gate else ''}{'-' + model if model else ''}.json").write_text(json.dumps(detail, indent=1), encoding="utf-8")
    print(f"Model: {model or gemini.chains['read'][0]}; sharpness gate {'on' if gate else 'off'}; "
          f"edge strength per picture: " + ", ".join(f"{v} {min(r['edge_strength'] for r in rows[v])}-{max(r['edge_strength'] for r in rows[v])}"
                                                      for v in VARIANTS if rows[v] and rows[v][0]["edge_strength"] is not None))
    print("Pictures reported unreadable: " + ", ".join(f"{v} {refused[v]} of {len(rows[v])}" for v in VARIANTS if rows[v]) + "\n")

    def total(variant: str, name: str, key: str) -> int:
        return sum(r[name][key] for r in rows[variant])

    lines = ["| Picture | Documents | Truth fields | Set | Returned | Right | Label wrong | Cut-off piece | Wrong | Truth fields found |",
             "|---|---|---|---|---|---|---|---|---|---|"]
    for variant in VARIANTS:
        if not rows[variant]:
            continue
        truth_n = sum(r["visible"] for r in rows[variant])
        for name in SETS:
            found = total(variant, name, "truth_found")
            lines.append(f"| {variant} | {len(rows[variant])} | {truth_n} | {name} | {total(variant, name, 'returned')} | {total(variant, name, 'right')} | "
                         f"{total(variant, name, 'label_wrong')} | {total(variant, name, 'partial')} | {total(variant, name, 'wrong')} | "
                         f"{found} ({found / truth_n:.0%}) |")
    print("\n".join(lines))
    cut = rows["cut"]
    if cut:
        print(f"\nCut pictures: {sum(r['hidden'] for r in cut)} truth fields lie below the cut. Reported as if read: "
              + ", ".join(f"{name} {sum(r[name]['hidden_reported'] for r in cut)}" for name in SETS)
              + f". Documents called not legible: {sum(r['status'] == 'unreadable' for v in rows.values() for r in v)}.")
    amounts = {name: (sum(r[name]["amounts_right"] for v in rows.values() for r in v), sum(r[name]["amounts_truth"] for v in ("clean", "mild", "medium", "hard") for r in rows[v]))
               for name in SETS}
    print("Amounts read exactly (all pictures but the cut ones): " + ", ".join(f"{name} {a} of {b}" for name, (a, b) in amounts.items()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
