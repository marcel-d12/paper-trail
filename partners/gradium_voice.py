"""Gradium voice: ask a question aloud and hear the answer.

``GradiumVoice.transcribe`` turns the spoken question into text,
``GradiumVoice.speak`` turns an answer into speech, and ``ask`` does both
around a function of the caller: the answer text comes from the engine, never
from this module.

The class talks to a transport at the level of Gradium's documented messages
(setup, audio or text, end of stream; the server answers with text or audio
messages), so the transport can be swapped or scripted:

* ``HttpTransport`` (the default) uses the one-shot endpoints
  ``POST https://api.gradium.ai/api/speech/asr`` (the audio as the body, the
  answer as lines of JSON) and ``POST .../api/speech/tts`` (JSON in, audio
  out). It needs nothing beyond the standard library.
* ``RealtimeTransport`` uses the WebSocket endpoints
  ``wss://api.gradium.ai/api/speech/asr`` and ``.../tts`` with the same
  messages. Its socket is injectable. The default socket needs the
  ``websockets`` package, which this project does not depend on yet: without
  it the realtime transport answers "not available" and says so.
  Choose it with ``GRADIUM_TRANSPORT=realtime`` or by passing the object.

Both authenticate with the header ``x-api-key`` (docs.gradium.ai, read 28 Nov
2026). ``GRADIUM_HOST`` may pin the region (``eu.api.gradium.ai``), and
``GRADIUM_VOICE_ID`` chooses the voice; without it the voice ID of Gradium's
own examples is used. One answer is at most 1,500 characters (the free plan's
limit per session). Answers are cached under ``cache/gradium/`` by the hash of
the request, so a recorded question and its spoken answer replay offline.

Usage:
    uv run python -m partners.gradium_voice say "Two cases are ready for review."      # dry run
    uv run python -m partners.gradium_voice hear question.wav --language en            # dry run
    uv run python -m partners.gradium_voice say "Test." --out test.wav --approved-by-marcel
"""

from __future__ import annotations

import argparse
import base64
import json
import sys
from pathlib import Path
from typing import Any, Callable, Protocol
from urllib.parse import urlencode, urlparse

from engine.env import env
from partners._common import (Cache, Http, NetworkError, body_text, mode_flags, not_available, request_key, require_approval,
                              scrub, send, show, switched_on, timestamp)

PARTNER = "gradium"
KEY = "GRADIUM_API_KEY"
NO_KEY = f"{KEY} is not set or GRADIUM_ENABLED is off"
HOSTS = ("api.gradium.ai", "eu.api.gradium.ai", "us.api.gradium.ai")   # nearest cluster, or pinned to a region
EXAMPLE_VOICE = "Bla6SbVMczYnOhfK"     # the voice ID in Gradium's examples; GRADIUM_VOICE_ID chooses another
MODEL = "default"
TIMEOUT = 30.0
MAX_SPOKEN_CHARS = 1500                # free plan: characters per text-to-speech session
MAX_QUESTION_BYTES = 4 * 1024 * 1024   # a question, not a recording (about 85 s of 24 kHz PCM)
CHUNK = 3840                           # bytes per audio message: 80 ms of 24 kHz 16-bit mono
CONTENT_TYPES = {"wav": "audio/wav", "pcm": "audio/pcm", "opus": "audio/ogg"}
SUFFIXES = {"wav": ".wav", "pcm": ".pcm", "opus": ".ogg"}
MAGIC = {"wav": b"RIFF", "opus": b"OggS"}   # how a file of that format begins (raw PCM has no header)
LANGUAGES = ("en", "fr", "es", "pt", "de", "any")


class NotInstalled(RuntimeError):
    """The realtime transport's socket library is missing."""


def enabled() -> bool:
    return switched_on(PARTNER, KEY)


def host() -> str | None:
    """The API host: the default, or the region named in GRADIUM_HOST. None if that is not a Gradium host."""
    chosen = (env("GRADIUM_HOST") or HOSTS[0]).strip().lower()
    return chosen if chosen in HOSTS else None


