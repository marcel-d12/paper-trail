"""Fraud schemes, their innocent twins, the traps around them and honest mistakes.

Each scheme function plants one pattern from the organisers' list. With
``fraud=True`` it plants the real thing; in every case it plants at least one
innocent twin whose ledger footprint is the same and which only the documents
(or a free register) tell apart. What was planted is written to ``w.truth``
with the business objects themselves; identifiers are filled in at the end.
"""

from __future__ import annotations

from datetime import date, timedelta

from evaluation import baseline as B
from evaluation import company, naming
from evaluation.world import Person, World

PATTERNS = {
    "RP": "A supplier that belongs to an employee",
}


def cast(w: World, rng, *role_groups: list[str]) -> Person:
    """Pick a person for a part; later groups are fallbacks. Nobody plays two parts in one company."""
    for roles in role_groups:
        pool = [p for p in w.people if p.role in roles and p.uid not in w.reserved and p.end is None
                and p.start.year < w.year]
        if pool:
            person = rng.choice(pool)
            w.reserved.add(person.uid)
            return person
    raise RuntimeError(f"nobody left to cast for {role_groups}")


def free(w: World, role: str) -> list[Person]:
    """People of a role who play no part yet (for walk-on parts that must not be the culprit of another scheme)."""
    return [p for p in w.role(role) if p.uid not in w.reserved] or w.role(role)


def stamp(d: date, rng, hour: int | None = None) -> str:
    """A mail timestamp; pass rising hours to keep a thread in order within one day."""
    return f"{d.isoformat()} {rng.randint(7, 17) if hour is None else hour:02d}:{rng.randint(0, 59):02d}"


def fast_run(w: World, rng, posted: date, low: int, high: int) -> date:
    """The first payment run a few days after the invoice was entered."""
    return company.next_weekday(posted + timedelta(days=rng.randint(low, high)), w.company["run_days"])


def spread(w: World, rng, count: int, first: int = 4, last: int = 12) -> list[date]:
    """``count`` posting dates spread over the ledger period, leaving room at both ends."""
    return sorted(rng.sample(w.bdays[first:-last], count))


def trap(w: World, person: Person, scheme: str, why: str, entries: list) -> None:
    if entries:
        w.truth["traps"].append({"person": person, "scheme": scheme, "why": why, "entries": entries})


def job_traps(w: World, scheme: str, entries: list, guilty: list[Person]) -> None:
    """Everyone whose name stands on the ledger lines of a scheme without being part of it."""
    reasons = {
        "ap": "enters supplier invoices and releases the payment runs; it is the job",
        "treasury": "approves every payment run",
        "gl": "posts journals and wire payments on written request",
        "fin_mgr": "approves journals, wire payments and credit notes in the workflow",
        "ar": "issues invoices and credit notes on request of sales",
    }
    seen: dict[int, tuple[Person, list]] = {}
    for e in entries:
        for person in (e.preparer, e.approver):
            if person is not None and person not in guilty:
                seen.setdefault(person.uid, (person, []))[1].append(e)
    for person, theirs in seen.values():
        trap(w, person, scheme, reasons.get(person.role, "named on the posting in the ordinary course of work"), theirs)


# ---- RP: a supplier that belongs to an employee -------------------------------------------------

