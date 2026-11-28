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
