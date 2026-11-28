import base64
import json

import pytest

from partners import _common as common
from partners import vonage_verify as vonage
from partners._common import ApprovalRequired, NetworkError
from partners.vonage_verify import VonageVerify
from tests.partners.fakes import FakeHttp, files_under, reply

KEY, SECRET = "not-a-key", "not-a-secret"
TOKEN = base64.b64encode(f"{KEY}:{SECRET}".encode()).decode()
PHONE = "+49 151 000 00 00"       # an invented number
DIGITS = "491510000000"
RID = "c11236f4-00bf-4b89-84ba-88b25df97315"
OTHER = "90596ac8-e1f1-46a9-a80f-ebd55e2296ae"
STARTED = reply(202, {"request_id": RID})
COMPLETED = reply(200, {"request_id": RID, "status": "completed"})


class Clock:
    def __init__(self, now=1_800_000_000.0):
        self.now = now

    def __call__(self):
        return self.now


@pytest.fixture
def live(monkeypatch):
    monkeypatch.setenv("VONAGE_API_KEY", KEY)
    monkeypatch.setenv("VONAGE_API_SECRET", SECRET)
    monkeypatch.setenv("APPROVER_PHONE", PHONE)


def make(tmp_path, *answers, **kw):
    http = FakeHttp(*answers)
    return VonageVerify(http=http, cache_dir=tmp_path / "vonage", **kw), http


@pytest.mark.parametrize("text, digits", [
    ("+49 151 000 00 00", "491510000000"),
    ("0049 (151) 000-00.00", "491510000000"),
    ("+1 212 555 0100", "12125550100"),
    ("0151 0000000", None),          # national: the country is unknown
    ("491510000000", None),          # no prefix: could be national
    ("+49 151", None),               # too short
    ("+0 151 0000000", None),
    ("+49 151 CALL ME", None),
    ("", None),
    (None, None),
])
def test_phone_must_be_international(text, digits):
    assert vonage.normalise_phone(text) == digits


def test_start_sends_one_sms_request(tmp_path, live):
    verify, http = make(tmp_path, STARTED)
    answer = verify.start(approved_by_marcel=True)
    assert answer == {"status": "sent", "request_id": RID, "code_valid_s": 300, "replay": False}
    call = http.calls[0]
    assert (call["method"], call["url"], call["timeout"]) == ("POST", "https://api.nexmo.com/v2/verify", 15.0)
    assert call["headers"]["Authorization"] == f"Basic {TOKEN}" and call["headers"]["Content-Type"] == "application/json"
    assert http.sent_json() == {"brand": "Paper Trail", "workflow": [{"channel": "sms", "to": DIGITS}],
                                "code_length": 6, "channel_timeout": 300}
    assert len(vonage.BRAND) <= 16


def test_nothing_personal_or_secret_is_written(tmp_path, live):
    verify, _ = make(tmp_path, STARTED, COMPLETED)
    out = [verify.start(approved_by_marcel=True), verify.check(RID, "123456", approved_by_marcel=True), verify.state()]
    written = files_under(tmp_path) + json.dumps(out)
    for secret in (KEY, SECRET, TOKEN, DIGITS, "0000000", "123456"):
        assert secret not in written
    assert "<APPROVER_PHONE>" in written and "<not stored>" in written and len(list((tmp_path / "vonage").iterdir())) == 2


def test_a_second_live_start_sends_a_second_sms(tmp_path, live):
    verify, http = make(tmp_path, STARTED, reply(202, {"request_id": OTHER}))
    assert verify.start(approved_by_marcel=True)["request_id"] == RID
    assert verify.start(approved_by_marcel=True)["request_id"] == OTHER  # never answered from the cache
    assert len(http.calls) == 2


def test_check_opens_the_gate_for_its_subject_until_a_stated_time(tmp_path, live):
    clock = Clock()
    verify, http = make(tmp_path, STARTED, COMPLETED, clock=clock)
    assert verify.state() == {"verified": False, "verified_until": None, "subject": None, "replay": False}
    assert not verify.allows("accusation-1")
    verify.start(subject="accusation-1", approved_by_marcel=True)
    assert not verify.allows("accusation-1")  # a sent code is not a confirmed code

    answer = verify.check(RID, " 123456 ", approved_by_marcel=True)
    assert answer["status"] == "verified" and answer["replay"] is False
    assert http.calls[1]["url"] == f"https://api.nexmo.com/v2/verify/{RID}" and http.sent_json() == {"code": "123456"}
    assert verify.allows("accusation-1") and not verify.allows("accusation-2") and not verify.allows()
    state = verify.state()
    assert state["verified"] and state["subject"] == "accusation-1" and state["verified_until"] == answer["verified_until"]
    assert state["verified_until"] == common.timestamp(clock.now + 600)

    clock.now += 599
    assert verify.allows("accusation-1")
    clock.now += 1
    assert not verify.allows("accusation-1") and verify.state()["verified"] is False


