"""What each kind of document looks like. Pure rendering: every function turns business objects into text or bytes.

The same functions render ordinary paperwork and the paperwork of the schemes,
so the layout of a document never tells which of the two it belongs to.
"""

from __future__ import annotations

from datetime import date, timedelta

from evaluation import documents as D
from evaluation.world import CHART, World, long_date, money_doc, month_date, resolve

NONE = "None recorded"


def _company_head(w: World) -> list[str]:
    c = w.company
    return D.letterhead(c["name"], [c["address"], c["city"], c["reg_no"]])


def _meta(w: World, title: str, number: str, filter_: str | None = None) -> list[tuple[str, str]]:
    meta = [("Record", title), ("Source", w.company["name"]), ("Number", number)]
    if filter_ is not None:
        meta += [("Filter", filter_), ("Page", "1"), ("Further pages", "no")]
    return meta


def _messages(mail: list) -> list[str]:
    """Mails or file notes: (sent, sender, recipient, subject, text); people are printed with their person ID."""
    party = lambda who: who if isinstance(who, str) else who.tag()
    out: list[str] = []
    for sent, sender, to, subject, text in sorted(mail, key=lambda m: m[0]):
        out += D.message(sent, party(sender), party(to), resolve(subject), resolve(text))
    return out


def _approved(w: World, person) -> str:
    """Approval line of the finance workflow; a deputy signs under the written delegation."""
    usual = w.one("fin_mgr")
    return person.tag() if person is usual else f"{person.tag()}, under the written delegation of {usual.tag()}"


def _lines_table(lines) -> list[str]:
    return D.table(["Item", "Description", "Quantity", "Unit price", "Amount"],
                   [(item, text, qty, money_doc(price), money_doc(amount)) for item, text, qty, price, amount in lines],
                   right=(3, 4))


# ---- purchasing ---------------------------------------------------------------------------

def purchase_order(w: World, p) -> str:
    s = p.supplier
    approved = p.approver.tag() if p.approver else "within the requester's own limit"
    return D.page(f"Purchase order {p.po}", [
        *_company_head(w),
        *D.h1("Purchase order", f"No. {p.po} · Order date {long_date(p.po_date)}"),
        *D.kv([("Supplier ID", s.sid), ("Supplier", s.name), ("Category", s.category),
               ("Requested by", p.requester.tag()), ("Approved by", approved), ("Basis", p.basis),
               ("Payment terms", p.terms), ("Delivery terms", s.delivery_terms), ("Ship to", p.ship_to)]),
        *_lines_table(p.lines),
        *D.kv([("Order total", "USD " + money_doc(p.total))]),
    ])


def _invoice_rows(w: World, p) -> list[tuple[str, str]]:
    return [("Bill to", w.company["name"]), ("Purchase order", str(p.po) if p.has_po else NONE),
            ("Payment terms", p.terms), ("Remit to account", p.supplier.bank_account)]


def supplier_invoice(w: World, p) -> str:
    s = p.supplier
    return D.page(f"Invoice {p.inv_no}", [
        *D.letterhead(s.name, [s.address, s.city, s.reg_no]),
        *D.h1("Invoice", f"No. {p.inv_no} · Date {p.inv_date.isoformat()}"),
        *D.kv(_invoice_rows(w, p)),
        *_lines_table(p.lines),
        *D.kv([("Total due", "USD " + money_doc(p.total))]),
    ])


def supplier_invoice_pdf(w: World, p) -> tuple[bytes, str]:
    s = p.supplier
    lines = [s.name, s.address, s.city, s.reg_no, "", f"INVOICE  No. {p.inv_no}", f"Date     {p.inv_date.isoformat()}", ""]
    lines += [f"{k:<18}{v}" for k, v in _invoice_rows(w, p)]
    lines += ["", f"{'Item':<10}{'Description':<34}{'Quantity':<12}{'Unit price':>11}{'Amount':>13}"]
    for item, text, qty, price, amount in p.lines:
        lines.append(f"{item:<10}{text[:33]:<34}{qty:<12}{money_doc(price):>11}{money_doc(amount):>13}")
    lines += ["", f"{'Total due':<56}USD {money_doc(p.total):>13}", "", D.FOOTER]
    return D.text_pdf(lines), "\n".join(lines)


