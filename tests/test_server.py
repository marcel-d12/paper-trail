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


def test_a_rehearsal_answers_from_the_documents_on_disk_and_starts_from_nothing(tmp_path):
    folder = dataset(tmp_path)
    answers = tmp_path / "answers"
    answers.mkdir()
    (answers / "TX-HELD.json").write_text(json.dumps({"transaction_id": "TX-HELD", "payload": {
        "status": "ready", "documents": [{"document_id": "d-1", "filename": "voucher.csv", "content_type": "text/csv"}]}}), encoding="utf-8")
    (folder / "rehearsal").mkdir()
    (folder / "rehearsal" / "left-over.txt").write_text("from an earlier rehearsal", encoding="utf-8")
    app = Cockpit(folder, rehearsal=True, answers_dir=answers, config=CONFIG)
    assert app.mode == "mock" and app.rehearsal and app.state()["rehearsal"] is True
    assert not (folder / "rehearsal" / "left-over.txt").exists()                  # every rehearsal starts from nothing
    assert app.client.transport.live is False and app.client.ledger_path == folder / "rehearsal" / "requests.jsonl"
    held = app.client.request(["TX-HELD"], reason="rehearsal", expected="the stored answer")["TX-HELD"]
    assert [d["document_id"] for d in held["documents"]] == ["d-1"]               # the answer we hold, not a call
    empty = app.client.request(["TX-NEVER-ASKED"], reason="rehearsal", expected="nothing")["TX-NEVER-ASKED"]
    assert empty["documents"] == []                                               # an entry we never requested answers empty
    with pytest.raises(ValueError):
        Cockpit(folder, rehearsal=True, live=True, config=CONFIG)
    with pytest.raises(ValueError):
        Cockpit(folder, rehearsal=True, readonly=True, config=CONFIG)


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


# ---- Layer B in the cockpit: rebuild after every answer, re-ranking, stop line and budget mode --------------

from engine import export as exporter  # noqa: E402
from server.app import BUDGET_PATH  # noqa: E402
from tests.synthetic import DOC_CONFIG, signal, staff  # noqa: E402

EIGHT = [f"TX-2026-000002{i}" for i in range(3)]
SEVEN = "TX-2026-0000017"


def cached_dataset(tmp_path, monkeypatch):
    """A dataset folder as the exporter leaves it for offline rebuilds: signals plus cached inputs, no run file, no database."""
    folder = tmp_path / "t"
    folder.mkdir()
    doc = signals_doc()
    doc["signals"] = ([signal("21_duplicate_payment", tid, "U2", "Vendor Eight", amount=900.0, line=10 + i) for i, tid in enumerate(EIGHT)]
                      + [signal("10_self_approval", SEVEN, "U2", "Vendor Seven", exoneration="no delegation covers the posting date",
                                amount=20.0, line=7)])
    (folder / "signals.json").write_text(json.dumps(doc), encoding="utf-8")
    exporter.save_inputs(folder, {"staff": staff(), "relations": [], "currency": "EUR", "exoneration_quotes": {}, "warnings": []})

    def no_database(*args, **kwargs):
        raise AssertionError("the cockpit must never ask the database")

    monkeypatch.setattr(exporter, "fetch_inputs", no_database)
    return folder


def layer_b_app(tmp_path, monkeypatch, config=DOC_CONFIG, **kw):
    return Cockpit(cached_dataset(tmp_path, monkeypatch), cache_dir=tmp_path / "cache", ledger_path=tmp_path / "ledger.jsonl",
                   config=config, **kw)


def switched_on(app, serve):
    base = serve(app)
    assert call(base, "/api/switch", {"interface": "cortea", "on": True}, token=app.session_token)[0] == 200
    return base


def test_state_is_rebuilt_from_cached_inputs_without_a_database(tmp_path, monkeypatch):
    app = layer_b_app(tmp_path, monkeypatch)
    state = app.state()                                   # no run file existed: the first look builds it from files
    assert state["refresh"]["possible"] is True and state["refresh"]["last"] and state["refresh"]["error"] is None
    assert [q["transaction_id"] for q in state["queue"]] == [EIGHT[0], SEVEN]
    top = state["queue"][0]
    assert top["family"] == "duplicate payment, repeating" and top["family_evidence"] == "untested" and top["optimism_bonus"] > 0
    assert abs(top["priority"] - (top["expected_persons"] + top["optimism_bonus"]) * top["damage_weight"]) < 1e-3
    assert state["stop"]["cases_below"] == 0 and state["stop"]["sentence"].startswith("No stop yet")
    assert {f["family"] for f in state["families"]} == {"duplicate payment, repeating", "self approval"}
    assert state["curve"]["points"] == [{"requests": 0, "persons_proven": 0, "persons_accused": 0, "cases_resolved": 0}] and state["curve"]["baselines"] == {}
    assert state["budget"] == {"max_units": 20, "per_kind_default": 3, "running": False, "possible": True, "last_report": None}
    # mock mode keeps its rebuilt files apart: nothing is written next to the real run file
    assert (tmp_path / "t" / "mock" / "run.json").exists() and not (tmp_path / "t" / "run.json").exists()


