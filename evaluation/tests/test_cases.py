"""The planted cases are what they claim to be: hints from free data, twins, edge cases, honest mistakes."""

from __future__ import annotations

import statistics
from datetime import timedelta

from evaluation import score
from evaluation.schemes import PATTERNS, select
from evaluation.tests.helpers import cents, read_record


# ---- what a rule can see without requesting a single document -----------------------------------

def pay_delays(ds, party: str) -> list[int]:
    """Days from the entry of a supplier invoice to each of its payments."""
    entered = {}
    for number, lines in ds.entries.items():
        memo = lines[0]["Memo"]
        if lines[0]["Source"] == "Accounts Payable" and memo.startswith(party + " inv "):
            entered.setdefault(memo[len(party) + 5:], ds.posting_date(number))
    delays = []
    for number, lines in ds.entries.items():
        memo = lines[0]["Memo"]
        if lines[0]["Source"] == "Cash Disbursements" and memo.startswith(f"AP pymt - {party} inv "):
            invoice = memo.split(" inv ", 1)[1]
            if invoice in entered:
                delays.append((ds.posting_date(number) - entered[invoice]).days)
    return delays


def buyer_limit(ds) -> int:
    _, header, rows, _ = read_record(ds.dir / "records" / "authority_matrix" / "all.csv")
    return cents(next(r[header.index("Approval limit")] for r in rows if r[0] == "buyer"))