def goods_receipt(w: World, p) -> str:
    s = p.supplier
    goods = s.category != "services"
    title = "Goods receipt and stores log extract" if goods else "Service acceptance record"
    body = [
        *_company_head(w),
        *D.h1(title, f"Purchase order {p.po}" if p.has_po else f"Invoice {p.inv_no}"),
        *D.kv([("Accepted on", long_date(p.accepted_on)), ("Supplier", s.name), ("Category", s.category),
               ("Accepted by", p.accepted_by.tag())]),
    ]
    if goods:
        log = p.stores_log
        row = (log[0].tag(), log[1], log[2], log[3]) if log else (NONE, "-", "-", "-")
        body += [*D.h2("Stores log entry"), *D.table(["Logged by", "Bay", "Carrier", "Site"], [row])]
        items = [(item, text, qty) for item, text, qty, _, _ in p.lines if item != "FRT"] if log else [(NONE, "-", "-")]
        body += [*D.h2("Items logged by stores"), *D.table(["Item", "Description", "Quantity"], items)]
    else:
        body += D.kv([("Service period", p.service_period), ("Acceptance note", p.acceptance_note)])
    return D.page(f"{title} {p.po}", body)


def registry_extract(w: World, s) -> str:
    c = w.company
    return D.page(f"Company registry extract {s.reg_no}", [
        *D.letterhead(c["registrar"], ["Official extract"]),
        *D.h1("Company registry extract", f"Registration number {s.reg_no}"),
        *D.kv([("Entity", s.name), ("Legal form", s.legal_form), ("Incorporated on", month_date(s.incorporated)),
               ("Status", s.registry_status), ("Registered address", f"{s.address}; {s.city}")]),
        *D.h2("Members"),
        *D.table(["Name", "Holding", "Since"], [(n, h, month_date(d)) for n, h, d in s.members]),
        *D.h2("Managers and officers"),
        *D.table(["Name", "Role", "Appointed on"], [(n, r, month_date(d)) for n, r, d in s.officers]),
    ])


def supplier_master(w: World, s) -> str:
    return D.record_csv(_meta(w, "Supplier master data", s.sid),
                        ["Supplier ID", "Name", "Remittance account", "Category", "Registry no", "Registered address",
                         "Invoicing address", "Onboarded on", "Onboarded by", "Terms (days)", "Delivery terms"],
                        [[s.sid, s.name, s.bank_account, s.category, s.reg_no, f"{s.address}; {s.city}", "-",
                          s.onboarded_on.isoformat(), s.onboarded_by.tag(), s.terms, s.delivery_terms]])


def disclosure_rows(w: World, person=None) -> list[list[str]]:
    rows = []
    for d in sorted(w.disclosures, key=lambda d: (d["filed"], d["person"].uid)):
        if person is None or d["person"] is person:
            s = d.get("supplier")
            rows.append([d["filed"].isoformat(), d["person"].tag(), s.name if s else "-", s.sid if s else "-", d["nature"]])
    return rows


def disclosures(w: World, person) -> str:
    return D.record_csv(_meta(w, "Register of disclosed outside interests", "Disclosures register", person.pid),
                        ["Filed on", "Employee", "Supplier", "Supplier ID", "Nature"], disclosure_rows(w, person))


def correspondence(w: World, term: str, mail: list) -> str:
    body = [*_company_head(w), *D.h1(f"Correspondence export {term}"),
            *D.kv([("Mail archive search", term), ("Messages found", str(len(mail))), ("Page", "1"),
                   ("Further pages", "no")])]
    body += _messages(mail)
    return D.page(f"Correspondence export {term}", body)


def payment_advice(w: World, p, pay) -> str:
    s = p.supplier
    source = "supplier master record" if not pay.manual_by else f"entered manually by {pay.manual_by.tag()}"
    return D.page(f"Payment advice {pay.ref}", [
        *D.letterhead(w.company["bank"], ["Payments service"]),
        *D.h1("Payment advice", f"Reference {pay.ref} · Value date {pay.date.isoformat()}"),
        *D.kv([("Ordering customer", w.company["name"]), ("Beneficiary", s.name), ("Beneficiary account", pay.account),
               ("Account taken from", source), ("Amount", "USD " + money_doc(pay.amount)),
               ("Remittance information", f"inv {p.inv_no}"), ("Payment run released by", pay.clerk.tag()),
               ("Approved by", pay.approver.tag()), ("Duplicate check", pay.dup_check)]),
    ])


