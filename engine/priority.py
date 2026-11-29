"""Layer B: which request to make next, what one answer says about similar cases, and when to stop.

One document says something about many cases. Cases flagged by the same kind of
rule form a *family*; each family has a Beta belief about "a flagged case of
this family is real". The belief starts at what the configured ratios say today
(with a small pseudo-count) and is updated by the outcome of every answered
case: *confirmed* (a person reaches the proof threshold), *cleared* (a
document or register shows the innocent explanation), *read without a finding*
(every document was read, the case stays undecided and no further document
could decide it: one case of this kind that did not prove real) or
*inconclusive* (a further document is still proposed: no update). A clearing
for a reason of that one case counts half as long as no case of the family is
confirmed, and not at all once one is. The change is handed to the other open
cases of the family as one more named likelihood ratio, so suspicion stays
"prior odds times named ratios".

The ranking score of an open case is

    (expected persons per unit + optimism bonus) x damage weight

where the expected persons per unit is the suspicion, discounted for every
answer the case already has without a result, and the optimism bonus is a
multiple of the family's standard deviation as long as the family has no answer
at all (one request per kind of case is worth more than its suspicion says).
Below a configured number of expected persons per unit the tool would stop.

Everything here is pure arithmetic over numbers from ``config/engine.json``;
all of them are preliminary and uncalibrated. Nothing here sends anything.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from pathlib import Path

DEFAULTS = {
    "family_pseudo_count": 4.0,
    "optimism_bonus_sd_multiple": 0.5,
    "repeat_request_discount": 0.5,
    "max_follow_ups_per_case": 2,
    "stop_below_expected_persons_per_unit": 0.15,
    "budget_max_units": 20,
    "budget_max_per_kind": 3,          # of one budget, at most this many units go to one kind of case (the cockpit's default; the auditor may change it)
    # how much one case counts against its family: read in full without a finding, and cleared for a reason of its own
    # while no case of the family is confirmed (0 switches either off)
    "family_weight_read_without_finding": 1.0,
    "family_weight_cleared_for_own_reason": 0.5,
}
CONFIRMED, CLEARED, INCONCLUSIVE = "confirmed", "cleared", "inconclusive"
READ_WITHOUT_FINDING = "read_without_finding"   # for the family only: the case itself stays inconclusive

# Hook for the comparison lines of the curve "persons found against requests": random sampling and monetary unit
# sampling (ISA 530). They are measured on the synthetic companies with known truth (``evaluation/``) and are
# registered here per dataset as {"random": [{"requests": n, "persons_proven": x}, ...], "monetary_unit": [...]}.
# Until that has run, this stays empty: no comparison line is drawn rather than an invented one.
BASELINE_CURVES: dict[str, dict[str, list[dict]]] = {}


def settings(config: dict) -> dict:
    return {**DEFAULTS, **(config.get("layer_b") or {})}


def rule_ratio(rule: str, config: dict) -> float:
    return float(config["likelihood_ratios"].get(rule, config["default_likelihood_ratio"]))


REPEATS = "+repeats"


def family_of(rules: list[str], config: dict, open_signals: int = 0) -> str:
    """The family of a case. The one place that defines it.

    Today: the strongest rule that flagged the case, and whether the pattern repeats in it (the same threshold as the
    ``pattern_repeats`` ratio). A recurring payment to an unknown payee and a single one are different kinds of case:
    the answer to one should not move the other.
    """
    top = min(rules, key=lambda r: (-rule_ratio(r, config), r))
    repeats = open_signals >= int(config.get("pattern_repeats_min_signals", 10 ** 9))
    return top + (REPEATS if repeats else "")


def family_label(family: str) -> str:
    """For people: 'payee not in master, repeating'."""
    rule = family[: -len(REPEATS)] if family.endswith(REPEATS) else family
    words = rule.split("_", 1)[1] if rule.split("_", 1)[0].isdigit() and "_" in rule else rule
    return words.replace("_", " ") + (", repeating" if family.endswith(REPEATS) else "")


@dataclass
class Belief:
    """Beta belief about "a flagged case of this family is real"."""

    family: str
    alpha: float
    beta: float
    confirmed: int = 0
    cleared: int = 0
    answered: int = 0  # cases of the family that have an answer, whatever it showed
    cleared_for_own_reason: int = 0  # of the cleared ones: cleared by a detail of that one case
    read_without_finding: int = 0  # read in full, still undecided, and no further document could decide them
    observed: float = 0.0  # the weight the answers have added to the belief (the rest of alpha + beta is the prior)
    own_reason_weight: float = 0.0  # of that weight: what clearings for a reason of their own contribute at present

    @property
    def mean(self) -> float:
        return self.alpha / (self.alpha + self.beta)

    @property
    def sd(self) -> float:
        n = self.alpha + self.beta
        return math.sqrt(self.mean * (1 - self.mean) / (n + 1))

    @property
    def odds(self) -> float:
        return self.mean / (1 - self.mean)

    def evidence(self) -> str:
        if not self.answered:
            return "untested"
        inconclusive = self.answered - self.confirmed - self.cleared - self.read_without_finding
        own = f" ({self.cleared_for_own_reason} for a reason of its own)" if self.cleared_for_own_reason else ""
        return (f"{self.confirmed} confirmed, {self.cleared} cleared{own}"
                + (f", {self.read_without_finding} read without a finding" if self.read_without_finding else "")
                + (f", {inconclusive} inconclusive" if inconclusive else ""))

    def as_dict(self) -> dict:
        return {"family": self.family, "mean": round(self.mean, 6), "sd": round(self.sd, 6),
                "pseudo_count": round(self.alpha + self.beta - self.observed, 6),
                "cleared_for_own_reason": self.cleared_for_own_reason, "read_without_finding": self.read_without_finding,
                "own_reason_weight": round(self.own_reason_weight, 6),
                "confirmed": self.confirmed, "cleared": self.cleared, "answered": self.answered, "evidence": self.evidence()}


def prior_belief(family: str, config: dict) -> Belief:
    """What the configured ratios say today about a case of this family, held with a small pseudo-count."""
    repeats = family.endswith(REPEATS)
    odds = float(config["prior_odds"]) * rule_ratio(family[: -len(REPEATS)] if repeats else family, config)
    if repeats:
        odds *= float(config.get("modifiers", {}).get("pattern_repeats", 1))
    mean = odds / (1 + odds)
    weight = float(settings(config)["family_pseudo_count"])
    return Belief(family, mean * weight, (1 - mean) * weight)


def observe(belief: Belief, outcome: str, specific: bool = False, counted_before: bool = False,
            corrects_confirmation: bool = False, config: dict | None = None, replaces_reading: bool = False) -> float | None:
    """Count one answered case. Returns new odds / old odds of the family mean, or None when nothing was learned.

    ``counted_before`` says the case was already counted as answered (it had been inconclusive, and a later verdict
    now settles it): the outcome is recorded, the number of answered cases stays. ``corrects_confirmation`` says the
    case had been counted as confirmed and a label now says otherwise: that confirmation is taken back in the same
    step, so the returned ratio undoes it as well. ``replaces_reading`` says the case had been counted as read
    without a finding: that count becomes this outcome, so one case stays one observation.

    ``READ_WITHOUT_FINDING``: every document of the case was read, it stays undecided and no further document could
    decide it. For the family that is one flagged case that did not prove real (weight
    ``family_weight_read_without_finding``); the case itself stays inconclusive.

    ``specific`` marks a clearing that rests on a detail of that one case (its own contract terms, its own
    declaration in the register, its own rehire). It is counted here and moves nothing by itself: what such
    clearings say about the family depends on whether the family has a confirmed case, and that is settled once, on
    the family's final state (``settle_own_reason``).
    """
    weights = settings(config or {})
    if not counted_before:
        belief.answered += 1
    before = belief.odds
    if outcome == READ_WITHOUT_FINDING:
        weight = float(weights["family_weight_read_without_finding"])
        belief.read_without_finding += 1
        belief.beta += weight
        belief.observed += weight
        return belief.odds / before if weight else None
    if outcome not in (CONFIRMED, CLEARED):
        return None
    if replaces_reading and belief.read_without_finding > 0:
        weight = float(weights["family_weight_read_without_finding"])
        belief.read_without_finding -= 1
        belief.beta -= weight
        belief.observed -= weight
    if outcome == CLEARED and specific:
        belief.cleared += 1
        belief.cleared_for_own_reason += 1
        return belief.odds / before if belief.odds != before else None
    if corrects_confirmation and belief.confirmed > 0:
        belief.alpha -= 1
        belief.confirmed -= 1
        belief.observed -= 1
    if outcome == CONFIRMED:
        belief.alpha += 1
        belief.confirmed += 1
    else:
        belief.beta += 1
        belief.cleared += 1
    belief.observed += 1
    return belief.odds / before


def settle_own_reason(belief: Belief, config: dict) -> float | None:
    """What the clearings for a reason of their own say about the family, decided on its final state.

    Look-alikes and real cases come in pairs: once one case of the family is confirmed, a look-alike that was cleared
    by a detail of its own says nothing about the next case, and such clearings do not lower the family. As long as
    NO case of the family is confirmed, each of them counts as ``family_weight_cleared_for_own_reason`` of an
    observation against the family: a kind of case that only ever shows look-alikes is worth fewer requests.
    Called once per export, after every answer and verdict is counted, so the order in which the cases were read
    plays no part. Returns new odds / old odds, or None when nothing moves.
    """
    weight = 0.0 if belief.confirmed else float(settings(config)["family_weight_cleared_for_own_reason"]) * belief.cleared_for_own_reason
    if weight == belief.own_reason_weight:
        return None
    before = belief.odds
    belief.beta += weight - belief.own_reason_weight
    belief.observed += weight - belief.own_reason_weight
    belief.own_reason_weight = weight
    return belief.odds / before


def evidence_ratio_name(belief: Belief) -> str:
    return (f"family_evidence_{belief.confirmed}_confirmed_{belief.cleared}_cleared"
            + (f"_{belief.read_without_finding}_read_without_finding" if belief.read_without_finding else ""))


def own_reason_ratio_name(belief: Belief) -> str:
    return f"family_evidence_{belief.cleared_for_own_reason}_cleared_for_own_reason_none_confirmed"


def optimism_bonus(belief: Belief, config: dict) -> float:
    """Extra score for a family nobody has asked about yet; gone with the first answer."""
    if belief.answered:
        return 0.0
    return round(float(settings(config)["optimism_bonus_sd_multiple"]) * belief.sd, 6)


def expected_persons(suspicion: float, answers_without_result: int, config: dict) -> float:
    """What one more unit is expected to find in this case: the suspicion, less for every answer that proved nothing."""
    return round(suspicion * float(settings(config)["repeat_request_discount"]) ** max(0, answers_without_result), 6)


def score(expected: float, bonus: float, damage_weight: float) -> float:
    return round((expected + bonus) * damage_weight, 4)


def stop_summary(items: list[dict], config: dict) -> dict:
    """Where the queue (already in ranking order) crosses the stop line, and what would be left unasked."""
    threshold = float(settings(config)["stop_below_expected_persons_per_unit"])
    below = [i for i in items if i.get("below_stop_line")]
    above = len(items) - len(below)
    residual = round(sum(i.get("expected_persons", 0.0) for i in below), 2)
    if not items:
        sentence = "The queue is empty: no open case has an entry left to ask for."
    elif not below:
        sentence = (f"No stop yet: all {above} open request(s) are expected to find at least {threshold:g} persons per unit "
                    "at the current, uncalibrated suspicion.")
    else:
        sentence = (f"The tool would stop after {above} more request(s): from there on the best remaining request is expected to "
                    f"find fewer than {threshold:g} persons per unit. Residual risk: {len(below)} open case(s) stay unasked, "
                    f"together {residual:g} expected person(s) at the current, uncalibrated suspicion.")
    return {"threshold": threshold, "position": above, "requests_above": above, "cases_below": len(below),
            "expected_persons_below": residual, "sentence": sentence}


def curve_points(requests: list[str], proven_at: dict[str, int], resolved_at: dict[str, int],
                 accused_at: dict[str, int] | None = None) -> list[dict]:
    """The series "requests made" against "persons at or above the proof threshold", "persons accused" and "cases resolved".

    ``proven_at`` maps a person to the number of the request (1-based, in ledger order) with which they reached the
    proof threshold; ``resolved_at`` maps a case to the request that confirmed or cleared it; ``accused_at`` maps a
    person to the number of requests that had been made when the accusation was sent.
    """
    points = []
    for n in range(len(requests) + 1):
        points.append({"requests": n,
                       "persons_proven": sum(1 for at in proven_at.values() if at <= n),
                       "persons_accused": sum(1 for at in (accused_at or {}).values() if at <= n),
                       "cases_resolved": sum(1 for at in resolved_at.values() if at <= n)})
    return points


BASELINE_FILE = "baseline_curves.json"   # written per dataset by evaluation/benchmark.py, only where the truth is known


def load_baseline_curves(dataset_dir: Path | str) -> dict[str, list[dict]]:
    """Register the comparison lines that were measured for this dataset, from the file next to its data.

    The file exists only for a dataset whose truth is known (the synthetic companies): the benchmark judged every
    strategy against it. No file, no comparison line; a line is never estimated here.
    """
    folder = Path(dataset_dir)
    path = folder / BASELINE_FILE
    if not path.exists():
        BASELINE_CURVES.pop(folder.name, None)
        return {}
    stored = json.loads(path.read_text(encoding="utf-8"))
    curves = {name: [{"requests": int(p["requests"]), "persons_proven": float(p["persons_proven"])} for p in points]
              for name, points in (stored.get("curves") or {}).items()}
    BASELINE_CURVES[folder.name] = curves
    return curves


def baseline_curves(dataset: str) -> dict[str, list[dict]]:
    """Comparison lines for the curve, if they have been measured (see ``load_baseline_curves``). Never invented."""
    return BASELINE_CURVES.get(dataset, {})