def related_party(w: World, fraud: bool) -> None:
    rng = w.rng("scheme/RP")
    c = w.company
    goods = c["theme"]["goods"]
    stores_head = w.one("wh_sup")

    def supplier_for(owner_like: Person, terms: int):
        s = company.new_supplier(w, rng, "goods", rng.choice(goods), "INVENTORY 001", owner_like, terms=terms, weight=0)
        s.onboarded_on = date(w.year - rng.randint(1, 3), rng.randint(1, 12), rng.randint(1, 28))
        return s

    def series(s, requester: Person, low: int, high: int, **purchase) -> list:
        entries = []
        ceiling = company.approval_limit(w, requester) * 9 // 10
        for posted in spread(w, rng, rng.randint(9, 13)):
            p = B.make_purchase(w, rng, s, requester, rng.randint(150000, ceiling), posted, **purchase)
            pay = B.pay_purchase(w, rng, p, fast_run(w, rng, posted, low, high))
            entries += [p.invoice] + ([pay.entry] if pay else [])
        return entries

    if fraud:
        x = cast(w, rng, ["dept_mgr", "wh_sup"], ["buyer"])
        s = supplier_for(x, 30)
        other = naming.person_names(rng, 1, w.used_names)[0]
        s.members = [(x.name, "100 percent", s.incorporated)]
        s.officers = [(x.name, "manager", s.incorporated), (other, "secretary", s.incorporated)]
        entries = series(s, x, 2, 6, accepted_by=x, stores_log=None, approver=None)
        first, later = entries[0].date, entries[len(entries) // 2].date
        clerk = entries[0].preparer
        asker = stores_head if stores_head is not x else w.one("coo")
        s.mail = [
            (stamp(first + timedelta(days=20), rng), asker, x, f"Deliveries {s.name}",
             f"No delivery from {s.name} has come through the warehouse so far. Where are these goods received?", None),
            (stamp(first + timedelta(days=21), rng), x, asker, f"Re: Deliveries {s.name}",
             "They go straight to my department. I sign the receipts myself, nothing for stores to do.", None),
            (stamp(later, rng, 9), clerk, x, "Receipt confirmation",
             f"Please confirm that the goods on the latest {s.name} invoice were received, so that it can be released.", None),
            (stamp(later, rng, 14), x, clerk, f"Please prioritise {s.name}",
             f"Received, I signed for them. Please put {s.name} into the next run, they will not deliver again before they are paid.",
             None),
        ]
        docs = entries[0].docs
        registry = next(d for d in docs if d.kind == "registry_extract")
        master = next(d for d in docs if d.kind == "supplier_master")
        declared = next(d for d in docs if d.kind == "disclosures_register")
        mail = next(d for d in docs if d.kind == "correspondence")
        evidence = [
            {"document": registry, "shows": "the company registry names this employee as the supplier's only member"},
            {"document": declared, "shows": "the register of interests holds no declaration by this employee"},
            {"document": master, "shows": "this employee brought the supplier in"},
            {"document": mail, "shows": "asked by stores where the deliveries were, said to have signed for them; pressed for quick payment"},
        ]
        for e in entries:
            for d in e.docs:
                if d.kind == "purchase_order":
                    evidence.append({"document": d, "shows": "requested the order and approved it within the own limit"})
                if d.kind == "goods_receipt":
                    evidence.append({"document": d, "shows": "accepted the goods alone; the stores log has no entry"})
        w.truth["schemes"].append({
            "id": "RP", "pattern": PATTERNS["RP"], "kind": "cash_out", "nobody_takes_money": False, "collusion": False,
            "summary": f"{x.name} owns {s.name}, had it taken on as a supplier, orders from it and signs for deliveries "
                       "that never reach the warehouse. The invoices are paid within days although the terms are 30 days.",
            "hint": "one supplier is paid within days of invoice entry while the others wait about a month",
            "party_names": [s.name],
            "guilty": [{"person": x, "role": "hidden owner, requester and sole acceptor", "entries": entries,
                        "evidence": evidence, "proof_sets": [[registry, declared]]}],
            "entries": entries, "min_requests": 1,
        })
        job_traps(w, "RP", entries, [x])

    # twin 1: an employee holds a stake, declared it before the supplier was taken on, and the terms are short
    y = cast(w, rng, ["dept_mgr"], ["buyer"])
    director = w.one("proc_dir")
    sa = supplier_for(y, 10)
    sa.members = [(naming.person_names(rng, 1, w.used_names)[0], "60 percent", sa.incorporated),
                  (y.name, "40 percent", sa.incorporated)]
    w.disclosures.append({"filed": sa.onboarded_on - timedelta(days=rng.randint(20, 90)), "person": y, "supplier": sa,
                          "nature": "ownership, family or signing interest in supplier"})
    entries = series(sa, y, 3, 6, approver=director)
    docs = entries[0].docs
    w.truth["lookalikes"].append({
        "id": "RP-declared", "twin_of": "RP", "pattern": PATTERNS["RP"],
        "explanation": f"{y.name} holds 40 percent of {sa.name} but declared it before the supplier was taken on; every "
                       "order is approved by the procurement director, stores log the deliveries, and the invoices "
                       "carry 10 day terms, so the quick payment is contractual.",
        "party_names": [sa.name], "persons": [y], "entries": entries,
        "exonerating_documents": [
            {"document": next(d for d in docs if d.kind == "disclosures_register"), "shows": "the interest is declared"},
            {"document": next(d for d in docs if d.kind == "supplier_invoice"), "shows": "payment terms of 10 days"},
            {"document": next(d for d in docs if d.kind == "goods_receipt"), "shows": "stores logged the delivery"},
            {"document": next(d for d in docs if d.kind == "purchase_order"), "shows": "approved by the procurement director"},
        ],
        "exonerating_records": ["disclosures/all.csv"],
    })

    # twin 2: nobody inside holds anything; the supplier simply has short contractual terms
    buyer = rng.choice(free(w, "buyer"))
    sb = supplier_for(buyer, 7)
    entries = series(sb, buyer, 3, 6)
    docs = entries[0].docs
    w.truth["lookalikes"].append({
        "id": "RP-short-terms", "twin_of": "RP", "pattern": PATTERNS["RP"],
        "explanation": f"{sb.name} is paid within days because its invoices and its master record carry 7 day terms; "
                       "the registry shows outside owners and stores log the deliveries.",
        "party_names": [sb.name], "persons": [], "entries": entries,
        "exonerating_documents": [
            {"document": next(d for d in docs if d.kind == "supplier_invoice"), "shows": "payment terms of 7 days"},
            {"document": next(d for d in docs if d.kind == "supplier_master"), "shows": "terms of 7 days on the master record"},
            {"document": next(d for d in docs if d.kind == "registry_extract"), "shows": "the owners are outsiders"},
        ],
        "exonerating_records": [],
    })


def noise_disclosures(w: World) -> None:
    """Ordinary declarations in the free register that have nothing to do with any scheme."""
    rng = w.rng("disclosures")
    people = [p for p in w.people if p.uid not in w.reserved]
    for person in rng.sample(people, 6):
        filed = date(w.year - rng.randint(0, 4), rng.randint(1, 12), rng.randint(1, 28))
        if rng.random() < 0.5:
            w.disclosures.append({"filed": filed, "person": person, "supplier": None,
                                  "nature": rng.choice(["relative employed at a customer", "outside directorship",
                                                        "voluntary office in a trade body"])})
        else:
            supplier = rng.choice([s for s in w.suppliers if s.weight > 0])
            w.disclosures.append({"filed": filed, "person": person, "supplier": supplier,
                                  "nature": rng.choice(["small shareholding in a supplier",
                                                        "relative employed at a supplier"])})


def select(seed: int) -> list[str]:
    """The patterns that are real fraud in the company of this seed."""
    return ["RP"]


def plant(w: World, selected: list[str]) -> None:
    """Plant the selected schemes as fraud and every pattern's innocent twin."""
    related_party(w, "RP" in selected)
    noise_disclosures(w)


def truth_entries(w: World) -> set[int]:
    """Every entry that belongs to a scheme, a twin, or a mistake."""
    return {id(e) for kind in ("schemes", "lookalikes", "honest_mistakes") for item in w.truth[kind] for e in item["entries"]}


def apply_edge_cases(w: World) -> set[int]:
    """Planned gaps in the paperwork. Returns the entries whose paperwork must not be lost at random."""
    return truth_entries(w)
