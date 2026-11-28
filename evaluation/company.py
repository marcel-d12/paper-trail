"""The company itself: who works there, who it buys from and sells to, and its rules."""

from __future__ import annotations

from datetime import date, timedelta

from evaluation import naming
from evaluation.world import Customer, Person, Supplier, World

# role code, title, department, head count, monthly salary in whole currency units
ROLES = [
    ("ceo", "Chief executive officer", "Management", 1, 15200),
    ("cfo", "Chief financial officer", "Finance", 1, 12400),
    ("coo", "Operations director", "Operations", 1, 11300),
    ("controller", "Financial controller", "Finance", 1, 9100),
    ("fin_mgr", "Finance manager", "Finance", 1, 7600),
    ("gl", "General ledger accountant", "Finance", 2, 4900),
    ("ap_sup", "Accounts payable supervisor", "Finance", 1, 5600),
    ("ap", "Accounts payable specialist", "Finance", 2, 4200),
    ("ar", "Accounts receivable specialist", "Finance", 1, 4250),
    ("treasury", "Treasury manager", "Finance", 1, 7500),
    ("pay_mgr", "Payroll manager", "People", 1, 6100),
    ("pay", "Payroll administrator", "People", 1, 4150),
    ("hr", "HR business partner", "People", 1, 5050),
    ("proc_dir", "Procurement director", "Procurement", 1, 9000),
    ("buyer", "Buyer", "Procurement", 3, 4800),
    ("wh_sup", "Stores supervisor", "Stores", 1, 4650),
    ("wh", "Stores operative", "Stores", 2, 3400),
    ("sales_dir", "Sales director", "Sales", 1, 10100),
    ("sales_mgr", "Regional sales manager", "Sales", 1, 7100),
    ("rep", "Account executive", "Sales", 3, 5000),
    ("dept_mgr", "Department manager", "", 3, 7000),
    ("field", "Field service technician", "Field service", 2, 4300),
]
MANAGER_OF = {
    "cfo": "ceo", "coo": "ceo", "sales_dir": "ceo", "controller": "cfo", "treasury": "cfo", "fin_mgr": "controller",
    "pay_mgr": "controller", "gl": "fin_mgr", "ap_sup": "fin_mgr", "ar": "fin_mgr", "ap": "ap_sup", "pay": "pay_mgr",
    "hr": "coo", "proc_dir": "coo", "buyer": "proc_dir", "wh_sup": "coo", "wh": "wh_sup", "sales_mgr": "sales_dir",
    "rep": "sales_mgr", "dept_mgr": "coo",
}
DEPARTMENTS = {  # department of a department manager -> titles of the staff there
    "Assembly": ["Assembly technician", "Line operator", "Test technician"],
    "Machining": ["CNC machinist", "Toolmaker", "Welder"],
    "Design office": ["Design engineer", "Draughtsman", "Production planner"],
}
RIGHTS = {
    "ap": ["edit payment bank details", "enter supplier invoices", "override duplicate check", "release payment runs"],
    "ap_sup": ["enter supplier invoices", "file supplier bank notice", "maintain supplier master",
               "override duplicate check", "set up one-time payees"],
    "ar": ["issue credit notes", "release billing hold"],
    "buyer": ["accept goods and services", "raise purchase orders", "request supplier onboarding"],
    "ceo": [], "cfo": [],
    "controller": ["post manual journals", "request wire payments"],
    "coo": ["request wire payments"],
    "dept_mgr": ["accept goods and services", "raise purchase orders", "request supplier onboarding",
                 "request wire payments"],
    "field": [],
    "fin_mgr": ["approve manual journals", "post manual journals"],
    "gl": ["post manual journals"],
    "hr": ["create employee record", "set leave date"],
    "pay": ["change payroll status", "create employee record", "edit payroll bank details", "run payroll"],
    "pay_mgr": ["change payroll status", "edit payroll bank details", "run payroll"],
    "proc_dir": ["raise purchase orders", "request wire payments"],
    "rep": ["release billing hold"],
    "sales_dir": ["release billing hold", "request wire payments"],
    "sales_mgr": ["release billing hold", "request wire payments"],
    "staff": [],
    "treasury": ["release payment runs", "set up one-time payees"],
    "wh": ["accept goods and services"],
    "wh_sup": ["accept goods and services", "post stock count adjustments", "request supplier onboarding"],
}
COMMON_RIGHTS = ["register own expense account", "submit expense claims"]


