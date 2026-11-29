"""Four eyes for an accusation sent from the cockpit: a one-time code for exactly one draft (Vonage Verify).

Offline only, and no test here can cause an SMS: the Vonage keys and the approver's number are removed, the keys
file is never read, and the partners' HTTP layer is replaced by a failure. Where the real verifier class is used
it talks to a scripted HTTP layer with an invented number.
"""

from __future__ import annotations

import json
import os

import pytest

import engine.env
import partners._common as common
from engine import export as exporter
from engine.config import load_config
from partners._common import NetworkError
from partners.vonage_verify import SimulatedVerify, VonageVerify
from sampling.client import SampleClient
from server.app import ACCUSE_CODE_PATH, ACCUSE_PATH, PAGE, SEND_PATH, Cockpit, draft_digest
from tests.partners.fakes import FakeHttp, files_under, reply
from tests.synthetic import CONFIG, DOC_CONFIG
from tests.test_cockpit_decisions import DRAFT, with_draft
from tests.test_server import FakeLive, call, dataset, layer_b_app, mock_app, serve  # noqa: F401  (serve is a fixture)

GATE = {**CONFIG, "cockpit": {"accuse_four_eyes_sms": True}}
LIVE_GATE = {**CONFIG, "cockpit": {"accuse_from_page_live": True, "accuse_four_eyes_sms": True}}
OTHER = {**DRAFT, "case_id": "C-002", "person_id": "P-2", "name": "Berta Example", "employee_id": "4712"}
BODY = {"employee_number": "4711", "typed": "4711"}
PIN = "246810"
PHONE, DIGITS = "+49 151 000 00 00", "491510000000"       # an invented number
RID = "c11236f4-00bf-4b89-84ba-88b25df97315"
CODE = "482913"


