"""The exporter writes the public source of each cited standard into the run file, from the Tavily cache alone.

Nothing here sends anything: ``conftest.py`` in this folder removes the keys, fails every connection and moves the
cache to a temporary folder. A cached answer is written by hand, the way ``StandardsSearch.find`` stores one.
"""

from __future__ import annotations

import json
import sys

import partners._common as common
from engine import export as exporter
from engine.export import fill_standard_sources, validate
from partners import tavily_standards as tavily
from tests.partners.fakes import FakeHttp
from tests.synthetic import DOC_CONFIG, run_file, signals_doc, staff

OFFICIAL = "https://www.iaasb.org/publications/isa-240-revised"
KEPT = "https://example.org/kept"
OVERRIDE = "ISA 240 (management override of controls)"    # stands in a rule file header
ANSWER = {"query": "ISA 240", "results": [
    {"title": "Some blog", "url": "https://audit-blog.example/isa-240", "content": "Not the standard setter.", "score": 0.99},
    {"title": "ISA 240 (Revised)", "url": OFFICIAL, "content": "The auditor's responsibilities relating to fraud.", "score": 0.9},
]}
NO_OFFICIAL_SOURCE = {"query": "ISA 330", "results": [{"title": "Blog", "url": "https://audit-blog.example/x", "content": "c"}]}


def store(cache_dir, standard="ISA 240", answer=ANSWER):
    """Put one answer into a Tavily cache folder under the key it is looked up by. No request is made."""
    request = tavily.search_request(standard, {OVERRIDE})
    common.Cache(tavily.PARTNER, cache_dir).put(common.request_key(request["url"], request["body"]), {
        "standard": standard, "request": request["body"], "response": answer, "fetched_at": "2026-01-01T10:00:00+0100"})
    return cache_dir


def refs(*standards):
    return [{"standard": standard, "url": None} for standard in standards]


def urls(cases):
    return [[ref["url"] for ref in case["standard_refs"]] for case in cases]


def dataset(tmp_path):
    """A dataset folder the exporter can rebuild offline: the synthetic signals and their cached inputs."""
    folder = tmp_path / "t"
    folder.mkdir()
    (folder / "signals.json").write_text(json.dumps(signals_doc()), encoding="utf-8")
    exporter.save_inputs(folder, {"staff": staff(), "relations": [], "currency": "EUR", "warnings": [],
                                  "exoneration_quotes": {("delegations.csv", 3): "Person A (U0),Person Two (U2),2026-01-01,2026-01-31,close"}})
    return folder


def export_offline(tmp_path, folder, **more):
    exporter.export(folder, ledger_path=tmp_path / "ledger.jsonl", cache_dir=tmp_path / "documents", offline=True,
                    out_dir=tmp_path / "out", config=DOC_CONFIG, **more)
    read = lambda name: json.loads((tmp_path / "out" / name).read_text(encoding="utf-8"))
    return read("run.json"), read("run_notes.json")


def by_standard(run):
    return {ref["standard"]: ref["url"] for case in run["cases"] for ref in case["standard_refs"]}


def test_a_cached_source_goes_to_the_standard_and_to_its_references_with_a_topic(tmp_path):
    cases = [{"standard_refs": refs("ISA 240", OVERRIDE, "ISA 240 (override)")},         # the last one is in no rule file
             {"standard_refs": refs("ISA 315 (duties)") + [{"standard": "ISA 500", "url": KEPT}]}]
    report = fill_standard_sources(cases, store(tmp_path / "tavily"))
    assert urls(cases) == [[OFFICIAL, OFFICIAL, OFFICIAL], [None, KEPT]]                 # a URL that is set is kept
    assert report == {"references": 5, "with_source": 4, "standards_without_source": ["ISA 315 (duties)"]}
    assert all(set(ref) == {"standard", "url"} for case in cases for ref in case["standard_refs"])


def test_without_a_cached_source_the_url_stays_empty(tmp_path):
    cases = [{"standard_refs": refs("ISA 240", OVERRIDE, "Payment to Acme GmbH")}]
    report = fill_standard_sources(cases, tmp_path / "tavily")                           # the folder does not exist
    assert cases == [{"standard_refs": refs("ISA 240", OVERRIDE, "Payment to Acme GmbH")}]
    assert report == {"references": 3, "with_source": 0, "standards_without_source": ["ISA 240", OVERRIDE, "Payment to Acme GmbH"]}
    # an answer that named no page of the standard setter is no source either
    cases = [{"standard_refs": refs("ISA 330")}]
    report = fill_standard_sources(cases, store(tmp_path / "tavily", "ISA 330", NO_OFFICIAL_SOURCE))
    assert urls(cases) == [[None]] and report["with_source"] == 0 and "not_available" not in report