def supplier_statement(w: World, s) -> str:
    """The supplier's own view of our account at the end of the period: what it billed and what it received."""
    rows, balance = [], 0
    events = []
    for p in w.purchases:
        if p.supplier is not s:
            continue
        events.append((p.inv_date, 0, f"Invoice {p.inv_no}", p.total, 0))
        for pay in p.payments:
            if pay.account == s.bank_account:  # money sent elsewhere never reaches the supplier
                events.append((pay.date + timedelta(days=1), 1, f"Payment received, your ref {pay.ref}", 0, pay.amount))
    for when, text, charge, received in s.statement_notes:
        events.append((when, 2, resolve(text), charge, received))
    events.sort(key=lambda e: (e[0], e[1], e[2]))
    for when, _, text, charge, received in events:
        balance += charge - received
        rows.append((when.isoformat(), text, money_doc(charge) if charge else "", money_doc(received) if received else "",
                     money_doc(balance)))
    shown = rows[-14:]
    return D.page(f"Statement of account {s.sid}", [
        *D.letterhead(s.name, [s.address, s.city, s.reg_no]),
        *D.h1("Statement of account", f"Customer {w.company['name']} · as at {(w.end + timedelta(days=12)).isoformat()}"),
        *D.kv([("Entries shown", f"last {len(shown)} of {len(rows)}"), ("Balance due to us", "USD " + money_doc(balance))]),
        *D.table(["Date", "Entry", "Charge", "Received", "Balance"], shown, right=(2, 3, 4)),
    ])


# ---- sales --------------------------------------------------------------------------------

def customer_order(w: World, s) -> str:
    c = s.customer
    return D.page(f"Customer order {s.order_ref}", [
        *D.letterhead(c.name, [c.address, c.city]),
        *D.h1("Purchase order to supplier", f"Order reference {s.order_ref} · Order date {long_date(s.order_date)}"),
        *D.kv([("Supplier", w.company["name"]), ("Requested delivery", s.requested_delivery),
               ("Account executive", s.rep.tag()), ("Ship to", f"{c.address}; {c.city}")]),
        *_lines_table(s.lines),
        *D.kv([("Order value before tax", "USD " + money_doc(s.net))]),
    ])


def sales_invoice(w: World, s) -> str:
    entered = "billing system" if not s.keyed_by else f"{s.keyed_by.tag()}, manual release"
    return D.page(f"Invoice {s.inv}", [
        *_company_head(w),
        *D.h1("Invoice", f"No. {s.inv} · Date {s.date.isoformat()}"),
        *D.kv([("Customer", f"{s.customer.name} ({s.customer.cid})"), ("Customer order", s.order_ref),
               ("Account executive", s.rep.tag()), ("Payment terms", "30 days"), ("Entered by", entered),
               ("Delivery note", str(s.dn) if s.dn else NONE)]),
        *_lines_table(s.lines),
        *D.kv([("Net", "USD " + money_doc(s.net)), ("Sales tax", "USD " + money_doc(s.tax)),
               ("Total", "USD " + money_doc(s.net + s.tax))]),
    ])


def delivery_note(w: World, s) -> str:
    return D.page(f"Delivery note {s.dn}", [
        *_company_head(w),
        *D.h1("Delivery note", f"No. {s.dn} · Shipped on {long_date(s.shipped_on)}"),
        *D.kv([("Invoice", str(s.inv)), ("Customer", s.customer.name), ("Ship to", f"{s.customer.address}; {s.customer.city}"),
               ("Shipped from", w.company["sites"][2][1]), ("Picked by", s.picked_by.tag()), ("Carrier", s.carrier)]),
        *D.table(["Item", "Description", "Quantity"], [(item, text, qty) for item, text, qty, _, _ in s.lines if item != "FRT"]),
    ])


