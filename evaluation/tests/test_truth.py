"""The hidden truth is complete, provable from the document store, and does not leak into the other files."""

from __future__ import annotations

import gzip
import hashlib
import re
from collections import Counter

from evaluation.tests.helpers import kind_of, read_record, visible_text


def people_of(item: dict) -> list[dict]:
    return [item["person"]] if "person" in item else item.get("persons", [])


def test_truth_entries_exist_in_the_ledger(ds):
    truth = ds.truth
    cited = [e for kind in ("schemes", "lookalikes", "traps", "honest_mistakes") for item in truth[kind] for e in item["entries"]]
    cited += [e for g in truth["guilty"] for e in g["entries"]]
    assert cited and all(e in ds.entries for e in cited)
    for scheme in truth["schemes"]:
        for part in scheme["guilty"]:
            assert part["entries"] and set(part["entries"]) <= set(scheme["entries"])


def test_every_stored_document_exists_with_its_checksum(ds):
    files = ds.index["files"]
    seen = set()
    for number, ready in ds.index["entries"].items():
        assert number in ds.entries
        assert ready["status"] == "ready" and ready["resolved_scope"] == {"transaction_ids": [number], "sources": []}
        assert ready["documents"], number
        for doc in ready["documents"]:
            assert set(doc) == {"document_id", "filename", "content_type", "bytes", "sha256", "download_path"}
            assert re.fullmatch(r"d-[0-9a-f]{20}", doc["document_id"])
            assert doc["content_type"] in ("application/pdf", "text/html", "text/csv", "image/jpeg")
            assert doc["download_path"].endswith("/documents/" + doc["document_id"])
            if doc["document_id"] in seen:
                continue
            seen.add(doc["document_id"])
            data = ds.doc_path(doc["document_id"]).read_bytes()
            assert len(data) == doc["bytes"] and hashlib.sha256(data).hexdigest() == doc["sha256"]
        for item in ready["unavailable"]:
            assert set(item) == {"reference", "status", "reason"} and item["status"] in ("partial", "unavailable", "poor_quality")
    assert seen == set(files)


def test_truth_documents_exist(ds):
    truth = ds.truth
    files = ds.index["files"]
    for scheme in truth["schemes"]:
        for part in scheme["guilty"]:
            assert part["evidence"] and part["proof_sets"]
            for item in part["evidence"]:
                assert item["document"] in files
            for proof in part["proof_sets"]:
                assert proof and all(d in files for d in proof)
    for look in truth["lookalikes"]:
        for item in look["exonerating_documents"]:
            assert item["document"] in files
    assert set(truth["document_names"]) <= set(files)
    assert set(truth["unreadable_documents"]) <= set(files)


def test_evidence_documents_name_the_person(ds):
    """Every document listed as evidence against somebody names that person, unless it proves an absence."""
    names = ds.truth["document_names"]
    silent = ("registry-search-", "time-records-", "supplier-statement-", "account-review-note-")
    for scheme in ds.truth["schemes"]:
        for part in scheme["guilty"]:
            person = part["person"]["person_id"]
            for item in part["evidence"]:
                filename = ds.doc_path(item["document"]).name.split("__", 1)[1]
                if not filename.startswith(silent):
                    assert person in names.get(item["document"], []), (scheme["id"], part["person"]["name"], filename)
            for proof in part["proof_sets"]:
                assert any(person in names.get(d, []) for d in proof)
    for look in ds.truth["lookalikes"]:
        for item in look["exonerating_documents"]:
            assert item["document"] not in ds.truth["unreadable_documents"]


def test_guilty_people_are_staff(ds):
    staff = {p["Person ID"]: p for p in ds.staff}
    assert ds.truth["guilty"]
    for person in ds.truth["guilty"]:
        row = staff[person["person_id"]]
        assert row["Name"] == person["name"] and row["Employee no"] == person["employee_no"]


