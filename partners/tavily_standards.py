"""Tavily search: the public source behind each auditing standard a finding cites.

A finding type names its standard in the ``-- standard:`` header of its rule
file, for example "ISA 240 (management override of controls)". For such a
reference this module asks Tavily for pages on the standard setter's own site
and keeps title, URL and a short snippet. The run file only has room for the
URL (``standard_refs[].url``); title and snippet stay in the cache and in the
return value of ``find``. The snippet is the first text chunk Tavily returns
for the page, cut by code; it is not compared with the page itself.

What leaves the machine is one search query per reference, and nothing but the
name of a standard: a reference becomes a query only if it has the shape
"<family> <number>", or "<family> <number> (<topic in lower-case words>)" and
stands in a rule file header of this repository. Anything else is refused, not
sent. Only results on the standard setters' own sites are used.

API: Tavily Search, ``POST https://api.tavily.com/search`` with
``Authorization: Bearer <TAVILY_API_KEY>`` (docs.tavily.com, read 28 Nov 2026).
A basic search costs one credit.

Usage:
    uv run python -m partners.tavily_standards                    # dry run over the references of the rule files
    uv run python -m partners.tavily_standards data/practice/run.json
    uv run python -m partners.tavily_standards --bare             # one query per standard, without the topic
    uv run python -m partners.tavily_standards --only "ISA 240"   # a single reference: the smallest real call
    uv run python -m partners.tavily_standards RUN_FILE --fill    # write cached URLs into the run file (offline)
    uv run python -m partners.tavily_standards ... --approved-by-marcel   # really send what is not cached yet
"""

from __future__ import annotations

import copy
import json
import re
import sys
from pathlib import Path
from typing import Iterable
from urllib.parse import urlparse

from engine.env import env
from engine.export import split_standards
from partners._common import (REPO_ROOT, Cache, Http, NetworkError, body_text, cli_parser, json_body, not_available,
                              request_key, require_approval, retry_after, scrub, send, switched_on, timestamp)

PARTNER = "tavily"
KEY = "TAVILY_API_KEY"
URL = "https://api.tavily.com/search"
TIMEOUT = 20.0
RULES_DIR = REPO_ROOT / "rules"
MAX_RESULTS = 5       # asked of Tavily
MAX_SOURCES = 2       # kept per reference
MAX_SNIPPET = 300     # characters

# The standard setters' own sites, per family of standards.
SETTERS = {
    "ISA": ("iaasb.org", "ifac.org"),
    "ISQM": ("iaasb.org", "ifac.org"),
    "ISRE": ("iaasb.org", "ifac.org"),
    "ISAE": ("iaasb.org", "ifac.org"),
    "IFRS": ("ifrs.org",),
    "IAS": ("ifrs.org",),
    "IDW PS": ("idw.de",),
}
REFERENCE = re.compile(
    r"(?P<family>%s) (?P<number>\d{1,4})(?: \((?P<topic>[a-z]+(?:[ -][a-z]+){0,11})\))?" % "|".join(map(re.escape, SETTERS))
)


class NotAStandard(ValueError):
    """The text is not a reference this module may turn into a search query."""


def enabled() -> bool:
    return switched_on(PARTNER, KEY)


def known_references(rules_dir: Path | None = None) -> set[str]:
    """Every reference named in a ``-- standard:`` header of the rule files, split as the exporter splits them."""
    found: set[str] = set()
    for path in sorted((rules_dir or RULES_DIR).glob("*.sql")):
        for header in re.finditer(r"^--\s*standard:\s*(.+)$", path.read_text(encoding="utf-8"), re.M):
            found.update(ref["standard"] for ref in split_standards(header.group(1).strip()))
    return found


def bare(standard: str) -> str:
    """The reference without its topic: "ISA 240 (management override of controls)" -> "ISA 240"."""
    return standard.split("(")[0].strip()


