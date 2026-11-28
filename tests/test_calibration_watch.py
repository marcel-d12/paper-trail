"""The watcher for calibration questions: Marcel's standing release for one night, practice only. All data invented."""

import json

from engine import accuse, probes
from tests.test_probes import PROBE, FakeClient, built, dataset


def run(folder, client, **kwargs):
    waits = []
    options = {"budget": 5, "until": "23:59", "client_factory": lambda d: client, "sleep": waits.append,
               "clock": lambda: "22:00", "max_polls": 1}
    options.update(kwargs)
    return accuse.watch(folder, **options), waits


def test_the_watcher_exists_for_the_practice_case_only_and_needs_a_budget_and_an_end(tmp_path, capsys):
    folder, spec, cache = dataset(tmp_path, [PROBE], name="final")
    client = FakeClient()
    assert run(folder, client)[0] == 2
    (tmp_path / "p").mkdir()
    practice = built(tmp_path / "p")
    for bad in ({"budget": 0}, {"budget": accuse.MAX_WATCH_BUDGET + 1}, {"budget": "many"}, {"until": ""}, {"until": "soon"},
                {"until": "25:00"}, {"until": None}):
        assert run(practice, client, **bad)[0] == 2
    assert client.calls == []
    assert "only for the 'practice' case" in capsys.readouterr().err


def test_main_refuses_a_watch_without_send_budget_or_end(tmp_path, monkeypatch):
    def explode(*args, **kwargs):
        raise AssertionError("nothing may be sent")

    monkeypatch.setattr(accuse, "make_client", explode)
    folder = built(tmp_path)
    assert accuse.main([str(folder), "--calibration", "--watch"]) == 2
    assert accuse.main([str(folder), "--calibration", "--watch", "--budget", "3"]) == 2
    assert accuse.main([str(folder), "--calibration", "--watch", "--budget", "3", "--until", "23:00"]) == 2   # no send flag
    assert accuse.main([str(folder), "--calibration", "--watch", "--budget", "3", "--send"]) == 2            # no end time
    assert accuse.main([str(folder), "--watch", "--budget", "3", "--until", "23:00", "--send"]) == 2          # not a calibration


def test_it_sends_each_unanswered_question_once_with_a_pause(tmp_path, capsys):
    folder = built(tmp_path)                      # two questions: alpha-claims (1001), beta-claims (1002)
    client = FakeClient()
    code, waits = run(folder, client, max_polls=2)
    assert code == 0
    assert [c["employee_id"] for c in client.calls] == ["1001", "1002"]
    assert all(c["approved_by_marcel"] is True and c["replace"] is True for c in client.calls)
    assert waits[0] == accuse.PAUSE_SECONDS      # between the two questions; later waits are polls
    verdicts = json.loads((folder / probes.VERDICTS).read_text(encoding="utf-8"))
    assert [v["calibration_id"] for v in verdicts] == ["alpha-claims", "beta-claims"]
    again = FakeClient()                          # a second run finds both answered: nothing is sent
    assert run(folder, again)[0] == 0 and again.calls == []
    assert "0 question(s) sent" in capsys.readouterr().out


def test_the_budget_is_a_hard_limit(tmp_path, capsys):
    folder = built(tmp_path)
    client = FakeClient()
    assert run(folder, client, budget=1)[0] == 0
    assert len(client.calls) == 1
    assert "the budget of 1 question(s) is used" in capsys.readouterr().out


def test_a_stop_file_or_the_end_time_stops_before_anything_is_sent(tmp_path, capsys):
    folder = built(tmp_path)
    client = FakeClient()
    (folder / accuse.STOP_FILE).write_text("", encoding="utf-8")
    assert run(folder, client)[0] == 0 and client.calls == []
    (folder / accuse.STOP_FILE).unlink()
    assert run(folder, client, until="21:00", clock=iter(["20:00", "21:05", "21:05"]).__next__)[0] == 0 and client.calls == []
    out = capsys.readouterr().out
    assert "stop file" in out and "it is 21:00" in out


def test_an_end_time_after_midnight_is_understood(tmp_path):
    folder = built(tmp_path)
    late = FakeClient()                           # started 22:00, until 01:00: at 23:30 still running
    assert run(folder, late, until="01:00", clock=iter(["22:00"] + ["23:30"] * 20).__next__)[0] == 0
    assert len(late.calls) == 2
    over = FakeClient()                           # at 01:10 it is over
    assert run(folder, over, until="01:00", clock=iter(["22:00"] + ["01:10"] * 20).__next__)[0] == 0
    assert over.calls == []


def test_questions_written_later_are_picked_up_and_a_rejected_one_is_not_repeated(tmp_path):
    folder = built(tmp_path)
    drafts = json.loads((folder / probes.OUTPUT).read_text(encoding="utf-8"))
    first, second = drafts["drafts"]
    (folder / probes.OUTPUT).write_text(json.dumps({"drafts": [first]}), encoding="utf-8")
    client = FakeClient(fail_for={"1001"})        # the client refuses the first question

    def sleeper(seconds):
        if seconds == accuse.POLL_SECONDS:        # between two polls a new question arrives
            (folder / probes.OUTPUT).write_text(json.dumps({"drafts": [first, second]}), encoding="utf-8")

    assert accuse.watch(folder, budget=5, until="23:59", client_factory=lambda d: client, sleep=sleeper,
                        clock=lambda: "22:00", max_polls=3) == 0
    assert [c["employee_id"] for c in client.calls] == ["1001", "1002"]     # the refused one is not sent a second time


def test_the_watcher_stops_when_everybody_is_found(tmp_path, capsys):
    class AllFound(FakeClient):
        def accuse(self, **kwargs):
            self.calls.append(kwargs)
            return {"http_status": 200, "correct": True, "entries_matched": 1, "entries_cited": 1, "found": 6, "culprits": 6, "wrong": 0}

    folder = built(tmp_path)
    client = AllFound()
    assert run(folder, client)[0] == 0
    assert len(client.calls) == 1 and "every person of the practice case is found" in capsys.readouterr().out