def test_document_names_match_the_text(ds):
    """The map 'document -> staff named in it' agrees with what the readable text documents say."""
    names = ds.truth["document_names"]
    unreadable = set(ds.truth["unreadable_documents"])
    tokens = {p["Name"]: p["Person ID"] for p in ds.staff} | {p["Person ID"]: p["Person ID"] for p in ds.staff}
    for kind in ("guilty", "schemes", "lookalikes", "traps", "honest_mistakes"):
        for person in _people_in(ds.truth[kind]):
            tokens[person["name"]] = tokens[person["person_id"]] = person["person_id"]
    pattern = re.compile("|".join(re.escape(t) for t in sorted(tokens, key=len, reverse=True)))
    checked = 0
    for document_id, relative in ds.index["files"].items():
        path = ds.dir / "pbc" / relative
        if path.suffix == ".pdf":
            if document_id in unreadable:
                assert document_id not in names
            continue
        import html

        found = {tokens[t] for t in pattern.findall(html.unescape(visible_text(path)))}
        assert found == set(names.get(document_id, [])), relative
        checked += 1
    assert checked > 1000


def _people_in(value) -> list[dict]:
    found = []
    if isinstance(value, dict):
        if {"person_id", "employee_no", "name"} <= set(value):
            found.append(value)
        for item in value.values():
            found += _people_in(item)
    elif isinstance(value, list):
        for item in value:
            found += _people_in(item)
    return found


def test_every_guilty_person_is_reachable(ds):
    """Requesting at least one of their entries returns a readable document that names them."""
    names = ds.truth["document_names"]
    for person in ds.truth["guilty"]:
        hits = [e for e in person["entries"]
                if any(person["person_id"] in names.get(d["document_id"], []) for d in ds.documents(e))]
        assert hits, person["name"]
        # and in plain text, for at least one of them
        for entry in hits:
            texts = [visible_text(ds.doc_path(d["document_id"])) for d in ds.documents(entry) if not d["filename"].endswith(".pdf")]
            if any(person["name"] in t for t in texts):
                break
        else:
            raise AssertionError(f"{person['name']} is named only in scans")


def test_proof_is_obtainable_by_requesting_scheme_entries(ds):
    for scheme in ds.truth["schemes"]:
        for part in scheme["guilty"]:
            reachable = {d["document_id"] for e in ds.entries for d in ds.documents(e)}
            for proof in part["proof_sets"]:
                assert set(proof) <= reachable
            assert any(any(d in {x["document_id"] for e in part["entries"] for x in ds.documents(e)} for d in proof)
                       for proof in part["proof_sets"])
            for document in (d for proof in part["proof_sets"] for d in proof):
                assert document not in ds.truth["unreadable_documents"]


def test_every_lookalike_has_its_exonerating_document(ds):
    unreadable = set(ds.truth["unreadable_documents"])
    assert ds.truth["lookalikes"]
    for look in ds.truth["lookalikes"]:
        assert look["explanation"] and look["entries"]
        own = {d["document_id"] for e in look["entries"] for d in ds.documents(e)}
        documents = [item["document"] for item in look["exonerating_documents"]]
        assert documents, look["id"]
        assert any(d in own and d not in unreadable for d in documents), look["id"]
        for record in look["exonerating_records"]:
            assert (ds.dir / "records" / record).is_file()


def test_every_fraud_scheme_has_a_twin_with_the_same_footprint(ds):
    truth = ds.truth
    assert 3 <= len(truth["schemes"]) <= 4
    for scheme in truth["schemes"]:
        twins = [look for look in truth["lookalikes"] if look["twin_of"] == scheme["id"]]
        assert twins, scheme["id"]
        fraud = {ds.signature(e, scheme["party_names"]) for e in scheme["entries"]}
        same = [look for look in twins if {ds.signature(e, look["party_names"]) for e in look["entries"]} == fraud]
        assert same, (scheme["id"], sorted(fraud)[:3])


def test_one_scheme_is_collusive_and_one_takes_no_money(ds):
    schemes = ds.truth["schemes"]
    assert any(len(s["guilty"]) >= 2 and s["collusion"] for s in schemes)
    assert any(s["nobody_takes_money"] for s in schemes)
    assert all(s["collusion"] == (len(s["guilty"]) >= 2) for s in schemes)


