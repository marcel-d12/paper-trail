import base64
import json
import sys
import types
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest

from partners import _common as common
from partners import gradium_voice as gradium
from partners._common import ApprovalRequired, NetworkError
from partners.gradium_voice import GradiumVoice, HttpTransport, RealtimeTransport
from tests.partners.fakes import FakeHttp, files_under, reply

SECRET = "not-a-real-gradium-key"
QUESTION = b"RIFF" + bytes(range(256)) * 40          # stands in for a recorded question (10,244 bytes)
SPEECH = b"RIFF\x24\x00\x00\x00WAVEfmt " + b"\x01\x02" * 500   # stands in for synthesised audio
HEARD = (b'{"type": "text", "text": "Which cases", "start_s": 0.4, "stream_id": 0}\n'
         b'{"type": "end_text", "stop_s": 1.1, "stream_id": 0}\n\n'
         b'{"type": "text", "text": " are ready? ", "start_s": 1.2, "stream_id": 0}\n')


@pytest.fixture
def key(monkeypatch):
    monkeypatch.setenv("GRADIUM_API_KEY", SECRET)


def over_http(tmp_path, *answers, **options):
    http = FakeHttp(*answers)
    return GradiumVoice(HttpTransport(http), cache_dir=tmp_path / "gradium", **options), http


class FakeSocket:
    """Scripted WebSocket: records what is sent, hands out the server's messages, then reports the close."""

    def __init__(self, *incoming, hang_up_after: int | None = None) -> None:
        self.incoming = [m if isinstance(m, str) else json.dumps(m) for m in incoming]
        self.sent: list[dict] = []
        self.closed = False
        self.hang_up_after = hang_up_after
        self.opened: tuple[str, dict] | None = None

    def connect(self, url, headers):
        self.opened = (url, headers)
        return self

    def send(self, text):
        if self.hang_up_after is not None and len(self.sent) >= self.hang_up_after:
            raise EOFError("closed")
        self.sent.append(json.loads(text))

    def recv(self):
        if not self.incoming:
            raise EOFError("closed")
        return self.incoming.pop(0)

    def close(self):
        self.closed = True


def realtime(tmp_path, socket, **options):
    return GradiumVoice(RealtimeTransport(socket.connect), cache_dir=tmp_path / "gradium", **options)


# ---- HTTP transport: the documented one-shot endpoints ----------------------------------------

def test_transcribe_posts_the_audio_and_joins_the_text(tmp_path, key):
    voice, http = over_http(tmp_path, reply(200, HEARD, Content_Type="application/x-ndjson"))
    answer = voice.transcribe(QUESTION, approved_by_marcel=True)
    assert answer == {"status": "ok", "text": "Which cases are ready?", "cached": False}
    call = http.calls[0]
    url = urlparse(call["url"])
    assert (call["method"], url.scheme, url.netloc, url.path) == ("POST", "https", "api.gradium.ai", "/api/speech/asr")
    assert parse_qs(url.query) == {"json_config": ['{"language":"en"}']}
    assert call["headers"] == {"x-api-key": SECRET, "Content-Type": "audio/wav"}
    assert call["body"] == QUESTION and call["timeout"] == 30.0


def test_speak_posts_the_text_and_returns_the_audio(tmp_path, key):
    voice, http = over_http(tmp_path, reply(200, SPEECH, Content_Type="audio/wav"))
    answer = voice.speak("  Two cases are\nready for review. ", approved_by_marcel=True)
    assert answer["status"] == "ok" and answer["audio"] == SPEECH and answer["cached"] is False
    assert (answer["format"], answer["content_type"]) == ("wav", "audio/wav")
    assert Path(answer["path"]).read_bytes() == SPEECH and Path(answer["path"]).suffix == ".wav"
    call = http.calls[0]
    assert (call["method"], call["url"]) == ("POST", "https://api.gradium.ai/api/speech/tts")
    assert call["headers"] == {"x-api-key": SECRET, "Content-Type": "application/json"}
    assert http.sent_json() == {"text": "Two cases are ready for review.", "voice_id": "Bla6SbVMczYnOhfK",
                                "output_format": "wav", "only_audio": True}


