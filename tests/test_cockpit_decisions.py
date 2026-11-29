"""The two additions to the cockpit, tested without any network: the question box (questions to the assistant in the
terminal and its answers) and the accusation path (the same gate as a request, plus the typed employee number)."""

import json

import pytest

from sampling.client import SampleClient
from server import assistant
from server.app import ACCUSE_PATH, Cockpit
from tests.synthetic import CONFIG
from tests.test_server import FakeLive, call, dataset, mock_app, serve  # noqa: F401  (serve is a fixture)

LIVE_CONFIG = {**CONFIG, "cockpit": {"accuse_from_page_live": True}}     # the auditor's yes to the button on the counted API
DRAFT = {"case_id": "C-001", "person_id": "P-1", "name": "Alex Example", "employee_id": "4711", "transaction_ids": ["TX-0001"],
         "document_ids": ["DOC-1"], "reasoning": "A reasoning of more than fifty characters, assembled from quoted documents only.",
         "proof_level": 4, "probability": 0.99}


def held_answer(app, document_id="DOC-1", entry="TX-0001"):
    """An answer in the client's cache: an accusation may only cite documents that were received."""
    app.client.cache_dir.mkdir(parents=True, exist_ok=True)
    (app.client.cache_dir / f"{entry}.json").write_text(json.dumps(
        {"transaction_id": entry, "payload": {"documents": [{"document_id": document_id, "filename": "voucher.csv"}]}}), encoding="utf-8")


def with_draft(app, drafts=(DRAFT,)):
    app.out_dir.mkdir(parents=True, exist_ok=True)
    (app.out_dir / "accusation_drafts.json").write_text(json.dumps({"drafts": list(drafts)}), encoding="utf-8")
    held_answer(app)
    return app


def switched_on(app, serve):
    base = serve(app)
    assert call(base, "/api/switch", {"interface": "cortea", "on": True}, token=app.session_token)[0] == 200
    return base


# ---- the question box ---------------------------------------------------------------------------------------------

def test_a_question_is_stored_with_its_context_and_the_answer_comes_back(tmp_path, serve):
    app = mock_app(tmp_path)
    base = serve(app)
    assert call(base, "/api/ask", {"text": "Why is this first?"})[0] == 403                      # the page's token is needed
    assert call(base, "/api/ask", {"text": "  "}, token=app.session_token)[0] == 400
    status, stored = call(base, "/api/ask", {"text": "Why is this first?", "context": {"page": "cockpit", "about": "entry TX-0001"}},
                          token=app.session_token)
    assert status == 200 and stored["id"] == "q-0001" and stored["open"] == 1 and stored["listening"] is False
    status, thread = call(base, "/api/assistant")
    question = thread["thread"][0]
    assert status == 200 and question["status"] == "waiting" and question["context"]["about"] == "entry TX-0001" and question["mode"] == "mock"

    home = app.assistant_home                                # a mock keeps its own thread, apart from the real case
    assert home == app.out_dir and not (app.dataset_dir / "assistant").exists()
    found = assistant.wait([home], timeout=0)                                                    # the terminal side picks it up at once
    assert [q["id"] for q in found] == ["q-0001"]
    assert assistant.thread(home)["thread"][0]["status"] == "picked_up"
    assistant.answer(home, "q-0001", "Because its **suspicion** is highest.\n- one\n- two")
    status, thread = call(base, "/api/assistant")
    assert thread["thread"][0]["status"] == "answered" and thread["thread"][0]["answers"][0]["text"].startswith("Because") and thread["open"] == 0
    assert assistant.wait([home], timeout=0) == []                                               # nothing open: the waiter keeps waiting
    assert assistant.thread(home)["listening"] is True                                          # and the page can say that somebody listens
    with pytest.raises(ValueError):
        assistant.answer(home, "q-0099", "an answer to a question nobody asked")


