import json
from pathlib import Path

from jsonschema import Draft202012Validator

from sampling.client import MockTransport, SampleClient

ROOT = Path(__file__).resolve().parent.parent
SCHEMA = json.loads((ROOT / "contract" / "schema.json").read_text())
FIXTURE = json.loads((ROOT / "contract" / "fixture.json").read_text())


def errors(instance, schema=SCHEMA):
    return [f"{list(e.absolute_path)}: {e.message}" for e in Draft202012Validator(schema).iter_errors(instance)]


def test_schema_is_valid_and_fixture_conforms():
    Draft202012Validator.check_schema(SCHEMA)
    assert errors(FIXTURE) == []


def test_schema_rejects_unknown_and_missing_fields():
    broken = json.loads(json.dumps(FIXTURE))
    broken["persons"][0]["probability"] = 0.5  # the probability lives on the link only
    del broken["evidence"][0]["source"]["quote"]
    assert len(errors(broken)) == 2


def test_fixture_references_resolve():
    persons = {p["person_id"] for p in FIXTURE["persons"]}
    users = {u["user_id"] for u in FIXTURE["users"]}
    cases = {c["case_id"] for c in FIXTURE["cases"]}
    signals = {s["signal_id"] for s in FIXTURE["signals"]}
    evidence = {e["evidence_id"] for e in FIXTURE["evidence"]}
    assert {u["person_id"] for u in FIXTURE["users"]} - {None} <= persons
    assert {s["case_id"] for s in FIXTURE["signals"]} | {e["case_id"] for e in FIXTURE["evidence"]} <= cases
    for link in FIXTURE["person_case_links"]:
        assert link["person_id"] in persons and link["case_id"] in cases and link["user_id"] in users
        assert set(link["proof_evidence_ids"]) <= evidence
        assert {lr["signal_id"] for lr in link["suspicion"]["likelihood_ratios"]} - {None} <= signals
    assert [e["seq"] for e in FIXTURE["events"]] == list(range(len(FIXTURE["events"])))


def test_fixture_numbers_follow_from_their_formulas():
    for link in FIXTURE["person_case_links"]:
        odds = link["suspicion"]["prior_odds"]
        for lr in link["suspicion"]["likelihood_ratios"]:
            odds *= lr["ratio"]
        assert abs(odds / (1 + odds) - link["suspicion"]["posterior_probability"]) < 1e-4
    for case in FIXTURE["cases"]:
        if case["amount"]:
            a = case["amount"]
            assert abs(sum(t["amount"] * t["sign"] for t in a["terms"]) - a["net"]) < 0.005
            assert abs(a["net"] + a["vat"] - a["gross"]) < 0.005


def test_client_ledger_lines_match_the_contract(tmp_path):
    class Flaky(MockTransport):
        fail = False

        def fetch_documents(self, transaction_ids):
            if self.fail:
                raise ConnectionError
            return super().fetch_documents(transaction_ids)

    transport = Flaky(documents={"T1": {"documents": [{"document_id": "d-1"}]}})
    client = SampleClient(transport, case="t", cap=9, cache_dir=tmp_path / "c", ledger_path=tmp_path / "l.jsonl")
    client.request(["T1"], reason="r", expected="e")
    client.note_outcome("T1", "as expected")
    client.accuse(name="N", employee_id="E", transaction_ids=["T1"], document_ids=["d-1"], reasoning="r" * 60)
    transport.fail = True
    try:
        client.request(["T2"], reason="r")
    except ConnectionError:
        pass
    client.void_pending(leaderboard_count=1, reason="never left")
    ledger = client.ledger()
    assert {e["event"] for e in ledger} == {"sent", "received", "outcome", "accusation_sent", "accusation_answer", "voided"}
    entry_schema = {"$ref": "#/$defs/request_ledger_entry", "$defs": SCHEMA["$defs"]}
    assert [errors(e, entry_schema) for e in ledger] == [[]] * len(ledger)


def test_replaying_the_events_gives_the_final_state():
    """Rule 5: the UI renders from the log alone, so the log must carry the whole state."""
    links = {(l["person_id"], l["case_id"]): l for l in FIXTURE["person_case_links"]}
    state = {}
    for e in FIXTURE["events"]:
        key = (e["person_id"], e["case_id"])
        if key not in links:
            continue
        prior = links[key]["suspicion"]["prior_odds"]
        s = state.setdefault(key, {"p": prior / (1 + prior), "proof": 0, "status": "candidate", "ratios": []})
        if e["type"] == "probability_changed":
            assert abs(e["data"]["from"] - s["p"]) < 1e-4
            s["p"] = e["data"]["to"]
            s["ratios"].append(e["data"]["likelihood_ratio"])
        elif e["type"] == "proof_level_changed":
            assert e["data"]["from"] == s["proof"]
            s["proof"] = e["data"]["to"]
        elif e["type"] == "person_cleared":
            s["status"] = "cleared"
        elif e["type"] == "person_accused":
            s["status"] = "accused"
    assert state.keys() == links.keys()
    th = FIXTURE["thresholds"]
    for key, link in links.items():
        s = state[key]
        if s["status"] == "candidate" and s["p"] >= th["accuse_min_probability"] and s["proof"] >= th["accuse_min_proof_level"]:
            s["status"] = "ready_to_accuse"
        assert abs(s["p"] - link["suspicion"]["posterior_probability"]) < 1e-4
        assert s["proof"] == link["proof_level"] and s["status"] == link["status"]
        assert s["ratios"] == [r["name"] for r in link["suspicion"]["likelihood_ratios"]]
    known = (
        {x["signal_id"] for x in FIXTURE["signals"]} | {x["evidence_id"] for x in FIXTURE["evidence"]}
        | {x["transaction_id"] for x in FIXTURE["request_ledger"]}
    )
    referenced = {r for e in FIXTURE["events"] for r in e["refs"]}
    assert referenced <= known
    assert {x["signal_id"] for x in FIXTURE["signals"]} | {x["evidence_id"] for x in FIXTURE["evidence"]} <= referenced