def test_second_call_is_served_from_disk(tmp_path, key, monkeypatch):
    voice, http = over_http(tmp_path, reply(200, HEARD), reply(200, SPEECH))
    heard = voice.transcribe(QUESTION, approved_by_marcel=True)
    spoken = voice.speak("Two cases are ready.", approved_by_marcel=True)
    monkeypatch.delenv("GRADIUM_API_KEY")
    offline, none = over_http(tmp_path)   # no key, no approval, no scripted answer
    assert offline.transcribe(QUESTION) == {**heard, "cached": True}
    again = offline.speak("Two cases are ready.")
    assert again["audio"] == SPEECH and again["cached"] is True and again["path"] == spoken["path"]
    assert none.calls == [] and len(http.calls) == 2
    assert SECRET not in files_under(tmp_path / "gradium")


def test_cache_depends_on_voice_language_and_content(tmp_path, key):
    voice, http = over_http(tmp_path, reply(200, SPEECH), reply(200, SPEECH), reply(200, HEARD), reply(200, HEARD))
    voice.speak("Hello.", approved_by_marcel=True)
    GradiumVoice(voice.transport, cache_dir=tmp_path / "gradium", voice_id="OtherVoice").speak("Hello.", approved_by_marcel=True)
    assert http.sent_json()["voice_id"] == "OtherVoice"
    voice.transcribe(QUESTION, approved_by_marcel=True)
    GradiumVoice(voice.transport, cache_dir=tmp_path / "gradium", language="de").transcribe(QUESTION, approved_by_marcel=True)
    assert len(http.calls) == 4 and "language%22%3A%22de" in http.calls[3]["url"]


def test_voice_and_region_come_from_the_environment(tmp_path, key, monkeypatch):
    monkeypatch.setenv("GRADIUM_VOICE_ID", "MyVoice")
    monkeypatch.setenv("GRADIUM_HOST", "eu.api.gradium.ai")
    voice, http = over_http(tmp_path, reply(200, SPEECH))
    voice.speak("Hello.", approved_by_marcel=True)
    assert http.calls[0]["url"] == "https://eu.api.gradium.ai/api/speech/tts" and http.sent_json()["voice_id"] == "MyVoice"
    monkeypatch.setenv("GRADIUM_HOST", "gradium.example.org")   # the key must never go to another host
    refused = voice.speak("Hello again.", approved_by_marcel=True)
    assert refused["status"] == "not_available" and "GRADIUM_HOST" in refused["reason"] and len(http.calls) == 1


def test_a_redirect_is_followed_only_to_a_gradium_host(tmp_path, key):
    moved = reply(307, b"", Location="https://eu.api.gradium.ai/api/speech/tts")
    voice, http = over_http(tmp_path, moved, reply(200, SPEECH))
    assert voice.speak("Hello.", approved_by_marcel=True)["audio"] == SPEECH
    assert [c["url"] for c in http.calls] == ["https://api.gradium.ai/api/speech/tts", "https://eu.api.gradium.ai/api/speech/tts"]
    assert http.calls[1]["body"] == http.calls[0]["body"] and http.calls[1]["headers"]["x-api-key"] == SECRET

    for target in ("https://gradium.ai.evil.example/api/speech/tts", "http://eu.api.gradium.ai/api/speech/tts", ""):
        voice, http = over_http(tmp_path / "x", reply(308, b"", Location=target))
        answer = voice.speak("Hello.", approved_by_marcel=True)
        assert answer["status"] == "not_available" and answer["reason"].startswith("Gradium: HTTP 308") and len(http.calls) == 1