def build(w: World) -> None:
    rng = w.rng("company")
    theme = rng.choice(naming.THEMES)
    stem = naming.brand(rng, w.used_brands)
    city_list = naming.cities(rng, 9)
    limits = {
        "buyer": rng.choice([4000, 5000, 6000, 7500]) * 100,
        "dept_mgr": rng.choice([10000, 12000, 15000]) * 100,
        "ap_sup": 10000 * 100,
        "wh_sup": rng.choice([4000, 5000]) * 100,
        "sales_mgr": rng.choice([25000, 30000]) * 100,
        "fin_mgr": rng.choice([50000, 60000]) * 100,
        "pay_mgr": 50000 * 100,
    }
    for role in ("coo", "controller", "treasury", "proc_dir", "sales_dir"):
        limits[role] = rng.choice([200000, 250000]) * 100
    w.company = {
        "name": f"{stem} {theme['word']}, Inc.",
        "stem": stem,
        "code": stem[:2].upper() + str(rng.randint(10, 89)),
        "address": naming.street(rng),
        "city": city_list[0],
        "reg_no": "REG-" + naming.digits(rng, 8),
        "theme": theme,
        "cities": city_list,
        "sites": [("HQ", "Headquarters", city_list[0]), ("P1", f"{city_list[1].split()[0]} works", city_list[1]),
                  ("W1", "Central warehouse", city_list[1])],
        "limits": limits,
        "tax_rate": rng.choice([550, 600, 625, 700, 725, 775]),  # sales tax in basis points
        "employer_tax": rng.choice([690, 720, 745, 780]),  # basis points of gross pay
        "withholding": rng.choice([1900, 2050, 2200, 2350]),
        "expense_second_approval": rng.choice([400, 500, 600]) * 100,
        "receipt_from": rng.choice([50, 60, 75]) * 100,
        "run_days": rng.choice([(1, 3), (0, 2), (2, 4), (1, 4)]),  # weekdays of the payment runs
        "bank": f"{naming.brand(rng, w.used_brands)} Commercial Bank",
        "tax_office": rng.choice(["Central Revenue Office", "National Tax Collection Agency", "Treasury Receipts Office"]),
        "sales_tax_office": rng.choice(["Provincial Sales Tax Board", "Regional Duties Office", "County Excise Bureau"]),
        "registrar": f"Commercial Register, Province of {naming.brand(rng, w.used_brands)}",
        "landlord": f"{naming.brand(rng, w.used_brands)} Estates {rng.choice(naming.LEGAL_FORMS)}",
        "insurer": f"{naming.brand(rng, w.used_brands)} Mutual Assurance",
        "association": f"{naming.brand(rng, w.used_brands)} Industry Association",
        "loan": f"FAC-{rng.randint(11, 49)}",
    }
    _staff(w)
    _suppliers(w)
    _customers(w)


def _staff(w: World) -> None:
    rng = w.rng("staff")
    c = w.company
    slots: list[tuple[str, str, str, int]] = []
    departments = list(DEPARTMENTS)
    for code, title, department, count, salary in ROLES:
        for i in range(count):
            slots.append((code, title, department or departments[i % len(departments)], salary))
    for i in range(rng.randint(15, 24)):
        department = departments[i % len(departments)]
        slots.append(("staff", rng.choice(DEPARTMENTS[department]), department, rng.randint(3500, 4700)))
    names = naming.person_names(rng, len(slots), w.used_names)
    for (code, title, department, salary), name in zip(slots, names):
        emp_no = new_emp_no(w, rng)
        site = "Headquarters" if department in ("Management", "Finance", "People", "Sales", "Procurement", "Operations") \
            else "Central warehouse" if department == "Stores" else c["sites"][1][1]
        w.people.append(Person(
            uid=w.uid(), emp_no=emp_no, name=name, role=code, title=title, department=department, site=site,
            manager=None, account=w.new_account(rng), salary=int(salary * rng.uniform(0.94, 1.08)) * 100,
            start=date(w.year - rng.randint(1, 14), rng.randint(1, 12), rng.randint(1, 28)),
            hiring_request=f"HR-{rng.randint(1000, 9999)}",
        ))
    by_role = lambda code: [p for p in w.people if p.role == code]
    for p in w.people:
        if p.role in MANAGER_OF:
            p.manager = by_role(MANAGER_OF[p.role])[0]
        elif p.role in ("staff", "field"):
            heads = [m for m in by_role("dept_mgr") if m.department == p.department] or by_role("dept_mgr")
            p.manager = heads[0] if p.role == "staff" else rng.choice(by_role("dept_mgr"))
    hr = by_role("hr")[0]
    for p in w.people:
        p.created_by = hr
    # two people joined during the year, two left: ordinary movement on the payroll
    movers = rng.sample(by_role("staff"), 4)
    movers[0].start = date(w.year, rng.randint(2, 5), rng.choice([1, 15]))
    movers[1].start = date(w.year, rng.randint(6, 9), rng.choice([1, 15]))
    movers[2].end = date(w.year, rng.randint(4, 7), rng.choice([15, 28]))
    movers[3].end = date(w.year, rng.randint(8, 11), rng.choice([15, 28]))


