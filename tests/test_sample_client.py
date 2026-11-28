import pytest

from sampling.client import (
    ApprovalRequired,
    CapExceeded,
    LiveTransport,
    MockTransport,
    NotConfigured,
    SampleClient,
    UnsupportedAccusation,
)


class FakeLive(MockTransport):
    """Behaves like the mock but claims to be live, to exercise the approval gate offline."""

    def __init__(self, **kw):
        super().__init__(**kw)
        self.live = True


def make(tmp_path, transport=None, cap=5):
    transport = transport or MockTransport(documents={"T1": {"documents": ["invoice"]}})
    client = SampleClient(
        transport, case="practice", cap=cap,
        cache_dir=tmp_path / "cache", ledger_path=tmp_path / "ledger.jsonl",
    )
    return client, transport


def test_same_id_is_sent_once(tmp_path):
    client, transport = make(tmp_path)
    first = client.request(["T1"], reason="test")
    second = client.request(["T1", "T1"], reason="again")
    assert first == second == {"T1": {"documents": ["invoice"]}}
    assert transport.sent_ids == ["T1"]
    assert client.counted_ids() == ["T1"]


def test_cache_survives_a_new_client(tmp_path):
    client, transport = make(tmp_path)
    client.request(["T1"], reason="test")
    again, transport2 = make(tmp_path)
    again.request(["T1"], reason="test")
    assert transport2.sent_ids == []
    assert again.remaining() == 4


def test_every_id_counts_not_every_call(tmp_path):
    client, _ = make(tmp_path)
    client.request(["A", "B", "C"], reason="batch")
    assert len(client.counted_ids()) == 3


def test_cap_is_all_or_nothing(tmp_path):
    client, transport = make(tmp_path, cap=2)
    with pytest.raises(CapExceeded):
        client.request(["A", "B", "C"], reason="too many")
    assert transport.sent_ids == [] and client.counted_ids() == []
    client.request(["A", "B"], reason="fits")
    with pytest.raises(CapExceeded):
        client.request(["D"], reason="one more")


def test_live_needs_approval(tmp_path):
    client, transport = make(tmp_path, transport=FakeLive())
    with pytest.raises(ApprovalRequired):
        client.request(["A"], reason="no go yet")
    assert transport.sent_ids == [] and client.counted_ids() == []
    client.request(["A"], reason="go", approved_by_marcel=True)
    assert transport.sent_ids == ["A"]
    client.request(["A"], reason="cached needs no approval")


def test_plan_sends_nothing(tmp_path):
    client, transport = make(tmp_path)
    client.request(["A"], reason="x")
    plan = client.plan(["A", "B"])
    assert plan["cost"] == 1 and plan["would_send"] == ["B"] and plan["free_from_cache"] == ["A"]
    assert transport.sent_ids == ["A"]


def test_id_logged_before_sending(tmp_path):
    class Crashing(MockTransport):
        def fetch_documents(self, transaction_ids):
            raise ConnectionError("network down")

    client, _ = make(tmp_path, transport=Crashing())
    with pytest.raises(ConnectionError):
        client.request(["A"], reason="x")
    assert client.counted_ids() == ["A"]
    with pytest.raises(RuntimeError, match="already sent"):
        client.request(["A"], reason="retry")


REASON = "The approval form names this person as the only approver of the payment to their own company."


def test_accusation_needs_received_documents_and_approval(tmp_path):
    transport = FakeLive(documents={"A": {"documents": [{"document_id": "d-1"}]}})
    client, _ = make(tmp_path, transport=transport)
    kw = dict(name="Jane Doe", employee_id="E1", transaction_ids=["A"], document_ids=["d-1"], reasoning=REASON)
    with pytest.raises(UnsupportedAccusation, match="never received"):
        client.accuse(**kw, approved_by_marcel=True)
    client.request(["A"], reason="evidence", approved_by_marcel=True)
    with pytest.raises(UnsupportedAccusation, match="50 to 4000"):
        client.accuse(**{**kw, "reasoning": "too short"}, approved_by_marcel=True)
    with pytest.raises(ApprovalRequired):
        client.accuse(**kw)
    client.accuse(**kw, approved_by_marcel=True)
    with pytest.raises(RuntimeError, match="already accused"):
        client.accuse(**kw, approved_by_marcel=True)
    assert transport.sent_accusations == [kw]


def test_live_transport_refuses_placeholder_host(tmp_path):
    host_file = tmp_path / "host.txt"
    host_file.write_text("not-set.invalid\n")
    with pytest.raises(NotConfigured):
        LiveTransport("practice", token="t", host_file=host_file)
    host_file.write_text("api.example.org\n")
    assert LiveTransport("practice", token="t", host_file=host_file).host == "api.example.org"


