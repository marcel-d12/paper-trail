"""The cockpit's send gate, tested without any network: the server runs on a local port against fake transports."""

import json
import threading
import urllib.error
import urllib.request

import pytest

from sampling.client import MockTransport, SampleClient
from server.app import SEND_PATH, Cockpit, make_server
from tests.synthetic import CONFIG, run_file, signals_doc


class FakeLive(MockTransport):
    """A mock that claims to be live, so the approval gate of the client is exercised offline."""

    def __init__(self, **kw):
        super().__init__(**kw)
        self.live = True


def dataset(tmp_path):
    folder = tmp_path / "t"
    folder.mkdir()
    run, _ = run_file()
    (folder / "run.json").write_text(json.dumps(run), encoding="utf-8")
    (folder / "signals.json").write_text(json.dumps(signals_doc()), encoding="utf-8")
    return folder


@pytest.fixture
def serve():
    servers = []

    def start(app):
        server = make_server(app, 0)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        servers.append(server)
        return f"http://127.0.0.1:{server.server_address[1]}"

    yield start
    for server in servers:
        server.shutdown()
        server.server_close()


def call(base, path, body=None, token=None):
    headers = {"Content-Type": "application/json"}
    if token:
        headers["X-Session-Token"] = token
    request = urllib.request.Request(base + path, data=None if body is None else json.dumps(body).encode(), headers=headers,
                                     method="GET" if body is None else "POST")
    try:
        with urllib.request.urlopen(request, timeout=5) as response:
            return response.status, json.loads(response.read())
    except urllib.error.HTTPError as error:
        return error.code, json.loads(error.read() or b"{}")


def mock_app(tmp_path):
    return Cockpit(dataset(tmp_path), cache_dir=tmp_path / "cache", ledger_path=tmp_path / "ledger.jsonl", config=CONFIG)


def live_app(tmp_path):
    transport = FakeLive()
    client = SampleClient(transport, case="t", cap=5, cache_dir=tmp_path / "cache", ledger_path=tmp_path / "ledger.jsonl")
    return Cockpit(dataset(tmp_path), live=True, client=client, pin="246810", config=CONFIG), transport


def test_default_start_is_mock_with_both_switches_off(tmp_path):
    app = mock_app(tmp_path)
    assert app.mode == "mock" and isinstance(app.client.transport, MockTransport) and app.client.transport.live is False
    assert app.switches == {"cortea": False, "llm": False} and app.pin is None
    state = app.state()
    assert state["mode"] == "mock" and state["requests"]["counted"] == 0 and len(state["queue"]) == 2
    assert state["queue"][0]["calculation"]["likelihood_ratios"][0]["name"] == "duplicate_payment"
    assert state["llm_pre_assessment"]["status"] == "off, not run" and state["preliminary"] is True


def test_send_is_refused_without_token_or_with_the_switch_off(tmp_path, serve):
    app = mock_app(tmp_path)
    base = serve(app)
    transport = app.client.transport
    assert call(base, SEND_PATH, {"transaction_id": "TX-0001"})[0] == 403                      # no session token
    assert call(base, SEND_PATH, {"transaction_id": "TX-0001"}, token="guess")[0] == 403       # wrong session token
    assert call(base, "/api/switch", {"interface": "cortea", "on": True})[0] == 403            # the switch needs the token too
    assert call(base, SEND_PATH, {"transaction_id": "TX-0001"}, token=app.session_token)[0] == 409  # switch off
    assert transport.sent_ids == [] and app.client.counted_ids() == []


def test_live_send_needs_the_pin(tmp_path, serve):
    app, transport = live_app(tmp_path)
    base = serve(app)
    token = app.session_token
    assert call(base, "/api/switch", {"interface": "cortea", "on": True}, token=token)[0] == 200
    assert call(base, SEND_PATH, {"transaction_id": "TX-0001"}, token=token)[0] == 403
    assert call(base, SEND_PATH, {"transaction_id": "TX-0001", "pin": "000000"}, token=token)[0] == 403
    assert transport.sent_ids == [] and app.client.counted_ids() == []
    status, answer = call(base, SEND_PATH, {"transaction_id": "TX-0001", "pin": "246810"}, token=token)
    assert status == 200 and answer["mode"] == "live" and transport.sent_ids == ["TX-0001"]


def test_only_queue_entries_can_be_sent_and_only_once(tmp_path, serve):
    app = mock_app(tmp_path)
    base = serve(app)
    token = app.session_token
    call(base, "/api/switch", {"interface": "cortea", "on": True}, token=token)
    assert call(base, SEND_PATH, {"transaction_id": "TX-9999"}, token=token)[0] == 404
    assert call(base, SEND_PATH, {"transaction_id": "TX-0001"}, token=token)[0] == 200
    assert call(base, SEND_PATH, {"transaction_id": "TX-0001"}, token=token)[0] == 409
    assert app.client.transport.sent_ids == ["TX-0001"]


def test_mock_send_shows_up_in_the_mock_ledger_and_in_the_state(tmp_path, serve):
    app = mock_app(tmp_path)
    base = serve(app)
    token = app.session_token
    call(base, "/api/switch", {"interface": "cortea", "on": True}, token=token)
    status, answer = call(base, SEND_PATH, {"transaction_id": "TX-0005"}, token=token)
    assert status == 200 and answer["mode"] == "mock" and answer["remaining"] == 4
    ledger = [json.loads(line) for line in (tmp_path / "ledger.jsonl").read_text().splitlines()]
    assert [e["event"] for e in ledger] == ["sent", "received"] and ledger[0]["transaction_id"] == "TX-0005"
    assert ledger[0]["expected"] == "the approval record"
    status, state = call(base, "/api/state")
    assert status == 200 and state["requests"]["counted"] == 1 and state["metrics"]["units_used"] == 1
    assert [q["already_sent"] for q in state["queue"]] == [False, True]
    assert state["documents"][0]["transaction_id"] == "TX-0005"
    status, run = call(base, "/run.json")
    assert status == 200 and [e["event"] for e in run["request_ledger"]] == ["sent", "received"]