def test_close_ends_the_release(tmp_path, live):
    verify, _ = make(tmp_path, STARTED, COMPLETED)
    verify.start(approved_by_marcel=True)
    verify.check(RID, "123456", approved_by_marcel=True)
    assert verify.allows()
    verify.close()
    assert not verify.allows() and verify.state()["verified"] is False


@pytest.mark.parametrize("status, title, reason", [
    (400, "Invalid Code", "wrong code"),
    (404, "Not Found", "unknown or expired request: start again"),
    (409, "Conflict", "this request does not expect a code now"),
    (410, "Invalid Code", "too many wrong codes: start again"),
])
def test_a_refused_code_keeps_the_gate_shut(tmp_path, live, status, title, reason):
    problem = {"type": "https://developer.vonage.com/api-errors", "title": title, "detail": "The code 999999 was not accepted.", "instance": "x"}
    verify, _ = make(tmp_path, STARTED, reply(status, problem))
    verify.start(approved_by_marcel=True)
    answer = verify.check(RID, "999999", approved_by_marcel=True)
    assert answer == {"status": "rejected", "reason": reason, "replay": False,
                      "detail": f"HTTP {status}: {title} The code <redacted> was not accepted."}
    assert not verify.allows() and len(list((tmp_path / "vonage").iterdir())) == 1  # only the start was recorded


@pytest.mark.parametrize("answer, expected", [
    (reply(401, {"title": "Unauthorized", "detail": f"Bad credentials {TOKEN}"}), "HTTP 401: Unauthorized Bad credentials <redacted>"),
    (reply(402, {"title": "Low balance"}), "HTTP 402: Low balance"),
    (reply(422, {"title": "Invalid params", "detail": f"to: {DIGITS} is not reachable"}), "HTTP 422: Invalid params to: <redacted> is not reachable"),
    (reply(429, {"title": "Rate Limit Hit"}), "HTTP 429: Rate Limit Hit"),
    (reply(500, b"<html>oops</html>"), "HTTP 500: <html>oops</html>"),
    (reply(202, {"unexpected": True}), "HTTP 202"),
    (NetworkError("ConnectionRefusedError: refused"), "no answer from Vonage: ConnectionRefusedError: refused"),
])
def test_start_failures_degrade_and_record_nothing(tmp_path, live, answer, expected):
    verify, _ = make(tmp_path, answer)
    result = verify.start(approved_by_marcel=True)
    assert result["status"] == "not_available" and result["reason"].startswith(expected)
    assert not (tmp_path / "vonage").exists() and not verify.allows()


@pytest.mark.parametrize("answer", [
    reply(401, {"title": "Unauthorized"}), reply(429, {"title": "Rate Limit Hit"}), reply(500, b"oops"),
    reply(200, {"request_id": RID, "status": "pending"}), NetworkError("TimeoutError: timed out", timed_out=True),
])
def test_check_failures_degrade_and_verify_nothing(tmp_path, live, answer):
    verify, _ = make(tmp_path, STARTED, answer)
    verify.start(approved_by_marcel=True)
    assert verify.check(RID, "123456", approved_by_marcel=True)["status"] == "not_available"
    assert not verify.allows() and verify.state()["verified"] is False


def test_a_code_still_open_is_reported_and_binds_no_new_subject(tmp_path, live):
    conflict = {"title": "Conflict", "detail": "Concurrent verifications to the same number are not allowed", "request_id": RID}
    verify, _ = make(tmp_path, reply(409, conflict), COMPLETED)
    answer = verify.start(subject="accusation-2", approved_by_marcel=True)
    assert answer["status"] == "in_progress" and answer["request_id"] == RID and "Concurrent" in answer["reason"]
    assert verify.check(RID, "123456", approved_by_marcel=True)["status"] == "verified"
    assert not verify.allows("accusation-2") and not verify.allows()  # the old code was sent for something else
    assert verify.state()["subject"] is None


def test_a_live_check_never_trusts_an_old_completed(tmp_path, live):
    verify, http = make(tmp_path, STARTED, COMPLETED, reply(404, {"title": "Not Found"}))
    verify.start(approved_by_marcel=True)
    assert verify.check(RID, "123456", approved_by_marcel=True)["status"] == "verified"
    verify.close()
    again = verify.check(RID, "123456", approved_by_marcel=True)  # same request, same code: asked again, not read from disk
    assert again["status"] == "rejected" and len(http.calls) == 3 and not verify.allows()