@pytest.mark.parametrize("answer, expected", [
    (reply(500, b"error from server 1008: API key is revoked or expired"), "Gradium: HTTP 500: error from server 1008: API key is revoked or expired"),
    (reply(500, f"error from server 1008: bad key {SECRET}".encode()), "Gradium: HTTP 500: error from server 1008: bad key <redacted>"),
    (reply(500, b"unsupported content type for SST 'audio/mpeg'"), "Gradium: HTTP 500: unsupported content type"),
    (reply(200, b""), "Gradium: HTTP 200: empty answer"),
    (reply(200, b'{"type": "text", "text": "Which"}\n{"type": "error", "message": "worker failed"}\n'), "Gradium: worker failed"),
    (reply(200, b"<html>gateway</html>"), "Gradium: not a JSON line: <html>gateway</html>"),
    (NetworkError("TimeoutError: timed out", timed_out=True), "no answer from Gradium (http): TimeoutError: timed out"),
])
def test_failures_degrade_and_are_not_cached(tmp_path, key, answer, expected):
    voice, http = over_http(tmp_path, answer)
    result = voice.transcribe(QUESTION, approved_by_marcel=True)
    assert result["status"] == "not_available" and result["reason"].startswith(expected)
    assert SECRET not in json.dumps(result) and not (tmp_path / "gradium").exists()
    assert len(http.calls) == 1   # an error is not retried: a refused key stays refused


def test_speech_failures_degrade_and_are_not_cached(tmp_path, key):
    voice, _ = over_http(tmp_path, reply(500, b"error from server 1008: Session is too long, please upgrade your plan."),
                         reply(200, b"<html>gateway error</html>"))
    answer = voice.speak("Hello.", approved_by_marcel=True)
    assert answer["status"] == "not_available" and "Session is too long" in answer["reason"]
    assert voice.speak("Hello.", approved_by_marcel=True)["reason"] == "Gradium's answer is not wav audio"
    assert not (tmp_path / "gradium").exists()


def test_realtime_ignores_frames_that_are_not_json(tmp_path, key):
    socket = FakeSocket({"type": "ready"}, "not json", "[1, 2]", {"type": "text", "text": "Hello"}, {"type": "end_of_stream"})
    assert realtime(tmp_path, socket).transcribe(QUESTION, approved_by_marcel=True)["text"] == "Hello"


def test_disabled_without_key_or_when_switched_off(tmp_path, monkeypatch):
    voice, http = over_http(tmp_path)
    assert not gradium.enabled()
    for answer in (voice.transcribe(QUESTION, approved_by_marcel=True), voice.speak("Hello.", approved_by_marcel=True),
                   voice.ask(QUESTION, lambda question: "Hello.", approved_by_marcel=True)):
        assert answer["status"] == "not_available" and "GRADIUM_API_KEY" in answer["reason"]
    monkeypatch.setenv("GRADIUM_API_KEY", SECRET)
    assert gradium.enabled()
    monkeypatch.setenv("GRADIUM_ENABLED", "off")
    assert not gradium.enabled() and voice.speak("Hello.", approved_by_marcel=True)["status"] == "not_available"
    assert http.calls == []


def test_nothing_is_sent_without_approval(tmp_path, key):
    voice, http = over_http(tmp_path)
    with pytest.raises(ApprovalRequired, match="recorded speech"):
        voice.transcribe(QUESTION)
    with pytest.raises(ApprovalRequired, match="6 characters"):
        voice.speak("Hello.")
    with pytest.raises(ApprovalRequired):
        voice.ask(QUESTION, lambda question: "Hello.")
    assert http.calls == []


def test_what_can_never_be_sent_is_refused_first(tmp_path, key):
    voice, http = over_http(tmp_path)
    assert "1500 characters" in voice.speak("word " * 301, approved_by_marcel=True)["reason"]
    assert voice.speak("   ", approved_by_marcel=True)["reason"] == "there is nothing to say"
    assert "unsupported audio format" in voice.speak("Hello.", output_format="mp3", approved_by_marcel=True)["reason"]
    assert "bytes of audio" in voice.transcribe(b"", approved_by_marcel=True)["reason"]
    assert "bytes of audio" in voice.transcribe(b"x" * (gradium.MAX_QUESTION_BYTES + 1), approved_by_marcel=True)["reason"]
    assert "unsupported audio format" in voice.transcribe(QUESTION, input_format="mp3", approved_by_marcel=True)["reason"]
    klingon, _ = over_http(tmp_path, language="tlh")
    assert "unsupported language" in klingon.transcribe(QUESTION, approved_by_marcel=True)["reason"]
    assert "1500 characters" in voice.speak("x" * 1501, approved_by_marcel=True)["reason"]
    assert http.calls == []