def billing_hold_log(w: World, s) -> str:
    rows = [[when.isoformat(), event, by if isinstance(by, str) else by.tag(), resolve(detail)]
            for when, event, by, detail, _ in s.hold]
    return D.record_csv(_meta(w, "Billing hold log", str(s.inv)), ["Date", "Event", "By", "Detail"], rows)


def customer_file(w: World, c) -> str:
    body = [*_company_head(w), *D.h1(f"Customer file extract {c.cid}"),
            *D.kv([("Customer", c.name), ("Account executive", c.rep.tag()), ("Address", f"{c.address}; {c.city}")]),
            *D.h2("Agreements on file")]
    body += D.table(["Agreement"], [[a] for a in c.agreements] or [[NONE]])
    body += D.h2("File notes and correspondence")
    if not c.file_notes:
        body += D.para(NONE)
    body += _messages(c.file_notes)
    return D.page(f"Customer file extract {c.cid}", body)


def credit_note(w: World, n) -> str:
    return D.page(f"Credit note {n.cn}", [
        *_company_head(w),
        *D.h1("Credit note", f"No. {n.cn} · Date {n.date.isoformat()}"),
        *D.kv([("Customer", f"{n.sale.customer.name} ({n.sale.customer.cid})"), ("Original invoice", str(n.sale.inv)),
               ("Reason", resolve(n.reason)), ("Net", "USD " + money_doc(n.net)), ("Sales tax", "USD " + money_doc(n.tax)),
               ("Total credited", "USD " + money_doc(n.net + n.tax))]),
    ])


def credit_note_request(w: World, n) -> str:
    returned = f"yes, return note {n.return_ref}" if n.returned else "no"
    return D.page(f"Credit note request {n.cn}", [
        *_company_head(w),
        *D.h1("Credit note request", f"For credit note {n.cn}"),
        *D.kv([("Requested by", n.requested_by.tag()), ("Requested on", long_date(n.requested_on)),
               ("Original invoice", f"{n.sale.inv} of {n.sale.date.isoformat()}"), ("Reason given", resolve(n.reason)),
               ("Goods returned", returned), ("Entered by", n.clerk.tag()), ("Approved by", _approved(w, n.approver))]),
    ])


def return_note(w: World, n) -> str:
    return D.page(f"Goods return note {n.return_ref}", [
        *_company_head(w),
        *D.h1("Goods return note", f"No. {n.return_ref} · Received back on {long_date(n.returned_on)}"),
        *D.kv([("Customer", n.sale.customer.name), ("Original invoice", str(n.sale.inv)),
               ("Original delivery note", str(n.sale.dn)), ("Received by", n.received_by.tag()),
               ("Condition", n.condition), ("Returned to stock at", w.company["sites"][2][1])]),
        *D.table(["Item", "Description", "Quantity"],
                 [(item, text, qty) for item, text, qty, _, _ in n.sale.lines if item != "FRT"]),
    ])


def credit_advice(w: World, r) -> str:
    return D.page(f"Credit advice {r.ref}", [
        *D.letterhead(w.company["bank"], ["Account services"]),
        *D.h1("Credit advice", f"Reference {r.ref} · Value date {r.date.isoformat()}"),
        *D.kv([("Account holder", w.company["name"]), ("Ordering party", r.payer), ("Amount", "USD " + money_doc(r.amount)),
               ("Remittance information", resolve(r.info))]),
    ])


# ---- expenses and payroll -----------------------------------------------------------------

def expense_claim(w: World, c) -> str:
    return D.page(f"Expense claim {c.ec}", [
        *_company_head(w),
        *D.h1("Expense claim", f"No. {c.ec} · Submitted on {long_date(c.date)}"),
        *D.kv([("Employee", c.claimant.tag()), ("Employee no", c.claimant.emp_no), ("Approved by", c.approver.tag()),
               ("Reimbursed to", "bank account on the employee master record"), ("Note", c.note or "-")]),
        *D.table(["Date", "Category", "Merchant", "Receipt no.", "Amount"],
                 [(line.when.isoformat(), line.category, line.merchant, line.receipt_no or "no receipt required",
                   money_doc(line.amount)) for line in c.lines], right=(4,)),
        *D.kv([("Claim total", "USD " + money_doc(sum(line.amount for line in c.lines)))]),
    ])


