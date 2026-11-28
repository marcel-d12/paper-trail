import json
import socket
import urllib.error
import urllib.request

import pytest

from engine.env import env
from partners import _common as common
from partners._common import ApprovalRequired, Cache, NetworkError
from tests.partners.fakes import FakeHttp, reply


def test_the_sandbox_hides_keys_and_refuses_connections():
    assert env("GEMINI_API_KEY") is None and env("TAVILY_API_KEY") is None and env("APPROVER_PHONE") is None
    with pytest.raises(AssertionError, match="network"):
        socket.create_connection(("example.invalid", 443))
    with pytest.raises(AssertionError, match="network"):
        common.urllib_http("GET", "https://example.invalid/", {}, None, 1.0)


def test_request_key_is_stable_and_hashes_bytes():
    a = common.request_key("POST", "https://x", {"b": 1, "a": [1, 2]})
    assert a == common.request_key("POST", "https://x", {"a": [1, 2], "b": 1})
    assert a != common.request_key("POST", "https://x", {"a": [1, 2], "b": 2})
    assert common.request_key(b"audio") == common.request_key(bytearray(b"audio")) != common.request_key(b"other")
    assert len(a) == 64


def test_cache_round_trip_and_torn_file(tmp_path):
    cache = Cache("demo", tmp_path / "c")
    assert cache.get("k") is None
    cache.put("k", {"answer": "ä"})
    assert cache.get("k") == {"answer": "ä"}
    assert [p.name for p in cache.dir.iterdir()] == ["k.json"]  # no partial file is left behind
    cache.file("k").write_text("{ torn", encoding="utf-8")
    assert cache.get("k") is None


def test_cache_default_folder_is_per_partner(tmp_path):
    assert Cache("demo").dir == tmp_path / "cache" / "demo"  # the sandbox redirected the cache root


def test_switch_needs_every_name_and_respects_off(monkeypatch):
    assert not common.switched_on("demo", "DEMO_KEY")
    monkeypatch.setenv("DEMO_KEY", "k")
    assert common.switched_on("demo", "DEMO_KEY")
    assert not common.switched_on("demo", "DEMO_KEY", "DEMO_SECRET")
    for off in ("off", "0", "False", " no "):
        monkeypatch.setenv("DEMO_ENABLED", off)
        assert not common.switched_on("demo", "DEMO_KEY")
    monkeypatch.setenv("DEMO_ENABLED", "on")
    assert common.switched_on("demo", "DEMO_KEY")


def test_send_replaces_placeholders_and_encodes_json():
    http = FakeHttp(reply(200, {"ok": True}, Retry_After="3"))
    request = {"method": "POST", "url": "https://x/y", "headers": {"Authorization": "Bearer <KEY>", "Content-Type": "application/json"},
               "body": {"q": "ü"}}
    status, headers, raw = common.send(request, {"Authorization": "Bearer real"}, http, 7.0)
    assert (status, headers, json.loads(raw)) == (200, {"retry-after": "3"}, {"ok": True})
    call = http.calls[0]
    assert call["headers"]["Authorization"] == "Bearer real" and call["timeout"] == 7.0
    assert json.loads(call["body"].decode("utf-8")) == {"q": "ü"}
    assert request["headers"]["Authorization"] == "Bearer <KEY>"  # the prepared request keeps its placeholder


def test_send_passes_bytes_through():
    http = FakeHttp(reply(200))
    common.send({"method": "POST", "url": "https://x", "headers": {}, "body": b"\x00\x01"}, {}, http, 1.0)
    assert http.calls[0]["body"] == b"\x00\x01"


def test_urllib_layer_turns_failures_into_network_errors(monkeypatch):
    def timeout(request, timeout):
        raise urllib.error.URLError(TimeoutError("timed out"))

    monkeypatch.setattr(common.OPENER, "open", timeout)
    with pytest.raises(NetworkError) as caught:
        common.urllib_http("GET", "https://example.invalid/", {}, None, 1.0)
    assert caught.value.timed_out

    def refused(request, timeout):
        raise urllib.error.URLError(ConnectionRefusedError("refused"))

    monkeypatch.setattr(common.OPENER, "open", refused)
    with pytest.raises(NetworkError) as caught:
        common.urllib_http("GET", "https://example.invalid/", {}, None, 1.0)
    assert not caught.value.timed_out