def test_filling_never_sends_whatever_the_key_and_the_switch_say(tmp_path, monkeypatch):
    http = FakeHttp()                                                                    # it has no answer: a request would fail
    monkeypatch.setattr(common, "urllib_http", http)
    cache = store(tmp_path / "tavily")
    for key, switch in ((None, None), ("tvly-not-a-real-key", None), ("tvly-not-a-real-key", "off")):
        for name, value in (("TAVILY_API_KEY", key), ("TAVILY_ENABLED", switch)):
            monkeypatch.delenv(name, raising=False) if value is None else monkeypatch.setenv(name, value)
        cases = [{"standard_refs": refs("ISA 240", "ISA 330")}]                          # ISA 330 was never looked up
        report = fill_standard_sources(cases, cache)
        assert urls(cases) == [[OFFICIAL, None]] and "not_available" not in report       # the answer on disk is used
    assert http.calls == []


def test_a_partner_module_that_fails_leaves_the_references_alone(tmp_path, monkeypatch):
    cache = store(tmp_path / "tavily")
    untouched = [{"standard_refs": refs("ISA 240", "ISA 330") + [{"standard": "ISA 500", "url": KEPT}]}]

    class FailsOnTheSecond(tavily.StandardsSearch):
        def cached(self, standard):
            if standard == "ISA 330":
                raise ValueError("torn cache file")
            return super().cached(standard)

    monkeypatch.setattr(tavily, "StandardsSearch", FailsOnTheSecond)
    cases = json.loads(json.dumps(untouched))
    report = fill_standard_sources(cases, cache)
    assert cases == untouched                                                            # not even the first one is filled
    assert report == {"references": 3, "not_available": "ValueError: torn cache file", "with_source": 1,
                      "standards_without_source": ["ISA 240", "ISA 330"]}

    monkeypatch.setitem(sys.modules, "partners.tavily_standards", None)                  # the module cannot be imported
    cases = json.loads(json.dumps(untouched))
    report = fill_standard_sources(cases, cache)
    assert cases == untouched and report["not_available"].startswith(("ImportError", "ModuleNotFoundError"))


def test_the_export_writes_the_sources_and_the_run_file_still_meets_the_contract(tmp_path):
    folder = dataset(tmp_path)
    run, notes = export_offline(tmp_path, folder, standards_cache=store(tmp_path / "tavily"))
    assert validate(run) == []
    assert by_standard(run) == {"ISA 240": OFFICIAL, "ISA 240 (override)": OFFICIAL, "ISA 315 (duties)": None}
    assert notes["standard_sources"] == {"references": 5, "with_source": 3, "standards_without_source": ["ISA 315 (duties)"]}


def test_the_export_reads_the_usual_cache_folder_and_works_without_one(tmp_path):
    folder = dataset(tmp_path)
    run, notes = export_offline(tmp_path, folder)                                        # no Tavily cache at all
    assert validate(run) == [] and set(by_standard(run).values()) == {None}
    assert notes["standard_sources"] == {"references": 5, "with_source": 0,
                                         "standards_without_source": ["ISA 240", "ISA 240 (override)", "ISA 315 (duties)"]}
    store(common.CACHE_ROOT / tavily.PARTNER)                                            # where ``find`` keeps its answers
    run, notes = export_offline(tmp_path, folder)
    assert validate(run) == [] and by_standard(run)["ISA 240"] == OFFICIAL and notes["standard_sources"]["with_source"] == 3
    built, _ = run_file()                                                                # ``build_run`` itself reads no cache
    assert set(by_standard(built).values()) == {None}


def test_the_export_does_not_stop_when_the_partner_module_fails(tmp_path, monkeypatch):
    class Broken:
        def __init__(self, **_):
            raise RuntimeError("cache unreadable")

    monkeypatch.setattr(tavily, "StandardsSearch", Broken)
    run, notes = export_offline(tmp_path, dataset(tmp_path), standards_cache=store(tmp_path / "tavily"))
    assert validate(run) == [] and set(by_standard(run).values()) == {None}
    assert notes["standard_sources"]["not_available"] == "RuntimeError: cache unreadable"
    assert notes["standard_sources"]["with_source"] == 0 and notes["offline"] is True
