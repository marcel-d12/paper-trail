"""Scripted stand-ins for the partners' HTTP layer."""

from __future__ import annotations

import json


class FakeHttp:
    """Scripted HTTP layer: hands out the prepared answers in order and records every call."""

    def __init__(self, *answers) -> None:
        self.answers = list(answers)
        self.calls: list[dict] = []

    def __call__(self, method, url, headers, body, timeout):
        self.calls.append({"method": method, "url": url, "headers": headers, "body": body, "timeout": timeout})
        assert self.answers, f"unexpected request: {method} {url}"
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        if callable(answer):
            answer = answer(method, url, headers, body)
        return answer

    def sent_json(self, index: int = -1) -> dict:
        return json.loads(self.calls[index]["body"].decode("utf-8"))


def reply(status: int, payload=b"", **headers: str) -> tuple[int, dict[str, str], bytes]:
    """One scripted answer; a dict or list is sent as JSON."""
    raw = payload if isinstance(payload, bytes) else json.dumps(payload).encode("utf-8")
    return status, {k.replace("_", "-"): v for k, v in headers.items()}, raw


def files_under(directory) -> str:
    """Everything written below a folder, as one text (to prove that no key is in it)."""
    return "\n".join(p.read_bytes().decode("utf-8", "replace") for p in sorted(directory.rglob("*")) if p.is_file())