def new_emp_no(w: World, rng) -> str:
    taken = {p.emp_no for p in w.people}
    while True:
        emp_no = naming.digits(rng, 6)
        if emp_no not in taken:
            return emp_no


def _outside_person(w: World, rng) -> str:
    return naming.person_names(rng, 1, w.used_names)[0]


def new_supplier(w: World, rng, category: str, trade: str, account: str, onboarded_by: Person, terms: int = 30,
                 weight: float = 1.0) -> Supplier:
    c = w.company
    name = f"{naming.brand(rng, w.used_brands)} {trade} {rng.choice(naming.LEGAL_FORMS)}"
    incorporated = date(w.year - rng.randint(4, 30), rng.randint(1, 12), rng.randint(1, 28))
    owner_a, owner_b = _outside_person(w, rng), _outside_person(w, rng)
    members = [(owner_a, "60 percent", incorporated), (owner_b, "40 percent", incorporated)] if rng.random() < 0.6 \
        else [(owner_a, "100 percent", incorporated)]
    s = Supplier(
        uid=w.uid(), name=name, category=category, trade=trade, account=account,
        city=rng.choice(c["cities"]), address=naming.street(rng), reg_no="REG-" + naming.digits(rng, 8),
        bank_account=w.new_account(rng), terms=terms,
        onboarded_on=date(w.year - rng.randint(1, 9), rng.randint(1, 12), rng.randint(1, 28)), onboarded_by=onboarded_by,
        inv_fmt=rng.choice(["R-{:06d}", "{:05d}/" + str(w.year % 100), "F{:07d}", "INV{:06d}", "B-{:06d}", "{:06d}",
                            "RE{:05d}", "S{:06d}-A"]),
        members=members, officers=[(owner_a, "managing director", incorporated)], incorporated=incorporated,
        weight=weight, delivery_terms=rng.choice(["DAP buyer site", "FCA supplier works", "DDP buyer site"]),
    )
    if category != "services":
        nouns = ["lot", "set", "kit", "batch", "pack"]
        grades = ["Type A", "Type B", "Grade 2", "Series M", "No. 4", "Standard", "Heavy duty", "Compact"]
        prefix = f"K{rng.randint(100, 999)}"
        for i in range(rng.randint(2, 4)):
            s.items.append((f"{prefix}-{i + 1:02d}", f"{trade} {rng.choice(nouns)} {rng.choice(grades)}",
                            rng.choice(["each", "each", "kg", "m", "box"]), rng.randint(180, 9800)))
    w.suppliers.append(s)
    w.series[f"SINV/{s.uid}"] = (rng.randint(1200, 640000), 1, rng.choice([3, 9, 40, 160]))
    return s


def _suppliers(w: World) -> None:
    rng = w.rng("suppliers")
    theme = w.company["theme"]
    buyers = w.role("buyer")
    requesters = w.role("dept_mgr") + [w.one("proc_dir")]
    pick_terms = lambda: rng.choices([30, 45, 60, 21], weights=[70, 15, 5, 10])[0]
    for trade in theme["goods"]:
        new_supplier(w, rng, "goods", trade, "INVENTORY 001", rng.choice(buyers), pick_terms(), rng.paretovariate(1.3))
    for trade in rng.sample(theme["goods"], 6):
        new_supplier(w, rng, "goods", trade, "INVENTORY 001", rng.choice(buyers), pick_terms(), rng.paretovariate(1.3))
    for trade, account in naming.SERVICE_TRADES:
        new_supplier(w, rng, "services", trade, account, rng.choice(requesters), pick_terms(), rng.uniform(0.4, 1.6))
    for trade in rng.sample(naming.EQUIPMENT_TRADES, 3):
        new_supplier(w, rng, "equipment", trade, "FIXED ASSET 001", rng.choice(w.role("dept_mgr")), pick_terms(), 0.12)
    for s in rng.sample([s for s in w.suppliers if s.category == "goods"], 2):
        s.pdf_invoices = True


def _customers(w: World) -> None:
    rng = w.rng("customers")
    c = w.company
    reps = w.role("rep")
    for i in range(rng.randint(40, 52)):
        w.customers.append(Customer(
            uid=w.uid(),
            name=f"{naming.brand(rng, w.used_brands)} {rng.choice(c['theme']['customers'])} {rng.choice(naming.LEGAL_FORMS)}",
            city=rng.choice(c["cities"]), address=naming.street(rng), rep=reps[i % len(reps)],
            weight=rng.paretovariate(1.15), delay=rng.randint(24, 52),
        ))


def approval_limit(w: World, person: Person) -> int | None:
    """Approval limit in cents; None means unlimited; 0 means no authority."""
    if person.role in ("ceo", "cfo"):
        return None
    return w.company["limits"].get(person.role, 0)


def next_weekday(d: date, weekdays: tuple[int, ...]) -> date:
    while d.weekday() not in weekdays:
        d += timedelta(days=1)
    return d
