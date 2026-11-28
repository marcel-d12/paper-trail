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


def test_accusation_needs_held_documents_and_approval(tmp_path):
    client, transport = make(tmp_path, transport=FakeLive())
    kw = dict(name="Jane Doe", employee_number="E1", document_refs=["DOC-1"], cited_transaction_ids=["A"])
    with pytest.raises(UnsupportedAccusation):
        client.accuse(**kw, approved_by_marcel=True)
    client.request(["A"], reason="evidence", approved_by_marcel=True)
    with pytest.raises(ApprovalRequired):
        client.accuse(**kw)
    client.accuse(**kw, approved_by_marcel=True)
    with pytest.raises(RuntimeError, match="already accused"):
        client.accuse(**kw, approved_by_marcel=True)
    assert len(transport.sent_accusations) == 1


def test_live_transport_refuses_placeholder_host(tmp_path):
    host_file = tmp_path / "host.txt"
    host_file.write_text("not-set.invalid\n")
    with pytest.raises(NotConfigured):
        LiveTransport(host_file)
    host_file.write_text("api.example.org\n")
    assert LiveTransport(host_file).host == "api.example.org"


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
        client.accuse(name="J", employee_number="E", document_refs=["D"], cited_transaction_ids=["A"])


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
