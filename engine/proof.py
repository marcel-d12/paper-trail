"""The proof level of one person in one case, computed from facts only.

    0  anomaly only (nothing from a requested document)
    1  a control breach is documented
    2  a document names the person (in an acting role on the entry, or as the party behind the counterparty)
    3  the innocent explanation is refuted, by a document or by the full check of a free register
    4  two independent sources agree

A person who is named only in a routine role (keyed, released, approved in the
normal workflow) stays at 2 at most: they are on the lines and may only be
doing their job. The function returns the level together with the facts behind
each step, so the UI can show why; it also names the likelihood ratios the
documents contribute to the suspicion. The ratios' values live in the config.
"""

from __future__ import annotations

from typing import Any

BREACH_CODES = {"approval_route_override", "prepared_and_approved_by_same_person", "approval_recorded_by_preparer",
                "approval_set_by_preparer"}
EXONERATING_CODES = {"interest_disclosed"}
LEVEL_NAMES = ["anomaly only", "control breach documented", "a document names the person",
               "innocent explanation refuted", "two independent sources agree"]

RATIO_BREACH = "document_control_breach_by_person"
RATIO_IDENTITY = "document_links_counterparty_to_person"
RATIO_ROUTINE = "document_names_person_in_routine_role"
RATIO_INNOCENT = "document_shows_innocent_explanation"
RATIO_NOT_NAMED = "documents_do_not_name_person"


def _get(fact: Any, name: str) -> Any:
    return fact[name] if isinstance(fact, dict) else getattr(fact, name)


def assess(user_id: str, facts: list[Any], *, exoneration_refuted: bool = False, person_name: str | None = None) -> dict:
    """Level, justification steps (with indexes into ``facts``) and ratio names for one person.

    ``exoneration_refuted`` says that the free-data test of the case's rule failed for this person over the whole
    register (for example: no delegation covers the posting date).
    """
    who = person_name or user_id
    index = {id(f): i for i, f in enumerate(facts)}
    is_mine = lambda f: _get(f, "person_id") == user_id
    breaches = [f for f in facts if _get(f, "type") == "control" and _get(f, "code") in BREACH_CODES]
    acting = [f for f in facts if is_mine(f) and _get(f, "type") == "person_in_role" and _get(f, "family") == "acting"]
    my_breaches = [f for f in breaches if is_mine(f)]
    identity = [f for f in facts if is_mine(f) and _get(f, "family") == "identity"]
    nothing_on_file = [f for f in facts if is_mine(f) and _get(f, "code") == "no_disclosure_on_file"]
    exonerating = [f for f in facts if is_mine(f) and _get(f, "code") in EXONERATING_CODES]

    steps: list[dict] = []

    def step(level: int, statement: str, used: list[Any]) -> None:
        steps.append({"level": level, "statement": statement, "fact_indexes": [index[id(f)] for f in used]})

    level = 0
    if breaches:
        level = 1
        step(1, "A control breach is documented: " + "; ".join(sorted({_get(f, "code").replace("_", " ") for f in breaches})) + ".",
             breaches)
    if acting or identity:
        level = 2
        roles = sorted({_get(f, "label") for f in acting})
        parts = []
        if roles:
            parts.append(f"the documents name {who} under " + ", ".join(f"'{r}'" for r in roles))
        if identity:
            parts.append(f"a document ties the counterparty to {who}")
        step(2, "A document points at the person: " + " and ".join(parts) + ".", acting + identity)

    irregular = bool(my_breaches or identity)
    override = [f for f in my_breaches if _get(f, "code") == "approval_route_override"]
    refuted_by_document = bool(override) or bool(identity and nothing_on_file)
    capped = bool(acting) and not irregular
    if level == 2 and irregular and (exoneration_refuted or refuted_by_document) and not exonerating:
        level = 3
        reasons, used = [], []
        if exoneration_refuted:
            reasons.append("the full check of the free register finds nothing that covers this person")
        if override:
            reasons.append("the approval route is recorded as 'override', so the entry did not pass the normal workflow")
            used += override
        if identity and nothing_on_file:
            reasons.append("no interest was disclosed although the counterparty is tied to the person")
            used += nothing_on_file
        step(3, "The innocent explanation is refuted: " + "; ".join(reasons) + ".", used + [f for f in my_breaches if f not in used])

    families = []
    if my_breaches:
        families.append("approval records")
    if identity:
        families.append("the tie between counterparty and person")
    if nothing_on_file:
        families.append("the register")
    if level == 3 and len(families) >= 2:
        level = 4
        step(4, "Two independent sources agree: " + " and ".join(families[:3]) + ".", identity + my_breaches[:2] + nothing_on_file)

    ratios = []
    if my_breaches:
        ratios.append((RATIO_BREACH, my_breaches[0]))
    if identity:
        ratios.append((RATIO_IDENTITY, identity[0]))
    if exonerating:
        ratios.append((RATIO_INNOCENT, exonerating[0]))
    if capped:
        ratios.append((RATIO_ROUTINE, acting[0]))
    if not (acting or identity or my_breaches or exonerating):
        ratios.append((RATIO_NOT_NAMED, None))

    note = None
    if capped:
        note = f"{who} is named only in a routine role: on the lines, and may only be doing their job. Capped at level 2."
    elif exonerating:
        note = f"A document shows the innocent explanation for {who}."
    return {"level": level, "steps": steps, "note": note,
            "ratios": [{"name": name, "fact_index": index[id(f)] if f is not None else None} for name, f in ratios]}