def test_a_question_sends_nothing_and_changes_no_ledger(tmp_path, serve):
    app = mock_app(tmp_path)
    base = serve(app)
    call(base, "/api/ask", {"text": "Please request TX-0001 and accuse 4711."}, token=app.session_token)
    assert app.client.ledger() == [] and app.client.transport.sent_ids == [] and app.client.transport.sent_accusations == []
    assert app.switches == {"cortea": False, "llm": False}


def test_the_pages_carry_the_question_box(tmp_path, serve):
    import urllib.request
    app = mock_app(tmp_path)
    base = serve(app)
    with urllib.request.urlopen(base + "/", timeout=5) as response:
        page = response.read().decode()
    assert "/assistant.js" in page and f'window.PT_SESSION = "{app.session_token}"' in page
    with urllib.request.urlopen(base + "/assistant.js", timeout=5) as response:
        script = response.read().decode()
    assert "never sends a request or an accusation" in script and "/api/ask" in script


# ---- the accusation path ---------------------------------------------------------------------------------------------

def test_an_accusation_needs_token_switch_typed_number_and_the_one_draft(tmp_path, serve):
    app = with_draft(mock_app(tmp_path))
    base = serve(app)
    token = app.session_token
    body = {"employee_number": "4711", "typed": "4711", "case_id": "C-001"}
    assert call(base, ACCUSE_PATH, body)[0] == 403                                               # no token
    assert call(base, ACCUSE_PATH, body, token=token)[0] == 409                                  # interface off
    call(base, "/api/switch", {"interface": "cortea", "on": True}, token=token)
    assert call(base, ACCUSE_PATH, {**body, "typed": "4712"}, token=token)[0] == 400             # the number was not typed
    assert call(base, ACCUSE_PATH, {**body, "typed": ""}, token=token)[0] == 400
    assert call(base, ACCUSE_PATH, {"employee_number": "9999", "typed": "9999"}, token=token)[0] == 409   # no draft for this person
    assert call(base, ACCUSE_PATH, {**body, "case_id": "C-777"}, token=token)[0] == 409          # not this case
    assert app.client.transport.sent_accusations == [] and app.client.ledger() == []

    status, sent = call(base, ACCUSE_PATH, body, token=token)
    assert status == 200 and sent["mode"] == "mock" and sent["name"] == "Alex Example" and sent["answer"] == {"status": "mock-accepted"}
    assert [a["employee_id"] for a in app.client.transport.sent_accusations] == ["4711"]
    assert [e["event"] for e in app.client.ledger()] == ["accusation_sent", "accusation_answer"]
    status, state = call(base, "/api/state")
    assert [a["employee_id"] for a in state["accused"]] == ["4711"]
    assert call(base, ACCUSE_PATH, body, token=token)[0] in (409, 429)                           # never twice, never in quick succession
    assert len(app.client.transport.sent_accusations) == 1


def test_two_drafts_for_one_person_need_the_case(tmp_path, serve):
    app = with_draft(mock_app(tmp_path), drafts=(DRAFT, {**DRAFT, "case_id": "C-002"}))
    base = switched_on(app, serve)
    status, answer = call(base, ACCUSE_PATH, {"employee_number": "4711", "typed": "4711"}, token=app.session_token)
    assert status == 409 and "found 2" in answer["error"] and app.client.transport.sent_accusations == []
    assert call(base, ACCUSE_PATH, {"employee_number": "4711", "typed": "4711", "case_id": "C-002"}, token=app.session_token)[0] == 200


def test_an_accusation_may_only_cite_documents_we_received(tmp_path, serve):
    app = with_draft(mock_app(tmp_path), drafts=({**DRAFT, "document_ids": ["DOC-NEVER-RECEIVED"]},))
    base = switched_on(app, serve)
    status, answer = call(base, ACCUSE_PATH, {"employee_number": "4711", "typed": "4711"}, token=app.session_token)
    assert status == 409 and "never received" in answer["error"] and app.client.transport.sent_accusations == []


