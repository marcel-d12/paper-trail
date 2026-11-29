import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from partners import _common as common
from partners import tavily_standards as tavily
from partners._common import ApprovalRequired, NetworkError
from partners.tavily_standards import NotAStandard, StandardsSearch
from tests.partners.fakes import FakeHttp, files_under, reply

ROOT = Path(__file__).resolve().parent.parent.parent
OVERRIDE = "ISA 240 (management override of controls)"
KNOWN = {OVERRIDE, "ISA 240", "ISA 315 (segregation of duties)"}
SECRET = "tvly-not-a-real-key"
ANSWER = {
    "query": "ISA 240 management override of controls",
    "results": [
        {"title": "Some  blog\non fraud", "url": "https://audit-blog.example/isa-240", "content": "Not the standard setter.", "score": 0.99},
        {"title": "ISA 240 (Revised)", "url": "https://www.iaasb.org/publications/isa-240-revised", "score": 0.9,
         "content": "Management is in a unique position\nto perpetrate fraud. [...] A second chunk that is not used."},
        {"title": "Insecure copy", "url": "http://www.ifac.org/isa-240.pdf", "content": "Plain http is not used.", "score": 0.8},
        {"title": "Handbook", "url": "https://www.ifac.org/handbook.pdf", "content": "word " * 100, "score": 0.7},
        {"title": "Look-alike", "url": "https://notiaasb.org/isa-240", "content": "Wrong host.", "score": 0.6},
        {"title": "Third", "url": "https://iaasb.org/third", "content": "Beyond the two kept sources.", "score": 0.5},
    ],
    "response_time": 0.4,
}


def search(tmp_path, *answers, known=KNOWN):
    http = FakeHttp(*answers)
    return StandardsSearch(http=http, cache_dir=tmp_path / "tavily", known=known), http


def test_rule_files_name_their_standards():
    known = tavily.known_references()
    assert {OVERRIDE, "ISA 315 (segregation of duties)", "ISA 240", "ISA 501 (inventory)"} <= known
    assert all(ref.startswith("ISA ") for ref in known)


def test_query_holds_only_the_name_of_the_standard():
    request = tavily.search_request(OVERRIDE, KNOWN)
    assert request["url"] == "https://api.tavily.com/search" and request["method"] == "POST"
    assert request["body"] == {"query": "ISA 240 management override of controls", "search_depth": "basic",
                               "max_results": 5, "include_domains": ["iaasb.org", "ifac.org"]}
    assert request["headers"]["Authorization"] == "Bearer <TAVILY_API_KEY>"
    assert tavily.search_request("IFRS 15", set())["body"] == {
        "query": "IFRS 15", "search_depth": "basic", "max_results": 5, "include_domains": ["ifrs.org"]}
    assert tavily.search_request("IDW PS 210", set())["body"]["include_domains"] == ["idw.de"]


@pytest.mark.parametrize("text", [
    "Acme GmbH invoice 4711",                      # company data
    "ISA 240 (acme gmbh)",                         # right shape, but in no rule file
    "ISA 240 (Jane Doe approved it)",              # capitals: a name
    "ISA 240 (entry 4711)",                        # digits
    "ISA 240 management override of controls",     # free text after the number
    "ISA 240 (override) site:evil.example",
    "XYZ 12",                                      # unknown family
    "ISA",
    "",
])
def test_anything_else_is_refused(text):
    with pytest.raises(NotAStandard):
        tavily.search_request(text, KNOWN)


def test_find_keeps_two_official_sources_and_caches(tmp_path, monkeypatch):
    monkeypatch.setenv("TAVILY_API_KEY", SECRET)
    finder, http = search(tmp_path, reply(200, ANSWER))
    first = finder.find(OVERRIDE, approved_by_marcel=True)
    assert first["status"] == "ok" and first["cached"] is False
    assert [s["url"] for s in first["sources"]] == ["https://www.iaasb.org/publications/isa-240-revised", "https://www.ifac.org/handbook.pdf"]
    assert first["sources"][0] == {"title": "ISA 240 (Revised)", "url": "https://www.iaasb.org/publications/isa-240-revised",
                                   "snippet": "Management is in a unique position to perpetrate fraud.", "host": "www.iaasb.org"}
    long = first["sources"][1]["snippet"]
    assert len(long) <= 300 and long.endswith("word") and ("word " * 100).startswith(long)

    call = http.calls[0]
    assert call["headers"]["Authorization"] == f"Bearer {SECRET}" and call["url"] == tavily.URL and call["timeout"] == 20.0
    assert http.sent_json()["query"] == "ISA 240 management override of controls"

    second = finder.find(OVERRIDE)  # from disk: no approval, no key, no request
    assert second["cached"] is True and second["sources"] == first["sources"] and len(http.calls) == 1
    assert SECRET not in files_under(tmp_path) and SECRET not in json.dumps([first, second])