def test_replay_answers_from_the_recording_and_is_marked(tmp_path, live, monkeypatch):
    recorder, _ = make(tmp_path, STARTED, COMPLETED)
    recorder.start(approved_by_marcel=True)
    recorder.check(RID, "123456", approved_by_marcel=True)

    monkeypatch.delenv("VONAGE_API_KEY")
    monkeypatch.delenv("VONAGE_API_SECRET")
    replay, http = make(tmp_path, replay=True)  # no scripted answer: any request would fail the test
    assert replay.state()["replay"] is True
    first = replay.start(subject="accusation-1")  # the second call for this request: a cache hit, no approval needed
    assert first == {"status": "sent", "request_id": RID, "code_valid_s": 300, "replay": True}
    assert replay.check(RID, "654321") == {"status": "not_available", "partner": "vonage", "replay": True,
                                           "reason": "replay: no recorded check for this request and code"}
    assert not replay.allows("accusation-1", accept_replay=True)
    done = replay.check(RID, "123456")
    assert done["status"] == "verified" and done["replay"] is True and http.calls == []
    assert not replay.allows("accusation-1")                       # a replay releases nothing real
    assert replay.allows("accusation-1", accept_replay=True)       # a mock demo may accept it
    assert not replay.allows("accusation-2", accept_replay=True)
    assert replay.state()["replay"] is True


def test_replay_without_a_recording_is_not_available(tmp_path, live):
    replay, http = make(tmp_path, replay=True)
    assert replay.start()["status"] == "not_available" and replay.check(RID, "123456")["status"] == "not_available"
    assert http.calls == []


def test_disabled_without_keys_or_when_switched_off(tmp_path, monkeypatch):
    monkeypatch.setenv("APPROVER_PHONE", PHONE)
    verify, http = make(tmp_path)
    assert not vonage.enabled()
    assert verify.start(approved_by_marcel=True)["status"] == "not_available"
    assert verify.check(RID, "123456", approved_by_marcel=True)["status"] == "not_available"
    monkeypatch.setenv("VONAGE_API_KEY", KEY)
    assert not vonage.enabled()  # the secret is missing
    monkeypatch.setenv("VONAGE_API_SECRET", SECRET)
    assert vonage.enabled()
    monkeypatch.setenv("VONAGE_ENABLED", "0")
    assert not vonage.enabled() and verify.start(approved_by_marcel=True)["status"] == "not_available"
    assert http.calls == []


def test_nothing_is_sent_without_approval(tmp_path, live):
    verify, http = make(tmp_path)
    with pytest.raises(ApprovalRequired, match="SMS"):
        verify.start()
    with pytest.raises(ApprovalRequired, match="code check"):
        verify.check(RID, "123456")
    assert http.calls == []


@pytest.mark.parametrize("number", [None, "0151 0000000", "call me"])
def test_no_sms_without_an_international_number(tmp_path, live, monkeypatch, number):
    verify, http = make(tmp_path)
    if number is None:
        monkeypatch.delenv("APPROVER_PHONE")
        answer = verify.start(approved_by_marcel=True)
    else:
        answer = verify.start(number, approved_by_marcel=True)
    assert answer["status"] == "not_available" and "APPROVER_PHONE" in answer["reason"] and http.calls == []


@pytest.mark.parametrize("request_id, code", [
    ("../../v1/accounts", "123456"), (RID + "/next_workflow", "123456"), ("short", "123456"),
    (RID, "12"), (RID, "12 34 56"), (RID, "<script>"), (RID, ""),
])
def test_malformed_input_is_rejected_before_any_request(tmp_path, live, request_id, code):
    verify, http = make(tmp_path)
    assert verify.check(request_id, code, approved_by_marcel=True)["status"] == "rejected" and http.calls == []


def test_cli_is_a_dry_run_by_default(live, capsys):
    assert vonage.main(["start"]) == 0  # the sandbox would fail the test if this opened a connection
    assert vonage.main(["check", RID, "123456", "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert '"to": "<APPROVER_PHONE>"' in out and "APPROVER_PHONE: set, international format" in out
    assert f"https://api.nexmo.com/v2/verify/{RID}" in out and '"code": "<code>"' in out
    assert out.count("Dry run: nothing was sent.") == 2
    for secret in (KEY, SECRET, TOKEN, DIGITS, "151", "123456"):
        assert secret not in out


def test_cli_sends_only_with_the_flag(live, monkeypatch, capsys):
    http = FakeHttp(STARTED, reply(400, {"title": "Invalid Code"}))
    monkeypatch.setattr(common, "urllib_http", http)
    assert vonage.main(["start", "--approved-by-marcel"]) == 0
    assert vonage.main(["check", RID, "000000", "--approved-by-marcel"]) == 1
    out = capsys.readouterr().out
    assert '"status": "sent"' in out and '"reason": "wrong code"' in out and len(http.calls) == 2
    assert http.calls[0]["headers"]["Authorization"] == f"Basic {TOKEN}" and TOKEN not in out and DIGITS not in out