def test_a_live_accusation_needs_the_pin_and_readonly_refuses(tmp_path, serve):
    transport = FakeLive()
    client = SampleClient(transport, case="t", cap=5, cache_dir=tmp_path / "cache", ledger_path=tmp_path / "ledger.jsonl")
    app = with_draft(Cockpit(dataset(tmp_path), live=True, client=client, pin="246810", config=LIVE_CONFIG))
    base = switched_on(app, serve)
    body = {"employee_number": "4711", "typed": "4711"}
    assert call(base, ACCUSE_PATH, body, token=app.session_token)[0] == 403
    assert call(base, ACCUSE_PATH, {**body, "pin": "000000"}, token=app.session_token)[0] == 403
    assert transport.sent_accusations == []
    assert call(base, ACCUSE_PATH, {**body, "pin": "246810"}, token=app.session_token)[0] == 200
    assert len(transport.sent_accusations) == 1

    other = tmp_path / "ro"
    other.mkdir()
    closed = Cockpit(dataset(other), readonly=True, cache_dir=other / "cache", ledger_path=other / "ledger.jsonl", config=CONFIG)
    base = serve(closed)
    assert call(base, ACCUSE_PATH, body, token=closed.session_token)[0] == 403 and closed.client.ledger() == []


# ---- budget mode: not more than a few units per kind of case ----------------------------------------------------------

def test_a_budget_spends_at_most_the_given_number_of_units_on_one_kind_of_case(tmp_path, monkeypatch, serve):
    from server.app import BUDGET_PATH
    from tests.test_server import DOC_CONFIG, EIGHT, SEVEN, layer_b_app

    no_stop_line = {**DOC_CONFIG, "layer_b": {"stop_below_expected_persons_per_unit": 0.0}}
    app = layer_b_app(tmp_path, monkeypatch, config=no_stop_line)
    base = switched_on(app, serve)
    assert call(base, BUDGET_PATH, {"units": 5, "per_kind": "0"}, token=app.session_token)[0] == 400
    assert call(base, BUDGET_PATH, {"units": 5, "per_kind": "two"}, token=app.session_token)[0] == 400
    assert app.client.transport.sent_ids == []
    status, report = call(base, BUDGET_PATH, {"units": 5, "per_kind": 1}, token=app.session_token)
    assert status == 200 and report["per_kind"] == 1 and report["units_used"] == 2
    assert [s["transaction_id"] for s in report["steps"]] == [EIGHT[0], SEVEN]                # one of each kind, although three more units were free
    assert "limit of 1 per budget" in report["stopped_because"]
    assert len({s["family"] for s in report["steps"]}) == 2

    other = tmp_path / "second"
    other.mkdir()
    unlimited = layer_b_app(other, monkeypatch, config=no_stop_line)
    base = switched_on(unlimited, serve)
    status, report = call(base, BUDGET_PATH, {"units": 3, "per_kind": ""}, token=unlimited.session_token)   # empty: no limit, as before
    assert status == 200 and report["per_kind"] is None and report["units_used"] == 3


def test_an_accusation_the_api_refused_does_not_stand_and_may_be_sent_again(tmp_path, serve):
    class Refusing(FakeLive):
        """Refuses the first accusation like a rate limit, takes the second."""

        def send_accusation(self, accusation):
            self.sent_accusations.append(accusation)
            if len(self.sent_accusations) == 1:
                return {"http_status": 429, "message": "Per-minute request limit reached; retry in 57 seconds."}
            return {"http_status": 200, "accusation_id": "A-1"}

    transport = Refusing()
    client = SampleClient(transport, case="t", cap=5, cache_dir=tmp_path / "cache", ledger_path=tmp_path / "ledger.jsonl")
    app = with_draft(Cockpit(dataset(tmp_path), live=True, client=client, pin="246810", config=LIVE_CONFIG))
    base = switched_on(app, serve)
    body = {"employee_number": "4711", "typed": "4711", "pin": "246810"}
    status, answer = call(base, ACCUSE_PATH, body, token=app.session_token)
    assert status == 502 and "HTTP 429" in answer["error"] and "does not stand" in answer["error"]
    assert call(base, "/api/state")[1]["accused"] == []                         # the page keeps proposing the person
    app._last_accusation = 0.0                                                   # the pause between two accusations is over
    status, answer = call(base, ACCUSE_PATH, body, token=app.session_token)
    assert status == 200 and answer["answer"]["accusation_id"] == "A-1" and len(transport.sent_accusations) == 2
    assert [a["employee_id"] for a in call(base, "/api/state")[1]["accused"]] == ["4711"]
    app._last_accusation = 0.0
    assert call(base, ACCUSE_PATH, body, token=app.session_token)[0] == 409      # taken once: never a second time
    assert len(transport.sent_accusations) == 2