def test_cache_survives_a_new_object_without_a_key(tmp_path, monkeypatch):
    monkeypatch.setenv("TAVILY_API_KEY", SECRET)
    finder, _ = search(tmp_path, reply(200, ANSWER))
    finder.find(OVERRIDE, approved_by_marcel=True)
    monkeypatch.delenv("TAVILY_API_KEY")
    offline, http = search(tmp_path)
    assert offline.find(OVERRIDE)["cached"] is True and http.calls == []


def test_disabled_without_key_or_when_switched_off(tmp_path, monkeypatch):
    finder, http = search(tmp_path)
    assert not tavily.enabled()
    answer = finder.find(OVERRIDE, approved_by_marcel=True)
    assert answer["status"] == "not_available" and "TAVILY_API_KEY" in answer["reason"] and http.calls == []
    monkeypatch.setenv("TAVILY_API_KEY", SECRET)
    assert tavily.enabled()
    monkeypatch.setenv("TAVILY_ENABLED", "off")
    assert not tavily.enabled()
    assert finder.find(OVERRIDE, approved_by_marcel=True)["status"] == "not_available" and http.calls == []


def test_nothing_is_sent_without_approval(tmp_path, monkeypatch):
    monkeypatch.setenv("TAVILY_API_KEY", SECRET)
    finder, http = search(tmp_path)
    with pytest.raises(ApprovalRequired, match="ISA 240 management override of controls"):
        finder.find(OVERRIDE)
    assert http.calls == [] and not (tmp_path / "tavily").exists()


def test_a_refused_reference_is_not_sent(tmp_path, monkeypatch):
    monkeypatch.setenv("TAVILY_API_KEY", SECRET)
    finder, http = search(tmp_path)
    answer = finder.find("Payment to Acme GmbH", approved_by_marcel=True)
    assert answer["status"] == "refused" and http.calls == []


@pytest.mark.parametrize("answer, expected", [
    (reply(401, {"detail": {"error": f"Unauthorized: invalid API key {SECRET}"}}), "HTTP 401: Unauthorized: invalid API key <redacted>"),
    (reply(429, {"detail": {"error": "Too many requests"}}, Retry_After="7"), "HTTP 429: Too many requests"),
    (reply(432, {"detail": {"error": "Plan limit exceeded"}}), "HTTP 432: Plan limit exceeded"),
    (reply(500, b"<html>Internal Server Error</html>"), "HTTP 500: <html>Internal Server Error</html>"),
    (reply(200, b"not json"), "HTTP 200: not json"),
    (reply(200, {"results": "nope"}), "HTTP 200"),
    (NetworkError("TimeoutError: timed out", timed_out=True), "no answer from Tavily: TimeoutError: timed out"),
])
def test_errors_degrade_and_are_not_cached(tmp_path, monkeypatch, answer, expected):
    monkeypatch.setenv("TAVILY_API_KEY", SECRET)
    finder, http = search(tmp_path, answer)
    result = finder.find(OVERRIDE, approved_by_marcel=True)
    assert result["status"] == "not_available" and result["reason"].startswith(expected)
    assert SECRET not in json.dumps(result)
    assert not (tmp_path / "tavily").exists()
    if expected.startswith("HTTP 429"):
        assert result["retry_after"] == 7.0


def test_only_https_pages_on_the_setters_own_hosts_count():
    results = {"results": [
        {"title": "Look-alike", "url": "https://notiaasb.org/isa-240", "content": "wrong host"},
        {"title": "Suffix trick", "url": "https://iaasb.org.evil.example/isa-240", "content": "wrong host"},
        {"title": "Plain http", "url": "http://iaasb.org/isa-240", "content": "no tls"},
        "not a result",
        {"title": "Real", "url": "https://www.iaasb.org/isa-240", "content": "x"},
    ]}
    assert [s["title"] for s in tavily.sources_in(results, ["iaasb.org", "ifac.org"])] == ["Real"]
    assert tavily.sources_in({}, ["iaasb.org"]) == [] and tavily.sources_in({"results": None}, ["iaasb.org"]) == []


def page(title, path, host="www.iaasb.org"):
    return {"title": title, "url": f"https://{host}{path}", "content": "c"}