class Transport(Protocol):
    name: str

    def plan(self, kind: str, setup: dict, payload: bytes | str) -> dict:
        """What would be sent for one request ("asr" or "tts"), with a placeholder where the key goes."""

    def run(self, kind: str, setup: dict, payload: bytes | str, key: str) -> list[dict]:
        """Send it and return the server's messages (type "text", "audio", "error", ...)."""


class HttpTransport:
    """The one-shot endpoints: the whole question in, the whole answer out, over plain HTTPS."""

    name = "http"

    def __init__(self, http: Http | None = None) -> None:
        self.http = http

    def plan(self, kind: str, setup: dict, payload: bytes | str) -> dict:
        url = f"https://{host()}/api/speech/{kind}"
        if kind == "asr":  # the audio is the body; the settings travel in the query, as in Gradium's own example
            query = urlencode({"json_config": json.dumps(setup["json_config"], separators=(",", ":"))})
            return {"method": "POST", "url": f"{url}?{query}",
                    "headers": {"x-api-key": f"<{KEY}>", "Content-Type": CONTENT_TYPES[setup["input_format"]]}, "body": payload}
        return {"method": "POST", "url": url, "headers": {"x-api-key": f"<{KEY}>", "Content-Type": "application/json"},
                "body": {"text": payload, "voice_id": setup["voice_id"], "output_format": setup["output_format"], "only_audio": True}}

    def run(self, kind: str, setup: dict, payload: bytes | str, key: str) -> list[dict]:
        request, auth = self.plan(kind, setup, payload), {"x-api-key": key}
        status, headers, raw = send(request, auth, self.http, TIMEOUT)
        if status in (307, 308):  # Gradium's examples follow redirects (curl -L); here only to another Gradium host
            target = urlparse(headers.get("location") or "")
            if target.scheme == "https" and (target.hostname or "").endswith(".gradium.ai"):
                status, headers, raw = send({**request, "url": target.geturl()}, auth, self.http, TIMEOUT)
        if status != 200 or not raw:  # before the stream starts an error is plain text, e.g. "error from server 1008: ..."
            return [{"type": "error", "message": f"HTTP {status}: {body_text(raw) or 'empty answer'}"}]
        if kind == "tts":
            return [{"type": "audio", "audio": raw}]
        messages: list[dict] = []
        for line in raw.decode("utf-8", "replace").splitlines():
            if line.strip():
                try:
                    message = json.loads(line)
                except ValueError:
                    message = None
                messages.append(message if isinstance(message, dict) else {"type": "error", "message": f"not a JSON line: {line[:80]}"})
        return messages


class RealtimeTransport:
    """The WebSocket endpoints: setup, wait for "ready", the audio or the text, end_of_stream, read to the end."""

    name = "realtime"

    def __init__(self, connect: Callable[[str, dict[str, str]], Any] | None = None) -> None:
        self.connect = connect   # (url, headers) -> object with send(text), recv() -> text (EOFError once closed), close()

    def _messages(self, kind: str, payload: bytes | str) -> list[dict]:
        if kind == "tts":
            return [{"type": "text", "text": payload}]
        return [{"type": "audio", "audio": base64.b64encode(payload[i:i + CHUNK]).decode("ascii")} for i in range(0, len(payload), CHUNK)]

    def plan(self, kind: str, setup: dict, payload: bytes | str) -> dict:
        body: list[Any] = [{"type": "setup", **setup}]
        body += self._messages(kind, payload) if kind == "tts" else [
            f"<{-(-len(payload) // CHUNK)} audio messages, base64 of up to {CHUNK} bytes each>", payload]
        return {"connect": f"wss://{host()}/api/speech/{kind}", "headers": {"x-api-key": f"<{KEY}>"},
                "messages": body + [{"type": "end_of_stream"}]}

    def run(self, kind: str, setup: dict, payload: bytes | str, key: str) -> list[dict]:
        socket = (self.connect or websockets_connect)(f"wss://{host()}/api/speech/{kind}", {"x-api-key": key})
        received: list[dict] = []

        def read_until(*last: str) -> bool:
            """Collect messages up to one of the given types. False if the server reported an error or hung up."""
            while True:
                try:
                    message = json.loads(socket.recv())
                except EOFError:
                    return False
                except ValueError:  # not JSON: nothing this protocol knows
                    continue
                if not isinstance(message, dict):
                    continue
                received.append(message)
                if message.get("type") == "error":
                    return False
                if message.get("type") in last:
                    return True

        try:
            socket.send(json.dumps({"type": "setup", **setup}))
            complete = read_until("ready")
            if complete:
                try:
                    for message in self._messages(kind, payload):
                        socket.send(json.dumps(message))
                    socket.send(json.dumps({"type": "end_of_stream"}))
                except EOFError:
                    pass  # the server hung up while we were sending: its last messages say why
                complete = read_until("end_of_stream")
        finally:
            socket.close()
        if not complete and not any(m.get("type") == "error" for m in received):
            received.append({"type": "error", "message": "the connection closed before the end of the stream"})
        return received