def test_empty_answer_is_stored_and_not_resent(tmp_path):
    class Empty(MockTransport):
        def fetch_documents(self, transaction_ids):
            self.sent_ids.extend(transaction_ids)
            return {}

    client, transport = make(tmp_path, transport=Empty())
    assert client.request(["A"], reason="x") == {"A": None}
    assert client.request(["A", "B"], reason="y") == {"A": None, "B": None}
    assert transport.sent_ids == ["A", "B"]
    with pytest.raises(UnsupportedAccusation):
        client.accuse(name="J", employee_id="E", transaction_ids=["A"], document_ids=["D"], reasoning=REASON)


class FlakyLive(FakeLive):
    """Live transport whose first call dies before anything leaves the machine."""

    def __init__(self, **kw):
        super().__init__(**kw)
        self.fail = True

    def fetch_documents(self, transaction_ids):
        if self.fail:
            self.fail = False
            raise ConnectionError("network down")
        return super().fetch_documents(transaction_ids)


def test_void_frees_a_batch_that_never_left(tmp_path):
    client, transport = make(tmp_path, transport=FlakyLive())
    transport.fail = False
    client.request(["OK"], reason="works", approved_by_marcel=True)
    transport.fail = True
    with pytest.raises(ConnectionError):
        client.request(["A", "B"], reason="x", approved_by_marcel=True)
    assert client.pending_ids() == ["A", "B"] and client.remaining() == 2

    with pytest.raises(ApprovalRequired):
        client.void_pending(leaderboard_count=1, reason="network down")
    with pytest.raises(RuntimeError, match="Resolve by hand"):  # leaderboard says they did count
        client.void_pending(leaderboard_count=3, reason="network down", approved_by_marcel=True)
    with pytest.raises(RuntimeError, match="Resolve by hand"):
        client.void_pending(leaderboard_count=2, reason="network down", approved_by_marcel=True)
    assert client.pending_ids() == ["A", "B"]

    assert client.void_pending(leaderboard_count=1, reason="network down", approved_by_marcel=True) == ["A", "B"]
    assert client.remaining() == 4 and client.counted_ids() == ["OK"]

    client.request(["A"], reason="retry", approved_by_marcel=True)
    assert transport.sent_ids == ["OK", "A"]
    assert client.counted_ids() == ["OK", "A"]
    assert [e["event"] for e in client.ledger()].count("voided") == 2  # nothing deleted


def test_void_refuses_when_every_id_has_an_answer(tmp_path):
    client, _ = make(tmp_path)
    client.request(["A"], reason="x")
    with pytest.raises(RuntimeError, match="Nothing to void"):
        client.void_pending(leaderboard_count=0, reason="x")
    assert client.counted_ids() == ["A"]


def test_void_can_check_a_leaderboard_that_spans_cases(tmp_path):
    other = SampleClient(
        MockTransport(), case="main", cap=5,
        cache_dir=tmp_path / "cache-main", ledger_path=tmp_path / "ledger.jsonl",
    )
    other.request(["M1", "M2"], reason="x")
    client, transport = make(tmp_path, transport=FlakyLive())
    with pytest.raises(ConnectionError):
        client.request(["A"], reason="x", approved_by_marcel=True)
    with pytest.raises(RuntimeError, match="Resolve by hand"):
        client.void_pending(leaderboard_count=2, reason="x", approved_by_marcel=True)
    client.void_pending(leaderboard_count=2, reason="x", counted_cases=["practice", "main"], approved_by_marcel=True)
    assert client.counted_ids() == [] and other.counted_ids() == ["M1", "M2"]


def test_answered_id_is_not_pending_when_the_cache_is_gone(tmp_path):
    client, _ = make(tmp_path)
    client.request(["A"], reason="x")
    fresh = SampleClient(
        MockTransport(), case="practice", cap=5,
        cache_dir=tmp_path / "empty-cache", ledger_path=tmp_path / "ledger.jsonl",
    )
    assert fresh.pending_ids() == []
    with pytest.raises(RuntimeError, match="Nothing to void"):
        fresh.void_pending(leaderboard_count=0, reason="x")


# ---- LiveTransport against a scripted HTTP layer: nothing here touches the network ----

import hashlib
import json