def test_the_first_hit_is_not_the_source_unless_it_is_about_this_standard():
    """A search for one standard answered first with a news item on another subject, then with the standard's text.
    Kept are only the standard itself, the setter's own page for exactly this standard, and its publications on it."""
    answer = {"results": [
        page("Setter issues standard to enhance written representations", "/news-events/2008-04/setter-issues-standard"),   # news, other subject
        page("IAASB, ISA 560 Subsequent Events - IFAC", "/system/files/publications/files/A031%20Handbook%20ISA%20560.pdf", "www.ifac.org"),
        page("PRINCIPIO DI REVISIONE (ISA Italia) 560 EVENTI SUCCESSIVI", "/publications/principio-isa-italia-560-eventi"),  # a translation
        page("2013 Handbook of International Standards", "/publications/2013-handbook"),                                    # does not name it
        page("Subsequent Events - ISA 560 | IAASB", "/consultations-projects/subsequent-events-isa-560"),
    ]}
    kept = tavily.sources_in(answer, ["iaasb.org", "ifac.org"], standard="ISA 560")
    assert [(s["about"], s["host"]) for s in kept] == [("the standard itself", "www.ifac.org"), ("the setter's page for this standard", "www.iaasb.org")]
    assert tavily.sources_in(answer, ["iaasb.org", "ifac.org"])[0]["title"].startswith("Setter issues")       # without a standard: as answered


@pytest.mark.parametrize("title, path, expected", [
    ("ISA 315 (Revised 2019): Identifying and Assessing the Risks", "/publications/isa-315-revised-2019-identifying", 0),
    ("ISA 315 (Revised) | IAASB", "/consultations-projects/isa-315-revised", 1),
    ("Basis for Conclusions: ISA 315 (Redrafted)", "/publications/basis-conclusions-isa-315-redrafted", 2),
    ("Post-Implementation Review of ISA 315 (Revised 2019)", "/consultations-projects/post-implementation-review-isa-315", None),
    ("Audit Evidence and Risk Response - ISA 330, ISA 315, ISA 520", "/consultations-projects/audit-evidence-isa-330-isa-315", None),
    ("Proposed Revisions to ISA 315", "/publications/proposed-revisions-isa-315", None),
    ("ISA 300 Series | IAASB", "/consultations-projects/isa-300-series", None),
    ("Special Edition eNews: ISA 315", "/news-events/2026-10/special-edition-enews-isa-315", None),
    ("Quarterly Board Meeting", "/meetings/quarterly-board-meeting-isa-315", None),
    ("ISA 3150 Something Else", "/publications/isa-3150-something-else", None),
])
def test_what_a_page_is_about(title, path, expected):
    assert tavily.about(title, f"https://www.iaasb.org{path}", "ISA 315 (segregation of duties)") == expected


def test_a_reference_without_a_page_of_its_own_gets_no_address(tmp_path, monkeypatch):
    monkeypatch.setenv("TAVILY_API_KEY", SECRET)
    only_about_others = {"results": [page("ISA 500 Series | IAASB", "/consultations-projects/isa-500-series"),
                                     page("Proposed International Standard on Auditing 500 (Revised)", "/publications/proposed-auditing-500-revised")]}
    finder, _ = search(tmp_path, reply(200, only_about_others), known={"ISA 500"})
    assert len(finder.find("ISA 500", approved_by_marcel=True)["sources"]) == 2      # what the search answered is still shown
    assert finder.cached("ISA 500") == []                                             # but none of it is the source of ISA 500
    run = fixture_run()
    run["cases"][0]["standard_refs"] = [{"standard": "ISA 500", "url": None}]
    filled, report = tavily.fill_standard_refs(run, finder)
    assert filled["cases"][0]["standard_refs"] == [{"standard": "ISA 500", "url": None}] and report["missing"] == ["ISA 500"]


def test_plan_lists_what_would_be_sent_and_sends_nothing(tmp_path, monkeypatch):
    monkeypatch.setenv("TAVILY_API_KEY", SECRET)
    finder, http = search(tmp_path, reply(200, ANSWER))
    finder.find(OVERRIDE, approved_by_marcel=True)
    plan = finder.plan([OVERRIDE, "ISA 240", "ISA 240", "Acme GmbH", "ISA 315 (segregation of duties)"])
    assert [(p["standard"], p["state"]) for p in plan] == [
        (OVERRIDE, "cached"), ("ISA 240", "would_send"), ("Acme GmbH", "refused"), ("ISA 315 (segregation of duties)", "would_send")]
    assert plan[1]["request"]["body"]["query"] == "ISA 240" and len(http.calls) == 1


def fixture_run():
    return json.loads((ROOT / "contract" / "fixture.json").read_text(encoding="utf-8"))


