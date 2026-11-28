import json

from engine import accuse


def write_drafts(folder, drafts):
    (folder / "accusation_drafts.json").write_text(json.dumps({"drafts": drafts}), encoding="utf-8")


DRAFT = {"case_id": "C-1", "name": "Example Person Alpha", "employee_id": "EMP-0001", "transaction_ids": ["TX-1"],
         "document_ids": ["d-1"], "reasoning": "The approval form names this person as the only approver. " * 2}


def test_listing_and_showing_a_draft_send_nothing(tmp_path, capsys, monkeypatch):
    import sampling.client as client

    def explode(*args, **kwargs):
        raise AssertionError("a dry run must not build a transport")

    monkeypatch.setattr(client, "LiveTransport", explode)
    write_drafts(tmp_path, [DRAFT])
    assert accuse.main([str(tmp_path)]) == 0
    assert "EMP-0001" in capsys.readouterr().out
    assert accuse.main([str(tmp_path), "--person", "EMP-0001"]) == 0
    out = capsys.readouterr().out
    assert "Dry run: nothing was sent" in out and "TX-1" in out and "d-1" in out


def test_unknown_or_ambiguous_person_is_refused(tmp_path, capsys):
    write_drafts(tmp_path, [DRAFT, DRAFT])
    assert accuse.main([str(tmp_path), "--person", "EMP-0001"]) == 2
    assert accuse.main([str(tmp_path), "--person", "EMP-9999"]) == 2
