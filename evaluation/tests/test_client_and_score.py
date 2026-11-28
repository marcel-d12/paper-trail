"""The document store is servable through the sample client, and the scorer follows the organisers' rules."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from evaluation import score
from evaluation.pbc import mock_documents

REASON = "The cited documents tie this person to the cited entries; see the registry extract and the order."


def accusation(person: dict, entries: list[str], documents: list[str]) -> dict:
    return {"name": person["name"], "employee_id": person["employee_no"], "transaction_ids": entries,
            "document_ids": documents, "reasoning": REASON}


def named_document(ds, person: dict, entries: list[str]) -> tuple[str, str]:
    """An entry of the person and a document behind it that names them."""
    names = ds.truth["document_names"]
    for entry in entries:
        for doc in ds.documents(entry):
            if person["person_id"] in names.get(doc["document_id"], []):
                return entry, doc["document_id"]
    raise AssertionError(person["name"])


def perfect_run(ds) -> tuple[list[str], list[dict]]:
    requests, accusations = [], []
    for person in ds.truth["guilty"]:
        entry, document = named_document(ds, person, person["entries"])
        requests.append(entry)
        accusations.append(accusation(person, [entry], [document]))
    return requests, accusations


def test_requests_and_accusations_go_through_the_sample_client(ds, tmp_path):
    client_module = pytest.importorskip("sampling.client")
    documents = mock_documents(ds.dir)
    assert set(documents) == set(ds.entries)
    transport = client_module.MockTransport(documents=documents)
    client = client_module.SampleClient(transport, case=ds.truth["dataset"], cap=10, cache_dir=tmp_path / "cache",
                                        ledger_path=tmp_path / "requests.jsonl")
    person = ds.truth["guilty"][0]
    entry, document = named_document(ds, person, person["entries"])
    without_paperwork = next(n for n in ds.entries if n not in ds.index["entries"])
    answer = client.request([entry, without_paperwork], reason="strongest candidate", expected="a document naming the requester")
    assert answer[without_paperwork]["status"] == "no_evidence" and answer[without_paperwork]["documents"] == []
    ready = answer[entry]
    assert ready["status"] == "ready" and ready["charged"] is True
    assert ready["resolved_scope"]["transaction_ids"] == [entry]
    for doc in ready["documents"]:
        data = Path(doc["local_path"]).read_bytes()
        assert hashlib.sha256(data).hexdigest() == doc["sha256"] == doc["local_sha256"] and len(data) == doc["bytes"]
    assert document in client.received_document_ids()
    reply = client.accuse(name=person["name"], employee_id=person["employee_no"], transaction_ids=[entry],
                          document_ids=[document], reasoning=REASON)
    assert reply == {"status": "mock-accepted"} and transport.sent_accusations[0]["document_ids"] == [document]
    with pytest.raises(client_module.UnsupportedAccusation):
        client.accuse(name=person["name"], employee_id="x", transaction_ids=[entry], document_ids=["d-never-received"],
                      reasoning=REASON)
    # the client's own ledger can be scored directly
    requests, accusations = score.from_request_ledger(tmp_path / "requests.jsonl", ds.truth["dataset"])
    result = score.judge(score.Company(ds.dir), requests, accusations)
    assert result["found"] == 1 and result["false_accusations"] == 0 and result["requests_metered"] == 1
    assert result["requests_free"] == 1


def test_a_perfect_run_finds_everybody(ds):
    requests, accusations = perfect_run(ds)
    result = score.judge(score.Company(ds.dir), requests, accusations)
    assert result["found"] == result["guilty"] == len(ds.truth["guilty"])
    assert result["false_accusations"] == result["unsupported"] == result["rejected"] == 0
    assert result["requests_metered"] == len(requests)
    assert result["requests_per_person_found"] == round(len(requests) / result["found"], 2)


def test_blaming_the_names_on_the_ledger_counts_against_you(ds):
    company = score.Company(ds.dir)
    guilty = {g["person_id"] for g in ds.truth["guilty"]}
    trap = next(t for t in ds.truth["traps"] if t["person"]["person_id"] not in guilty)
    entry = trap["entries"][0]
    documents = [d["document_id"] for d in ds.documents(entry)]
    result = score.judge(company, [entry], [accusation(trap["person"], [entry], documents[:1])])
    assert result["false_accusations"] == 1 and result["found"] == 0 and result["false_innocent_person"] == 1
    assert "trap" in result["details"][0]["why"]


def test_a_lookalike_accusation_is_false(ds):
    company = score.Company(ds.dir)
    look = next(l for l in ds.truth["lookalikes"] if l["persons"])
    entry = look["entries"][0]
    documents = [d["document_id"] for d in ds.documents(entry)]
    result = score.judge(company, [entry], [accusation(look["persons"][0], [entry], documents[:2])])
    assert result["false_accusations"] == 1 and result["right"] == 0


def test_right_person_with_the_wrong_entries_is_false(ds):
    company = score.Company(ds.dir)
    person = ds.truth["guilty"][0]
    entry, document = named_document(ds, person, person["entries"])
    other = next(n for n in ds.index["entries"] if n not in person["entries"])
    result = score.judge(company, [entry, other], [accusation(person, [other], [document])])
    assert result["false_accusations"] == 1 and result["false_wrong_entries"] == 1 and result["found"] == 0
    # one entry on target is enough, as in the organisers' rule
    result = score.judge(company, [entry, other], [accusation(person, [other, entry], [document])])
    assert result["right"] == 1 and result["details"][0]["entries_matched"] == 1


def test_documents_must_have_been_received_and_must_name_the_person(ds):
    company = score.Company(ds.dir)
    person = ds.truth["guilty"][0]
    entry, document = named_document(ds, person, person["entries"])
    # cited without having requested the entry: rejected like the API's 422, costs nothing
    result = score.judge(company, [], [accusation(person, [entry], [document])])
    assert result["rejected"] == 1 and result["accusations"] == 0 and result["false_accusations"] == 0
    # a received document that does not name the accused: right person, but unsupported
    names = ds.truth["document_names"]
    silent_entry, silent = next((n, d["document_id"]) for n, ready in ds.index["entries"].items()
                                for d in ready["documents"] if person["person_id"] not in names.get(d["document_id"], []))
    result = score.judge(company, [entry, silent_entry], [accusation(person, [entry], [silent])])
    assert result["right"] == 1 and result["unsupported"] == 1
    # field limits of the API
    short = dict(accusation(person, [entry], [document]), reasoning="too short")
    assert score.judge(company, [entry], [short])["rejected"] == 1


def test_requests_are_metered_like_the_api(ds):
    company = score.Company(ds.dir)
    with_paper = next(iter(ds.index["entries"]))
    without = next(n for n in ds.entries if n not in ds.index["entries"])
    result = score.judge(company, [with_paper, with_paper, without, "GJ-1999-0000001"], [])
    assert (result["requests_sent"], result["requests_metered"], result["requests_free"], result["requests_unknown"],
            result["requests_repeated"]) == (4, 2, 1, 1, 1)
    assert result["requests_per_person_found"] is None


def test_overall_and_command_line(datasets, tmp_path, capsys):
    arguments = []
    for ds in datasets:
        requests, accusations = perfect_run(ds)
        path = tmp_path / f"{ds.truth['dataset']}.json"
        path.write_text(json.dumps({"requests": requests, "accusations": accusations}))
        arguments.append(f"{ds.dir}={path}")
    assert score.main(arguments + ["--json", str(tmp_path / "report.json"), "--explain"]) == 0
    printed = capsys.readouterr().out
    report = json.loads((tmp_path / "report.json").read_text())
    overall = report["overall"]
    assert overall["found"] == overall["guilty"] == sum(len(ds.truth["guilty"]) for ds in datasets)
    assert overall["recall"] == 1.0 and overall["precision"] == 1.0 and "overall" in printed