def test_on_the_counted_api_the_page_sends_no_accusation_until_the_config_says_so(tmp_path, serve):
    transport = FakeLive()
    client = SampleClient(transport, case="t", cap=5, cache_dir=tmp_path / "cache", ledger_path=tmp_path / "ledger.jsonl")
    app = with_draft(Cockpit(dataset(tmp_path), live=True, client=client, pin="246810", config=CONFIG))   # no yes in the config
    base = switched_on(app, serve)
    status, answer = call(base, ACCUSE_PATH, {"employee_number": "4711", "typed": "4711", "pin": "246810"}, token=app.session_token)
    assert status == 403 and "switched off" in answer["error"] and transport.sent_accusations == [] and app.client.ledger() == []
    assert call(base, "/api/state")[1]["accuse_from_page"] is False
    other = tmp_path / "m"
    other.mkdir()
    assert mock_app(other).state()["accuse_from_page"] is True                    # a mock always offers it: the flow can be practised


def test_an_accusation_without_an_answer_is_settled_against_the_list_of_the_api(tmp_path, serve):
    class Dropping(FakeLive):
        """The connection drops after the accusation left; later the API's list shows whether it arrived."""
        listed: list = []

        def send_accusation(self, accusation):
            self.sent_accusations.append(accusation)
            raise ConnectionError("connection dropped")

        def list_accusations(self):
            return {"limit": 200, "accusations": self.listed}

    transport = Dropping()
    client = SampleClient(transport, case="t", cap=5, cache_dir=tmp_path / "cache", ledger_path=tmp_path / "ledger.jsonl")
    app = with_draft(Cockpit(dataset(tmp_path), live=True, client=client, pin="246810", config=LIVE_CONFIG))
    base = switched_on(app, serve)
    body = {"employee_number": "4711", "typed": "4711", "pin": "246810"}
    assert call(base, ACCUSE_PATH, body, token=app.session_token)[0] == 502
    state = call(base, "/api/state")[1]
    assert [a["employee_id"] for a in state["accusations_open"]] == ["4711"]     # its own card on the page
    app._last_accusation = 0.0
    status, answer = call(base, ACCUSE_PATH, body, token=app.session_token)
    assert status == 409 and "no answer was recorded" in answer["error"] and len(transport.sent_accusations) == 1   # never blindly again

    assert call(base, "/api/accusations/settle", {"employee_number": "4711"}, token=app.session_token)[0] == 403   # the PIN
    status, settled = call(base, "/api/accusations/settle", {"employee_number": "4711", "pin": "246810"}, token=app.session_token)
    assert status == 200 and settled["stands"] is False                           # the API does not list it: it never arrived
    state = call(base, "/api/state")[1]
    assert state["accusations_open"] == [] and state["accused"] == []

    transport.listed = [{"accusation_id": "A-9", "name": "Alex Example", "employee_id": "4711"}]
    transport.send_accusation = lambda accusation: (_ for _ in ()).throw(ConnectionError("dropped again"))
    app._last_accusation = 0.0
    assert call(base, ACCUSE_PATH, body, token=app.session_token)[0] == 502
    status, settled = call(base, "/api/accusations/settle", {"employee_number": "4711", "pin": "246810"}, token=app.session_token)
    assert status == 200 and settled["stands"] is True and settled["answer"]["accusation_id"] == "A-9"
    assert [a["employee_id"] for a in call(base, "/api/state")[1]["accused"]] == ["4711"]