def test_an_answer_of_exactly_the_session_limit_is_sent(tmp_path, key):
    voice, http = over_http(tmp_path, reply(200, SPEECH))
    assert voice.speak("x" * gradium.MAX_SPOKEN_CHARS, approved_by_marcel=True)["status"] == "ok"
    assert len(http.sent_json()["text"]) == 1500


# ---- ask: question in, the caller's answer out ------------------------------------------------

def test_ask_hears_lets_the_caller_answer_and_speaks(tmp_path, key):
    voice, http = over_http(tmp_path, reply(200, HEARD), reply(200, SPEECH))
    questions = []

    def engine(question: str) -> str:
        questions.append(question)
        return "Two cases are ready for review."

    result = voice.ask(QUESTION, engine, approved_by_marcel=True)
    assert questions == ["Which cases are ready?"]
    assert (result["status"], result["question"], result["answer"]) == ("ok", "Which cases are ready?", "Two cases are ready for review.")
    assert result["audio"] == SPEECH and http.sent_json()["text"] == "Two cases are ready for review."

    replayed = voice.ask(QUESTION, engine)   # the same recording and the same answer: all from disk
    assert replayed["audio"] == SPEECH and replayed["cached"] is True and len(http.calls) == 2


def test_ask_keeps_the_text_answer_when_only_the_speech_fails(tmp_path, key):
    voice, _ = over_http(tmp_path, reply(200, HEARD), reply(500, b"error from server 1011: internal"))
    result = voice.ask(QUESTION, lambda question: "Two cases.", approved_by_marcel=True)
    assert result["status"] == "text_only" and result["answer"] == "Two cases." and result["audio"] is None
    assert "1011" in result["reason"]


def test_ask_does_not_answer_silence(tmp_path, key):
    voice, http = over_http(tmp_path, reply(200, b'{"type": "end_text", "stop_s": 0.0}\n'))
    result = voice.ask(QUESTION, lambda question: pytest.fail("silence must not be answered"), approved_by_marcel=True)
    assert result == {"status": "nothing_heard", "question": "", "answer": "", "audio": None} and len(http.calls) == 1


# ---- realtime transport: the documented WebSocket messages ------------------------------------

def test_realtime_transcription_follows_the_documented_order(tmp_path, key):
    socket = FakeSocket(
        {"type": "ready", "request_id": "r-1", "model_name": "default", "sample_rate": 24000, "frame_size": 1920},
        {"type": "step", "vad": [{"horizon_s": 0.5, "inactivity_prob": 0.1}], "step_idx": 1},
        {"type": "text", "text": "Which cases", "start_s": 0.4, "stream_id": 0},
        {"type": "end_text", "stop_s": 1.1, "stream_id": 0},
        {"type": "text", "text": "are ready?", "start_s": 1.2, "stream_id": 0},
        {"type": "end_of_stream"},
        {"type": "text", "text": "never read"})
    answer = realtime(tmp_path, socket).transcribe(QUESTION, approved_by_marcel=True)
    assert answer == {"status": "ok", "text": "Which cases are ready?", "cached": False}
    assert socket.opened == ("wss://api.gradium.ai/api/speech/asr", {"x-api-key": SECRET}) and socket.closed
    assert socket.sent[0] == {"type": "setup", "model_name": "default", "input_format": "wav", "json_config": {"language": "en"}}
    assert socket.sent[-1] == {"type": "end_of_stream"}
    chunks = socket.sent[1:-1]
    assert all(m["type"] == "audio" for m in chunks) and len(chunks) == 3   # 10,244 bytes in messages of 3,840
    assert b"".join(base64.b64decode(m["audio"]) for m in chunks) == QUESTION