def test_usage_is_refused_in_mock_mode_and_page_carries_the_token(tmp_path, serve):
    app = mock_app(tmp_path)
    base = serve(app)
    assert call(base, "/api/usage", {}, token=app.session_token)[0] == 409
    with urllib.request.urlopen(base + "/", timeout=5) as response:
        page = response.read().decode()
    assert app.session_token in page and "__SESSION_TOKEN__" not in page and "MOCK" in page
    request = urllib.request.Request(base + "/api/state", headers={"Host": "evil.example"})
    with pytest.raises(urllib.error.HTTPError) as refused:
        urllib.request.urlopen(request, timeout=5)
    assert refused.value.code == 403


# ---- read-only mode: the real state, and no way to send -----------------------------------------------------

from server.app import ClosedTransport  # noqa: E402


def readonly_app(tmp_path, folder=None):
    return Cockpit(folder or dataset(tmp_path), readonly=True, cache_dir=tmp_path / "cache", ledger_path=tmp_path / "ledger.jsonl", config=CONFIG)


def test_readonly_refuses_every_send_and_logs_nothing(tmp_path, serve):
    app = readonly_app(tmp_path)
    base = serve(app)
    token = app.session_token
    assert app.mode == "readonly" and app.pin is None and isinstance(app.client.transport, ClosedTransport)
    assert call(base, "/api/switch", {"interface": "cortea", "on": True}, token=token)[0] == 403
    assert call(base, SEND_PATH, {"transaction_id": "TX-0001"}, token=token)[0] == 403
    assert call(base, SEND_PATH, {"transaction_id": "TX-0001", "pin": "000000"}, token=token)[0] == 403
    assert call(base, "/api/usage", {}, token=token)[0] == 403
    assert app.client.ledger() == [] and app.client.counted_ids() == [] and app.switches == {"cortea": False, "llm": False}
    with pytest.raises(RuntimeError, match="nothing is sent"):
        app.client.transport.fetch_documents(["TX-0001"])
    status, state = call(base, "/api/state")
    assert status == 200 and state["mode"] == "readonly" and state["interfaces"]["cortea"]["mode"] == "readonly"
    with pytest.raises(ValueError):          # one mode at a time; the check comes before any transport is built
        Cockpit(tmp_path / "t", live=True, readonly=True, config=CONFIG)


def test_readonly_state_shows_documents_facts_proof_steps_and_the_draft(tmp_path):
    from tests.synthetic import answer, run_with_documents, signal
    from tests.test_documents import ENTRIES, HISTORY, HTML, VOUCHER, WIRE
    from tests.test_export import ONE, self_approvals, sent

    held = answer(ONE, {"voucher.csv": VOUCHER, "history.csv": HISTORY, "wire.csv": WIRE, "payee.html": HTML}, ENTRIES)
    run, notes = run_with_documents(self_approvals(), [held], sent(ONE))
    folder = tmp_path / "t"
    folder.mkdir()
    doc = signals_doc()
    doc["signals"] = self_approvals()
    (folder / "signals.json").write_text(json.dumps(doc), encoding="utf-8")
    (folder / "run.json").write_text(json.dumps(run), encoding="utf-8")
    (folder / "documents.json").write_text(json.dumps({"answers": [{**held, "facts_total": len(held["facts"])}], "cases": notes["cases"]}), encoding="utf-8")
    (folder / "accusation_drafts.json").write_text(json.dumps({"drafts": notes["accusation_drafts"]}), encoding="utf-8")
    (tmp_path / "cache").mkdir()
    (tmp_path / "cache" / f"{ONE}.json").write_text(json.dumps({"transaction_id": ONE, "payload": {
        "status": "ready", "documents": [{"document_id": d["document_id"], "filename": d["filename"], "content_type": d["content_type"]}
                                         for d in held["documents"]]}}), encoding="utf-8")
    (tmp_path / "ledger.jsonl").write_text("\n".join(json.dumps(e) for e in sent(ONE)) + "\n", encoding="utf-8")

    state = readonly_app(tmp_path, folder).state()
    assert state["mode"] == "readonly" and state["queue"] == [] and state["requests"]["counted"] == 1
    assert [(c["status"], c["proof_level"], c["requested_entries"]) for c in state["requested_cases"]] == [("proven", 4, [ONE])]
    top = state["proof"][0]
    assert top["person"] == "Example Person One" and top["proof_level"] == 4 and top["status"] == "ready_to_accuse"
    assert [st["level"] for st in top["proof_steps"]] == [1, 2, 3, 4] and top["proof_steps"][0]["evidence"][0]["quote"]
    assert top["draft"]["employee_id"] == "1001" and top["draft"]["transaction_ids"][0] == ONE
    documents = state["documents"][0]["documents"]
    assert len(documents) == 4 and all(d["read_status"] == "read" for d in documents)
    voucher = next(d for d in documents if d["filename"] == "voucher.csv")
    assert any(f["code"] == "approval_route_override" and f["quote"] == "Approval route,override" for f in voucher["facts"])
    assert "Prepared by: Example Person One" in voucher["roles"]
    assert state["metrics"]["proven_cases"] == 1 and state["metrics"]["persons_ready_to_accuse"] == 1
    assert state["llm_assessment"]["read_by_code"] == 4 and state["llm_assessment"]["status"] == "not run"
