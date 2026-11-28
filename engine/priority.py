"""Layer B: which request to make next, what one answer says about similar cases, and when to stop.

One document says something about many cases. Cases flagged by the same kind of
rule form a *family*; each family has a Beta belief about "a flagged case of
this family is real". The belief starts at what the configured ratios say today
(with a small pseudo-count) and is updated by the outcome of every answered
request: *confirmed* (a person reaches the proof threshold), *cleared* (a
document or register shows the innocent explanation) or *inconclusive* (no
update). The change is handed to the other open cases of the family as one
more named likelihood ratio, so suspicion stays "prior odds times named ratios".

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
}
CONFIRMED, CLEARED, INCONCLUSIVE = "confirmed", "cleared", "inconclusive"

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
    cleared_for_own_reason: int = 0  # of the cleared ones: cleared by a detail of that one case (says nothing about the others)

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
        inconclusive = self.answered - self.confirmed - self.cleared
        own = f" ({self.cleared_for_own_reason} for a reason of its own)" if self.cleared_for_own_reason else ""
        return f"{self.confirmed} confirmed, {self.cleared} cleared{own}" + (f", {inconclusive} inconclusive" if inconclusive else "")

    def as_dict(self) -> dict:
        return {"family": self.family, "mean": round(self.mean, 6), "sd": round(self.sd, 6),
                "pseudo_count": round(self.alpha + self.beta - self.confirmed - (self.cleared - self.cleared_for_own_reason), 6),
                "cleared_for_own_reason": self.cleared_for_own_reason,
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
            corrects_confirmation: bool = False) -> float | None:
    """Count one answered case. Returns new odds / old odds of the family mean, or None when nothing was learned.

    ``counted_before`` says the case was already counted as answered (it had been inconclusive, and a later verdict
    now settles it): the outcome is recorded, the number of answered cases stays. ``corrects_confirmation`` says the
    case had been counted as confirmed and a label now says otherwise: that confirmation is taken back in the same
    step, so the returned ratio undoes it as well.

    ``specific`` marks a clearing that rests on a detail of that one case (its own contract terms, its own
    declaration in the register, its own rehire). Such a clearing is counted, and the family is no longer
    "untested", but it does not lower the other cases of the family: look-alikes and real cases come in pairs, and
    the reason that cleared one says nothing about the next. Only a clearing whose reason applies to the siblings
    too moves them.
    """
    if not counted_before:
        belief.answered += 1
    if outcome not in (CONFIRMED, CLEARED):
        return None
    if outcome == CLEARED and specific:
        belief.cleared += 1
        belief.cleared_for_own_reason += 1
        return None
    before = belief.odds
    if corrects_confirmation and belief.confirmed > 0:
        belief.alpha -= 1
        belief.confirmed -= 1
    if outcome == CONFIRMED:
        belief.alpha += 1
        belief.confirmed += 1
    else:
        belief.beta += 1
        belief.cleared += 1
    return belief.odds / before


def evidence_ratio_name(belief: Belief) -> str:
    return f"family_evidence_{belief.confirmed}_confirmed_{belief.cleared}_cleared"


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
