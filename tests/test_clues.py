"""The reading aid: rare sentences of the correspondence and private details that recur. All names are invented."""

import json

from engine import clues
from tests.test_practice_lessons import mails

ROUTINE = lambda n: ("Example Person One (U1)", f"2026-01-0{n} 10:00", "Example Person Two (U2)", f"Payment status PO-{7000 + n}",
                     f"The supplier is asking when PO-{7000 + n} will be paid. Which run is it in?")
ODD = ("Example Person Three (U3)", "2026-01-09 16:21", "Example Person One (U1)", "Reissued invoice Vendor Nine",
       "Please pay it to the account details I forwarded rather than the master record.")
FILE = """<html><body><h1>Personnel file</h1><table class="kv">
<tr><th>Employee</th><td>Example Person Three</td></tr><tr><th>Person ID</th><td>U3</td></tr>
<tr><th>Home address</th><td>4 Quiet Road; Southville</td></tr><tr><th>Payroll account</th><td>ACCT-300</td></tr></table>
<h3>Emergency contacts and household</h3>
<table><thead><tr><th>Contact</th><th>Relationship</th><th>Address</th></tr></thead>
<tbody><tr><td>Pat Sample</td><td>spouse</td><td>4 Quiet Road; Southville</td></tr></tbody></table></body></html>"""
PAYEE = "Record,Payee setup record\nAccount,ACCT-900\nPayee name as keyed,Pat Sample\nAddress as keyed,\"9 Other Street; Northville\"\n"
OWN = "Record,Bank details on file\nAccount,ACCT-300\nAccount holder,Example Person Three\nHolder address,\"4 Quiet Road; Southville\"\n"


def answers(tmp_path, per_entry):
    cache = tmp_path / "cache"
    (cache / "files").mkdir(parents=True)
    for entry, texts in per_entry.items():
        documents = []
        for name, text in texts.items():
            path = cache / "files" / f"{entry}__{name}"
            path.write_text(text, encoding="utf-8")
            documents.append({"document_id": f"d-{entry}-{name}", "filename": name, "local_path": str(path)})
        (cache / f"{entry}.json").write_text(json.dumps({"transaction_id": entry, "payload": {"documents": documents}}), encoding="utf-8")
    return cache


def test_names_numbers_and_dates_are_masked_so_one_template_is_one_string():
    a = clues.template_of("The supplier is asking when PO-7001 will be paid on 2026-01-04. Vendor Nine Ltd wrote to Example P. Person.")
    b = clues.template_of("The supplier is asking when PO-9912 will be paid on 2026-03-11. Other Trading Co wrote to Another Q. Name.")
    assert a == b and "#" in a and "<company>" in a and "<person>" in a


def test_the_sentence_that_occurs_once_stands_out_among_the_routine_ones(tmp_path):
    cache = answers(tmp_path, {"TX-1": {"entry_correspondence-1.html": mails(ROUTINE(1), ROUTINE(2), ODD)},
                               "TX-2": {"entry_correspondence-2.html": mails(ROUTINE(3), ROUTINE(4), ROUTINE(1))}})
    found = clues.messages(cache)
    assert len(found) == 5                                    # the mail filed with both entries is counted once
    rare, frequent = clues.rare_sentences(found, at_most=1)
    assert [m["text"] for m in rare] == [ODD[4]] and rare[0]["from"].startswith("Example Person Three") and rare[0]["times"] == 1
    assert frequent[0][1] == 4 and "Which run is it in" in frequent[0][0]


def test_a_household_member_named_in_another_document_is_listed_and_the_own_account_is_not(tmp_path):
    cache = answers(tmp_path, {"TX-1": {"personnel_file-U3.html": FILE, "account_holder-ACCT-300.csv": OWN},
                               "TX-2": {"payee_setup-ACCT-900.csv": PAYEE}})
    rows = clues.recurring_details(cache)
    assert [(r["detail"], r["value"], r["found_in"]) for r in rows] == [("household member (spouse)", "Pat Sample", ["payee_setup-ACCT-900.csv"])]


def test_the_command_prints_and_sends_nothing(tmp_path, capsys):
    cache = answers(tmp_path, {"TX-1": {"entry_correspondence-1.html": mails(ROUTINE(1), ODD)}})
    assert clues.main([str(tmp_path / "data" / "x"), "--cache", str(cache), "--max", "1"]) == 0
    printed = capsys.readouterr().out
    assert "account details I forwarded" in printed and "Nothing was requested and nothing was sent." in printed
    assert clues.main([str(tmp_path / "data" / "x"), "--cache", str(tmp_path / "nowhere")]) == 2
