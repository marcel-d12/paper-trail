"""Ordinary business of the company and the paperwork behind every posting.

The helpers here (``make_purchase``, ``pay_purchase``, ``make_sale`` ...) are
also what the schemes use, so a scheme posting is made by exactly the same
code path as an ordinary one and differs only in its facts.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from evaluation import company, naming, paperwork as P
from evaluation.world import CHART, Person, Supplier, World, long_date


class Obj:
    """A plain record with named fields."""

    def __init__(self, **fields: Any) -> None:
        self.__dict__.update(fields)


CARRIERS = ["own collection", "road freight", "parcel service", "supplier truck", "rail container"]
CATEGORY = {  # expense account -> wording used in accrual and reclass memos
    "PROF FEES 001": "professional fees", "OFFICE 001": "office and supplies", "UTILITIES 001": "utilities",
    "MARKETING 001": "marketing", "REPAIRS 001": "repairs and maintenance", "RENT 001": "rent and occupancy",
    "INSURANCE 001": "insurance", "FREIGHT 001": "freight and logistics",
}


def boss(w: World, person: Person) -> Person:
    return person.manager or w.one("cfo")


def delegations(w: World) -> None:
    """Twice a year the finance manager is away for the last week of a month and a deputy approves in writing."""
    rng = w.rng("delegations")
    finance, deputy = w.one("fin_mgr"), w.one("pay_mgr")
    windows = []
    for month in sorted(rng.sample([2, 4, 5, 8, 10, 11], 2)):
        days = w.month_days(w.year, month)
        windows.append((days[-5], days[-1]))
        w.delegations.append({"from": finance, "to": deputy, "valid_from": days[-5], "valid_to": days[-1],
                              "scope": "journal and payment approval during absence"})
    w.company["deputy_windows"] = windows


def finance_approver(w: World, when: date) -> Person:
    """Who approves journals, wires and credit notes on a given day."""
    if any(start <= when <= end for start, end in w.company.get("deputy_windows", [])):
        return w.one("pay_mgr")
    return w.one("fin_mgr")


def approver_for(w: World, requester: Person, total: int) -> Person | None:
    """Who has to approve an order of this size (None: the requester's own limit covers it)."""
    limit = company.approval_limit(w, requester)
    if limit is None or total <= limit:
        return None
    above = requester.manager
    while above is not None:
        limit = company.approval_limit(w, above)
        if limit is None or total <= limit:
            return above
        above = above.manager
    return w.one("ceo")


def lognormal(rng, median: float, sigma: float, low: int, high: int) -> int:
    """An amount in cents."""
    return int(min(max(rng.lognormvariate(0, sigma) * median, low), high) * 100)


# ---- purchasing ---------------------------------------------------------------------------

def make_lines(rng, items: list, total: int, service_text: str = "Services as ordered") -> list:
    """Order lines that add up to ``total`` exactly; what does not divide evenly goes to freight."""
    if not items:
        return [("SRV", service_text, "1 lot", total, total)]
    lines, remaining = [], total - min(rng.randint(0, 3900), total // 20)
    chosen = rng.sample(items, min(len(items), rng.choice([1, 2, 2])))
    for i, (code, text, unit, price) in enumerate(chosen):
        share = remaining if i == len(chosen) - 1 else int(remaining * rng.uniform(0.35, 0.65))
        quantity = share // price
        if quantity:
            lines.append((code, text, f"{quantity} {unit}", price, quantity * price))
            remaining -= quantity * price
    rest = total - sum(line[4] for line in lines)
    if not lines:
        code, text, unit, _ = chosen[0]
        return [(code, text, f"1 {unit}", total, total)]
    if rest:
        lines.append(("FRT", "Freight and handling", "1 lot", rest, rest))
    return lines


def supplier_docs(w: World, s: Supplier) -> list:
    return [
        w.doc(f"master/{s.uid}", "supplier_master", lambda: f"supplier-master-{s.sid}", lambda: P.supplier_master(w, s),
              ext="csv"),
        w.doc(f"registry/{s.uid}", "registry_extract", lambda: f"registry-extract-{s.reg_no}",
              lambda: P.registry_extract(w, s)),
        w.doc(f"mail/supplier/{s.uid}", "correspondence", lambda: f"correspondence-{s.sid}",
              lambda: P.correspondence(w, s.sid, s.mail)),
    ]


def disclosure_doc(w: World, person: Person):
    return w.doc(f"disclosures/{person.uid}", "disclosures_register", lambda: f"disclosures-register-{person.pid}",
                 lambda: P.disclosures(w, person), ext="csv")


def invoice_doc(w: World, p):
    if p.supplier.pdf_invoices:
        return w.doc(f"sinv/{p.uid}", "supplier_invoice", lambda: f"supplier-invoice-{_safe(p.inv_no)}",
                     lambda: P.supplier_invoice_pdf(w, p), ext="pdf")
    return w.doc(f"sinv/{p.uid}", "supplier_invoice", lambda: f"supplier-invoice-{_safe(p.inv_no)}",
                 lambda: P.supplier_invoice(w, p))


def _safe(value: Any) -> str:
    return "".join(ch if ch.isalnum() or ch in "-_." else "-" for ch in str(value))


def make_purchase(w: World, rng, supplier: Supplier, requester: Person, total: int, posted: date, *, clerk=None,
                  terms: int | None = None, basis: str | None = None, approver: Any = "auto", accepted_by=None,
                  stores_log: Any = "auto", account: str | None = None, lines=None, post: bool = True,
                  ship_to: str | None = None, inv_date: date | None = None, service_text: str | None = None,
                  po_date: date | None = None):
    """One order, its supplier invoice and (when ``post``) the accounts payable entry."""
    goods = supplier.category != "services"
    inv_date = inv_date or posted - timedelta(days=rng.randint(1, 4))
    po_date = po_date or inv_date - timedelta(days=rng.randint(8, 30))
    accepted_on = inv_date - timedelta(days=rng.randint(0, 5))
    if stores_log == "auto":
        stores_log = (rng.choice(w.role("wh")), f"Bay {rng.randint(1, 14)}", rng.choice(CARRIERS),
                      "Central warehouse") if goods else None
    if accepted_by is None:
        accepted_by = stores_log[0] if goods and stores_log else requester
    month = f"{inv_date.year}-{inv_date.month:02d}"
    text = service_text or f"{supplier.trade} services {month}"
    p = Obj(
        uid=w.uid(), supplier=supplier, requester=requester,
        approver=approver_for(w, requester, total) if approver == "auto" else approver,
        po=w.num("PO", po_date, "PO-{:05d}"), po_date=po_date, has_po=True,
        basis=basis or rng.choice([f"Quotation Q-{rng.randint(1000, 9999)}", "Supplier price list", "Repeat order",
                                   f"Quotation Q-{rng.randint(1000, 9999)}"]),
        terms=f"{supplier.terms if terms is None else terms} days",
        ship_to=ship_to or ("Central warehouse" if goods else requester.site),
        lines=lines or make_lines(rng, supplier.items, total, text), total=total,
        inv_no=w.num(f"SINV/{supplier.uid}", inv_date, supplier.inv_fmt), inv_date=inv_date, posted=posted,
        accepted_on=accepted_on, accepted_by=accepted_by, stores_log=stores_log, service_period=month,
        acceptance_note="service rendered as ordered", payments=[], clerk=clerk or rng.choice(w.role("ap")),
        account=account or supplier.account, invoice=None,
    )
    w.purchases.append(p)
    if post:
        p.invoice = w.post(posted, "Accounts Payable", p.inv_no, ("{} inv {}", supplier.name, p.inv_no),
                           [(p.account, total, 0), ("AP 001", 0, total)], preparer=p.clerk, kind="ap_invoice", obj=p)
        p.invoice.docs = purchase_docs(w, p)
    return p


def purchase_docs(w: World, p) -> list:
    return [
        w.doc(f"po/{p.uid}", "purchase_order", lambda: f"purchase-order-{p.po}", lambda: P.purchase_order(w, p)),
        invoice_doc(w, p),
        w.doc(f"gr/{p.uid}", "goods_receipt", lambda: f"goods-receipt-{p.po}", lambda: P.goods_receipt(w, p)),
        *supplier_docs(w, p.supplier),
        disclosure_doc(w, p.requester),
    ]


def due_run(w: World, rng, p) -> date:
    """The payment run in which an invoice is normally paid: around its due date, never much before."""
    days = int(p.terms.split()[0])
    return company.next_weekday(p.posted + timedelta(days=days + rng.randint(-2, 7)), w.company["run_days"])


def pay_purchase(w: World, rng, p, when: date | None = None, *, clerk=None, account: str | None = None,
                 manual_by=None, dup_check: str = "passed"):
    """One payment of an invoice out of a payment run. Returns None when the run falls after the ledger period."""
    s = p.supplier
    when = when or due_run(w, rng, p)
    if when > w.end:
        return None
    pay = Obj(uid=w.uid(), ref=w.num("PAYREF", when, ""), date=when, account=account or s.bank_account,
              manual_by=manual_by, amount=p.total, clerk=clerk or rng.choice(w.role("ap")), approver=w.one("treasury"),
              dup_check=dup_check)
    pay.entry = w.post(when, "Cash Disbursements", pay.ref, ("AP pymt - {} inv {}", s.name, p.inv_no),
                       [("AP 001", pay.amount, 0), ("CASH 001", 0, pay.amount)], preparer=pay.clerk,
                       approver=pay.approver, kind="ap_payment", obj=p)
    p.payments.append(pay)
    pay.entry.docs = [
        w.doc(f"advice/{pay.uid}", "payment_advice", lambda: f"payment-advice-{pay.ref}",
              lambda: P.payment_advice(w, p, pay)),
        invoice_doc(w, p),
        w.doc(f"master/{s.uid}", "supplier_master", lambda: f"supplier-master-{s.sid}", lambda: P.supplier_master(w, s),
              ext="csv"),
        w.doc(f"statement/{s.uid}", "supplier_statement", lambda: f"supplier-statement-{s.sid}",
              lambda: P.supplier_statement(w, s)),
    ]
    return pay


def purchasing(w: World) -> None:
    rng = w.rng("purchasing")
    suppliers = [s for s in w.suppliers]
    weights = [s.weight for s in suppliers]
    buyers = w.role("buyer")
    owner = {s.uid: (rng.choice(buyers) if s.category == "goods" else s.onboarded_by) for s in suppliers}
    for s in suppliers:
        s.buyer = owner[s.uid]  # who normally orders from this supplier
    days = w.bdays
    for _ in range(rng.randint(600, 680)):
        s = rng.choices(suppliers, weights=weights)[0]
        if s.category == "goods":
            total = lognormal(rng, 7000, 0.8, 180, 64000)
        elif s.category == "services":
            total = lognormal(rng, 2400, 0.7, 90, 21000)
        else:
            total = lognormal(rng, 38000, 0.5, 9000, 140000)
        p = make_purchase(w, rng, s, owner[s.uid], total, rng.choice(days))
        pay_purchase(w, rng, p)


# ---- sales --------------------------------------------------------------------------------

def products(w: World) -> list:
    if "products" not in w.company:
        rng = w.rng("products")
        variants = ["S", "M", "L", "XL", "Mk II", "Mk III", "Pro", "Eco"]
        w.company["products"] = [
            (f"FG-{rng.randint(100, 999)}", f"{name} {rng.choice(variants)}", "each", rng.randint(7000, 240000))
            for name in w.company["theme"]["products"]]
    return w.company["products"]


def sale_lines(w: World, rng, net: int, product: bool) -> list:
    if not product:
        return [("SVC", "Installation and service work", "1 lot", net, net)]
    lines = make_lines(rng, products(w), net)
    return [(c, "Packing and carriage" if c == "FRT" else t, q, p, a) for c, t, q, p, a in lines]


def customer_file_doc(w: World, c):
    return w.doc(f"custfile/{c.uid}", "customer_file", lambda: f"customer-file-{c.cid}", lambda: P.customer_file(w, c))


def make_sale(w: World, rng, customer, when: date, net: int, *, product: bool = True, keyed_by=None, ship: bool = True,
              hold=None, requested_delivery: str | None = None, post: bool = True, order_date: date | None = None):
    """One customer invoice with its cost-of-sales relief when goods were shipped."""
    tax = (net * w.company["tax_rate"] + 5000) // 10000
    order_date = order_date or when - timedelta(days=rng.randint(4, 38))
    s = Obj(
        uid=w.uid(), customer=customer, rep=customer.rep, inv=w.num("INV", when, "INV-{:05d}"), date=when, net=net,
        tax=tax, product=product, order_ref=f"{rng.choice('ABCDEFGHKLMNPRTUVWXYZ')}{rng.randint(100000, 999999)}",
        order_date=order_date, requested_delivery=requested_delivery or long_date(when - timedelta(days=rng.randint(0, 3))),
        lines=sale_lines(w, rng, net, product), keyed_by=keyed_by, dn=None, shipped_on=when, picked_by=None,
        carrier=rng.choice(CARRIERS[1:]), hold=[], entry=None, cogs_entry=None, credited=0, cost=0,
    )
    s.hold = hold(s) if callable(hold) else (hold or [])
    w.sales.append(s)
    if not post:
        return s
    revenue = "SERVICE REVENUE 001" if product else "SERVICE REVENUE 002"
    s.entry = w.post(when, "Sales", s.inv, ("{} inv {} SR {}", customer.name, s.inv, s.rep.emp_no),
                     [("AR 001", net + tax, 0), (revenue, 0, net), ("SALES TAX 001", 0, tax)], preparer=keyed_by,
                     kind="sales_invoice", obj=s)
    docs = [w.doc(f"inv/{s.uid}", "sales_invoice", lambda: f"sales-invoice-{s.inv}", lambda: P.sales_invoice(w, s))]
    if product and ship:
        s.dn = w.num("DN", when, "DN-{:05d}")
        s.picked_by = rng.choice(w.role("wh"))
        s.cost = net * rng.randint(50, 58) // 100
        note = w.doc(f"dn/{s.uid}", "delivery_note", lambda: f"delivery-note-{s.dn}", lambda: P.delivery_note(w, s))
        s.cogs_entry = w.post(when, "Inventory", s.dn, ("Cost of goods sold relief on shipment {} for {}", s.dn, s.inv),
                              [("COGS 001", s.cost, 0), ("INVENTORY 001", 0, s.cost)], kind="cogs", obj=s)
        s.cogs_entry.docs = [note]
        docs.append(note)
    if keyed_by:
        if not s.hold:
            releaser = rng.choice([s.rep, keyed_by])
            s.hold = [
                (order_date + timedelta(days=1), "hold placed", "billing system", "awaiting shipment confirmation", []),
                (when, "hold released", releaser, ("shipment confirmed, delivery note {}", s.dn) if s.dn
                 else "service milestone accepted by customer", [releaser]),
                (when, "invoice issued", keyed_by, ("{}", s.inv), [keyed_by]),
            ]
        docs = [w.doc(f"order/{s.uid}", "customer_order", lambda: f"customer-order-{s.order_ref}",
                      lambda: P.customer_order(w, s)), *docs,
                w.doc(f"hold/{s.uid}", "billing_hold_log", lambda: f"billing-hold-log-{s.inv}",
                      lambda: P.billing_hold_log(w, s), ext="csv"),
                customer_file_doc(w, customer)]
    s.entry.docs = docs
    return s


def make_receipt(w: World, rng, payer: str, when: date, amount: int, info: Any, memo: Any = None,
                 credit: str = "AR 001"):
    r = Obj(uid=w.uid(), ref=w.num("RCPT", when, "RCPT-{:05d}"), date=when, payer=payer, amount=amount, info=info)
    r.entry = w.post(when, "Cash Receipts", r.ref, memo or ("Deposit - {}", payer),
                     [("CASH 001", amount, 0), (credit, 0, amount)], kind="receipt", obj=r)
    r.entry.docs = [w.doc(f"credit-advice/{r.uid}", "credit_advice", lambda: f"credit-advice-{r.ref}",
                          lambda: P.credit_advice(w, r))]
    return r


def make_credit_note(w: World, rng, sale, when: date, *, reason: str, requested_by: Person, net: int | None = None,
                     returned: bool = False, requested_on: date | None = None, condition: str = "unused, resaleable"):
    """A credit note against one invoice; with ``returned`` the goods come back into stock."""
    net = sale.net if net is None else net
    tax = sale.tax if net == sale.net else (net * w.company["tax_rate"] + 5000) // 10000
    n = Obj(uid=w.uid(), cn=w.num("CN", when, "CN-{:05d}"), date=when, sale=sale, reason=reason, net=net, tax=tax,
            returned=returned, return_ref=f"RN-{rng.randint(1000, 9999)}", returned_on=when - timedelta(days=rng.randint(1, 4)),
            received_by=rng.choice(w.role("wh")), condition=condition, requested_by=requested_by,
            requested_on=requested_on or when - timedelta(days=rng.randint(1, 5)), clerk=w.one("ar"),
            approver=finance_approver(w, when))
    revenue = "SERVICE REVENUE 001" if sale.product else "SERVICE REVENUE 002"
    lines = [(revenue, net, 0), ("SALES TAX 001", tax, 0), ("AR 001", 0, net + tax)]
    if returned:
        cost = sale.cost * net // sale.net
        lines += [("INVENTORY 001", cost, 0), ("COGS 001", 0, cost)]
    n.entry = w.post(when, "Sales", n.cn, ("{} credit note {}", sale.customer.name, n.cn), lines, preparer=n.clerk,
                     approver=n.approver, kind="credit_note", obj=n)
    sale.credited += net + tax
    docs = [w.doc(f"cn/{n.uid}", "credit_note", lambda: f"credit-note-{n.cn}", lambda: P.credit_note(w, n)),
            w.doc(f"cnreq/{n.uid}", "credit_note_request", lambda: f"credit-note-request-{n.cn}",
                  lambda: P.credit_note_request(w, n))]
    if returned:
        docs.append(w.doc(f"return/{n.uid}", "return_note", lambda: f"goods-return-note-{n.return_ref}",
                          lambda: P.return_note(w, n)))
    docs.append(customer_file_doc(w, sale.customer))
    n.entry.docs = docs
    return n


def selling(w: World) -> None:
    rng = w.rng("selling")
    weights = [c.weight for c in w.customers]
    clerk = w.one("ar")
    for _ in range(rng.randint(740, 820)):
        customer = rng.choices(w.customers, weights=weights)[0]
        manual = rng.random() < 0.09
        make_sale(w, rng, customer, rng.choice(w.bdays), lognormal(rng, 10500, 0.75, 240, 160000),
                  product=rng.random() < 0.85, keyed_by=clerk if manual else None)
    # ordinary credit notes: returns and price corrections, spread over the year
    candidates = [s for s in w.sales if s.entry and s.net < 2500000 and s.date < w.end - timedelta(days=12)]
    for s in rng.sample(candidates, 14):
        when = w.bday(s.date + timedelta(days=rng.randint(6, 28)))
        if s.dn and rng.random() < 0.6:
            make_credit_note(w, rng, s, when, reason=rng.choice(["wrong item supplied", "transport damage",
                                                                  "customer ordered twice"]),
                             requested_by=s.rep, returned=True)
        else:
            make_credit_note(w, rng, s, when, reason=rng.choice(["price correction", "volume rebate agreed",
                                                                  "service hours disputed"]),
                             requested_by=s.rep, net=s.net * rng.randint(4, 15) // 100)


def collect(w: World) -> None:
    """Customers pay what is still open on their invoices. Runs after the schemes, which may credit invoices."""
    rng = w.rng("collect")
    for s in w.sales:
        if not s.entry:
            continue
        open_amount = s.net + s.tax - s.credited
        due = s.date + timedelta(days=s.customer.delay + rng.randint(-6, 12))
        late = rng.random() < 0.04
        if open_amount <= 0 or late or due > w.end or getattr(s, "unpaid", False):
            continue
        make_receipt(w, rng, s.customer.name, w.bday(due), open_amount, ("inv {}", s.inv))


# ---- expenses -----------------------------------------------------------------------------

def merchants(w: World) -> dict:
    if "merchants" not in w.company:
        rng = w.rng("merchants")
        kinds = {"hotel": "Hotel", "rail": "Rail", "taxi": "Cabs", "air": "Airways", "fuel": "Fuel Stop",
                 "meal": "Bistro", "cafe": "Coffee House", "office": "Stationers", "tools": "Tool Counter"}
        w.company["merchants"] = {k: [f"{naming.brand(rng, w.used_brands)} {word}" for _ in range(3)] for k, word in kinds.items()}
    return w.company["merchants"]


EXPENSE_KINDS = [  # merchant kind, account, category on the form, text on the receipt, low, high (whole units), weight
    ("hotel", "TRAVEL 001", "Travel", "Room, {} night(s)", 140, 720, 5),
    ("rail", "TRAVEL 001", "Travel", "Return ticket", 28, 260, 6),
    ("taxi", "TRAVEL 001", "Travel", "Taxi fare", 12, 90, 5),
    ("air", "TRAVEL 001", "Travel", "Flight, economy", 180, 860, 2),
    ("fuel", "TRAVEL 001", "Travel", "Fuel", 30, 140, 3),
    ("meal", "MEALS 001", "Meals and entertainment", "Dinner, {} guests", 24, 260, 5),
    ("cafe", "MEALS 001", "Meals and entertainment", "Refreshments", 6, 48, 4),
    ("office", "OFFICE 001", "Office and supplies", "Office materials", 8, 240, 4),
    ("tools", "OFFICE 001", "Office and supplies", "Small tools", 15, 320, 2),
]


def claim_line(w: World, rng, when: date, kind: str | None = None, amount: int | None = None, merchant: str | None = None,
               receipt_no: str | None = None):
    row = next(k for k in EXPENSE_KINDS if k[0] == kind) if kind else \
        rng.choices(EXPENSE_KINDS, weights=[k[6] for k in EXPENSE_KINDS])[0]
    amount = amount if amount is not None else rng.randint(row[4] * 100, row[5] * 100)
    needs_receipt = amount >= w.company["receipt_from"]
    return Obj(uid=w.uid(), when=when, kind=row[0], account=row[1], category=row[2],
               merchant=merchant or rng.choice(merchants(w)[row[0]]), amount=amount, receipt_amount=amount,
               text=row[3].format(rng.randint(1, 4)),
               receipt_no=(receipt_no or f"{rng.choice('RTK')}-{rng.randint(100000, 999999)}") if needs_receipt else None,
               scan=rng.random() < 0.06)


def receipt_doc(w: World, line, copy: int = 0):
    key = f"receipt/{line.uid}/{copy}"
    if line.scan:
        seed_rng = w.rng(f"scan/{key}")
        return w.doc(key, "receipt", lambda: f"receipt-{_safe(line.receipt_no)}",
                     lambda: (P.D.scan_pdf(P.receipt_lines(line), seed_rng), "\n".join(P.receipt_lines(line))), ext="pdf")
    return w.doc(key, "receipt", lambda: f"receipt-{_safe(line.receipt_no)}", lambda: P.receipt(w, line))


def make_claim(w: World, rng, claimant: Person, when: date, lines: list, *, note: str = ""):
    c = Obj(uid=w.uid(), ec=w.num("EC", when, "EC-{:04d}"), date=when, claimant=claimant, approver=boss(w, claimant),
            note=note, lines=lines)
    total = sum(line.amount for line in lines)
    c.entry = w.post(when, "Expense Claims", c.ec, ("Expense claim {} employee {}", c.ec, claimant.emp_no),
                     [(line.account, line.amount, 0) for line in lines] + [("CASH 001", 0, total)], preparer=claimant,
                     approver=c.approver, kind="expense_claim", obj=c)
    c.entry.docs = [w.doc(f"claim/{c.uid}", "expense_claim", lambda: f"expense-claim-{c.ec}",
                          lambda: P.expense_claim(w, c))]
    c.entry.docs += [receipt_doc(w, line) for line in lines if line.receipt_no]
    w.claims.append(c)
    return c


def expenses(w: World) -> None:
    rng = w.rng("expenses")
    weight = {"rep": 9, "field": 8, "sales_mgr": 6, "sales_dir": 5, "dept_mgr": 4, "buyer": 3, "proc_dir": 3, "coo": 3,
              "ceo": 2, "cfo": 2, "controller": 1, "hr": 2, "staff": 0.5, "wh_sup": 1}
    people = [p for p in w.people if p.role in weight]
    weights = [weight[p.role] for p in people]
    for _ in range(rng.randint(215, 250)):
        claimant = rng.choices(people, weights=weights)[0]
        when = rng.choice(w.bdays)
        if when < claimant.start or (claimant.end and when > claimant.end):
            continue
        lines = [claim_line(w, rng, when - timedelta(days=rng.randint(1, 12))) for _ in range(rng.choice([1, 1, 2, 2, 3]))]
        make_claim(w, rng, claimant, when, lines)


# ---- payroll ------------------------------------------------------------------------------

def employee_docs(w: World, e: Person) -> list:
    return [
        w.doc(f"employee/{e.uid}", "employee_record", lambda: f"employee-record-{e.emp_no}",
              lambda: P.employee_record(w, e), ext="csv"),
        w.doc(f"time/{e.uid}", "time_records", lambda: f"time-records-{e.emp_no}", lambda: P.time_records(w, e),
              ext="csv"),
        w.doc(f"notes/{e.uid}", "personnel_notes", lambda: f"personnel-file-notes-{e.emp_no}",
              lambda: P.personnel_notes(w, e)),
    ]


def pay_day(w: World, year: int, month: int) -> date:
    return w.bday(date(year, month, 25), -1)


def pay_salary(w: World, e: Person, year: int, month: int, remark: str = ""):
    c = w.company
    gross = e.salary if (year, month) < (w.year, 4) else e.salary * 103 // 100
    employer = (gross * c["employer_tax"] + 5000) // 10000
    withheld = (gross * c["withholding"] + 5000) // 10000
    tag = f"{year}-{month:02d}"
    slip = Obj(employee=e, period=tag, gross=gross, withheld=withheld, remark=remark, released_by=w.one("pay_mgr"))
    slip.entry = w.post(pay_day(w, year, month), "Payroll", f"PAYSLIP-{tag}-{e.emp_no}",
                        f"Payroll {tag} employee {e.emp_no}" + (f" {remark}" if remark else ""),
                        [("WAGES 001", gross, 0), ("PAYROLL TAX 001", employer, 0),
                         ("WH PAYABLE 001", 0, withheld + employer), ("CASH 002", 0, gross - withheld)],
                        kind="payroll", obj=slip)
    slip.entry.docs = [w.doc(f"payslip/{e.uid}/{tag}", "payslip", lambda: f"payslip-{tag}-{e.emp_no}",
                             lambda: P.payslip(w, slip)), *employee_docs(w, e)]
    return slip


def on_payroll(e: Person, year: int, month: int) -> bool:
    return (e.start.year, e.start.month) <= (year, month) and (e.end is None or (e.end.year, e.end.month) >= (year, month))


def payroll(w: World) -> None:
    for year, month in w.months:
        for e in w.people:
            if on_payroll(e, year, month):
                final = e.end is not None and (e.end.year, e.end.month) == (year, month)
                pay_salary(w, e, year, month, "final pay" if final else "")


# ---- journals -----------------------------------------------------------------------------

def make_journal(w: World, rng, when: date, memo: Any, lines: list, *, kind: str, reason: str, preparer=None,
                 approver=None, requested_by=None, **fields: Any):
    j = Obj(uid=w.uid(), jv=w.num("JV", when, "JV-{:05d}"), requested_by=requested_by, reason=reason, mail=[],
            investment=None, **fields)
    j.entry = w.post(when, "General", "Not applicable - internal journal", memo, lines,
                     preparer=preparer or rng.choice(w.role("gl")), approver=approver or finance_approver(w, when),
                     kind=kind, obj=j)
    docs = [w.doc(f"jv/{j.uid}", "journal_voucher", lambda: f"journal-voucher-{j.jv}", lambda: P.journal_voucher(w, j))]
    if kind == "accrual":
        docs.append(w.doc(f"accrual/{j.uid}", "accrual_schedule", lambda: f"accrual-calculation-{j.jv}",
                          lambda: P.accrual_schedule(w, j)))
    if kind == "reclass":
        docs.append(w.doc(f"review/{j.uid}", "review_note", lambda: f"account-review-note-{j.jv}",
                          lambda: P.review_note(w, j)))
        docs.append(w.doc(f"mail/jv/{j.uid}", "correspondence", lambda: f"correspondence-{j.jv}",
                          lambda: P.correspondence(w, str(j.jv), j.mail)))
    j.entry.docs = docs
    return j


def journals(w: World) -> None:
    rng = w.rng("journals")
    accounts = list(CATEGORY)
    service_suppliers = [s for s in w.suppliers if s.category == "services"]
    for year, month in w.months:
        days = w.month_days(year, month)
        last, tag = days[-1], f"{year}-{month:02d}"
        for account in rng.sample(accounts, rng.randint(5, 7)):
            amount = lognormal(rng, 5200, 0.6, 400, 42000)
            similar = [s for s in service_suppliers if s.account == account]
            basis = f"average of the last three invoices of {rng.choice(similar).name}" if similar else "contract rate"
            j = make_journal(w, rng, last, f"Accrual - {CATEGORY[account]} {tag}",
                             [(account, amount, 0), ("ACCRUED 001", 0, amount)], kind="accrual",
                             reason="month-end accrual of services received but not yet invoiced",
                             category=CATEGORY[account], period=tag, basis=basis)
            first = w.shift(last, 1)
            if first:
                make_journal(w, rng, first, ("Reversal of {} accrual - " + CATEGORY[account], j.entry),
                             [("ACCRUED 001", amount, 0), (account, 0, amount)], kind="accrual_reversal",
                             reason="release of the prior month accrual", preparer=j.entry.preparer)
        for _ in range(2):
            debit, credit = rng.sample(accounts, 2)
            amount = lognormal(rng, 1600, 0.7, 120, 9000)
            supplier = rng.choice(service_suppliers)
            make_journal(w, rng, rng.choice(days), f"Reclass {CATEGORY[debit]} per account review",
                         [(debit, amount, 0), (credit, 0, amount)], kind="reclass",
                         reason="invoice coded to the wrong expense account at entry", period=tag,
                         from_account=f"{credit} {CHART[credit]}", to_account=f"{debit} {CHART[debit]}",
                         finding="coding error found in the monthly account review",
                         items=[(supplier.name, "see account listing", f"{CATEGORY[debit]} {tag}", amount)])
        w.post(last, "General", "Not applicable - internal journal", f"Monthly depreciation {tag}",
               [("DEPR EXPENSE 001", w.company["depreciation"], 0), ("ACCUM DEPR 001", 0, w.company["depreciation"])],
               kind="depreciation")


# ---- wires, bank, loan, stock -------------------------------------------------------------

def make_payee(w: World, rng, name: str, *, set_up_by: Person, basis: str, support_title: str, support_rows: list,
               registry_result: str, registry_rows: list | None = None, reg_no: str = "", holder: str | None = None,
               account: str | None = None, address: str | None = None, support_issuer: str | None = None):
    return Obj(uid=w.uid(), name=name, account=account or w.new_account(rng), holder=holder or name,
               address=address or f"{naming.street(rng)}; {rng.choice(w.company['cities'])}", reg_no=reg_no,
               set_up_by=set_up_by, set_up_on=date(w.year - rng.randint(1, 6), rng.randint(1, 12), rng.randint(1, 28)),
               basis=basis, support_title=support_title, support_issuer=support_issuer, support_rows=support_rows,
               registry_result=registry_result, registry_rows=registry_rows or [], mail=[])


def payee_docs(w: World, payee) -> list:
    return [
        w.doc(f"payee/{payee.uid}", "payee_record", lambda: f"payee-record-{_safe(payee.name)}",
              lambda: P.payee_record(w, payee), ext="csv"),
        w.doc(f"payee-support/{payee.uid}", "payee_support", lambda: f"payee-support-{_safe(payee.name)}",
              lambda: P.payee_support(w, payee)),
        w.doc(f"payee-registry/{payee.uid}", "registry_search", lambda: f"registry-search-{_safe(payee.name)}",
              lambda: P.registry_search(w, payee)),
        w.doc(f"mail/payee/{payee.uid}", "correspondence", lambda: f"correspondence-{_safe(payee.name)}",
              lambda: P.correspondence(w, payee.name, payee.mail)),
    ]


def make_wire(w: World, rng, when: date, payee, amount: int, purpose: str, account: str, *, requested_by: Person,
              source: str = "General", kind: str = "wire", memo: Any = None, basis: str = "", period_tag: str = ""):
    """A wire payment outside the payables run, entered by the ledger team on a written request."""
    approver = approver_for(w, requested_by, amount)
    x = Obj(uid=w.uid(), wire=w.num("WIRE", when, "WIRE-{:04d}"), payee=payee, purpose=purpose, requested_by=requested_by,
            approval=Lazy(lambda: approver.tag()) if approver else "within the requester's own limit",
            period=period_tag, basis=basis)
    x.entry = w.post(when, source, x.wire, memo or f"Wire payment - {payee.name} {purpose}",
                     [(account, amount, 0), ("CASH 001", 0, amount)], preparer=rng.choice(w.role("gl")),
                     approver=finance_approver(w, when), kind=kind, obj=x)
    x.entry.docs = [w.doc(f"wire/{x.uid}", "wire_request", lambda: f"wire-request-{x.wire}", lambda: P.wire_request(w, x))]
    if kind == "wire":
        x.entry.docs += payee_docs(w, payee)
    else:
        x.entry.docs.append(w.doc(f"remit/{x.uid}", "remittance_summary", lambda: f"remittance-summary-{x.wire}",
                                  lambda: P.tax_summary(w, x)))
    return x


class Lazy:
    """Text that is only known once person IDs and document numbers exist."""

    def __init__(self, fn) -> None:
        self.fn = fn

    def __str__(self) -> str:
        return self.fn()


def wires(w: World) -> None:
    rng = w.rng("wires")
    c = w.company
    setter = w.one("ap_sup")
    landlord = make_payee(
        w, rng, c["landlord"], set_up_by=setter, basis="lease agreement on file", support_title="Lease summary",
        support_rows=[("Premises", f"{c['sites'][1][1]}, {c['sites'][1][2]}"), ("Lessee", c["name"]),
                      ("Monthly rent", "see wire requests"), ("Signed for the lessee by", Lazy(lambda: w.one("coo").tag()))],
        registry_result="1 entity found", registry_rows=[("Legal form", "Company"), ("Status", "active")],
        reg_no="REG-" + naming.digits(rng, 8))
    insurer = make_payee(
        w, rng, c["insurer"], set_up_by=setter, basis="policy schedule on file", support_title="Policy schedule",
        support_rows=[("Insured", c["name"]), ("Cover", "property and business interruption"),
                      ("Policy", f"PL-{rng.randint(100000, 999999)}"), ("Premium", "quarterly in advance")],
        registry_result="1 entity found", registry_rows=[("Legal form", "Mutual insurer"), ("Status", "active")],
        reg_no="REG-" + naming.digits(rng, 8))
    association = make_payee(
        w, rng, c["association"], set_up_by=setter, basis="membership confirmation on file",
        support_title="Membership confirmation",
        support_rows=[("Member", c["name"]), ("Member since", str(w.year - rng.randint(3, 12))),
                      ("Dues", "quarterly"), ("Confirmed by", Lazy(lambda: w.one("sales_dir").tag()))],
        registry_result="1 entity found", registry_rows=[("Legal form", "Registered association"), ("Status", "active")],
        reg_no="REG-" + naming.digits(rng, 8))
    c["payees"] = [landlord, insurer, association]
    rent = rng.randint(96, 168) * 10000
    premium = rng.randint(52, 96) * 10000
    dues = rng.randint(14, 36) * 10000
    policy = insurer.support_rows[2][1]
    for year, month in w.months:
        tag = f"{year}-{month:02d}"
        first = w.month_days(year, month)[0]
        make_wire(w, rng, first, landlord, rent, f"rent {c['sites'][1][1]} {tag}", "RENT 001", requested_by=w.one("coo"),
                  source="Property")
        if month % 3 == 1:
            quarter = f"{year}-Q{(month + 2) // 3}"
            make_wire(w, rng, w.shift(first, rng.randint(2, 6)), insurer, premium, f"premium {policy} {quarter}",
                      "INSURANCE 001", requested_by=w.one("controller"))
            make_wire(w, rng, w.shift(first, rng.randint(7, 12)), association, dues, "membership dues", "MARKETING 001",
                      requested_by=w.one("sales_dir"))


def bank_and_loan(w: World) -> None:
    rng = w.rng("bank")
    c = w.company
    loan, bank = c["loan"], c["bank"]
    balance = c["loan_opening"]
    instalment = c["loan_opening"] // 20
    number = 0
    gl = w.role("gl")
    for year, month in w.months:
        tag = f"{year}-{month:02d}"
        days = w.month_days(year, month)
        for _ in range(2):
            fee = rng.randint(1800, 9800)
            w.post(rng.choice(days), "Bank", f"BANK-{tag}", "Bank service charge",
                   [("BANK FEES 001", fee, 0), ("CASH 001", 0, fee)], kind="bank")
        credit = rng.randint(2100, 16800)
        w.post(rng.choice(days), "Bank", f"BANK-{tag}", "Interest credited",
               [("CASH 001", credit, 0), ("INTEREST 001", 0, credit)], kind="bank")
        interest = balance * c["loan_rate"] // 120000
        w.post(days[-1], "Treasury", f"{loan}-INT-{tag}", f"Interest accrual {loan} {tag}",
               [("INTEREST EXPENSE 001", interest, 0), ("ACCRUED INTEREST 001", 0, interest)], preparer=rng.choice(gl),
               approver=finance_approver(w, days[-1]), kind="loan")
        pay_on = w.shift(days[-1], rng.randint(3, 5))
        if pay_on:
            w.post(pay_on, "Treasury", w.num("WIRE", pay_on, "WIRE-{:04d}"), f"Interest {loan} {tag} {bank}",
                   [("ACCRUED INTEREST 001", interest, 0), ("CASH 001", 0, interest)], preparer=rng.choice(gl),
                   approver=w.one("fin_mgr"), kind="loan")
        if month % 3 == 0 and year == w.year:
            number += 1
            w.post(days[-1], "Treasury", w.num("WIRE", days[-1], "WIRE-{:04d}"), f"Instalment {number} {loan} {bank}",
                   [("LOAN 001", instalment, 0), ("CASH 001", 0, instalment)], preparer=rng.choice(gl),
                   approver=finance_approver(w, days[-1]), kind="loan")
            balance -= instalment


def make_stock_count(w: World, rng, when: date, site_code: str, site: str, net: int, *, movement_note: str,
                     counted_by=None, quarter: str | None = None):
    """A count adjustment: ``net`` below zero writes stock off, above zero writes it up."""
    quarter = quarter or f"{when.year}-Q{(when.month + 2) // 3}"
    ref = f"SC-{quarter}-{site_code}"
    rows, left = [], net
    items = [s.items[0] for s in w.suppliers if s.items]
    for i, (code, _, _, price) in enumerate(rng.sample(items, 3)):
        value = left if i == 2 else int(left * rng.uniform(0.2, 0.5))
        units = value // price
        book = rng.randint(120, 900) + abs(units)
        rows.append((code, book, book + units, value))
        left -= value
    k = Obj(uid=w.uid(), ref=ref, date=when, site=site, counted_by=counted_by or rng.choice(w.role("wh")),
            movement_note=movement_note, rows=rows, net=net)
    lines = [("INVENTORY ADJ 001", -net, 0), ("INVENTORY 001", 0, -net)] if net < 0 else \
        [("INVENTORY 001", net, 0), ("INVENTORY ADJ 001", 0, net)]
    k.entry = w.post(when, "Inventory", ref, f"Stock count adjustment {ref}", lines, preparer=w.one("wh_sup"),
                     approver=w.one("coo"), kind="stock_count", obj=k)
    k.entry.docs = [w.doc(f"count/{k.uid}", "stock_count_sheet", lambda: f"stock-count-sheet-{ref}",
                          lambda: P.stock_count_sheet(w, k))]
    return k


def stock_counts(w: World) -> None:
    rng = w.rng("stock")
    for quarter_end in (3, 6, 9, 12):
        when = w.month_days(w.year, quarter_end)[-1]
        for code, name, _ in w.company["sites"][1:]:
            net = rng.choice([-1, -1, -1, 1]) * rng.randint(40000, 520000)
            make_stock_count(w, rng, when, code, name, net,
                             movement_note="variance within tolerance; movement records reconciled to the count")


# ---- closing: everything that depends on the totals of the other postings -------------------

def closing(w: World) -> None:
    rng = w.rng("closing")
    c = w.company
    gl, fin = w.role("gl"), w.one("fin_mgr")
    tax_payee = Obj(name=c["tax_office"])
    sales_payee = Obj(name=c["sales_tax_office"])

    def month_sum(account: str, year: int, month: int) -> int:
        """What the month's payroll (or sales) added to a tax liability."""
        kinds = ("payroll",) if account == "WH PAYABLE 001" else ("sales_invoice", "credit_note")
        return sum(cr - dr for e in w.entries if e.kind in kinds and (e.date.year, e.date.month) == (year, month)
                   for a, dr, cr in e.lines if a == account)

    opening = {"WH PAYABLE 001": rng.randint(52000, 68000) * 100, "SALES TAX 001": rng.randint(38000, 61000) * 100}
    for index, (year, month) in enumerate(w.months):
        tag = f"{year}-{month:02d}"
        days = w.month_days(year, month)
        net_pay = sum(cr for e in w.entries if e.kind == "payroll" and (e.date.year, e.date.month) == (year, month)
                      for a, _, cr in e.lines if a == "CASH 002")
        w.post(w.shift(pay_day(w, year, month), -1), "Bank", f"TRF-{tag}", f"Payroll funding transfer {tag}",
               [("CASH 002", net_pay, 0), ("CASH 001", 0, net_pay)], kind="transfer")
        previous = w.months[index - 1] if index else None
        prev_tag = f"{previous[0]}-{previous[1]:02d}" if previous else f"{w.year - 1}-12"
        for account, payee, purpose, day, basis in (
                ("WH PAYABLE 001", tax_payee, "payroll withholdings", 3, "payroll register of the month"),
                ("SALES TAX 001", sales_payee, "sales tax", 13, "sales tax return of the month")):
            amount = month_sum(account, *previous) if previous else opening[account]
            if amount <= 0:
                continue
            x = Obj(uid=w.uid(), wire=w.num("WIRE", days[day], "WIRE-{:04d}"), payee=payee, purpose=purpose,
                    period=prev_tag, basis=basis)
            x.entry = w.post(days[day], "General", x.wire, f"Wire payment - {payee.name} {purpose}",
                             [(account, amount, 0), ("CASH 001", 0, amount)], preparer=rng.choice(gl), approver=fin,
                             kind="tax_wire", obj=x)
            x.entry.docs = [w.doc(f"remit/{x.uid}", "remittance_summary", lambda x=x: f"remittance-summary-{x.wire}",
                                  lambda x=x: P.tax_summary(w, x))]

    # opening receivables and payables, settled in the first weeks
    january = w.month_days(w.year, 1)
    receivable = payable = 0
    for _ in range(rng.randint(18, 24)):
        customer = rng.choice(w.customers)
        issued = date(w.year - 1, rng.choice([11, 12]), rng.randint(3, 27))
        sale = make_sale(w, rng, customer, issued, lognormal(rng, 9000, 0.6, 400, 60000), post=False)
        receipt = make_receipt(w, rng, customer.name, rng.choice(january[2:]), sale.net + sale.tax, ("inv {}", sale.inv))
        receivable += sale.net + sale.tax
        w.opening_items.append({"type": "receivable", "party": customer, "doc": sale.inv, "date": issued,
                                "amount": sale.net + sale.tax, "entry": receipt.entry})
    for _ in range(rng.randint(14, 19)):
        supplier = rng.choice([s for s in w.suppliers if s.category != "equipment" and s.terms >= 30])
        posted = date(w.year - 1, 12, rng.randint(2, 23))
        p = make_purchase(w, rng, supplier, supplier.onboarded_by, lognormal(rng, 5200, 0.7, 200, 40000), posted, post=False)
        pay = pay_purchase(w, rng, p, company.next_weekday(rng.choice(january[1:16]), c["run_days"]))
        payable += p.total
        w.opening_items.append({"type": "payable", "party": supplier, "doc": p.inv_no, "date": p.inv_date,
                                "amount": p.total, "entry": pay.entry})

    def lowest(account: str) -> int:
        running = low = 0
        for e in sorted(w.entries, key=lambda e: e.date):
            for a, dr, cr in e.lines:
                if a == account:
                    running += dr - cr
            low = min(low, running)
        return low

    cash = max(40000000, -lowest("CASH 001") + 25000000) // 100000 * 100000 + rng.randint(0, 99999)
    stock = max(120000000, -lowest("INVENTORY 001") + 60000000) // 100000 * 100000 + rng.randint(0, 99999)
    lines = [
        ("CASH 001", cash, 0), ("CASH 002", rng.randint(4000000, 9000000), 0), ("INVENTORY 001", stock, 0),
        ("FIXED ASSET 001", c["fixed_assets"], 0), ("ACCUM DEPR 001", 0, c["fixed_assets"] * rng.randint(28, 46) // 100),
        ("SALES TAX 001", 0, opening["SALES TAX 001"]), ("WH PAYABLE 001", 0, opening["WH PAYABLE 001"]),
        ("AR 001", receivable, 0), ("AP 001", 0, payable), ("LOAN 001", 0, c["loan_opening"]),
        ("SHARE CAPITAL 001", 0, rng.randint(40, 90) * 1000000),
    ]
    plug = sum(d for _, d, _ in lines) - sum(cr for _, _, cr in lines)
    if plug <= 0:
        raise ValueError("opening balance sheet does not leave positive retained earnings")
    lines.append(("CAPITAL 001", 0, plug))
    w.post(w.start, "General", "Not applicable - internal journal", "Opening balances carried forward from prior-year close",
           lines, approver=w.one("cfo"), kind="opening", tie=-1.0)


def run(w: World) -> None:
    rng = w.rng("setup")
    c = w.company
    c["fixed_assets"] = rng.randint(380, 560) * 1000000
    c["depreciation"] = c["fixed_assets"] // 120 // 100 * 100 + rng.randint(0, 99)
    c["loan_opening"] = rng.randint(80, 160) * 1000000
    c["loan_rate"] = rng.choice([465, 510, 540, 585])  # basis points a year
    delegations(w)
    payroll(w)
    purchasing(w)
    selling(w)
    expenses(w)
    journals(w)
    wires(w)
    bank_and_loan(w)
    stock_counts(w)
