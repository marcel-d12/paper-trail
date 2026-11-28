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