def test_a_send_rebuilds_the_run_file_and_the_queue_follows(tmp_path, monkeypatch, serve):
    app = layer_b_app(tmp_path, monkeypatch)
    base = switched_on(app, serve)
    status, answer = call(base, SEND_PATH, {"transaction_id": EIGHT[0]}, token=app.session_token)
    assert status == 200 and answer["refreshed"] is True and answer["outcome"] == "inconclusive" and answer["case_status"] == "requested"
    status, state = call(base, "/api/state")
    assert state["requests"]["counted"] == 1 and state["documents"][0]["transaction_id"] == EIGHT[0]
    # the answer proved nothing: the other family comes first, the asked case is discounted and falls below the stop line
    assert [q["transaction_id"] for q in state["queue"]] == [SEVEN, EIGHT[1]]
    again = state["queue"][1]
    assert again["answers_held"] == 1 and again["below_stop_line"] is True and again["optimism_bonus"] == 0
    assert state["stop"]["position"] == 1 and "would stop after 1 more request(s)" in state["stop"]["sentence"]
    assert state["curve"]["points"][-1] == {"requests": 1, "persons_proven": 0, "persons_accused": 0, "cases_resolved": 0}
    assert call(base, SEND_PATH, {"transaction_id": EIGHT[0]}, token=app.session_token)[0] == 409     # asked once, never twice


def test_budget_stops_when_the_budget_is_used(tmp_path, monkeypatch, serve):
    app = layer_b_app(tmp_path, monkeypatch)
    base = switched_on(app, serve)
    status, report = call(base, BUDGET_PATH, {"units": 1}, token=app.session_token)
    assert status == 200 and report["stopped_because"] == "budget used" and report["units_used"] == 1
    assert [s["transaction_id"] for s in report["steps"]] == [EIGHT[0]] and app.client.transport.sent_ids == [EIGHT[0]]
    assert app.state()["budget"]["last_report"]["units_released"] == 1


def test_budget_stops_at_the_stop_line_and_never_asks_twice(tmp_path, monkeypatch, serve):
    app = layer_b_app(tmp_path, monkeypatch)
    base = switched_on(app, serve)
    status, report = call(base, BUDGET_PATH, {"units": "5"}, token=app.session_token)      # the typed number may arrive as text
    assert status == 200 and report["stopped_because"] == "stop line reached" and report["units_used"] == 2
    assert [s["transaction_id"] for s in report["steps"]] == [EIGHT[0], SEVEN]              # one per family, then it stops
    assert all(s["outcome"] == "inconclusive" and s["refreshed"] for s in report["steps"])
    assert app.client.transport.sent_ids == [EIGHT[0], SEVEN] and report["remaining"] == 3
    assert report["stop"]["requests_above"] == 0 and report["stop"]["cases_below"] == 1
    ledger = [json.loads(line) for line in (tmp_path / "ledger.jsonl").read_text().splitlines()]
    assert [e["event"] for e in ledger] == ["sent", "received", "sent", "received"]
    assert not any(e["event"].startswith("accusation") for e in ledger)                     # a budget never accuses


def test_budget_stops_at_the_cap(tmp_path, monkeypatch, serve):
    app = layer_b_app(tmp_path, monkeypatch, config={**DOC_CONFIG, "request_cap": {"default": 1}})
    base = switched_on(app, serve)
    status, report = call(base, BUDGET_PATH, {"units": 3}, token=app.session_token)
    assert status == 200 and report["stopped_because"] == "cap reached" and report["units_used"] == 1 and report["remaining"] == 0
    assert app.client.transport.sent_ids == [EIGHT[0]]