def search_request(standard: str, known: set[str]) -> dict:
    """The one request a reference may cause, with a placeholder where the key goes."""
    standard = standard.strip()
    match = REFERENCE.fullmatch(standard)
    if not match:
        raise NotAStandard("not of the form '<family> <number>' or '<family> <number> (<topic in lower-case words>)'")
    if match["topic"] and standard not in known:
        raise NotAStandard("a topic is only sent if the reference stands in a rule file header")
    query = f"{match['family']} {match['number']}" + (f" {match['topic']}" if match["topic"] else "")
    return {
        "method": "POST",
        "url": URL,
        "headers": {"Authorization": f"Bearer <{KEY}>", "Content-Type": "application/json"},
        "body": {"query": query, "search_depth": "basic", "max_results": MAX_RESULTS,
                 "include_domains": list(SETTERS[match["family"]])},
    }


def snippet(content: str) -> str:
    """The first chunk of a result's text (Tavily joins chunks with "[...]"), cut at a word boundary."""
    first = next((chunk for chunk in content.split("[...]") if chunk.strip()), "")
    text = " ".join(first.split())
    return text if len(text) <= MAX_SNIPPET else text[:MAX_SNIPPET].rsplit(" ", 1)[0]


def sources_in(response: dict, domains: Iterable[str]) -> list[dict]:
    """The usable results of one answer, best first: https pages on one of the given sites."""
    domains = tuple(domains)
    out: list[dict] = []
    for result in response.get("results") or []:
        if not isinstance(result, dict):
            continue
        url = str(result.get("url") or "")
        parts = urlparse(url)
        host = (parts.hostname or "").lower()
        if parts.scheme != "https" or not any(host == d or host.endswith("." + d) for d in domains):
            continue
        out.append({"title": " ".join(str(result.get("title") or "").split()), "url": url,
                    "snippet": snippet(str(result.get("content") or "")), "host": host})
    return out[:MAX_SOURCES]


class StandardsSearch:
    def __init__(self, *, http: Http | None = None, cache_dir: Path | str | None = None, known: Iterable[str] | None = None) -> None:
        self.http = http
        self.cache = Cache(PARTNER, cache_dir)
        self.known = known_references() if known is None else set(known)

    def _lookup(self, standard: str) -> tuple[dict, str, dict | None]:
        request = search_request(standard, self.known)
        key = request_key(request["url"], request["body"])
        return request, key, self.cache.get(key)

    def plan(self, standards: Iterable[str]) -> list[dict]:
        """What each reference would cause: nothing (cached), one request, or a refusal. Sends nothing."""
        out: list[dict] = []
        for standard in dict.fromkeys(s.strip() for s in standards):
            try:
                request, _, stored = self._lookup(standard)
            except NotAStandard as error:
                out.append({"standard": standard, "state": "refused", "reason": str(error)})
                continue
            out.append({"standard": standard, "state": "cached" if stored is not None else "would_send", "request": request})
        return out

    def cached(self, standard: str) -> list[dict] | None:
        """Sources from the cache, for the reference itself or else for its standard without the topic.

        None means that neither was ever answered. No network.
        """
        answered, best = False, []
        for candidate in dict.fromkeys((standard.strip(), bare(standard))):
            try:
                request, _, stored = self._lookup(candidate)
            except NotAStandard:
                continue
            if stored is not None:
                answered = True
                best = best or sources_in(stored.get("response") or {}, request["body"]["include_domains"])
        return best if answered else None

    def find(self, standard: str, *, approved_by_marcel: bool = False) -> dict:
        """One or two sources for a reference: from the cache, or by one search after Marcel's go."""
        standard = standard.strip()
        try:
            request, key, stored = self._lookup(standard)
        except NotAStandard as error:
            return {"status": "refused", "partner": PARTNER, "standard": standard, "reason": str(error)}
        domains = request["body"]["include_domains"]
        if stored is not None:
            return {"status": "ok", "standard": standard, "sources": sources_in(stored.get("response") or {}, domains), "cached": True}
        if not enabled():
            return not_available(PARTNER, f"{KEY} is not set or TAVILY_ENABLED is off", standard=standard)
        require_approval(approved_by_marcel, f"One Tavily search for {request['body']['query']!r}")
        secret = env(KEY) or ""
        try:
            status, headers, raw = send(request, {"Authorization": f"Bearer {secret}"}, self.http, TIMEOUT)
        except NetworkError as error:
            return not_available(PARTNER, f"no answer from Tavily: {error}", standard=standard)
        body = json_body(raw)
        if status != 200 or not isinstance(body.get("results"), list):
            detail = body.get("detail")
            message = detail.get("error") if isinstance(detail, dict) else None
            return not_available(PARTNER, scrub(f"HTTP {status}: {message or body_text(raw)}", secret), standard=standard,
                                 retry_after=retry_after(headers))
        self.cache.put(key, {"standard": standard, "request": request["body"], "response": body, "fetched_at": timestamp()})
        return {"status": "ok", "standard": standard, "sources": sources_in(body, domains), "cached": False}