def test_urllib_layer_returns_error_statuses_as_answers(monkeypatch):
    import io

    def unauthorized(request, timeout):
        raise urllib.error.HTTPError(request.full_url, 401, "Unauthorized", {"X-A": "b"}, io.BytesIO(b'{"e": 1}'))

    monkeypatch.setattr(common.OPENER, "open", unauthorized)
    status, headers, raw = common.urllib_http("POST", "https://example.invalid/", {"A": "b"}, b"{}", 1.0)
    assert (status, raw) == (401, b'{"e": 1}')


def test_urllib_layer_never_follows_a_redirect():
    import io

    request = urllib.request.Request("https://example.invalid/a", data=b"{}", method="POST", headers={"X-Api-Key": "k"})
    handler = next(h for h in common.OPENER.handlers if isinstance(h, urllib.request.HTTPRedirectHandler))
    for code in (301, 302, 303, 307, 308):
        assert handler.redirect_request(request, io.BytesIO(b""), code, "Moved", {}, "https://elsewhere.invalid/b") is None
    assert sum(isinstance(h, urllib.request.HTTPRedirectHandler) for h in common.OPENER.handlers) == 1


def test_urllib_layer_reports_a_local_redirect_as_an_answer(monkeypatch):
    """End to end over the loopback interface: the opener hands back the 307 instead of following it."""
    import http.server
    import threading

    monkeypatch.undo()  # this one test needs real sockets, and it only ever talks to 127.0.0.1
    monkeypatch.setenv("no_proxy", "127.0.0.1")
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    hits = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            hits.append((self.path, self.headers.get("X-Api-Key")))
            self.send_response(307)
            self.send_header("Location", f"http://127.0.0.1:{self.server.server_address[1]}/elsewhere")
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, *args):
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.handle_request, daemon=True).start()
    try:
        status, headers, raw = common.urllib_http("POST", f"http://127.0.0.1:{server.server_address[1]}/start", {"X-Api-Key": "k"}, b"{}", 5.0)
    finally:
        server.server_close()
    assert status == 307 and {k.lower(): v for k, v in headers.items()}["location"].endswith("/elsewhere")
    assert hits == [("/start", "k")]  # the key was not carried to the second address


def test_retry_after_reads_seconds_and_dates():
    assert common.retry_after({"retry-after": "12"}) == 12.0
    assert common.retry_after({"retry-after": "Sat, 28 Nov 2026 12:00:30 GMT"}, now=1795867200.0) == 30.0
    assert common.retry_after({"retry-after": "soon"}) is None
    assert common.retry_after({}) is None


def test_approval_is_required():
    with pytest.raises(ApprovalRequired, match="approved_by_marcel=True"):
        common.require_approval(False, "One search")
    common.require_approval(True, "One search")


def test_show_never_dumps_bytes():
    text = common.show({"method": "POST", "body": b"\xff" * 2048, "nested": [{"data": b"abc"}]})
    assert "<2048 bytes, sha256 " in text and "<3 bytes, sha256 " in text and "\\u00ff" not in text


def test_json_body_tolerates_anything():
    assert common.json_body(b'{"a": 1}') == {"a": 1}
    assert common.json_body(b"[1]") == {} and common.json_body(b"<html>") == {} and common.json_body(b"") == {}


def test_cli_modes_exclude_each_other():
    parser = common.cli_parser("demo")
    assert not parser.parse_args([]).approved_by_marcel
    assert parser.parse_args(["--approved-by-marcel"]).approved_by_marcel
    with pytest.raises(SystemExit):
        parser.parse_args(["--dry-run", "--approved-by-marcel"])