def test_switching_the_interface_off_ends_a_running_budget(tmp_path, monkeypatch, serve):
    app = layer_b_app(tmp_path, monkeypatch, config={**DOC_CONFIG, "layer_b": {"stop_below_expected_persons_per_unit": 0.0}})
    base = switched_on(app, serve)
    original = app.client.transport.fetch_documents

    def fetch_then_brake(transaction_ids):
        app.switches["cortea"] = False            # what a click on the switch does while the budget is running
        return original(transaction_ids)

    app.client.transport.fetch_documents = fetch_then_brake
    status, report = call(base, BUDGET_PATH, {"units": 4}, token=app.session_token)
    assert status == 200 and report["stopped_because"] == "interface switched off" and report["units_used"] == 1
    assert app.client.transport.sent_ids == [EIGHT[0]]


def test_budget_is_refused_without_token_switch_number_or_pin(tmp_path, monkeypatch, serve):
    app = layer_b_app(tmp_path, monkeypatch)
    base = serve(app)
    token = app.session_token
    assert call(base, BUDGET_PATH, {"units": 2})[0] == 403                                   # no session token
    assert call(base, BUDGET_PATH, {"units": 2}, token=token)[0] == 409                      # switch off
    call(base, "/api/switch", {"interface": "cortea", "on": True}, token=token)
    for bad in ({}, {"units": 0}, {"units": "two"}, {"units": 21}, {"units": True}, {"units": 1.5}, {"units": -1}):
        assert call(base, BUDGET_PATH, bad, token=token)[0] == 400, bad                      # the number must be typed and sane
    assert app.client.transport.sent_ids == [] and app.client.counted_ids() == []

    transport = FakeLive()
    client = SampleClient(transport, case="t", cap=5, cache_dir=tmp_path / "live-cache", ledger_path=tmp_path / "live-ledger.jsonl")
    live = Cockpit(tmp_path / "t", live=True, client=client, pin="246810", config=DOC_CONFIG)
    live_base = switched_on(live, serve)
    assert call(live_base, BUDGET_PATH, {"units": 1}, token=live.session_token)[0] == 403                    # live: no PIN
    assert call(live_base, BUDGET_PATH, {"units": 1, "pin": "000000"}, token=live.session_token)[0] == 403   # live: wrong PIN
    assert transport.sent_ids == []
    status, report = call(live_base, BUDGET_PATH, {"units": 1, "pin": "246810"}, token=live.session_token)
    assert status == 200 and report["mode"] == "live" and transport.sent_ids == [EIGHT[0]]

    closed = Cockpit(tmp_path / "t", readonly=True, cache_dir=tmp_path / "ro-cache", ledger_path=tmp_path / "ro-ledger.jsonl", config=DOC_CONFIG)
    assert call(serve(closed), BUDGET_PATH, {"units": 1}, token=closed.session_token)[0] == 403              # read-only: never


def test_budget_needs_the_cached_inputs_and_the_page_offers_it(tmp_path, serve):
    app = mock_app(tmp_path)                              # a folder with a run file but without cached exporter inputs
    base = switched_on(app, serve)
    status, answer = call(base, BUDGET_PATH, {"units": 1}, token=app.session_token)
    assert status == 409 and "cached exporter inputs" in answer["error"] and app.client.transport.sent_ids == []
    assert app.state()["budget"]["possible"] is False and app.state()["refresh"]["possible"] is False
    with urllib.request.urlopen(base + "/", timeout=5) as response:
        page = response.read().decode()
    assert "Release budget" in page and "stop line" in page and "persons proven" in page


def test_the_built_ui_is_served_under_ui_without_leaving_its_folder(tmp_path, serve, monkeypatch):
    import server.app as server_app

    def raw(base, path):
        try:
            with urllib.request.urlopen(base + path, timeout=5) as response:
                return response.status, response.read().decode()
        except urllib.error.HTTPError as error:
            return error.code, ""

    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<!doctype html><title>ui</title>")
    (dist / "assets" / "app.js").write_text("console.log(1)")
    (tmp_path / "secret.txt").write_text("not for the browser")
    monkeypatch.setattr(server_app, "UI_DIST", dist)
    base = serve(mock_app(tmp_path))
    status, body = raw(base, "/ui/")
    assert status == 200 and "<title>ui</title>" in body
    assert raw(base, "/ui/assets/app.js") == (200, "console.log(1)")
    assert raw(base, "/ui/run.json")[0] == raw(base, "/run.json")[0]
    assert raw(base, "/ui/../secret.txt")[0] == 404
    assert raw(base, "/ui/%2e%2e/secret.txt")[0] == 404
    assert raw(base, "/ui/missing.js")[0] == 404