def fill_standard_refs(run: dict, search: StandardsSearch | None = None) -> tuple[dict, dict]:
    """A copy of a run file with ``standard_refs[].url`` set wherever the cache holds a source. No network.

    Only ``url`` is written (the contract allows nothing else in a reference), and only where it is
    still empty. The report lists what was filled and which references have no cached source yet.
    """
    search = search or StandardsSearch()
    run = copy.deepcopy(run)
    filled: dict[str, str] = {}
    missing: dict[str, None] = {}
    kept = 0
    for case in run.get("cases") or []:
        for ref in case.get("standard_refs") or []:
            if ref.get("url"):
                kept += 1
                continue
            sources = search.cached(str(ref.get("standard") or ""))
            if sources:
                ref["url"] = filled[ref["standard"]] = sources[0]["url"]
            else:
                missing[str(ref.get("standard"))] = None
    return run, {"filled": filled, "missing": list(missing), "kept": kept}


def main(argv: list[str] | None = None) -> int:
    parser = cli_parser("Find the public source behind each auditing standard (Tavily). Dry run unless approved.")
    parser.add_argument("run_file", nargs="?", help="a run file; without it the references of the rule files are used")
    parser.add_argument("--bare", action="store_true", help="one query per standard, without the topic in brackets")
    parser.add_argument("--fill", action="store_true", help="write the cached URLs into the run file; sends nothing")
    parser.add_argument("--only", action="append", metavar="REFERENCE", help='just this reference, e.g. "ISA 240" (repeatable)')
    args = parser.parse_args(argv)
    search = StandardsSearch()
    if args.run_file:
        run = json.loads(Path(args.run_file).read_text(encoding="utf-8"))
        standards = [str(ref.get("standard")) for case in run.get("cases") or [] for ref in case.get("standard_refs") or []]
    else:
        run, standards = None, sorted(search.known)
    if args.only and not args.fill:
        standards = args.only
    if args.fill:
        if run is None:
            parser.error("--fill needs a run file")
        run, report = fill_standard_refs(run, search)
        Path(args.run_file).write_text(json.dumps(run, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"{len(report['filled'])} reference(s) filled from the cache, {len(report['missing'])} without a cached source, "
              f"{report['kept']} already had a URL. Nothing was sent.")
        for standard in report["missing"]:
            print(f"  no cached source: {standard}")
        return 0
    plan = search.plan([bare(s) for s in standards] if args.bare else standards)
    counts = {state: sum(1 for item in plan if item["state"] == state) for state in ("cached", "would_send", "refused")}
    print(f"Tavily ({'on' if enabled() else 'off: ' + KEY + ' is not set or TAVILY_ENABLED is off'}): {len(plan)} reference(s), "
          f"{counts['cached']} cached, {counts['would_send']} to send, {counts['refused']} refused.")
    print(f"Each query is one request: POST {URL} with Authorization: Bearer <{KEY}> and this JSON body:")
    for item in plan:
        if item["state"] == "refused":
            print(f"  REFUSED  {item['standard']!r}: {item['reason']}")
        elif item["state"] == "cached":
            print(f"  cached   {item['standard']}")
        else:
            print(f"  send     {item['standard']}\n           {json.dumps(item['request']['body'], ensure_ascii=False)}")
    if not args.approved_by_marcel:
        print("\nDry run: nothing was sent.")
        return 0
    for item in plan:
        if item["state"] == "would_send":
            result = search.find(item["standard"], approved_by_marcel=True)
            print(f"\n{item['standard']}: {json.dumps(result, ensure_ascii=False, indent=1)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