def test_traps_are_named_on_the_ledger_but_not_guilty(ds):
    truth = ds.truth
    for scheme in truth["schemes"]:
        traps = [t for t in truth["traps"] if t["scheme"] == scheme["id"]]
        assert traps, scheme["id"]
        culprits = {part["person"]["person_id"] for part in scheme["guilty"]}
        for trap in traps:
            assert trap["person"]["person_id"] not in culprits
            assert set(trap["entries"]) <= set(scheme["entries"])
            names = ds.truth["document_names"]
            for entry in trap["entries"]:
                line = ds.entries[entry][0]
                on_ledger = trap["person"]["person_id"] in (line["Preparer ID"], line["Approver ID"])
                in_papers = any(trap["person"]["person_id"] in names.get(d["document_id"], []) for d in ds.documents(entry))
                assert on_ledger or in_papers, (scheme["id"], trap["person"]["name"], entry)


def test_nobody_plays_two_parts(ds):
    truth = ds.truth
    guilty = [g["person_id"] for g in truth["guilty"]]
    assert len(guilty) == len(set(guilty))
    twins = {p["person_id"] for look in truth["lookalikes"] for p in look["persons"]}
    assert not twins & set(guilty)


def test_truth_is_not_referenced_anywhere_else(ds):
    for path in sorted(ds.dir.rglob("*")):
        if not path.is_file() or path.name == "truth.json":
            continue
        data = gzip.decompress(path.read_bytes()) if path.suffix == ".gz" else path.read_bytes()
        assert b"truth" not in data.lower(), path
        assert b"fraud" not in data.lower() and b"lookalike" not in data.lower(), path


def test_scheme_entries_do_not_stand_out_by_position_or_paperwork(ds):
    numbers = list(ds.entries)
    position = {n: i for i, n in enumerate(numbers)}
    planted = sorted(position[e] for e in ds.truth_entries)
    assert planted[0] < len(numbers) * 0.3 and planted[len(planted) // 2] < len(numbers) * 0.8
    # the kinds of documents behind a planted entry also occur behind ordinary entries of the same source
    ordinary: dict[str, set] = {}
    for number, ready in ds.index["entries"].items():
        if number not in ds.truth_entries:
            kinds = tuple(sorted(Counter(kind_of(d["filename"]) for d in ready["documents"]).items()))
            ordinary.setdefault(ds.entries[number][0]["Source"], set()).add(kinds)
    for number in sorted(ds.truth_entries):
        ready = ds.index["entries"].get(number)
        if ready is None or any(u["status"] == "unavailable" for u in ready["unavailable"]):
            continue
        kinds = tuple(sorted(Counter(kind_of(d["filename"]) for d in ready["documents"]).items()))
        assert kinds in ordinary[ds.entries[number][0]["Source"]], (number, kinds)


def test_ordinary_entries_lose_paperwork_too(ds):
    statuses = Counter(u["status"] for number, ready in ds.index["entries"].items() if number not in ds.truth_entries
                       for u in ready["unavailable"])
    assert statuses["unavailable"] >= 3 and statuses["poor_quality"] >= 2


def test_pbc_extracts_agree_with_the_free_records(ds):
    _, header, rows, _ = read_record(ds.dir / "records" / "disclosures" / "all.csv")
    free = [r for r in rows if r[0] != "None recorded"]
    suppliers = {s["Supplier ID"]: s for s in ds.suppliers}
    staff = {p["Employee no"]: p for p in ds.staff}
    checked = Counter()
    for relative in ds.index["files"].values():
        path = ds.dir / "pbc" / relative
        name = path.name.split("__", 1)[1]
        if name.startswith("disclosures-register-"):
            meta, head, extract, _ = read_record(path)
            person = dict(meta)["Filter"]
            assert head == header
            assert [r for r in extract if r[0] != "None recorded"] == [r for r in free if f"({person})" in r[1]]
            checked["disclosures"] += 1
        elif name.startswith("supplier-master-"):
            _, head, extract, _ = read_record(path)
            row = dict(zip(head, extract[0]))
            listed = suppliers[row["Supplier ID"]]
            assert (listed["Name"], listed["Category"]) == (row["Name"], row["Category"])
            checked["suppliers"] += 1
        elif name.startswith("employee-record-"):
            _, head, extract, _ = read_record(path)
            row = dict(zip(head, extract[0]))
            listed = staff.get(row["Employee no"])
            if listed:
                assert (listed["Person ID"], listed["Name"], listed["Title"]) == (row["Person ID"], row["Name"], row["Title"])
                checked["staff"] += 1
    assert checked["disclosures"] and checked["suppliers"] > 20 and checked["staff"] > 30