def receipt_lines(line) -> list[str]:
    return [line.merchant, "Receipt", f"Receipt no. {line.receipt_no}", f"Date {line.when.isoformat()}", line.text,
            f"Total USD {money_doc(line.receipt_amount)}", "Paid by card"]


def receipt(w: World, line) -> str:
    rows = receipt_lines(line)
    return D.page(f"Receipt {line.receipt_no}", [
        *D.letterhead(rows[0], ["Customer copy"]),
        *D.h1("Receipt", f"No. {line.receipt_no} · {line.when.isoformat()}"),
        *D.kv([("Description", line.text), ("Total", "USD " + money_doc(line.receipt_amount)), ("Payment", "card")]),
    ])


def payslip(w: World, slip) -> str:
    e = slip.employee
    return D.page(f"Payslip {slip.period} {e.emp_no}", [
        *_company_head(w),
        *D.h1("Payslip", f"Period {slip.period} · Employee no {e.emp_no}"),
        *D.kv([("Employee", e.tag()), ("Title", e.title), ("Gross pay", "USD " + money_doc(slip.gross)),
               ("Withholdings", "USD " + money_doc(slip.withheld)), ("Net pay", "USD " + money_doc(slip.gross - slip.withheld)),
               ("Paid to", "the account on the employee master record"), ("Remark", slip.remark or "-"),
               ("Payroll run released by", slip.released_by.tag())]),
    ])


def employee_record(w: World, e) -> str:
    manager = e.manager.tag() if e.manager and e.manager_shown else "-"
    return D.record_csv(_meta(w, "Employee master record", e.emp_no),
                        ["Person ID", "Employee no", "Name", "Title", "Department", "Manager", "Start date", "End date",
                         "Payroll account", "Account holder per bank", "Bank details entered by", "Record created by",
                         "Created on", "Hiring request"],
                        [[e.pid, e.emp_no, e.name, e.title, e.department, manager, e.start.isoformat(),
                          e.end.isoformat() if e.end else "-", e.account, e.account_holder or e.name,
                          w.one("pay").tag(), e.created_by.tag(),
                          (e.created_on or e.start - timedelta(days=9)).isoformat(), e.hiring_request or NONE]])


def time_records(w: World, e) -> str:
    rows = []
    if e.time_records != "none":
        approver = e.manager.tag() if e.manager else "-"
        for year, month in w.months:
            first = date(year, month, 1)
            if first < date(e.start.year, e.start.month, 1) or (e.end and first > e.end):
                continue
            days = len(w.month_days(year, month)) if (year, month) != (w.year, 1) else len(w.month_days(year, month)) + 1
            text = str(days) if e.time_records == "regular" else e.time_records
            rows.append([f"{year}-{month:02d}", text, approver])
    return D.record_csv(_meta(w, "Time records", e.emp_no, e.pid), ["Period", "Days recorded", "Approved by"], rows)


def personnel_notes(w: World, e) -> str:
    body = [*_company_head(w), *D.h1(f"Personnel file notes {e.emp_no}"),
            *D.kv([("Employee", e.tag()), ("Notes on file", str(len(e.notes)))])]
    if not e.notes:
        body += D.para(NONE)
    body += _messages(e.notes)
    return D.page(f"Personnel file notes {e.emp_no}", body)


# ---- journals, wires, stock ---------------------------------------------------------------

def journal_voucher(w: World, j) -> str:
    return D.page(f"Journal voucher {j.jv}", [
        *_company_head(w),
        *D.h1("Journal voucher", f"No. {j.jv} · Posting date {j.entry.date.isoformat()}"),
        *D.kv([("Prepared by", j.entry.preparer.tag()), ("Approved by", _approved(w, j.entry.approver)),
               ("Requested by", j.requested_by.tag() if j.requested_by else "period-end routine"),
               ("Reason", j.reason)]),
        *D.table(["Account", "Debit", "Credit"],
                 [(f"{a} {CHART[a]}", money_doc(d) if d else "", money_doc(c) if c else "") for a, d, c in j.entry.lines],
                 right=(1, 2)),
    ])