def websockets_connect(url: str, headers: dict[str, str]) -> Any:
    """The default socket of the realtime transport: the ``websockets`` package, if it is installed."""
    try:
        from websockets.exceptions import ConnectionClosed, WebSocketException
        from websockets.sync.client import connect
    except ImportError:
        raise NotInstalled("the realtime transport needs the 'websockets' package (uv add websockets); "
                           "the default HTTP transport works without it") from None

    class Socket:
        def __init__(self) -> None:
            try:
                self.connection = connect(url, additional_headers=headers, open_timeout=TIMEOUT)
            except WebSocketException as error:  # for example a refused handshake
                raise NetworkError(f"{type(error).__name__}: {error}") from None

        def send(self, text: str) -> None:
            try:
                self.connection.send(text)
            except ConnectionClosed:
                raise EOFError("the server closed the connection") from None

        def recv(self) -> str:
            try:
                return self.connection.recv(timeout=TIMEOUT)
            except ConnectionClosed:
                raise EOFError("the server closed the connection") from None

        def close(self) -> None:
            self.connection.close()

    return Socket()


def default_transport() -> Transport:
    return RealtimeTransport() if (env("GRADIUM_TRANSPORT") or "").strip().lower() == "realtime" else HttpTransport()


class GradiumVoice:
    """Speech to text for the question, text to speech for the answer."""

    def __init__(self, transport: Transport | None = None, *, cache_dir: Path | str | None = None,
                 voice_id: str | None = None, language: str = "en") -> None:
        self.transport = transport
        self.cache = Cache(PARTNER, cache_dir)
        self.voice_id = voice_id
        self.language = language

    # ---- what would be sent -----------------------------------------------------------

    def listen_setup(self, input_format: str = "wav") -> dict:
        return {"model_name": MODEL, "input_format": input_format, "json_config": {"language": self.language}}

    def speak_setup(self, output_format: str = "wav") -> dict:
        return {"model_name": MODEL, "voice_id": self.voice_id or env("GRADIUM_VOICE_ID") or EXAMPLE_VOICE, "output_format": output_format}

    def _refusal(self, kind: str, payload: bytes | str, audio_format: str) -> str | None:
        """Why this request can never be sent, or None."""
        if host() is None:
            return f"GRADIUM_HOST must be one of {', '.join(HOSTS)}"
        if audio_format not in CONTENT_TYPES:
            return f"unsupported audio format {audio_format!r}; supported: {', '.join(CONTENT_TYPES)}"
        if kind == "asr":
            if self.language not in LANGUAGES:
                return f"unsupported language {self.language!r}; supported: {', '.join(LANGUAGES)}"
            return None if 0 < len(payload) <= MAX_QUESTION_BYTES else f"the question must be 1 to {MAX_QUESTION_BYTES} bytes of audio"
        if not payload:
            return "there is nothing to say"
        return None if len(payload) <= MAX_SPOKEN_CHARS else f"the answer is longer than {MAX_SPOKEN_CHARS} characters; shorten it"

    def _run(self, kind: str, setup: dict, payload: bytes | str, approved: bool, what: str) -> tuple[list[dict] | None, dict | None]:
        """The server's messages, or the "not available" answer. Raises ApprovalRequired before anything is sent."""
        if not enabled():
            return None, not_available(PARTNER, NO_KEY)
        require_approval(approved, what)
        key = env(KEY) or ""
        transport = self.transport or default_transport()
        try:
            messages = transport.run(kind, setup, payload, key)
        except NotInstalled as error:
            return None, not_available(PARTNER, str(error))
        except (NetworkError, OSError, EOFError) as error:  # the socket of the realtime transport raises OSErrors
            return None, not_available(PARTNER, scrub(f"no answer from Gradium ({transport.name}): {error}", key))
        problem = next((m for m in messages if m.get("type") == "error"), None)
        if problem is not None:
            return None, not_available(PARTNER, scrub(f"Gradium: {problem.get('message') or 'error without a message'}", key))
        return messages, None

    # ---- the two directions -----------------------------------------------------------

    def transcribe(self, audio: bytes, *, input_format: str = "wav", approved_by_marcel: bool = False) -> dict:
        """The spoken question as text. ``audio`` is a WAV file (or raw 24 kHz PCM, or Ogg Opus)."""
        refusal = self._refusal("asr", audio, input_format)
        if refusal:
            return not_available(PARTNER, refusal)
        setup = self.listen_setup(input_format)
        key = request_key("asr", setup, audio)
        stored = self.cache.get(key)
        if stored is not None and isinstance(stored.get("text"), str):
            return {"status": "ok", "text": stored["text"], "cached": True}
        messages, problem = self._run("asr", setup, audio, approved_by_marcel, f"{len(audio)} bytes of recorded speech to Gradium")
        if messages is None:
            return problem
        text = " ".join(" ".join(str(m.get("text") or "").split()) for m in messages if m.get("type") == "text").strip()
        self.cache.put(key, {"kind": "asr", "setup": setup, "text": text, "at": timestamp()})
        return {"status": "ok", "text": text, "cached": False}

    def speak(self, text: str, *, output_format: str = "wav", approved_by_marcel: bool = False) -> dict:
        """The given text as speech: audio bytes, and the cache file that holds them."""
        text = " ".join(str(text or "").split())
        refusal = self._refusal("tts", text, output_format)
        if refusal:
            return not_available(PARTNER, refusal)
        setup = self.speak_setup(output_format)
        key = request_key("tts", setup, text)
        answer = {"status": "ok", "format": output_format, "content_type": CONTENT_TYPES[output_format],
                  "path": str(self.cache.file(key, SUFFIXES[output_format]))}
        if self.cache.get(key) is not None and Path(answer["path"]).is_file():
            return {**answer, "audio": Path(answer["path"]).read_bytes(), "cached": True}
        messages, problem = self._run("tts", setup, text, approved_by_marcel, f"A text of {len(text)} characters to Gradium, to be spoken")
        if messages is None:
            return problem
        try:
            chunks = [m["audio"] if isinstance(m["audio"], bytes) else base64.b64decode(m["audio"], validate=True)
                      for m in messages if m.get("type") == "audio" and m.get("audio")]
        except (ValueError, TypeError):
            return not_available(PARTNER, "Gradium sent audio that could not be decoded")
        audio = b"".join(chunks)
        if not audio:
            return not_available(PARTNER, "Gradium sent no audio")
        if not audio.startswith(MAGIC.get(output_format, b"")):  # e.g. an error page with status 200: never cache that as audio
            return not_available(PARTNER, f"Gradium's answer is not {output_format} audio")
        self.cache.put_bytes(key, SUFFIXES[output_format], audio)
        self.cache.put(key, {"kind": "tts", "setup": setup, "text": text, "bytes": len(audio), "at": timestamp()})
        return {**answer, "audio": audio, "cached": False}

    def ask(self, question_audio: bytes, answer: Callable[[str], str], *, input_format: str = "wav",
            approved_by_marcel: bool = False) -> dict:
        """Hear the question, let the caller answer it, speak the answer.

        One approval covers both sends: the recording, and the answer text, which does not exist yet
        when the go is given. Where each send needs its own go, call ``transcribe`` and ``speak``
        separately. If only the speech fails, the text answer is still returned ("text_only").
        """
        heard = self.transcribe(question_audio, input_format=input_format, approved_by_marcel=approved_by_marcel)
        if heard["status"] != "ok":
            return heard
        if not heard["text"]:
            return {"status": "nothing_heard", "question": "", "answer": "", "audio": None}
        reply = " ".join(str(answer(heard["text"]) or "").split())
        spoken = self.speak(reply, approved_by_marcel=approved_by_marcel)
        if spoken["status"] != "ok":
            return {"status": "text_only", "question": heard["text"], "answer": reply, "audio": None, "reason": spoken["reason"]}
        return {**spoken, "question": heard["text"], "answer": reply}

    def plan(self, kind: str, payload: bytes | str, audio_format: str = "wav") -> dict:
        """What ``transcribe`` ("asr") or ``speak`` ("tts") would send, for a dry run. Sends nothing."""
        payload = payload if kind == "asr" else " ".join(str(payload or "").split())
        refusal = self._refusal(kind, payload, audio_format)
        if refusal:
            return {"refused": refusal}
        setup = self.listen_setup(audio_format) if kind == "asr" else self.speak_setup(audio_format)
        cached = self.cache.get(request_key(kind, setup, payload)) is not None
        transport = self.transport or default_transport()
        return {"transport": transport.name, "cached": cached, "request": transport.plan(kind, setup, payload)}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Gradium voice: speak a text or transcribe a recording. Dry run unless approved.")
    commands = parser.add_subparsers(dest="command", required=True)
    say = commands.add_parser("say", parents=[mode_flags()], help="text to speech")
    say.add_argument("text")
    say.add_argument("--out", help="where to write the audio (WAV)")
    hear = commands.add_parser("hear", parents=[mode_flags()], help="speech to text")
    hear.add_argument("audio_file")
    hear.add_argument("--format", default="wav", choices=sorted(CONTENT_TYPES))
    hear.add_argument("--language", default="en", choices=LANGUAGES)
    for command in (say, hear):
        command.add_argument("--transport", choices=("http", "realtime"), help="default: GRADIUM_TRANSPORT or http")
    args = parser.parse_args(argv)
    transport = {"http": HttpTransport, "realtime": RealtimeTransport}[args.transport]() if args.transport else None
    voice = GradiumVoice(transport, language=getattr(args, "language", "en"))
    if args.command == "hear" and not Path(args.audio_file).is_file():
        parser.error(f"{args.audio_file}: no such file")
    kind, payload, audio_format = ("tts", args.text, "wav") if args.command == "say" else (
        "asr", Path(args.audio_file).read_bytes(), args.format)
    if not args.approved_by_marcel:
        print(show(voice.plan(kind, payload, audio_format)))
        print(f"Gradium is {'on' if enabled() else 'off: ' + NO_KEY}.\nDry run: nothing was sent.")
        return 0
    if kind == "tts":
        result = voice.speak(payload, approved_by_marcel=True)
        if result["status"] == "ok" and args.out:
            Path(args.out).write_bytes(result["audio"])
    else:
        result = voice.transcribe(payload, input_format=audio_format, approved_by_marcel=True)
    print(show(result))
    return 0 if result["status"] == "ok" else 1


if __name__ == "__main__":
    sys.exit(main())