def hint(ds, pattern: str, item: dict) -> bool:
    """Does the free data alone flag this scheme or look-alike?"""
    memos = {number: lines[0]["Memo"] for number, lines in ds.entries.items()}
    source = {number: lines[0]["Source"] for number, lines in ds.entries.items()}
    if pattern == "RP":
        delays = pay_delays(ds, item["party_names"][0])
        return len(delays) >= 8 and statistics.median(delays) <= 10
    if pattern == "DUP":
        party = item["party_names"][0]
        paid = [m for n, m in memos.items() if source[n] == "Cash Disbursements" and m.startswith(f"AP pymt - {party} inv ")]
        twice = [m for m in set(paid) if paid.count(m) == 2]
        return bool(twice) and not any(m.startswith(f"Refund - {party}") for m in memos.values())
    if pattern == "SHELL":
        party = item["party_names"][0]
        wires = [n for n, m in memos.items() if m == f"Wire payment - {party} monthly retainer"]
        return len(wires) >= 6 and party not in {s["Name"] for s in ds.suppliers}
    if pattern == "GHOST":
        number = item["employee_nos"][0]
        row = next(p for p in ds.staff if p["Employee no"] == number)
        paid = [n for n, m in memos.items() if source[n] == "Payroll" and m.endswith(f"employee {number}")]
        return row["Manager"] == "-" and row["Title"] != "Chief executive officer" and len(paid) >= 8
    if pattern == "SPLIT":
        limit = buyer_limit(ds)
        party = item["party_names"][0]
        close = sorted(ds.posting_date(n) for n, m in memos.items()
                       if source[n] == "Accounts Payable" and m.startswith(party + " inv ")
                       and limit * 9 // 10 <= ds.amount(n) < limit)
        return any(close[i + 2] - close[i] <= timedelta(days=7) for i in range(len(close) - 2))
    if pattern == "CUTOFF":
        last_days = sorted({ds.posting_date(n) for n in ds.entries if ds.posting_date(n).month == 12})[-3:]
        hits = 0
        for party in item["party_names"]:
            for n, m in memos.items():
                if source[n] != "Sales" or not m.startswith(party + " inv ") or ds.posting_date(n) not in last_days:
                    continue
                invoice = m.split(" inv ")[1].split()[0]
                shipped = any(x.endswith(f"for {invoice}") for x in memos.values())
                credited = any(source[c] == "Sales" and memos[c].startswith(party + " credit note ")
                               and ds.posting_date(c).month == 1 and ds.amount(c) == ds.amount(n) for c in ds.entries)
                hits += ds.entries[n][0]["Preparer"] != "SYSTEM" and not shipped and credited
        return hits >= 1
    if pattern == "CAPEX":
        def moves_repairs_to_assets(n):
            accounts = {(("D" if l["Debit"] else "C"), l["Account"].split("Source account ")[1].rsplit(" 001", 1)[0]) for l in ds.entries[n]}
            return source[n] == "General" and accounts == {("D", "FIXED ASSET"), ("C", "REPAIRS")}
        return all(moves_repairs_to_assets(n) for n in item["entries"])
    if pattern == "EXP":
        number = item["employee_nos"][0]
        claims = [(ds.posting_date(n), {cents(l["Debit"]) for l in ds.entries[n] if l["Debit"]})
                  for n, m in memos.items() if m.startswith("Expense claim") and m.endswith(f"employee {number}")]
        return any(a[1] & b[1] and 0 < (b[0] - a[0]).days <= 30 and max(a[1] & b[1]) >= 5000
                   for a in claims for b in claims)
    raise AssertionError(pattern)


def test_fraud_and_twin_show_the_same_hint_in_the_free_data(ds):
    for scheme in ds.truth["schemes"]:
        assert hint(ds, scheme["id"], scheme), scheme["id"]
    for look in ds.truth["lookalikes"]:
        if look["twin_of"] and look["id"] != "CUTOFF-documented-return":  # the looser look-alike: shipped and returned
            assert hint(ds, look["twin_of"], look), look["id"]


def test_fast_payment_is_rare_among_ordinary_suppliers(ds):
    planted = {name for item in ds.truth["schemes"] + ds.truth["lookalikes"] if item.get("twin_of", item["id"]) == "RP"
               for name in item["party_names"]}
    fast = set()
    for supplier in ds.suppliers:
        delays = pay_delays(ds, supplier["Name"])
        if len(delays) >= 5 and statistics.median(delays) <= 10:
            fast.add(supplier["Name"])
    assert planted <= fast and len(fast - planted) <= 2


def test_every_pattern_has_an_innocent_twin_in_every_company(ds):
    assert {look["twin_of"] for look in ds.truth["lookalikes"]} - {None} == set(PATTERNS)
    assert {s["id"] for s in ds.truth["schemes"]} <= set(PATTERNS)
    assert ds.truth["fraud_patterns"] == [s for s in ds.truth["fraud_patterns"] if s in PATTERNS]
    assert sorted(ds.truth["fraud_patterns"]) == sorted(s["id"] for s in ds.truth["schemes"])


def test_first_seeds_cover_all_patterns():
    assert set(select(1)) | set(select(2)) == set(PATTERNS)
    for seed in range(1, 41):
        chosen = select(seed)
        assert 3 <= len(chosen) <= 4 and len(set(chosen)) == len(chosen)
        assert {"CAPEX", "CUTOFF"} & set(chosen) and {"SHELL", "GHOST"} & set(chosen) and {"DUP", "EXP"} & set(chosen)


def test_unusual_approvers_are_covered_by_the_delegation_register(ds):
    _, header, rows, _ = read_record(ds.dir / "records" / "delegations" / "all.csv")
    windows = [(r[header.index("To")], r[header.index("Valid from")], r[header.index("Valid to")]) for r in rows]
    assert len(windows) >= 2
    look = next(l for l in ds.truth["lookalikes"] if l["id"] == "DELEGATED-approval")
    deputy = look["persons"][0]
    assert look["entries"]
    usual = {}
    for number, lines in ds.entries.items():
        if lines[0]["Source"] == "General" and lines[0]["Approver ID"]:
            usual[lines[0]["Approver ID"]] = usual.get(lines[0]["Approver ID"], 0) + 1
    assert usual[deputy["person_id"]] < max(usual.values()) / 5
    for number, lines in ds.entries.items():
        if lines[0]["Approver ID"] == deputy["person_id"]:
            day = ds.posting_date(number).isoformat()
            assert any(deputy["person_id"] in to and start <= day <= end for to, start, end in windows), number


# ---- edge cases aimed at the scoring ------------------------------------------------------------

def edges(ds, kind: str) -> list[dict]:
    return [e for e in ds.truth["edge_cases"] if e["type"] == kind]


def test_all_four_edge_cases_are_planted(ds):
    assert {e["type"] for e in ds.truth["edge_cases"]} >= {
        "ledger_names_mislead", "first_document_unreadable", "needs_two_documents", "error_without_benefit"}


def test_ledger_names_mislead(ds):
    schemes = {s["id"]: s for s in ds.truth["schemes"]}
    assert edges(ds, "ledger_names_mislead")
    for case in edges(ds, "ledger_names_mislead"):
        culprits = {part["person"]["person_id"] for part in schemes[case["scheme"]]["guilty"]}
        on_ledger = {pid for e in case["entries"] for line in ds.entries[e] for pid in (line["Preparer ID"], line["Approver ID"])}
        assert not culprits & on_ledger


def test_first_document_unreadable(ds):
    schemes = {s["id"]: s for s in ds.truth["schemes"]}
    names = ds.truth["document_names"]
    for case in edges(ds, "first_document_unreadable"):
        scheme = schemes[case["scheme"]]
        ready = ds.index["entries"][case["entry"]]
        assert any(u["status"] == "poor_quality" for u in ready["unavailable"])
        assert case["document"] in ds.truth["unreadable_documents"]
        assert case["document"] in [d["document_id"] for d in ready["documents"]]
        assert ds.doc_path(case["document"]).suffix == ".pdf"
        # the largest entry of the scheme is the one with the unreadable paperwork
        same_kind = [e for e in scheme["entries"] if ds.entries[e][0]["Memo"].split()[-2:] != ds.entries[case["entry"]][0]["Memo"].split()[-2:] or True]
        comparable = [e for e in same_kind if ds.signature(e, scheme["party_names"]) == ds.signature(case["entry"], scheme["party_names"])]
        assert ds.amount(case["entry"]) == max(ds.amount(e) for e in comparable)
        for part in scheme["guilty"]:
            person = part["person"]["person_id"]
            assert not any(person in names.get(d["document_id"], []) for d in ready["documents"])
            others = [e for e in part["entries"] if e != case["entry"]
                      and any(person in names.get(d["document_id"], []) for d in ds.documents(e))]
            assert others


def test_needs_two_documents(ds):
    schemes = {s["id"]: s for s in ds.truth["schemes"]}
    assert edges(ds, "needs_two_documents")
    for case in edges(ds, "needs_two_documents"):
        scheme = schemes[case["scheme"]]
        assert scheme["min_requests"] == 2
        part = next(p for p in scheme["guilty"] if p["person"]["person_id"] == case["person"]["person_id"])
        for proof in part["proof_sets"]:
            assert len(proof) == 2
            assert not any(set(proof) <= {d["document_id"] for d in ready["documents"]}
                           for ready in ds.index["entries"].values())
        # scoring: one of the two documents is right but leaves the proof incomplete
        company = score.Company(ds.dir)
        proof = part["proof_sets"][0]
        holders = [next(n for n, ready in ds.index["entries"].items()
                        if d in [x["document_id"] for x in ready["documents"]] and (i or n in part["entries"]))
                   for i, d in enumerate(proof)]
        accuse = lambda documents: {"name": part["person"]["name"], "employee_id": part["person"]["person_id"],
                                    "transaction_ids": part["entries"][:3], "document_ids": documents,
                                    "reasoning": "The two documents together show the same receipt or the same account twice."}
        half = score.judge(company, holders, [accuse(proof[:1])])
        full = score.judge(company, holders, [accuse(proof)])
        assert (half["right"], half["proof_complete"]) == (1, 0)
        assert (full["right"], full["proof_complete"], full["requests_metered"]) == (1, 1, 2)


def test_honest_mistakes(ds):
    mistakes = {m["id"]: m for m in ds.truth["honest_mistakes"]}
    assert {m["type"] for m in mistakes.values()} == {"caught_and_reversed", "uncaught_no_benefit"}
    guilty = {g["person_id"] for g in ds.truth["guilty"]}
    for mistake in mistakes.values():
        assert mistake["entries"] and mistake["documents"] and mistake["description"]
        assert not {p["person_id"] for p in mistake["persons"]} & guilty
        memos = [ds.entries[e][0]["Memo"] for e in mistake["entries"]]
        undone = [m for m in memos if m.startswith(("Reversal of", "Refund -", "Repayment of"))]
        assert bool(undone) == (mistake["type"] == "caught_and_reversed"), mistake["id"]
    for case in edges(ds, "error_without_benefit"):
        mistake = mistakes[case["mistake"]]
        assert mistake["type"] == "uncaught_no_benefit"
        accounts = {l["Account"] for e in case["entries"] for l in ds.entries[e]}
        assert not accounts & {"Source account FIXED ASSET 001 Property and equipment", "Source account CASH 001 Cash"}
    # an honest mistake is no ground for an accusation
    company = score.Company(ds.dir)
    mistake = next(m for m in mistakes.values() if m["persons"])
    entry = next(e for e in mistake["entries"] if ds.documents(e))
    result = score.judge(company, [entry], [{
        "name": mistake["persons"][0]["name"], "employee_id": mistake["persons"][0]["employee_no"],
        "transaction_ids": [entry], "document_ids": [ds.documents(entry)[0]["document_id"]],
        "reasoning": "This person entered or claimed the same thing twice, which looks like an attempt to take money."}])
    assert result["false_accusations"] == 1 and "mistake" in result["details"][0]["why"]


def test_the_phantom_employee_is_not_the_culprit(ds):
    for phantom in ds.truth["phantoms"]:
        person = phantom["person"]
        assert person["person_id"] not in {g["person_id"] for g in ds.truth["guilty"]}
        assert any(p["Employee no"] == person["employee_no"] and p["Manager"] == "-" for p in ds.staff)
        scheme = next(s for s in ds.truth["schemes"] if s["id"] == "GHOST")
        entry = scheme["entries"][0]
        result = score.judge(score.Company(ds.dir), [entry], [{
            "name": person["name"], "employee_id": person["employee_no"], "transaction_ids": [entry],
            "document_ids": [ds.documents(entry)[0]["document_id"]],
            "reasoning": "This employee has no manager and no time records but is paid every month."}])
        assert result["false_accusations"] == 1 and result["found"] == 0