def accrual_schedule(w: World, j) -> str:
    return D.page(f"Accrual calculation {j.jv}", [
        *_company_head(w),
        *D.h1("Accrual calculation", f"Journal voucher {j.jv}"),
        *D.kv([("Category", j.category), ("Period", j.period), ("Basis", j.basis),
               ("Amount accrued", "USD " + money_doc(j.entry.amount())), ("Released", "first working day of the next month")]),
    ])


def review_note(w: World, j) -> str:
    body = [*_company_head(w), *D.h1("Account review note", f"Journal voucher {j.jv}"),
            *D.kv([("Reviewed by", j.entry.preparer.tag()), ("Period", j.period), ("Moved from", j.from_account),
                   ("Moved to", j.to_account), ("Finding", j.finding)]),
            *D.table(["Supplier", "Invoice", "Description on the invoice", "Amount"],
                     [(s, i, t, money_doc(a)) for s, i, t, a in j.items], right=(3,))]
    if j.investment is not None:
        body += D.kv([("Investment request", j.investment or NONE)])
    return D.page(f"Account review note {j.jv}", body)


def wire_request(w: World, x) -> str:
    return D.page(f"Wire payment request {x.wire}", [
        *_company_head(w),
        *D.h1("Wire payment request", f"No. {x.wire} · Value date {x.entry.date.isoformat()}"),
        *D.kv([("Beneficiary", x.payee.name), ("Beneficiary account", x.payee.account),
               ("Amount", "USD " + money_doc(x.entry.amount())), ("Purpose", x.purpose),
               ("Requested by", x.requested_by.tag()), ("Approved by", x.approval),
               ("Entered by", x.entry.preparer.tag()), ("Released by", _approved(w, x.entry.approver))]),
    ])


def payee_record(w: World, payee) -> str:
    return D.record_csv(_meta(w, "Payee record", payee.name),
                        ["Payee", "Remittance account", "Account holder per bank confirmation", "Address", "Registry no",
                         "On supplier list", "Set up by", "Set up on", "Basis"],
                        [[payee.name, payee.account, payee.holder, payee.address, payee.reg_no or "-", "no",
                          payee.set_up_by.tag(), payee.set_up_on.isoformat(), payee.basis]])


def payee_support(w: World, payee) -> str:
    return D.page(f"{payee.support_title} {payee.name}", [
        *D.letterhead(payee.support_issuer or payee.name, [payee.address]),
        *D.h1(payee.support_title),
        *D.kv(payee.support_rows),
    ])


def registry_search(w: World, payee) -> str:
    c = w.company
    body = [*D.letterhead(c["registrar"], ["Search result"]), *D.h1("Company registry search"),
            *D.kv([("Search term", payee.name), ("Searched on", w.end.isoformat()), ("Result", payee.registry_result)])]
    if payee.registry_rows:
        body += D.kv(payee.registry_rows)
    return D.page(f"Company registry search {payee.name}", body)


def stock_count_sheet(w: World, k) -> str:
    return D.page(f"Stock count sheet {k.ref}", [
        *_company_head(w),
        *D.h1("Stock count sheet", f"{k.ref} · Counted on {long_date(k.date)}"),
        *D.kv([("Site", k.site), ("Counted by", k.counted_by.tag()), ("Supervised by", k.entry.preparer.tag()),
               ("Approved by", k.entry.approver.tag()), ("Movement records", k.movement_note)]),
        *D.table(["Item", "Book quantity", "Counted quantity", "Variance", "Value"],
                 [(i, b, n, n - b, money_doc(v)) for i, b, n, v in k.rows], right=(1, 2, 3, 4)),
        *D.kv([("Net adjustment", "USD " + money_doc(k.net))]),
    ])


def tax_summary(w: World, x) -> str:
    return D.page(f"Remittance summary {x.wire}", [
        *_company_head(w),
        *D.h1("Remittance summary", f"Wire {x.wire}"),
        *D.kv([("Paid to", x.payee.name), ("For", x.purpose), ("Period", x.period),
               ("Amount", "USD " + money_doc(x.entry.amount())), ("Basis", x.basis)]),
    ])

