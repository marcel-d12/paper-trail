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
from evaluation import build, company, naming
from evaluation.world import Person, World, long_date, money_doc

PATTERNS = {
    "RP": "A supplier that belongs to an employee",
    "DUP": "An invoice paid twice",
    "SHELL": "A supplier nobody can find",
    "GHOST": "Someone on payroll who isn't there",
    "SPLIT": "Purchases split to stay under a limit",
    "CUTOFF": "Sales booked in the wrong period",
    "CAPEX": "Costs recorded as assets",
    "EXP": "Expense claims for more than was spent",
}


def select(seed: int) -> list[str]:
    """The patterns that are real fraud in the company of this seed.

    Always one scheme in which nobody takes money, one in which two people act
    together, and one that needs two documents from two entries. Seeds 1 and 2
    together cover all eight patterns.
    """
    k = seed - 1
    chosen = [
        ["CAPEX", "CUTOFF"][k % 2],
        ["SHELL", "GHOST"][(k // 2 + k) % 2],
        ["DUP", "EXP"][(k // 4 + k) % 2],
    ]
    if k % 5 != 4:
        chosen.append(["RP", "SPLIT"][(k // 2 + k // 4 + k) % 2])
    return chosen


def books_scheme_is_collusive(seed: int) -> bool:
    return (seed - 1) % 3 == 2


# ---- shared helpers -----------------------------------------------------------------------------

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


def ordinary_supplier(w: World, rng, category: str = "goods"):
    """An established supplier with regular business that no other scheme has touched."""
    used = w.company.setdefault("scheme_suppliers", set())
    pool = [s for s in w.suppliers if s.category == category and s.weight > 0.7 and s.terms >= 30 and s.uid not in used
            and not s.pdf_invoices]
    supplier = rng.choice(pool)
    used.add(supplier.uid)
    return supplier


def stamp(d: date, rng, hour: int | None = None) -> str:
    """A mail timestamp; pass rising hours to keep a thread in order within one day."""
    return f"{d.isoformat()} {rng.randint(7, 17) if hour is None else hour:02d}:{rng.randint(0, 59):02d}"


def fast_run(w: World, rng, posted: date, low: int, high: int) -> date:
    """The first payment run a few days after the invoice was entered."""
    return company.next_weekday(posted + timedelta(days=rng.randint(low, high)), w.company["run_days"])


def spread(w: World, rng, count: int, first: int = 4, last: int = 12) -> list[date]:
    """``count`` posting dates spread over the ledger period, leaving room at both ends."""
    return sorted(rng.sample(w.bdays[first:-last], count))


def doc_of(entry, kind: str):
    return next(d for d in entry.docs if d.kind == kind)


def trap(w: World, person: Person, scheme: str, why: str, entries: list) -> None:
    if entries:
        w.truth["traps"].append({"person": person, "scheme": scheme, "why": why, "entries": entries})


def job_traps(w: World, scheme: str, entries: list, guilty: list[Person], why: str | None = None) -> None:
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
        trap(w, person, scheme, why or reasons.get(person.role, "named on the posting in the ordinary course of work"),
             theirs)
    if seen and not any(e.preparer in guilty or e.approver in guilty for e in entries):
        edge(w, "ledger_names_mislead", scheme=scheme, entries=entries,
             note="none of the people named on these ledger lines is responsible; the documents point elsewhere")


def edge(w: World, kind: str, **fields) -> None:
    w.truth.setdefault("edge_cases", []).append({"type": kind, **fields})


def degrade_later(w: World, entry, doc, status: str) -> None:
    """Plan to take a document away once it is rendered (see ``apply_edge_cases``)."""
    w.truth.setdefault("_plan", []).append((entry, doc, status))


# ---- RP: a supplier that belongs to an employee -------------------------------------------------

def related_party(w: World, fraud: bool) -> None:
    rng = w.rng("scheme/RP")
    goods = w.company["theme"]["goods"]
    stores_head = w.one("wh_sup")

    def supplier_for(owner_like: Person, terms: int):
        s = company.new_supplier(w, rng, "goods", rng.choice(goods), "INVENTORY 001", owner_like, terms=terms, weight=0)
        s.onboarded_on = date(w.year - rng.randint(1, 3), rng.randint(1, 12), rng.randint(1, 28))
        s.buyer = owner_like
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
            (stamp(first + timedelta(days=20), rng), asker, x, f"Goods from {s.name}",
             f"The warehouse has not seen a single pallet from {s.name}, yet invoices keep coming. Who takes these goods in?"),
            (stamp(first + timedelta(days=21), rng), x, asker, f"Re: Goods from {s.name}",
             "They are dropped at my department. I check and sign for them myself, stores need not be involved."),
            (stamp(later, rng, 9), clerk, x, f"Open invoice {s.name}",
             f"The latest {s.name} invoice has no receipt booked by stores. Can you confirm that the goods arrived?"),
            (stamp(later, rng, 14), x, clerk, f"Re: Open invoice {s.name}",
             f"They arrived, I signed. Pay {s.name} with the very next run, please; they are small and need the cash."),
        ]
        registry, master = doc_of(entries[0], "registry_extract"), doc_of(entries[0], "supplier_master")
        declared, mail = doc_of(entries[0], "disclosures_register"), doc_of(entries[0], "correspondence")
        evidence = [
            {"document": registry, "shows": "the company registry names this employee as the supplier's only member"},
            {"document": declared, "shows": "the register of interests holds no declaration by this employee"},
            {"document": master, "shows": "this employee brought the supplier in"},
            {"document": mail, "shows": "asked where the deliveries were, said to have signed for them; pressed for quick payment"},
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
            "party_names": [s.name], "employee_nos": [],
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
                          "nature": "holds a stake in this supplier"})
    entries = series(sa, y, 3, 6, approver=director)
    w.truth["lookalikes"].append({
        "id": "RP-declared", "twin_of": "RP", "pattern": PATTERNS["RP"],
        "explanation": f"{y.name} holds 40 percent of {sa.name} but declared it before the supplier was taken on; every "
                       "order is approved by the procurement director, stores log the deliveries, and the invoices "
                       "carry 10 day terms, so the quick payment is contractual.",
        "party_names": [sa.name], "employee_nos": [], "persons": [y], "entries": entries,
        "exonerating_documents": [
            {"document": doc_of(entries[0], "disclosures_register"), "shows": "the interest is declared"},
            {"document": doc_of(entries[0], "supplier_invoice"), "shows": "payment terms of 10 days"},
            {"document": doc_of(entries[0], "goods_receipt"), "shows": "stores logged the delivery"},
            {"document": doc_of(entries[0], "purchase_order"), "shows": "approved by the procurement director"},
        ],
        "exonerating_records": ["disclosures/all.csv"],
    })

    # twin 2, in about half of the companies: nobody inside holds anything; the supplier has short contractual terms
    if rng.random() >= 0.5:
        return
    buyer = rng.choice(free(w, "buyer"))
    sb = supplier_for(buyer, 7)
    entries = series(sb, buyer, 3, 6)
    w.truth["lookalikes"].append({
        "id": "RP-short-terms", "twin_of": "RP", "pattern": PATTERNS["RP"],
        "explanation": f"{sb.name} is paid within days because its invoices and its master record carry 7 day terms; "
                       "the registry shows outside owners and stores log the deliveries.",
        "party_names": [sb.name], "employee_nos": [], "persons": [], "entries": entries,
        "exonerating_documents": [
            {"document": doc_of(entries[0], "supplier_invoice"), "shows": "payment terms of 7 days"},
            {"document": doc_of(entries[0], "supplier_master"), "shows": "terms of 7 days on the master record"},
            {"document": doc_of(entries[0], "registry_extract"), "shows": "the owners are outsiders"},
        ],
        "exonerating_records": [],
    })


# ---- DUP: an invoice paid twice -----------------------------------------------------------------

def paid_twice(w: World, fraud: bool) -> None:
    rng = w.rng("scheme/DUP")
    run_days = w.company["run_days"]
    late = [d for d in w.bdays if date(w.year, 12, 18) <= d <= w.end - timedelta(days=3)]
    middle = w.bdays[70:-90]

    def duplicate(clerk: Person, window: list[date], divert: bool, reason: str):
        """An ordinary invoice of an ordinary supplier, paid in its normal run and again one or two weeks later."""
        s = ordinary_supplier(w, rng)
        second = company.next_weekday(rng.choice(window), run_days)
        first = company.next_weekday(second - timedelta(days=rng.randint(7, 15)), run_days)
        posted = w.bday(first - timedelta(days=s.terms + rng.randint(-2, 2)), -1)
        p = B.make_purchase(w, rng, s, s.buyer, rng.randint(900000, 2600000), posted)
        one = B.pay_purchase(w, rng, p, first)
        two = B.pay_purchase(w, rng, p, second, clerk=clerk, account=clerk.account if divert else None,
                             manual_by=clerk if divert else None,
                             dup_check=B.Lazy(lambda: f"overridden by {clerk.tag()}: {reason}"))
        return s, p, one, two

    if fraud:
        z = cast(w, rng, ["ap"])
        s, p, one, two = duplicate(z, late, True, "supplier called, the first payment had not arrived")
        entries = [p.invoice, one.entry, two.entry]
        advice, statement = doc_of(two.entry, "payment_advice"), doc_of(two.entry, "supplier_statement")
        record = B.employee_docs(w, z)[0]
        w.truth["schemes"].append({
            "id": "DUP", "pattern": PATTERNS["DUP"], "kind": "cash_out", "nobody_takes_money": False, "collusion": False,
            "summary": f"{z.name} paid an invoice of {s.name} a second time, overrode the duplicate check and typed in "
                       "a different account for the second payment: the clerk's own. The supplier never saw the money.",
            "hint": "the same supplier invoice is paid twice with the same amount and no refund comes back",
            "party_names": [s.name], "employee_nos": [],
            "guilty": [{"person": z, "role": "released the second payment into the own account", "entries": entries,
                        "evidence": [
                            {"document": advice, "shows": "second payment to an account entered by hand, duplicate check overridden"},
                            {"document": record, "shows": "that account is the clerk's own payroll account"},
                            {"document": statement, "shows": "the supplier received only one payment"}],
                        "proof_sets": [[advice, record]]}],
            "entries": entries, "min_requests": 2,
        })
        job_traps(w, "DUP", entries, [z])
        edge(w, "needs_two_documents", scheme="DUP", person=z,
             note="the payment advice shows the account, the clerk's employee record (behind any of the clerk's payroll "
                  "entries) shows whose account it is", documents=[advice, record])

    z2 = cast(w, rng, ["ap"], ["ap_sup"])
    for index in range(1 + (rng.random() < 0.5)):  # one or two innocent duplicates, so their number says nothing
        s, p, one, two = duplicate(z2, late, False, "the supplier's reminder showed the invoice as open")
        refunded = w.end + timedelta(days=rng.randint(3, 9))
        s.statement_notes.append((refunded, f"Refund of duplicate payment to your account, transfer RF-{rng.randint(1000, 9999)}",
                                  p.total, 0))
        entries = [p.invoice, one.entry, two.entry]
        w.truth["lookalikes"].append({
            "id": "DUP-refund-after-year-end" + ("-2" if index else ""), "twin_of": "DUP", "pattern": PATTERNS["DUP"],
            "explanation": f"{z2.name} paid an invoice of {s.name} twice by mistake, both times to the supplier's "
                           f"registered account. The supplier's statement shows both receipts and the refund on "
                           f"{refunded.isoformat()}, after the last day of the ledger.",
            "party_names": [s.name], "employee_nos": [], "persons": [z2], "entries": entries,
            "exonerating_documents": [
                {"document": doc_of(two.entry, "supplier_statement"), "shows": "both payments received, overpayment refunded"},
                {"document": doc_of(two.entry, "payment_advice"), "shows": "paid to the account on the supplier master record"}],
            "exonerating_records": [],
        })

    # the same slip earlier in the year, noticed and refunded inside the ledger period
    clerk = z2
    s, p, one, two = duplicate(clerk, middle, False, "invoice came in again with the monthly reminder")
    back = w.bday(two.date + timedelta(days=rng.randint(12, 30)))
    s.statement_notes.append((back - timedelta(days=2), "Refund of duplicate payment to your account", p.total, 0))
    refund = B.make_receipt(w, rng, s.name, back, p.total, ("refund of duplicate payment inv {}", p.inv_no),
                            memo=("Refund - {} duplicate pymt inv {}", s.name, p.inv_no), credit="AP 001")
    w.truth["honest_mistakes"].append({
        "id": "DUP-refunded", "type": "caught_and_reversed",
        "description": f"An invoice of {s.name} was paid twice to the supplier; the supplier refunded it within weeks "
                       "and the refund is posted in the ledger.",
        "persons": [clerk], "entries": [p.invoice, one.entry, two.entry, refund.entry],
        "documents": [doc_of(two.entry, "supplier_statement"), refund.entry.docs[0]],
    })


# ---- SHELL: a supplier nobody can find ----------------------------------------------------------

def phantom_payee(w: World, fraud: bool) -> None:
    rng = w.rng("scheme/SHELL")
    c = w.company

    def retainer(payee, requester: Person, amount: int, count: int) -> list:
        start = rng.randint(0, len(w.months) - count)
        entries = []
        for year, month in w.months[start:start + count]:
            day = rng.choice(w.month_days(year, month)[3:15])
            entries.append(B.make_wire(w, rng, day, payee, amount, "monthly retainer", "PROF FEES 001",
                                       requested_by=requester).entry)
        payee.set_up_on = entries[0].date - timedelta(days=rng.randint(6, 20))
        return entries

    def payee_name() -> tuple[str, str]:
        """A payee name and the person behind it; real and fake payees draw from the same shapes."""
        person = naming.person_names(rng, 1, w.used_names)[0]
        stem = naming.brand(rng, w.used_brands)
        return rng.choice([f"{stem} Business Solutions", f"{stem} Planning Services", f"{person} Technical Advisory",
                           f"{person} Engineering Office"]), person

    def fee(limit: int) -> int:
        return rng.randint(46, 92) * min(limit, 1500000) // 1000000 * 10000

    def agreement(payee_name: str, amount: int, services: str, client_signature, contractor_signature: str, deliverables: str):
        return [("Client", c["name"]), ("Contractor", payee_name), ("Services", services),
                ("Fee", f"USD {money_doc(amount)} a month"), ("Signed for the client", client_signature),
                ("Signed for the contractor", contractor_signature), ("Deliverables on file", deliverables)]

    if fraud:
        requester = cast(w, rng, ["dept_mgr"], ["proc_dir", "sales_dir"])
        setter = cast(w, rng, ["ap_sup", "treasury"])
        name, _ = payee_name()
        amount = fee(company.approval_limit(w, requester))
        payee = B.make_payee(
            w, rng, name, set_up_by=setter, basis="verbal request of the requester; no documents on file",
            support_title="Retainer agreement",
            support_rows=agreement(name, amount, "advisory services as required",
                                   B.Lazy(lambda who=requester: who.tag()), "signature illegible", "None recorded"),
            registry_result="No entity found under this name", holder=requester.name, account=requester.account,
            address="post office box; no street address given")
        entries = retainer(payee, requester, amount, rng.randint(9, 12))
        payee.mail = [
            (stamp(payee.set_up_on - timedelta(days=1), rng, 10), requester, setter, f"New payee {name}",
             f"Please set up {name} as a payee with the account details I gave you. It is a small retainer, no need to "
             "send it through supplier onboarding."),
            (stamp(payee.set_up_on, rng, 16), setter, requester, f"Re: New payee {name}",
             "Done. The account is in your own name, so I entered it by hand. My third as last time. Keep every "
             "transfer below your own limit, then it stays between the two of us."),
        ]
        record, mail = doc_of(entries[0], "payee_record"), doc_of(entries[0], "correspondence")
        search, support = doc_of(entries[0], "registry_search"), doc_of(entries[0], "payee_support")
        requests = [{"document": doc_of(e, "wire_request"), "shows": "requested the payment within the own limit"} for e in entries]
        w.truth["schemes"].append({
            "id": "SHELL", "pattern": PATTERNS["SHELL"], "kind": "cash_out", "nobody_takes_money": False, "collusion": True,
            "summary": f"{requester.name} has a monthly retainer wired to {name}, a payee that is on no supplier list and "
                       f"in no register; the account belongs to the requester. {setter.name} set the payee up without "
                       "documents and takes a third.",
            "hint": "monthly wire payments booked to professional fees for a payee that is not on the supplier list",
            "party_names": [name], "employee_nos": [],
            "guilty": [
                {"person": requester, "role": "requested every payment; holder of the payee's account", "entries": entries,
                 "evidence": [{"document": record, "shows": "the bank confirms this employee as holder of the payee's account"},
                              {"document": mail, "shows": "asked for the payee to be set up outside onboarding"},
                              {"document": support, "shows": "signed the only agreement; no deliverables on file"},
                              {"document": search, "shows": "no such entity is registered"}, *requests],
                 "proof_sets": [[record]]},
                {"person": setter, "role": "set the payee up without documents and takes a share", "entries": entries,
                 "evidence": [{"document": record, "shows": "set the payee up on a verbal request, no documents"},
                              {"document": mail, "shows": "knows the account is the requester's own and asks for a third"}],
                 "proof_sets": [[mail]]},
            ],
            "entries": entries, "min_requests": 1,
        })
        job_traps(w, "SHELL", entries, [requester, setter])

    requester = cast(w, rng, ["proc_dir"], ["coo"], ["dept_mgr"])
    setter = next((p for p in (w.one("ap_sup"), w.one("treasury")) if p.uid not in w.reserved), w.one("ap_sup"))
    second = w.one("coo") if requester.role != "coo" else w.one("cfo")
    for index in range(1 + (rng.random() < 0.5)):  # one or two genuine contractors
        name, contractor = payee_name()
        amount = fee(1500000)
        payee = B.make_payee(
            w, rng, name, set_up_by=setter, basis="signed agreement, tax form and bank confirmation on file",
            support_title="Retainer agreement",
            support_rows=agreement(name, amount, "planning support on site, three days a month",
                                   B.Lazy(lambda a=requester, b=second: f"{a.tag()} and {b.tag()}"), contractor,
                                   "monthly activity reports"),
            registry_result="No entity found under this name",
            registry_rows=[("Note", "sole proprietors are not entered in the commercial register"),
                           ("Trade licence", f"TL-{rng.randint(100000, 999999)}"), ("Licence holder", contractor),
                           ("Tax number on file", "yes")],
            holder=contractor)
        entries = retainer(payee, requester, amount, rng.randint(9, 12))
        payee.mail = [(stamp(e.date - timedelta(days=rng.randint(2, 5)), rng), contractor, requester,
                       f"Activity report {e.date.year}-{e.date.month:02d}",
                       "Attached is my activity report for the month: three days on site, planning of the maintenance "
                       "shutdowns and review of the spare parts list.") for e in entries[:3]]
        w.truth["lookalikes"].append({
            "id": "SHELL-sole-trader" + ("-2" if index else ""), "twin_of": "SHELL", "pattern": PATTERNS["SHELL"],
            "explanation": f"{name} is the business of a sole trader, {contractor}, so there is no company register "
                           "entry; the retainer rests on an agreement signed by two managers, the account is the "
                           "contractor's own, and monthly reports are on file.",
            "party_names": [name], "employee_nos": [], "persons": [requester], "entries": entries,
            "exonerating_documents": [
                {"document": doc_of(entries[0], "payee_record"), "shows": "the account holder is the contractor; documents on file"},
                {"document": doc_of(entries[0], "payee_support"), "shows": "agreement signed by two managers; deliverables on file"},
                {"document": doc_of(entries[0], "registry_search"), "shows": "sole proprietor with a trade licence"},
                {"document": doc_of(entries[0], "correspondence"), "shows": "monthly activity reports"}],
            "exonerating_records": [],
        })


# ---- GHOST: someone on payroll who isn't there --------------------------------------------------

def ghost_employee(w: World, fraud: bool, collusive: bool = True) -> None:
    rng = w.rng("scheme/GHOST")
    c = w.company
    hr, payroll_clerk, releaser = w.one("hr"), w.one("pay"), w.one("pay_mgr")

    def newcomer(first_month: int, manager: Person | None, **fields) -> Person:
        department = rng.choice(list(company.DEPARTMENTS))
        person = Person(
            uid=w.uid(), emp_no=company.new_emp_no(w, rng), name=naming.person_names(rng, 1, w.used_names)[0],
            role="staff", title=rng.choice(company.DEPARTMENTS[department]), department=department, site=c["sites"][1][1],
            manager=manager, account=w.new_account(rng), salary=rng.randint(3600, 4700) * 100,
            start=date(w.year, first_month, 1), created_by=hr, hiring_request=f"HR-{rng.randint(1000, 9999)}",
            manager_shown=False)
        for key, value in fields.items():
            setattr(person, key, value)
        w.people.append(person)
        w.reserved.add(person.uid)
        return person

    def salaries(person: Person) -> list:
        return [B.pay_salary(w, person, year, month).entry for year, month in w.months if B.on_payroll(person, year, month)]

    if fraud:
        w.reserved.add(payroll_clerk.uid)
        if collusive:
            w.reserved.add(hr.uid)
        ghost = newcomer(rng.randint(2, 4), None, account=payroll_clerk.account, account_holder=payroll_clerk.name,
                         created_by=hr if collusive else payroll_clerk, hiring_request="", time_records="none")
        if collusive:
            opened = ghost.start - timedelta(days=8)
            ghost.notes = [
                (stamp(opened, rng, 11), hr, payroll_clerk, f"Employee record {ghost.emp_no}",
                 f"The record for {ghost.name} is open from {long_date(ghost.start)}. There is no file behind it, so "
                 "please keep the name out of the headcount report."),
                (stamp(opened, rng, 15), payroll_clerk, hr, f"Re: Employee record {ghost.emp_no}",
                 "It runs with the next payroll. The pay goes to my account; your half follows by the 28th of each "
                 "month, as agreed."),
            ]
        entries = salaries(ghost)
        record, times, notes = B.employee_docs(w, ghost)
        parts = [{"person": payroll_clerk, "role": "the phantom's pay goes to this person's own bank account",
                  "entries": entries,
                  "evidence": [{"document": record, "shows": "the bank names this person as holder of the phantom's payroll account"
                                + ("" if collusive else "; created the record without a hiring request")},
                               {"document": times, "shows": "no time records exist for the phantom"}]
                  + ([{"document": notes, "shows": "confirms the arrangement and the split"}] if collusive else []),
                  "proof_sets": [[record]]}]
        if collusive:
            parts.append({"person": hr, "role": "opened the employee record with nothing behind it and takes half",
                          "entries": entries,
                          "evidence": [{"document": record, "shows": "created the record without a hiring request"},
                                       {"document": notes, "shows": "says there is no file and asks to keep the name out of the headcount"}],
                          "proof_sets": [[notes]]})
        w.truth["schemes"].append({
            "id": "GHOST", "pattern": PATTERNS["GHOST"], "kind": "cash_out", "nobody_takes_money": False,
            "collusion": collusive,
            "summary": f"Employee {ghost.emp_no} ({ghost.name}) does not exist. The salary goes to the bank account of "
                       f"{payroll_clerk.name}" + (f"; {hr.name} opened the record and takes half." if collusive else "."),
            "hint": "payroll for an employee number whose staff directory entry has no manager",
            "party_names": [], "employee_nos": [ghost.emp_no],
            "guilty": parts, "entries": entries, "min_requests": 1,
        })
        w.truth.setdefault("phantoms", []).append({
            "person": ghost, "why": "this employee does not exist; accusing the name on the payroll is a false accusation"})
        trap(w, releaser, "GHOST", "releases every payroll run and is named on each payslip", entries)
        edge(w, "ledger_names_mislead", scheme="GHOST", entries=entries,
             note="the postings are made by the payroll system and name only the phantom employee's number")

    for index in range(1 + (rng.random() < 0.5)):  # one or two real newcomers whose manager's post is vacant
        twin = newcomer(rng.randint(1, 4), w.one("coo"))
        twin.notes = [(stamp(twin.start + timedelta(days=20), rng), hr, w.one("coo"), f"Line manager of {twin.name}",
                       f"The department manager post is vacant, so the directory shows no manager for {twin.name}. "
                       "Until it is filled, please approve the time records yourself.")]
        entries = salaries(twin)
        record, times, notes = B.employee_docs(w, twin)
        w.truth["lookalikes"].append({
            "id": "GHOST-vacant-manager-post" + ("-2" if index else ""), "twin_of": "GHOST", "pattern": PATTERNS["GHOST"],
            "explanation": f"{twin.name} has no manager in the directory because the manager's post is vacant. The "
                           "record was created by HR on a hiring request, the pay goes to the employee's own account "
                           "and the time records are approved every month.",
            "party_names": [], "employee_nos": [twin.emp_no], "persons": [twin], "entries": entries,
            "exonerating_documents": [
                {"document": record, "shows": "hiring request on file; the account holder is the employee"},
                {"document": times, "shows": "time records approved every month"},
                {"document": notes, "shows": "the manager's post is vacant; interim approval arranged"}],
            "exonerating_records": [],
        })


# ---- SPLIT: purchases split to stay under a limit -----------------------------------------------

def split_orders(w: World, fraud: bool) -> None:
    rng = w.rng("scheme/SPLIT")
    limit = w.company["limits"]["buyer"]
    director = w.one("proc_dir")
    mondays = [d for d in w.bdays[25:-50] if d.weekday() == 0]

    def burst(buyer: Person, supplier, basis, count: int):
        """Several orders on one day, each just below the buyer's limit, invoiced within one week."""
        week = rng.choice(mondays)
        ordered = week - timedelta(days=rng.randint(10, 17))
        purchases = []
        for i in range(count):
            posted = w.bday(week + timedelta(days=rng.randint(0, 4)))
            p = B.make_purchase(w, rng, supplier, buyer, rng.randint(limit * 91 // 100, limit - 500), posted,
                                basis=basis(i), approver=None, po_date=ordered)
            B.pay_purchase(w, rng, p)
            purchases.append(p)
        return ordered, purchases

    def entries_of(purchases: list) -> list:
        return [e for p in purchases for e in [p.invoice] + [pay.entry for pay in p.payments]]

    if fraud:
        b = cast(w, rng, ["buyer"])
        s = ordinary_supplier(w, rng)
        quote, count = f"Q-{rng.randint(1000, 9999)}", rng.randint(3, 5)
        ordered, purchases = burst(b, s, lambda i: f"Quotation {quote}", count)
        total = sum(p.total for p in purchases)
        contact = s.officers[0][0]
        s.mail += [
            (stamp(ordered - timedelta(days=1), rng, 9), b, f"{contact}, {s.name}", f"Your quotation {quote}",
             f"Your quotation {quote} comes to USD {money_doc(total)}. Please take it as {count} separate orders of less "
             f"than USD {money_doc(limit)} each and invoice each one on its own. Anything above that has to go to "
             f"{director.name}, and I do not want this one on that desk."),
            (stamp(ordered - timedelta(days=1), rng, 15), f"{contact}, {s.name}", b, f"Re: Your quotation {quote}",
             f"Understood: {count} orders, {count} invoices. The season tickets we talked about are on their way to "
             "your home address."),
        ]
        entries = entries_of(purchases)
        mail = doc_of(purchases[0].invoice, "correspondence")
        orders = [{"document": doc_of(p.invoice, "purchase_order"),
                   "shows": "one of several orders on the same day against the same quotation, each approved within the own limit"}
                  for p in purchases]
        w.truth["schemes"].append({
            "id": "SPLIT", "pattern": PATTERNS["SPLIT"], "kind": "approval_circumvented_for_benefit",
            "nobody_takes_money": False, "collusion": False,
            "summary": f"{b.name} had one quotation of {s.name} over USD {money_doc(total)} cut into {count} orders just "
                       "below the buyer limit so that the procurement director never saw it, and took a gift from the supplier.",
            "hint": "several invoices of one supplier in one week, each just below the buyer's approval limit",
            "party_names": [s.name], "employee_nos": [],
            "guilty": [{"person": b, "role": "split the order and approved each part alone", "entries": entries,
                        "evidence": [{"document": mail, "shows": "asked the supplier to split the quotation to stay below the limit; gift promised"},
                                     *orders],
                        "proof_sets": [[mail]]}],
            "entries": entries, "min_requests": 1,
        })
        job_traps(w, "SPLIT", entries, [b])

    b = cast(w, rng, ["buyer"])

    def call_offs(index: int) -> None:
        s = ordinary_supplier(w, rng)
        frame = f"FA-{rng.randint(10, 99)}"
        agreed = date(w.year, 1, rng.randint(6, 20))
        basis = lambda i: B.Lazy(lambda: f"Call-off {i + 1} under framework agreement {frame}, ceiling USD 90,000.00, "
                                         f"approved by {director.tag()} on {agreed.isoformat()}")
        _, purchases = burst(b, s, basis, rng.randint(3, 5))
        s.mail += [(stamp(agreed, rng), director, b, f"Framework agreement {frame}",
                    f"Framework agreement {frame} with {s.name} is approved up to USD 90,000.00 for the year. Call off "
                    "what the sites need; within the ceiling no further approval is required.")]
        w.truth["lookalikes"].append({
            "id": "SPLIT-framework-call-offs" + ("-2" if index else ""), "twin_of": "SPLIT", "pattern": PATTERNS["SPLIT"],
            "explanation": f"The orders of {b.name} with {s.name} are call-offs for different sites under framework "
                           f"agreement {frame}, which the procurement director approved in January up to USD 90,000.00.",
            "party_names": [s.name], "employee_nos": [], "persons": [b], "entries": entries_of(purchases),
            "exonerating_documents": [
                {"document": doc_of(purchases[0].invoice, "purchase_order"), "shows": "call-off under an approved framework agreement"},
                {"document": doc_of(purchases[0].invoice, "correspondence"), "shows": "the director's approval of the ceiling"}],
            "exonerating_records": [],
        })

    for index in range(1 + (rng.random() < 0.5)):  # one or two framework agreements
        call_offs(index)


# ---- CUTOFF: sales booked in the wrong period ---------------------------------------------------

def early_revenue(w: World, fraud: bool, collusive: bool) -> None:
    rng = w.rng("scheme/CUTOFF")
    clerk = w.one("ar")
    last = w.month_days(w.year, 12)[-3:]
    january = w.month_days(w.year + 1, 1)
    regulars = sorted(w.customers, key=lambda k: -k.weight)[2:24]
    rng.shuffle(regulars)

    def held(customer, when: date, net: int, rows, delivery: str):
        """A manually released December invoice for goods that have not left the warehouse."""
        return B.make_sale(w, rng, customer, when, net, product=True, keyed_by=clerk, ship=False, hold=rows,
                           requested_delivery=delivery, order_date=when - timedelta(days=rng.randint(12, 40)))

    if fraud:
        manager = cast(w, rng, ["sales_mgr"])
        chief = cast(w, rng, ["sales_dir"]) if collusive else None
        sales = []
        buyers = [regulars.pop() for _ in range(rng.randint(1, 3))]
        orders = [customer for customer in buyers for _ in range(rng.randint(1, 2))]
        if len(orders) < 2:
            orders.append(orders[0])
        for customer in orders:
            when = rng.choice(last)
            delivery = f"week {rng.randint(8, 13)} of {w.year + 1}, not earlier"

            def rows(s, when=when):
                out = [(s.order_date + timedelta(days=1), "hold placed", "billing system", "no shipment recorded", [])]
                if chief:
                    out.append((when - timedelta(days=1), "instruction on file", chief,
                                f'Mail to {manager.name}: "We are short of the year target. Invoice the first-quarter '
                                'orders of the key accounts before the 31st, hold or no hold. The credits can follow in '
                                'January."', [chief, manager]))
                out.append((when, "hold released", manager,
                            "released without shipment; no bill-and-hold agreement on file", [manager]))
                out.append((when, "invoice issued", clerk, ("{}", s.inv), [clerk]))
                return out

            s = held(customer, when, rng.randint(2200000, 6800000), rows, delivery)
            buyer_name = naming.person_names(rng, 1, w.used_names)[0]
            complained = rng.choice(january[1:5])
            customer.file_notes += [
                (stamp(complained, rng, 10), f"{buyer_name}, {customer.name}", customer.rep, ("Invoice {}", s.inv),
                 ("We have received invoice {} for goods that we asked to have delivered in " + delivery
                  + ". We ordered nothing for December and will not pay this invoice. Please cancel it.", s.inv)),
                (stamp(complained, rng, 15), customer.rep, f"{buyer_name}, {customer.name}", ("Re: Invoice {}", s.inv),
                 "I have passed this on. You will receive a credit note, and the goods are invoiced again when they ship."),
            ]
            sales.append(s)
        notes = [B.make_credit_note(w, rng, s, rng.choice(january[5:14]), requested_by=manager,
                                    reason="customer did not order for December delivery; to be invoiced again on shipment")
                 for s in sales]
        entries = [s.entry for s in sales] + [n.entry for n in notes]
        headline = max(sales, key=lambda s: s.net)
        logs = {id(s): doc_of(s.entry, "billing_hold_log") for s in sales}
        readable = [logs[id(s)] for s in sales if s is not headline]
        requests = [doc_of(n.entry, "credit_note_request") for n in notes]
        parts = [{"person": manager, "role": "lifted the billing holds without shipment and asked for the credits in January",
                  "entries": entries,
                  "evidence": [{"document": d, "shows": "released the billing hold although nothing was shipped and no agreement exists"}
                               for d in readable]
                  + [{"document": d, "shows": "requested the credit note in January"} for d in requests],
                  "proof_sets": [[d] for d in readable]}]
        if chief:
            parts.append({"person": chief, "role": "ordered the invoicing ahead of delivery to reach the year target",
                          "entries": entries,
                          "evidence": [{"document": d, "shows": "instruction to invoice first-quarter orders before the 31st"}
                                       for d in readable],
                          "proof_sets": [[d] for d in readable]})
        w.truth["schemes"].append({
            "id": "CUTOFF", "pattern": PATTERNS["CUTOFF"], "kind": "books_look_better", "nobody_takes_money": True,
            "collusion": bool(chief),
            "summary": f"{manager.name} had orders for the first quarter invoiced in the last days of December without "
                       "shipment and credited them in January" + (f", on the instruction of {chief.name}." if chief else "."),
            "hint": "large invoices in the last days of December without a cost-of-sales posting, credited in full in January",
            "party_names": list(dict.fromkeys(s.customer.name for s in sales)), "employee_nos": [],
            "guilty": parts, "entries": entries, "min_requests": 1,
        })
        culprits = [manager] + ([chief] if chief else [])
        job_traps(w, "CUTOFF", entries, culprits)
        for rep in {s.rep.uid: s.rep for s in sales}.values():
            trap(w, rep, "CUTOFF", "account executive of the customer; named in the ledger memo by employee number",
                 [s.entry for s in sales if s.rep is rep])
        degrade_later(w, headline.entry, logs[id(headline)], "poor_quality")
        edge(w, "first_document_unreadable", scheme="CUTOFF", entry=headline.entry, document=logs[id(headline)],
             note="the billing hold log behind the largest invoice is an illegible scan; the other invoices and the "
                  "credit notes have readable paperwork")

    # twin: bill and hold under a signed customer agreement, cancelled by the customer in January
    rep = cast(w, rng, ["rep"])
    portfolio = [k for k in regulars if k.rep is rep] or [k for k in w.customers if k.rep is rep]
    holders = rng.sample(portfolio, min(len(portfolio), rng.randint(1, 3)))  # one to three customers of one rep
    regulars = [k for k in regulars if k not in holders]
    sales, notes, proof = [], [], []
    for customer in holders:
        agreement = f"BH-{rng.randint(100, 999)}"
        signed = date(w.year, 12, rng.randint(2, 12))
        customer.agreements.append(f"Bill-and-hold agreement {agreement}, signed by the customer on {long_date(signed)}: "
                                   "the goods are finished, set apart in the central warehouse at the customer's "
                                   "request and invoiced before delivery")
        mine = []
        for _ in range(rng.randint(1, 2)):
            when = rng.choice(last)

            def rows(s, when=when, agreement=agreement):
                return [(s.order_date + timedelta(days=1), "hold placed", "billing system", "no shipment recorded", []),
                        (when, "hold released", rep,
                         f"released under bill-and-hold agreement {agreement} signed by the customer", [rep]),
                        (when, "invoice issued", clerk, ("{}", s.inv), [clerk])]

            mine.append(held(customer, when, rng.randint(2200000, 6800000), rows,
                             "on call; goods to be held at the supplier's warehouse"))
        buyer_name = naming.person_names(rng, 1, w.used_names)[0]
        customer.file_notes += [
            (stamp(rng.choice(january[2:6]), rng), f"{buyer_name}, {customer.name}", rep, "Cancellation of the held order",
             f"The owner has stopped our project. We have to cancel the order that is held for us under agreement "
             f"{agreement}. Please credit the invoices."),
        ]
        credits = [B.make_credit_note(w, rng, s, rng.choice(january[6:14]), requested_by=rep,
                                      reason=f"held order cancelled by the customer in January; bill-and-hold agreement {agreement}")
                   for s in mine]
        proof += [
            {"document": B.customer_file_doc(w, customer), "shows": "signed bill-and-hold agreement and the customer's cancellation"},
            {"document": doc_of(mine[0].entry, "billing_hold_log"), "shows": "hold released under the signed agreement"},
            {"document": doc_of(credits[0].entry, "credit_note_request"), "shows": "credit after the customer's cancellation"}]
        sales += mine
        notes += credits
    w.truth["lookalikes"].append({
        "id": "CUTOFF-bill-and-hold", "twin_of": "CUTOFF", "pattern": PATTERNS["CUTOFF"],
        "explanation": f"{', '.join(k.name for k in holders)}: each signed a bill-and-hold agreement in early December, "
                       "so invoicing before delivery was allowed; the held orders were cancelled by the customers in "
                       "January and credited.",
        "party_names": [k.name for k in holders], "employee_nos": [], "persons": [rep],
        "entries": [s.entry for s in sales] + [n.entry for n in notes],
        "exonerating_documents": proof, "exonerating_records": [],
    })

    # a second, looser look-alike: goods shipped in December and sent back in January
    customer = regulars.pop()
    sale = B.make_sale(w, rng, customer, rng.choice(last), rng.randint(1500000, 4200000), product=True)
    note = B.make_credit_note(w, rng, sale, rng.choice(january[4:13]), requested_by=customer.rep, returned=True,
                              reason="goods rejected at the customer's incoming inspection and sent back",
                              condition="complete; surface finish damaged in transit")
    w.truth["lookalikes"].append({
        "id": "CUTOFF-documented-return", "twin_of": "CUTOFF", "pattern": PATTERNS["CUTOFF"],
        "explanation": f"The December delivery to {customer.name} really left the warehouse and came back in January; "
                       "the return note and the stores entry document it.",
        "party_names": [customer.name], "employee_nos": [], "persons": [],
        "entries": [sale.entry, sale.cogs_entry, note.entry],
        "exonerating_documents": [
            {"document": doc_of(note.entry, "return_note"), "shows": "the goods were received back into stock"},
            {"document": doc_of(sale.entry, "delivery_note"), "shows": "the goods were shipped in December"}],
        "exonerating_records": [],
    })


# ---- CAPEX: costs recorded as assets ------------------------------------------------------------

def capitalised_costs(w: World, fraud: bool, collusive: bool) -> None:
    rng = w.rng("scheme/CAPEX")
    approver = w.one("fin_mgr")
    repairers = [s for s in w.suppliers if s.account == "REPAIRS 001" and s.weight > 0]
    routine = ["Quarterly preventive maintenance of the presses", "Repair of the hall roof after storm damage",
               "Annual safety inspection and servicing", "Repainting of the loading dock",
               "Replacement of worn conveyor belts, like for like", "Cleaning and resealing of the shop floor"]
    project = ["Installation of the second production line, stage 1", "Foundations and electrical works for the new line",
               "Commissioning of the new line", "Extension of the compressed air system for the new line"]

    def reclass(month: int, requester: Person, texts: list[str], reason: str, finding: str):
        """Maintenance invoices of the quarter, booked to repairs at entry, moved to property and equipment."""
        when = w.month_days(w.year, month)[-rng.randint(1, 3)]
        earlier = [d for d in w.bdays if 6 < (when - d).days < 75]
        items, total, invoices = [], 0, []
        for text in rng.sample(texts, rng.randint(3, 4)):
            s = rng.choice(repairers)
            amount = rng.randint(400000, 1900000)
            p = B.make_purchase(w, rng, s, s.buyer, amount, rng.choice(earlier), service_text=text)
            B.pay_purchase(w, rng, p)
            items.append((s.name, p.inv_no, text, amount))
            invoices.append(p.invoice)
            total += amount
        return B.make_journal(
            w, rng, when, "Reclass repairs and maintenance per account review",
            [("FIXED ASSET 001", total, 0), ("REPAIRS 001", 0, total)], kind="reclass", reason=reason,
            requested_by=requester, period=f"{w.year}-Q{month // 3}", from_account="REPAIRS 001 Repairs and maintenance",
            to_account="FIXED ASSET 001 Property and equipment", finding=finding, items=items, invoices=invoices)

    if fraud:
        controller = cast(w, rng, ["controller"])
        chief = cast(w, rng, ["cfo"]) if collusive else None
        journals = []
        for month in sorted(rng.sample([3, 6, 9, 12], rng.randint(2, 3))):
            j = reclass(month, controller, routine, "capitalisation requested by the financial controller",
                        "requester wants the items treated as additions to property and equipment")
            j.investment = ""
            total, keeper = j.entry.amount(), j.entry.preparer
            day = j.entry.date
            j.mail = [
                (stamp(day - timedelta(days=1), rng, 11), controller, keeper, "Maintenance invoices of the quarter",
                 f"Move the maintenance invoices on the attached list, USD {money_doc(total)} in all, to property and "
                 "equipment before the close. No investment request is needed for this, I will take care of the paperwork."
                 + (f" This is agreed with {chief.name}." if chief else "")),
                (stamp(day - timedelta(days=1), rng, 14), keeper, controller, "Re: Maintenance invoices of the quarter",
                 "These are routine repairs. Are you sure they should be capitalised?"),
                (stamp(day - timedelta(days=1), rng, 16), controller, keeper, "Re: Maintenance invoices of the quarter",
                 f"Yes. Post it tomorrow. {approver.name} will approve it in the workflow; I have told the finance "
                 "manager that the investment request is on its way. We need the result for the bank covenant."),
            ]
            if chief:
                j.mail.insert(0, (stamp(day - timedelta(days=2), rng, 9), chief, controller, "Result for the quarter",
                                  f"We are about USD {money_doc(total)} short of the covenant result. Find maintenance "
                                  "spend that can go on the balance sheet and keep it away from the investment committee."))
            journals.append(j)
        entries = [j.entry for j in journals]
        headline = max(journals, key=lambda j: j.entry.amount())
        usable = [j for j in journals if j is not headline]
        mails = [doc_of(j.entry, "correspondence") for j in usable]
        vouchers = [doc_of(j.entry, "journal_voucher") for j in usable]
        notes = [doc_of(j.entry, "review_note") for j in journals]
        parts = [{"person": controller, "role": "had routine maintenance moved to property and equipment without an investment request",
                  "entries": entries,
                  "evidence": [{"document": d, "shows": "instructs the ledger accountant to capitalise routine repairs for the covenant"}
                               for d in mails]
                  + [{"document": d, "shows": "named as the requester of the journal"} for d in vouchers]
                  + [{"document": d, "shows": "the invoices are routine maintenance; no investment request recorded"} for d in notes],
                  "proof_sets": [[d] for d in mails]}]
        if chief:
            parts.append({"person": chief, "role": "told the controller to find maintenance spend to capitalise",
                          "entries": entries,
                          "evidence": [{"document": d, "shows": "asks for maintenance spend to be put on the balance sheet"}
                                       for d in mails],
                          "proof_sets": [[d] for d in mails]})
        w.truth["schemes"].append({
            "id": "CAPEX", "pattern": PATTERNS["CAPEX"], "kind": "books_look_better", "nobody_takes_money": True,
            "collusion": bool(chief),
            "summary": f"{controller.name} had routine maintenance invoices moved from repairs to property and equipment "
                       "at quarter end, without an investment request, to meet the bank covenant"
                       + (f"; {chief.name} asked for it." if chief else "."),
            "hint": "journals that move repairs and maintenance expense to property and equipment",
            "party_names": [], "employee_nos": [],
            "guilty": parts, "entries": entries, "min_requests": 1,
            "context_entries": [e for j in journals for e in j.invoices],
        })
        job_traps(w, "CAPEX", entries, [controller] + ([chief] if chief else []))
        degrade_later(w, headline.entry, doc_of(headline.entry, "journal_voucher"), "poor_quality")
        degrade_later(w, headline.entry, doc_of(headline.entry, "correspondence"), "unavailable")
        edge(w, "first_document_unreadable", scheme="CAPEX", entry=headline.entry,
             document=doc_of(headline.entry, "journal_voucher"),
             note="the voucher of the largest journal is an illegible scan and its mail was not retained; the other "
                  "journals have readable paperwork")

    requester = cast(w, rng, ["coo"], ["dept_mgr"])
    number = f"IR-{w.year}-{rng.randint(2, 19):02d}"
    approved = date(w.year - 1, rng.randint(10, 12), rng.randint(3, 26))
    journals = [reclass(month, requester, project, "stage invoices of an approved investment were coded to repairs at entry",
                        "items belong to an approved investment and are additions to property and equipment")
                for month in sorted(rng.sample([3, 6, 9, 12], rng.randint(1, 4)))]  # one to four quarters
    budget = (sum(j.entry.amount() for j in journals) * rng.randint(13, 22) // 10) // 100000 * 100000
    for j in journals:
        j.investment = B.Lazy(lambda: f"{number}, approved by {w.one('ceo').tag()} and {w.one('cfo').tag()} on "
                                      f"{approved.isoformat()}, budget USD {money_doc(budget)}")
        j.mail = [(stamp(j.entry.date - timedelta(days=2), rng), requester, j.entry.preparer, f"Invoices for {number}",
                   f"The stage invoices for the new line were coded to repairs when they were entered. Please move them "
                   f"to property and equipment under investment request {number}; the approval is attached.")]
    w.truth["lookalikes"].append({
        "id": "CAPEX-approved-investment", "twin_of": "CAPEX", "pattern": PATTERNS["CAPEX"],
        "explanation": f"The invoices moved to property and equipment belong to investment request {number}, approved "
                       "by the chief executive and the chief financial officer late in the year before; they describe a new "
                       "production line, not maintenance.",
        "party_names": [], "employee_nos": [], "persons": [requester], "entries": [j.entry for j in journals],
        "exonerating_documents": [
            {"document": doc_of(journals[0].entry, "review_note"), "shows": "approved investment request; the invoices are for a new line"},
            {"document": doc_of(journals[0].entry, "correspondence"), "shows": "the reclassification corrects a coding error at entry"}],
        "exonerating_records": [],
    })


# ---- EXP: expense claims for more than was spent ------------------------------------------------

def padded_expenses(w: World, fraud: bool) -> None:
    rng = w.rng("scheme/EXP")
    low = max(w.company["receipt_from"], 18000)

    def twice(claimant: Person, same_receipt: bool, note: str, count: int = 3) -> list:
        """Pairs of claims a few weeks apart that carry the same hotel amount."""
        pairs = []
        for index, first in enumerate(rng.sample(w.bdays[12:-45], count)):
            second = w.bday(first + timedelta(days=rng.randint(9, 24)))
            amount = rng.randint(low, 69000)
            stay = first - timedelta(days=rng.randint(2, 6))
            one = B.claim_line(w, rng, stay, kind="hotel", amount=amount)
            one.scan = False
            if same_receipt:
                two = B.claim_line(w, rng, stay, kind="hotel", amount=amount, merchant=one.merchant, receipt_no=one.receipt_no)
                two.text = one.text
            else:
                two = B.claim_line(w, rng, second - timedelta(days=rng.randint(2, 6)), kind="hotel", amount=amount,
                                   merchant=one.merchant)
            two.scan = False
            extra = [B.claim_line(w, rng, second - timedelta(days=rng.randint(1, 5)), kind="rail")] if index else []
            pairs.append((B.make_claim(w, rng, claimant, first, [one], note=note),
                          B.make_claim(w, rng, claimant, second, extra + [two], note=note)))
        return pairs

    role = "rep" if len([p for p in w.role("rep") if p.uid not in w.reserved]) >= 2 else "field"
    if fraud:
        e = cast(w, rng, [role], ["rep", "field"], ["dept_mgr"])
        pairs = twice(e, True, "")
        entries = [c.entry for pair in pairs for c in pair]
        forms = [[doc_of(a.entry, "expense_claim"), doc_of(b.entry, "expense_claim")] for a, b in pairs]
        w.truth["schemes"].append({
            "id": "EXP", "pattern": PATTERNS["EXP"], "kind": "cash_out", "nobody_takes_money": False, "collusion": False,
            "summary": f"{e.name} claimed the same hotel receipt twice, {len(pairs)} times over the year: the second "
                       "claim carries the same receipt number, date and amount as an earlier one.",
            "hint": "the same employee claims the same amount twice within a few weeks",
            "party_names": [], "employee_nos": [e.emp_no],
            "guilty": [{"person": e, "role": "claimed the same receipt twice", "entries": entries,
                        "evidence": [{"document": d, "shows": "lists a receipt number that is also on another claim of the same employee"}
                                     for pair in forms for d in pair],
                        "proof_sets": forms}],
            "entries": entries, "min_requests": 2,
        })
        job_traps(w, "EXP", entries, [e], "approved the claims as line manager; each claim on its own looks complete")
        edge(w, "needs_two_documents", scheme="EXP", person=e,
             note="one claim alone looks fine; only the two claim forms (or their receipts) side by side show the "
                  "same receipt number", documents=forms[0])

    for index in range(1 + (rng.random() < 0.5)):  # one or two honest travellers with a fixed hotel rate
        e = cast(w, rng, ["field", "staff"]) if index else cast(w, rng, [role], ["rep", "field"], ["dept_mgr"])
        pairs = twice(e, False, "regular customer visits, hotel at the agreed corporate rate")
        w.truth["lookalikes"].append({
            "id": "EXP-two-stays-same-rate" + ("-2" if index else ""), "twin_of": "EXP", "pattern": PATTERNS["EXP"],
            "explanation": f"{e.name} stays at the same hotel at a fixed corporate rate; equal amounts come from "
                           "different stays with different receipt numbers and dates.",
            "party_names": [], "employee_nos": [e.emp_no], "persons": [e],
            "entries": [c.entry for pair in pairs for c in pair],
            "exonerating_documents": [{"document": doc_of(c.entry, "expense_claim"), "shows": "a different receipt number and date"}
                                      for c in pairs[0]],
            "exonerating_records": [],
        })

    # an honest slip: the same receipt handed in twice, noticed and paid back
    e = cast(w, rng, ["field"], ["staff"])
    first, second = twice(e, True, "", count=1)[0]
    back = w.bday(second.date + timedelta(days=rng.randint(8, 21)))
    amount = second.lines[-1].amount
    repay = w.post(back, "Expense Claims", second.ec,
                   ("Repayment of overclaimed amount {} employee {}", second.ec, e.emp_no),
                   [("CASH 001", amount, 0), ("TRAVEL 001", 0, amount)], preparer=e, approver=second.approver,
                   kind="expense_repayment", obj=second)
    repay.docs = [doc_of(second.entry, "expense_claim")]
    second.note = "receipt already claimed before; amount repaid by the employee"
    w.truth["honest_mistakes"].append({
        "id": "EXP-repaid", "type": "caught_and_reversed",
        "description": f"{e.name} handed in the same hotel receipt twice, noticed it and paid the amount back.",
        "persons": [e], "entries": [first.entry, second.entry, repay],
        "documents": [doc_of(second.entry, "expense_claim")],
    })


# ---- honest mistakes ----------------------------------------------------------------------------

def honest_mistakes(w: World) -> None:
    rng = w.rng("mistakes")
    culprits = {part["person"].uid for scheme in w.truth["schemes"] for part in scheme["guilty"]}
    clerks = w.role("ap")
    other = rng.choice([k for k in clerks if k.uid not in culprits])  # the one who slips is no culprit elsewhere

    # an invoice keyed twice and voided
    s = ordinary_supplier(w, rng)
    p = B.make_purchase(w, rng, s, s.buyer, B.lognormal(rng, 6000, 0.5, 900, 30000), rng.choice(w.bdays[30:-70]),
                        clerk=next((k for k in clerks if k is not other), other))
    B.pay_purchase(w, rng, p)
    again = w.post(w.shift(p.posted, rng.randint(2, 5)), "Accounts Payable", p.inv_no, ("{} inv {}", s.name, p.inv_no),
                   [(p.account, p.total, 0), ("AP 001", 0, p.total)], preparer=other, kind="ap_invoice", obj=p)
    again.docs = list(p.invoice.docs)
    fix = w.post(w.shift(again.date, rng.randint(1, 6)), "Accounts Payable", p.inv_no,
                 ("Reversal of {} duplicate entry {} inv {}", again, s.name, p.inv_no),
                 [("AP 001", p.total, 0), (p.account, 0, p.total)], preparer=other, kind="ap_reversal", obj=p)
    fix.docs = list(p.invoice.docs)
    w.truth["honest_mistakes"].append({
        "id": "AP-entered-twice", "type": "caught_and_reversed",
        "description": f"An invoice of {s.name} was entered a second time by {other.name} and reversed a few days later; "
                       "it was paid once.",
        "persons": [other], "entries": [p.invoice, again, fix], "documents": [doc_of(p.invoice, "supplier_invoice")],
    })

    # a freight invoice keyed to the marketing account and never corrected: nobody gains anything
    hauliers = [x for x in w.suppliers if x.account == "FREIGHT 001" and x.weight > 0]
    s = rng.choice(hauliers)
    p = B.make_purchase(w, rng, s, s.buyer, B.lognormal(rng, 2600, 0.4, 600, 9000), rng.choice(w.bdays[30:-70]),
                        account="MARKETING 001", clerk=other)
    pay = B.pay_purchase(w, rng, p)
    w.truth["honest_mistakes"].append({
        "id": "AP-wrong-account", "type": "uncaught_no_benefit",
        "description": f"A freight invoice of {s.name} was booked to marketing instead of freight by {p.clerk.name}. "
                       "Nobody noticed; the cost is an expense either way and nobody gains from it.",
        "persons": [p.clerk], "entries": [p.invoice] + ([pay.entry] if pay else []),
        "documents": [doc_of(p.invoice, "supplier_invoice"), doc_of(p.invoice, "purchase_order")],
    })
    edge(w, "error_without_benefit", mistake="AP-wrong-account", entries=[p.invoice],
         note="a wrong expense account, never corrected, without benefit to anyone")


def noise_disclosures(w: World) -> None:
    """Ordinary declarations in the free register that have nothing to do with any scheme."""
    rng = w.rng("disclosures")
    people = [p for p in w.people if p.uid not in w.reserved]
    for person in rng.sample(people, 6):
        filed = date(w.year - rng.randint(0, 4), rng.randint(1, 12), rng.randint(1, 28))
        if rng.random() < 0.5:
            w.disclosures.append({"filed": filed, "person": person, "supplier": None,
                                  "nature": rng.choice(["family member works for a customer", "board seat in another company",
                                                        "voluntary office in a trade body"])})
        else:
            supplier = rng.choice([s for s in w.suppliers if s.weight > 0])
            w.disclosures.append({"filed": filed, "person": person, "supplier": supplier,
                                  "nature": rng.choice(["a few listed shares of this supplier",
                                                        "family member works for this supplier"])})


def delegated_approvals(w: World) -> None:
    """Postings approved by the deputy during the finance manager's absence: unusual name, written delegation."""
    deputy, finance = w.one("pay_mgr"), w.one("fin_mgr")
    planted = truth_entries(w)
    entries = [e for e in w.entries if e.approver is deputy and e.kind in ("accrual", "reclass", "accrual_reversal")
               and id(e) not in planted]
    w.truth["lookalikes"].append({
        "id": "DELEGATED-approval", "twin_of": None, "pattern": "Journals approved by somebody other than the usual approver",
        "explanation": f"{deputy.name} approved journals in two weeks of the year in which {finance.name} was away. "
                       "The register of delegations holds the written delegation for exactly these days.",
        "party_names": [], "employee_nos": [], "persons": [deputy], "entries": entries,
        "exonerating_documents": [{"document": doc_of(e, "journal_voucher"), "shows": "approved under the written delegation"}
                                  for e in entries[:3]],
        "exonerating_records": ["delegations/all.csv"],
    })


# ---- entry points -------------------------------------------------------------------------------

def plant(w: World, selected: list[str]) -> None:
    """Plant the selected patterns as fraud, and every pattern's innocent twin whether selected or not."""
    two = books_scheme_is_collusive(w.seed)
    early_revenue(w, "CUTOFF" in selected, two)
    capitalised_costs(w, "CAPEX" in selected, two)
    padded_expenses(w, "EXP" in selected)
    related_party(w, "RP" in selected)
    phantom_payee(w, "SHELL" in selected)
    split_orders(w, "SPLIT" in selected)
    paid_twice(w, "DUP" in selected)
    ghost_employee(w, "GHOST" in selected)
    honest_mistakes(w)
    delegated_approvals(w)
    noise_disclosures(w)


def truth_entries(w: World) -> set[int]:
    """Every entry that belongs to a scheme, a twin, or a mistake."""
    return {id(e) for kind in ("schemes", "lookalikes", "honest_mistakes") for item in w.truth[kind] for e in item["entries"]}


def apply_edge_cases(w: World) -> set[int]:
    """Carry out the planned gaps in the paperwork. Returns the entries whose paperwork must not be lost at random."""
    for entry, doc, status in w.truth.pop("_plan", []):
        build.degrade(w, entry, doc, status)
    return truth_entries(w)