def test_realtime_speech_joins_the_audio_chunks(tmp_path, key):
    socket = FakeSocket(
        {"type": "ready", "request_id": "r-2"},
        {"type": "audio", "audio": base64.b64encode(SPEECH[:400]).decode()},
        {"type": "text", "text": "Two cases", "start_s": 0.0, "stop_s": 0.6},
        {"type": "audio", "audio": base64.b64encode(SPEECH[400:]).decode()},
        {"type": "end_of_stream"})
    answer = realtime(tmp_path, socket).speak("Two cases are ready.", approved_by_marcel=True)
    assert answer["audio"] == SPEECH and socket.closed
    assert socket.opened[0] == "wss://api.gradium.ai/api/speech/tts"
    assert socket.sent == [{"type": "setup", "model_name": "default", "voice_id": "Bla6SbVMczYnOhfK", "output_format": "wav"},
                           {"type": "text", "text": "Two cases are ready."}, {"type": "end_of_stream"}]


def test_both_transports_share_one_cache(tmp_path, key):
    voice, http = over_http(tmp_path, reply(200, HEARD))
    voice.transcribe(QUESTION, approved_by_marcel=True)
    silent = FakeSocket()
    assert realtime(tmp_path, silent).transcribe(QUESTION)["cached"] is True and silent.opened is None


@pytest.mark.parametrize("socket, expected", [
    (FakeSocket({"type": "error", "message": "API key is revoked or expired", "code": 1008}), "Gradium: API key is revoked or expired"),
    (FakeSocket({"type": "ready"}, {"type": "text", "text": "Which"}, {"type": "error", "message": "worker failed", "code": 1011}), "Gradium: worker failed"),
    (FakeSocket({"type": "ready"}, {"type": "text", "text": "Which"}), "Gradium: the connection closed before the end of the stream"),
    (FakeSocket(), "Gradium: the connection closed before the end of the stream"),
    (FakeSocket({"type": "ready"}, {"type": "error", "message": "Session is too long", "code": 1008}, hang_up_after=2), "Gradium: Session is too long"),
])
def test_realtime_errors_degrade_and_close_the_socket(tmp_path, key, socket, expected):
    answer = realtime(tmp_path, socket).transcribe(QUESTION, approved_by_marcel=True)
    assert answer["status"] == "not_available" and answer["reason"] == expected
    assert socket.closed and not (tmp_path / "gradium").exists()


def test_realtime_sends_nothing_before_ready(tmp_path, key):
    socket = FakeSocket({"type": "error", "message": "missing setup", "code": 1008})
    realtime(tmp_path, socket).speak("Hello.", approved_by_marcel=True)
    assert [m["type"] for m in socket.sent] == ["setup"]


def test_realtime_connection_failure_degrades(tmp_path, key):
    def refuse(url, headers):
        raise ConnectionRefusedError("refused")

    answer = GradiumVoice(RealtimeTransport(refuse), cache_dir=tmp_path / "gradium").speak("Hello.", approved_by_marcel=True)
    assert answer["status"] == "not_available" and answer["reason"] == "no answer from Gradium (realtime): refused"


def test_realtime_without_the_websockets_package_says_what_is_missing(tmp_path, key, monkeypatch):
    for name in ("websockets", "websockets.exceptions", "websockets.sync", "websockets.sync.client"):
        monkeypatch.setitem(sys.modules, name, None)   # importing it now fails, installed or not
    answer = GradiumVoice(RealtimeTransport(), cache_dir=tmp_path / "gradium").speak("Hello.", approved_by_marcel=True)
    assert answer["status"] == "not_available" and "'websockets' package" in answer["reason"]