class FakeApi:
    def __init__(self):
        self.calls = []
        self.script = []  # optional (status, headers, body) answers served first
        self.files = {"/api/practice/documents/d-1": b"%PDF-fake"}

    def __call__(self, method, path, headers, body):
        self.calls.append((method, path, dict(headers), json.loads(body) if body else None))
        if self.script:
            return self.script.pop(0)
        if method == "GET" and path in self.files:
            data = self.files[path]
            return 200, {"X-Content-SHA256": hashlib.sha256(data).hexdigest()}, data
        if path.endswith("/pbc"):
            tid = json.loads(body)["transaction_ids"][0]
            if tid == "NONE":
                return 422, {}, json.dumps({"code": "CLARIFICATION_REQUIRED", "reason": "no_evidence", "message": "m", "retryable": False}).encode()
            if tid == "BAD":
                return 422, {}, json.dumps({"code": "UNKNOWN_TRANSACTION", "message": "m", "retryable": False}).encode()
            if tid == "DOWN":
                return 401, {}, json.dumps({"code": "UNAUTHORIZED", "message": "m", "retryable": False}).encode()
            doc = {"document_id": "d-1", "filename": "po 1.pdf", "content_type": "application/pdf", "bytes": 9, "sha256": None,
                   "download_path": "/api/practice/documents/d-1"}
            return 200, {}, json.dumps({"status": "ready", "documents": [doc], "unavailable": [], "usage": {"metered_units": 1}}).encode()
        if path.endswith("/usage"):
            return 200, {}, json.dumps({"metered_units": 7}).encode()
        if path.endswith("/accuse"):
            return 200, {}, json.dumps({"correct": True}).encode()
        return 404, {}, b"{}"


def live(tmp_path, api):
    host_file = tmp_path / "host.txt"
    host_file.write_text("api.example.org\n")
    waits = []
    transport = LiveTransport("practice", token="secret", host_file=host_file, files_dir=tmp_path / "files", http=api, sleep=waits.append)
    client = SampleClient(transport, case="practice", cap=9, cache_dir=tmp_path / "cache", ledger_path=tmp_path / "ledger.jsonl")
    return client, transport, waits


def test_live_request_sends_one_id_per_call_with_key_and_stores_the_file(tmp_path):
    api = FakeApi()
    client, _, _ = live(tmp_path, api)
    with pytest.raises(ApprovalRequired):
        client.request(["A"], reason="x")
    assert api.calls == []
    answer = client.request(["A", "NONE", "BAD"], reason="x", approved_by_marcel=True)
    posts = [c for c in api.calls if c[0] == "POST"]
    assert [c[3] for c in posts] == [{"transaction_ids": [t]} for t in ("A", "NONE", "BAD")]
    assert all(c[2]["Authorization"] == "Bearer secret" and c[2]["Idempotency-Key"].endswith(c[3]["transaction_ids"][0]) for c in posts)
    document = answer["A"]["documents"][0]
    assert open(document["local_path"], "rb").read() == b"%PDF-fake" and answer["A"]["charged"] is True
    assert answer["NONE"]["status"] == "no_evidence" and answer["NONE"]["charged"] is False
    assert answer["BAD"]["status"] == "unknown_transaction"
    assert client.received_document_ids() == {"d-1"}
    before = len(api.calls)
    client.request(["A", "NONE"], reason="again", approved_by_marcel=True)
    assert len(api.calls) == before  # nothing is asked twice


def test_live_retry_honours_retry_after_with_the_same_key(tmp_path):
    api = FakeApi()
    api.script = [(429, {"Retry-After": "3"}, b"{}"), (503, {}, b"{}")]
    client, _, waits = live(tmp_path, api)
    client.request(["A"], reason="x", approved_by_marcel=True)
    keys = [c[2]["Idempotency-Key"] for c in api.calls if c[0] == "POST"]
    assert len(keys) == 3 and len(set(keys)) == 1 and waits == [3.0, 2.0]


def test_live_failure_midway_keeps_earlier_answers_and_leaves_the_rest_pending(tmp_path):
    api = FakeApi()
    client, transport, _ = live(tmp_path, api)
    with pytest.raises(RuntimeError, match="HTTP 401"):
        client.request(["A", "DOWN", "C"], reason="x", approved_by_marcel=True)
    assert client.has_response("A") and client.pending_ids() == ["DOWN", "C"]
    assert transport.usage()["metered_units"] == 7


def test_live_checksum_mismatch_is_reported_not_stored(tmp_path):
    api = FakeApi()
    client, _, _ = live(tmp_path, api)
    real = api.files["/api/practice/documents/d-1"]
    api.files = {}
    api.script = []
    original = api.__call__

    def tampered(method, path, headers, body):
        if method == "GET":
            api.calls.append((method, path, dict(headers), None))
            return 200, {"X-Content-SHA256": "0" * 64}, real
        return FakeApi.__call__(api, method, path, headers, body)

    client.transport._http = tampered
    answer = client.request(["A"], reason="x", approved_by_marcel=True)
    assert answer["A"]["documents"][0]["local_path"] is None
    assert answer["A"]["documents"][0]["download_error"] == "checksum mismatch"