def test_fill_writes_only_urls_and_the_result_fits_the_contract(tmp_path, monkeypatch):
    monkeypatch.setenv("TAVILY_API_KEY", SECRET)
    finder, http = search(tmp_path, reply(200, ANSWER))
    finder.find("ISA 240", approved_by_marcel=True)
    run = fixture_run()
    run["cases"][0]["standard_refs"] += [
        {"standard": OVERRIDE, "url": None},                                     # falls back to the answer for "ISA 240"
        {"standard": "ISA 315 (segregation of duties)", "url": None},            # never answered
        {"standard": "ISA 500", "url": "https://example.org/kept"},              # already set
        {"standard": "Payment to Acme GmbH", "url": None},                       # not a standard
    ]
    before = json.dumps(run, sort_keys=True)
    filled, report = tavily.fill_standard_refs(run, finder)

    assert json.dumps(run, sort_keys=True) == before  # the input is left alone
    official = "https://www.iaasb.org/publications/isa-240-revised"
    assert [r["url"] for r in filled["cases"][0]["standard_refs"]] == [official, official, None, "https://example.org/kept", None]
    assert report == {"filled": {"ISA 240": official, OVERRIDE: official},
                      "missing": ["ISA 315 (segregation of duties)", "Payment to Acme GmbH"], "kept": 1}
    for ref in filled["cases"][0]["standard_refs"]:
        assert set(ref) == {"standard", "url"}
    schema = json.loads((ROOT / "contract" / "schema.json").read_text(encoding="utf-8"))
    assert list(Draft202012Validator(schema).iter_errors(filled)) == []
    assert len(http.calls) == 1  # filling never sends


def test_fill_leaves_the_url_empty_when_the_answer_has_no_official_source(tmp_path, monkeypatch):
    monkeypatch.setenv("TAVILY_API_KEY", SECRET)
    finder, _ = search(tmp_path, reply(200, {"results": [{"title": "Blog", "url": "https://audit-blog.example/x", "content": "c"}]}))
    assert finder.find("ISA 240", approved_by_marcel=True)["sources"] == []
    assert finder.cached("ISA 240") == [] and finder.cached("ISA 330") is None
    filled, report = tavily.fill_standard_refs(fixture_run(), finder)
    assert filled["cases"][0]["standard_refs"] == [{"standard": "ISA 240", "url": None}] and report["missing"] == ["ISA 240"]


def test_cli_is_a_dry_run_by_default(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("TAVILY_API_KEY", SECRET)
    run_file = tmp_path / "run.json"
    run_file.write_text(json.dumps(fixture_run()), encoding="utf-8")
    assert tavily.main([str(run_file)]) == 0  # the sandbox would fail the test if this opened a connection
    out = capsys.readouterr().out
    assert "1 reference(s), 0 cached, 1 to send, 0 refused" in out and '"query": "ISA 240"' in out
    assert "Bearer <TAVILY_API_KEY>" in out and "Dry run: nothing was sent." in out and SECRET not in out
    assert tavily.main([]) == 0  # without a run file: the references of the rule files
    out = capsys.readouterr().out
    assert "ISA 240 management override of controls" in out and "0 refused" in out and SECRET not in out


def test_cli_bare_asks_once_per_standard(capsys):
    assert tavily.main(["--bare"]) == 0
    out = capsys.readouterr().out
    assert out.count("  send     ") == len({tavily.bare(s) for s in tavily.known_references()})
    assert "management override" not in out and "TAVILY_API_KEY is not set" in out


def test_cli_only_sends_the_one_reference_named(monkeypatch, capsys):
    monkeypatch.setenv("TAVILY_API_KEY", SECRET)
    http = FakeHttp(reply(200, ANSWER))
    monkeypatch.setattr(common, "urllib_http", http)
    assert tavily.main(["--only", "ISA 240", "--only", "Acme GmbH"]) == 0
    out = capsys.readouterr().out
    assert "2 reference(s), 0 cached, 1 to send, 1 refused" in out and "REFUSED  'Acme GmbH'" in out and http.calls == []
    assert tavily.main(["--only", "ISA 240", "--approved-by-marcel"]) == 0
    assert len(http.calls) == 1 and http.sent_json()["query"] == "ISA 240"   # one request, nothing else from the rule files


def test_cli_sends_only_with_the_flag_and_fills_from_the_cache(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("TAVILY_API_KEY", SECRET)
    http = FakeHttp(reply(200, ANSWER))
    monkeypatch.setattr(common, "urllib_http", http)
    run_file = tmp_path / "run.json"
    run_file.write_text(json.dumps(fixture_run()), encoding="utf-8")
    assert tavily.main([str(run_file), "--approved-by-marcel"]) == 0
    assert len(http.calls) == 1 and http.calls[0]["headers"]["Authorization"] == f"Bearer {SECRET}"
    assert tavily.main([str(run_file), "--fill"]) == 0
    out = capsys.readouterr().out
    assert "1 reference(s) filled from the cache" in out and SECRET not in out
    written = json.loads(run_file.read_text(encoding="utf-8"))
    assert written["cases"][0]["standard_refs"] == [{"standard": "ISA 240", "url": "https://www.iaasb.org/publications/isa-240-revised"}]
    assert len(http.calls) == 1