@pytest.fixture(autouse=True)
def no_sms(monkeypatch, tmp_path):
    for name in ("VONAGE_API_KEY", "VONAGE_API_SECRET", "APPROVER_PHONE", "VONAGE_ENABLED"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(engine.env, "_loaded", True)          # the real keys file is never read
    monkeypatch.setattr(engine.env, "KEYS_FILE", tmp_path / "no-keys.env")
    monkeypatch.setattr(common, "CACHE_ROOT", tmp_path / "partner-cache")

    def refuse(*args, **kwargs):
        raise AssertionError("a cockpit test tried to reach a partner")

    monkeypatch.setattr(common, "urllib_http", refuse)
    monkeypatch.setattr(common.OPENER, "open", refuse)


class RecordingVerifier:
    """A verifier that knows one code and writes down what it was asked."""

    simulated = False

    def __init__(self, code=CODE):
        self.code, self.starts, self.checks, self.closed = code, [], [], 0
        self._subjects, self._confirmed = {}, None

    def start(self, phone_number=None, *, subject="", approved_by_marcel=False):
        self.starts.append({"phone_number": phone_number, "subject": subject, "approved": approved_by_marcel})
        request_id = f"request-{len(self.starts):04d}"
        self._subjects[request_id] = subject
        return {"status": "sent", "request_id": request_id, "code_valid_s": 300, "replay": False}

    def check(self, request_id, code, *, approved_by_marcel=False):
        self.checks.append({"request_id": request_id, "approved": approved_by_marcel})
        if code != self.code:
            return {"status": "rejected", "reason": "wrong code", "replay": False}
        self._confirmed = self._subjects.get(request_id)
        return {"status": "verified", "request_id": request_id, "replay": False}

    def allows(self, subject="", *, accept_replay=False):
        return self._confirmed is not None and self._confirmed == subject

    def state(self):
        return {"verified": self._confirmed is not None, "verified_until": "later" if self._confirmed else None,
                "subject": self._confirmed, "replay": False}

    def close(self):
        self.closed += 1
        self._confirmed = None


def gated_mock(tmp_path, drafts=(DRAFT,), **kw):
    return with_draft(Cockpit(dataset(tmp_path), cache_dir=tmp_path / "cache", ledger_path=tmp_path / "ledger.jsonl", config=GATE, **kw), drafts)


def gated_live(tmp_path, verifier, config=LIVE_GATE, drafts=(DRAFT,)):
    transport = FakeLive()
    client = SampleClient(transport, case="t", cap=5, cache_dir=tmp_path / "cache", ledger_path=tmp_path / "ledger.jsonl")
    return with_draft(Cockpit(dataset(tmp_path), live=True, client=client, pin=PIN, config=config, verifier=verifier), drafts), transport


def switch_on(app, serve):
    base = serve(app)
    assert call(base, "/api/switch", {"interface": "cortea", "on": True}, token=app.session_token)[0] == 200
    return base


def nothing_left(app, transport):
    """No accusation went out, no pause was started, nobody is marked."""
    return (transport.sent_accusations == [] and app.client.ledger() == [] and app._last_accusation == 0.0
            and app.state()["accused"] == [])


# ---- off by default ----------------------------------------------------------------------------------------------------

def test_the_code_is_off_by_default_and_the_accusation_path_is_what_it_was(tmp_path, serve):
    assert load_config()["cockpit"]["accuse_four_eyes_sms"] is False
    unused = RecordingVerifier()
    app = with_draft(Cockpit(dataset(tmp_path), cache_dir=tmp_path / "cache", ledger_path=tmp_path / "ledger.jsonl",
                             config=CONFIG, verifier=unused))
    assert app.four_eyes is False and app.verifier is None            # the switch decides, not the argument
    base = switch_on(app, serve)
    assert call(base, "/api/state")[1]["four_eyes"] == {"on": False}
    status, answer = call(base, ACCUSE_CODE_PATH, {"employee_number": "4711"}, token=app.session_token)
    assert status == 409 and "switched off" in answer["error"]
    status, sent = call(base, ACCUSE_PATH, BODY, token=app.session_token)                     # no code asked, none needed
    assert status == 200 and sent["answer"] == {"status": "mock-accepted"}
    assert unused.starts == [] and unused.checks == []


def test_a_readonly_cockpit_has_no_code_even_when_the_config_asks_for_one(tmp_path, serve):
    app = Cockpit(dataset(tmp_path), readonly=True, cache_dir=tmp_path / "cache", ledger_path=tmp_path / "ledger.jsonl", config=LIVE_GATE)
    assert app.four_eyes is False and app.verifier is None
    base = serve(app)
    assert call(base, ACCUSE_CODE_PATH, {"employee_number": "4711"}, token=app.session_token)[0] == 403


# ---- a mock or a rehearsal: simulated, never Vonage ------------------------------------------------------------------

def test_a_mock_simulates_the_code_and_a_wrong_or_missing_one_sends_nothing(tmp_path, serve):
    app = gated_mock(tmp_path)
    assert isinstance(app.verifier, SimulatedVerify)                  # never the real service outside live mode
    transport, token = app.client.transport, app.session_token
    base = switch_on(app, serve)
    state = call(base, "/api/state")[1]["four_eyes"]
    assert state == {"on": True, "simulated": True, "asked_for": [], "confirmed_for": None, "confirmed_until": None}

    status, answer = call(base, ACCUSE_PATH, {**BODY, "code": "000000"}, token=token)         # no code was asked for this draft
    assert status == 409 and "no code was asked" in answer["error"] and nothing_left(app, transport)

    status, asked = call(base, ACCUSE_CODE_PATH, {"employee_number": "4711"}, token=token)
    assert status == 200 and asked["status"] == "sent" and asked["simulated"] is True and len(asked["code"]) == 6
    assert "request_id" not in asked
    digest = draft_digest(DRAFT)
    assert call(base, "/api/state")[1]["four_eyes"]["asked_for"] == [digest]

    status, answer = call(base, ACCUSE_PATH, BODY, token=token)                                # the code is missing
    assert status == 400 and "type the code" in answer["error"] and nothing_left(app, transport)
    wrong = "000000" if asked["code"] != "000000" else "111111"
    status, answer = call(base, ACCUSE_PATH, {**BODY, "code": wrong}, token=token)
    assert status == 403 and "wrong code" in answer["error"] and nothing_left(app, transport)

    status, sent = call(base, ACCUSE_PATH, {**BODY, "code": asked["code"]}, token=token)
    assert status == 200 and sent["name"] == "Alex Example"
    assert [a["employee_id"] for a in transport.sent_accusations] == ["4711"]
    assert [e["event"] for e in app.client.ledger()] == ["accusation_sent", "accusation_answer"]
    after = call(base, "/api/state")[1]["four_eyes"]                  # the accusation is out: the next one needs a new code
    assert after["asked_for"] == [] and after["confirmed_for"] is None


def test_a_rehearsal_simulates_the_code_too(tmp_path):
    folder = dataset(tmp_path)
    app = Cockpit(folder, rehearsal=True, answers_dir=tmp_path / "answers", config=GATE)
    assert app.four_eyes is True and isinstance(app.verifier, SimulatedVerify)


def test_three_wrong_codes_end_a_simulated_code_and_an_old_one_expires():
    now = [1_800_000_000.0]
    verify = SimulatedVerify(clock=lambda: now[0], make_code=lambda: CODE)
    started = verify.start(subject="draft-a")
    assert started["code"] == CODE and started["simulated"] is True
    for _ in range(2):
        assert verify.check(started["request_id"], "000000")["reason"] == "wrong code"
    assert "too many wrong codes" in verify.check(started["request_id"], "000000")["reason"]
    assert verify.check(started["request_id"], CODE)["status"] == "rejected" and not verify.allows("draft-a")

    started = verify.start(subject="draft-a")
    now[0] += 301                                                     # the code can be entered for five minutes
    assert verify.check(started["request_id"], CODE)["status"] == "rejected"
    started = verify.start(subject="draft-a")
    assert verify.check(started["request_id"], CODE)["status"] == "verified"
    assert verify.allows("draft-a") and not verify.allows("draft-b") and verify.state()["subject"] == "draft-a"
    now[0] += 601                                                     # a confirmed code keeps the gate open for ten minutes
    assert not verify.allows("draft-a") and verify.state()["verified"] is False


# ---- bound to the draft ---------------------------------------------------------------------------------------------------

def test_a_code_releases_only_the_draft_it_was_asked_for(tmp_path, serve):
    app = gated_mock(tmp_path, drafts=(DRAFT, OTHER))
    transport, token = app.client.transport, app.session_token
    base = switch_on(app, serve)
    code = call(base, ACCUSE_CODE_PATH, {"employee_number": "4711"}, token=token)[1]["code"]

    status, answer = call(base, ACCUSE_PATH, {"employee_number": "4712", "typed": "4712", "code": code}, token=token)
    assert status == 409 and "no code was asked for this draft" in answer["error"] and nothing_left(app, transport)

    changed = {**DRAFT, "reasoning": DRAFT["reasoning"] + " One more sentence that an answer added after the code was sent."}
    drafts_file = app.out_dir / "accusation_drafts.json"
    drafts_file.write_text(json.dumps({"drafts": [changed, OTHER]}), encoding="utf-8")
    os.utime(drafts_file, (drafts_file.stat().st_atime, drafts_file.stat().st_mtime + 5))    # the server rereads a changed file
    status, answer = call(base, ACCUSE_PATH, {**BODY, "code": code, "draft_sha256": draft_digest(changed)}, token=token)
    assert status == 409 and "no code was asked for this draft" in answer["error"] and nothing_left(app, transport)
    status, answer = call(base, ACCUSE_PATH, {**BODY, "code": code, "draft_sha256": draft_digest(DRAFT)}, token=token)
    assert status == 409 and "draft changed" in answer["error"] and nothing_left(app, transport)   # the gate that was there before


def test_a_code_is_refused_for_a_draft_that_is_not_the_one_shown(tmp_path, serve):
    app = gated_mock(tmp_path)
    base = switch_on(app, serve)
    status, answer = call(base, ACCUSE_CODE_PATH, {"employee_number": "4711", "draft_sha256": "0" * 64}, token=app.session_token)
    assert status == 409 and "No code was sent" in answer["error"]
    assert call(base, ACCUSE_CODE_PATH, {"employee_number": "9999"}, token=app.session_token)[0] == 409      # no draft for this person
    assert call(base, ACCUSE_CODE_PATH, {}, token=app.session_token)[0] == 409
    assert call(base, "/api/state")[1]["four_eyes"]["asked_for"] == []


def test_no_code_is_sent_for_a_draft_that_changed_or_may_be_out_of_date(tmp_path, monkeypatch, serve):
    app = gated_mock(tmp_path)
    base, token = switch_on(app, serve), app.session_token
    call(base, "/api/state")                                          # the page was given the draft as it is now
    changed = {**DRAFT, "reasoning": "A different reasoning that the exporter wrote after the auditor had read the briefing."}
    (app.out_dir / "accusation_drafts.json").write_text(json.dumps({"drafts": [changed]}), encoding="utf-8")
    app._files.clear()
    status, answer = call(base, ACCUSE_CODE_PATH, {"employee_number": "4711"}, token=token)   # no digest sent: the one shown counts
    assert status == 409 and "draft changed" in answer["error"] and "No code was sent" in answer["error"]
    assert app.four_eyes_state()["asked_for"] == []

    other = tmp_path / "stale"
    other.mkdir()
    stale = with_draft(layer_b_app(other, monkeypatch, config={**DOC_CONFIG, "cockpit": {"accuse_four_eyes_sms": True}}))
    base, token = switch_on(stale, serve), stale.session_token

    def broken_export(*args, **kwargs):
        raise ValueError("simulated failure of the rebuild after an answer")

    monkeypatch.setattr(exporter, "export", broken_export)
    assert stale.refresh(wait=True) is False
    status, answer = call(base, ACCUSE_CODE_PATH, {"employee_number": "4711"}, token=token)
    assert status == 409 and "could not be rebuilt" in answer["error"] and stale.four_eyes_state()["asked_for"] == []


# ---- asking for a code is a send --------------------------------------------------------------------------------------------

def test_asking_for_a_code_stands_behind_token_switch_and_pin(tmp_path, serve):
    verifier = RecordingVerifier()
    app, transport = gated_live(tmp_path, verifier)
    base, token = serve(app), app.session_token
    ask = {"employee_number": "4711", "pin": PIN}
    assert call(base, ACCUSE_CODE_PATH, ask)[0] == 403                                            # no session token
    assert call(base, ACCUSE_CODE_PATH, ask, token="guess")[0] == 403
    assert call(base, ACCUSE_CODE_PATH, ask, token=token)[0] == 409                               # interface off
    call(base, "/api/switch", {"interface": "cortea", "on": True}, token=token)
    assert call(base, ACCUSE_CODE_PATH, {"employee_number": "4711"}, token=token)[0] == 403       # no PIN
    assert call(base, ACCUSE_CODE_PATH, {**ask, "pin": "000000"}, token=token)[0] == 403
    assert verifier.starts == []

    status, asked = call(base, ACCUSE_CODE_PATH, ask, token=token)
    assert status == 200 and asked == {"status": "sent", "code_valid_s": 300, "simulated": False}   # no code, no number, no request ID
    assert verifier.starts == [{"phone_number": None, "subject": draft_digest(DRAFT), "approved": True}]   # the number is never passed in
    status, answer = call(base, ACCUSE_CODE_PATH, ask, token=token)                                # a second click sends no second SMS
    assert status == 429 and len(verifier.starts) == 1

    assert call(base, ACCUSE_PATH, {**BODY, "pin": PIN, "code": "999999"}, token=token)[0] == 403
    assert nothing_left(app, transport) and verifier.closed == 0
    assert call(base, ACCUSE_PATH, {**BODY, "pin": PIN, "code": CODE}, token=token)[0] == 200
    assert len(transport.sent_accusations) == 1 and verifier.closed == 1


def test_on_the_counted_api_no_code_is_sent_while_the_page_may_not_accuse(tmp_path, serve):
    verifier = RecordingVerifier()
    app, transport = gated_live(tmp_path, verifier, config=GATE)                                  # the code on, the button off
    base = switch_on(app, serve)
    status, answer = call(base, ACCUSE_CODE_PATH, {"employee_number": "4711", "pin": PIN}, token=app.session_token)
    assert status == 403 and "No code was sent" in answer["error"] and verifier.starts == []
    assert call(base, ACCUSE_PATH, {**BODY, "pin": PIN, "code": CODE}, token=app.session_token)[0] == 403
    assert nothing_left(app, transport)


def test_a_request_for_documents_knows_nothing_of_the_code(tmp_path, serve):
    verifier = RecordingVerifier()
    app, transport = gated_live(tmp_path, verifier)
    base = switch_on(app, serve)
    status, answer = call(base, SEND_PATH, {"transaction_id": "TX-0005", "pin": PIN}, token=app.session_token)   # TX-0001 is held already
    assert status == 200 and transport.sent_ids == ["TX-0005"] and verifier.starts == [] and verifier.checks == []


# ---- the real verifier class against a scripted service --------------------------------------------------------------------

@pytest.fixture
def vonage_env(monkeypatch):
    monkeypatch.setenv("VONAGE_API_KEY", "not-a-key")
    monkeypatch.setenv("VONAGE_API_SECRET", "not-a-secret")
    monkeypatch.setenv("APPROVER_PHONE", PHONE)


def test_the_real_verifier_releases_one_draft_and_neither_number_nor_code_is_written_anywhere(tmp_path, serve, vonage_env, capsys):
    http = FakeHttp(reply(202, {"request_id": RID}), reply(400, {"title": "Invalid Code", "detail": "The code is wrong."}),
                    reply(200, {"request_id": RID, "status": "completed"}))
    app, transport = gated_live(tmp_path, VonageVerify(http=http, cache_dir=tmp_path / "vonage"))
    base, token = switch_on(app, serve), app.session_token
    seen = []

    def post(path, body):
        status, answer = call(base, path, body, token=token)
        seen.append(json.dumps(answer))
        return status, answer

    status, asked = post(ACCUSE_CODE_PATH, {"employee_number": "4711", "pin": PIN})
    assert status == 200 and asked == {"status": "sent", "code_valid_s": 300, "simulated": False}
    assert http.sent_json(0)["workflow"] == [{"channel": "sms", "to": DIGITS}]                    # the number from the environment only

    status, answer = post(ACCUSE_PATH, {**BODY, "pin": PIN, "code": "111111"})
    assert status == 403 and "wrong code" in answer["error"] and nothing_left(app, transport)
    status, sent = post(ACCUSE_PATH, {**BODY, "pin": PIN, "code": CODE})
    assert status == 200 and len(transport.sent_accusations) == 1 and len(http.calls) == 3
    assert http.calls[2]["url"].endswith("/" + RID)

    seen.append(json.dumps(call(base, "/api/state")[1]))
    seen.append((tmp_path / "ledger.jsonl").read_text(encoding="utf-8"))
    seen.append(files_under(tmp_path / "vonage"))
    seen.append(files_under(app.out_dir))
    output = capsys.readouterr()
    everything = "\n".join(seen) + output.out + output.err
    for secret in (DIGITS, PHONE, CODE, "111111", "not-a-key", "not-a-secret"):
        assert secret not in everything, secret
    assert RID not in "\n".join(seen[:5])                            # neither the page nor the ledger learns the request ID


def test_without_the_service_or_the_number_nothing_is_sent_and_the_page_says_why(tmp_path, serve, vonage_env, monkeypatch):
    http = FakeHttp(NetworkError("TimeoutError: timed out", timed_out=True))
    app, transport = gated_live(tmp_path, VonageVerify(http=http, cache_dir=tmp_path / "vonage"))
    base, token = switch_on(app, serve), app.session_token
    status, answer = call(base, ACCUSE_CODE_PATH, {"employee_number": "4711", "pin": PIN}, token=token)
    assert status == 503 and "no answer from Vonage" in answer["error"] and "terminal command" in answer["error"]
    assert call(base, "/api/state")[1]["four_eyes"]["asked_for"] == []
    assert call(base, ACCUSE_PATH, {**BODY, "pin": PIN, "code": CODE}, token=token)[0] == 409 and nothing_left(app, transport)

    monkeypatch.delenv("APPROVER_PHONE")
    status, answer = call(base, ACCUSE_CODE_PATH, {"employee_number": "4711", "pin": PIN}, token=token)
    assert status == 503 and "APPROVER_PHONE" in answer["error"] and len(http.calls) == 1 and DIGITS not in json.dumps(answer)


def test_a_recorded_confirmation_never_releases_on_the_counted_api(tmp_path, serve, vonage_env):
    recorder = VonageVerify(http=FakeHttp(reply(202, {"request_id": RID}), reply(200, {"request_id": RID, "status": "completed"})),
                            cache_dir=tmp_path / "vonage")
    assert recorder.start(subject="x", approved_by_marcel=True)["status"] == "sent"               # the scripted layer, not the network
    assert recorder.check(RID, CODE, approved_by_marcel=True)["status"] == "verified"
    app, transport = gated_live(tmp_path, VonageVerify(cache_dir=tmp_path / "vonage", replay=True))
    base, token = switch_on(app, serve), app.session_token
    assert call(base, ACCUSE_CODE_PATH, {"employee_number": "4711", "pin": PIN}, token=token)[0] == 200
    status, answer = call(base, ACCUSE_PATH, {**BODY, "pin": PIN, "code": CODE}, token=token)
    assert status == 403 and "does not release" in answer["error"] and nothing_left(app, transport)


# ---- the page ---------------------------------------------------------------------------------------------------------------

def test_the_page_shows_field_and_button_only_with_the_code_on_and_clears_what_was_typed():
    page = PAGE.read_text(encoding="utf-8")
    assert ACCUSE_CODE_PATH.startswith("/api/send/") and f'post("{ACCUSE_CODE_PATH}"' in page    # the guard hook blocks it for agents
    assert "const fe = !!(s.four_eyes && s.four_eyes.on)" in page
    start = page.index('${!fe ? "" : `')
    for mark in ('id="accuse-code"', 'data-accuse-code='):
        assert page.count(mark) == 1 and page.index(mark) > start                                  # only inside the part the switch opens
    assert page.count("ui.accuseCode = {};") == page.count("ui.accuseTyped = {};") >= 3
    assert "<form" not in page.lower()