def test_default_socket_uses_the_websockets_package_as_documented(tmp_path, key, monkeypatch):
    """With a stand-in for the package: the header goes in ``additional_headers``, a close ends the reading."""
    class ConnectionClosed(Exception):
        pass

    class Connection:
        def __init__(self):
            self.incoming = [json.dumps({"type": "ready"}), json.dumps({"type": "audio", "audio": base64.b64encode(SPEECH).decode()}),
                             json.dumps({"type": "end_of_stream"})]
            self.sent, self.closed = [], False

        def send(self, text):
            self.sent.append(json.loads(text))

        def recv(self, timeout=None):
            if not self.incoming:
                raise ConnectionClosed()
            return self.incoming.pop(0)

        def close(self):
            self.closed = True

    opened = {}

    def connect(url, **options):
        opened.update(url=url, options=options, connection=Connection())
        return opened["connection"]

    package = types.ModuleType("websockets")
    exceptions = types.ModuleType("websockets.exceptions")
    exceptions.ConnectionClosed, exceptions.WebSocketException = ConnectionClosed, Exception
    sync = types.ModuleType("websockets.sync")
    client = types.ModuleType("websockets.sync.client")
    client.connect = connect
    for name, module in (("websockets", package), ("websockets.exceptions", exceptions), ("websockets.sync", sync),
                         ("websockets.sync.client", client)):
        monkeypatch.setitem(sys.modules, name, module)

    answer = GradiumVoice(RealtimeTransport(), cache_dir=tmp_path / "gradium").speak("Hello.", approved_by_marcel=True)
    assert answer["audio"] == SPEECH and opened["connection"].closed
    assert opened["url"] == "wss://api.gradium.ai/api/speech/tts"
    assert opened["options"] == {"additional_headers": {"x-api-key": SECRET}, "open_timeout": 30.0}


def test_transport_is_chosen_by_the_environment(monkeypatch):
    assert isinstance(gradium.default_transport(), HttpTransport)
    monkeypatch.setenv("GRADIUM_TRANSPORT", "Realtime")
    assert isinstance(gradium.default_transport(), RealtimeTransport)


# ---- the command line -------------------------------------------------------------------------

def test_cli_is_a_dry_run_by_default(tmp_path, key, capsys):
    recording = tmp_path / "question.wav"
    recording.write_bytes(QUESTION)
    assert gradium.main(["say", "Two cases are ready."]) == 0   # the sandbox would fail the test if this opened a connection
    assert gradium.main(["hear", str(recording), "--language", "de", "--dry-run"]) == 0
    assert gradium.main(["say", "Two cases are ready.", "--transport", "realtime"]) == 0
    assert gradium.main(["hear", str(recording), "--transport", "realtime"]) == 0
    out = capsys.readouterr().out
    assert out.count("Dry run: nothing was sent.") == 4 and SECRET not in out and out.count("<GRADIUM_API_KEY>") == 4
    assert '"url": "https://api.gradium.ai/api/speech/tts"' in out and '"only_audio": true' in out
    assert "json_config=%7B%22language%22%3A%22de%22%7D" in out and f"<{len(QUESTION)} bytes, sha256 " in out
    assert '"connect": "wss://api.gradium.ai/api/speech/asr"' in out and "<3 audio messages, base64 of up to 3840 bytes each>" in out
    assert '"type": "end_of_stream"' in out


def test_cli_shows_a_refusal_instead_of_a_request(tmp_path, key, capsys):
    assert gradium.main(["say", "word " * 301]) == 0
    assert '"refused": "the answer is longer than 1500 characters; shorten it"' in capsys.readouterr().out
    with pytest.raises(SystemExit):
        gradium.main(["hear", str(tmp_path / "missing.wav")])


def test_cli_sends_only_with_the_flag(tmp_path, key, monkeypatch, capsys):
    http = FakeHttp(reply(200, SPEECH), reply(200, HEARD))
    monkeypatch.setattr(common, "urllib_http", http)
    out_file, recording = tmp_path / "answer.wav", tmp_path / "question.wav"
    recording.write_bytes(QUESTION)
    assert gradium.main(["say", "Two cases are ready.", "--out", str(out_file), "--approved-by-marcel"]) == 0
    assert out_file.read_bytes() == SPEECH
    assert gradium.main(["hear", str(recording), "--approved-by-marcel"]) == 0
    out = capsys.readouterr().out
    assert '"text": "Which cases are ready?"' in out and f"<{len(SPEECH)} bytes, sha256 " in out and SECRET not in out
    assert len(http.calls) == 2 and http.calls[0]["headers"]["x-api-key"] == SECRET
