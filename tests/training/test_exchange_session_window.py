"""Imported time corrections are checked against the accepted session window."""

import json
from contextlib import ExitStack, closing

import pytest

from healthzip.db.repository import Repository
from healthzip.training import TrainingService
from healthzip.training.exchange import export_training, import_training
from tests.muscle_judgment_fixture import BENCH, training_clock

START = "2026-11-30T23:50:00+08:00"
END = "2026-11-30T23:59:00+08:00"
EARLY = "2026-11-30T15:47:00Z"
LATE = "2026-12-01T00:02:00+08:00"


@pytest.fixture
def pair(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    with ExitStack() as stack, training_clock("2026-12-02T17:00:00+08:00"):
        source, target = [
            TrainingService(stack.enter_context(closing(Repository(tmp_path / name))))
            for name in ("src.db", "dst.db")
        ]
        sid = source.start_session(started_at=START)["session_uuid"]
        move = source.add_exercise(sid, BENCH, {})
        uid = source.add_set(move["id"])["set_uuid"]
        source.end_session(sid, ended_at=END)
        assert import_training(target.repo, export_training(source.repo, "first.json"))["new"] == 1
        yield source, target, sid, uid


@pytest.mark.parametrize("suffix", ["json", "csv"])
@pytest.mark.parametrize("endpoint,when", [("started_at", EARLY), ("ended_at", LATE)])
def test_import_expansion_before_backfill_and_contraction_after_correction(pair, endpoint, when, suffix):
    src, dst, sid, uid = pair
    src.update_session(sid, {endpoint: when}, base_revision=2)
    src.edit_set(uid, dict(completion_state="completed", reps=9, ended_at=when), base_revision=1)
    for expected in (when, END):
        if expected == END:
            src.edit_set(uid, {"ended_at": END}, base_revision=2)
            src.update_session(sid, {"started_at": START, "ended_at": END}, base_revision=3)
        path = export_training(src.repo, "update." + suffix)
        for attempt in range(2):
            report = import_training(dst.repo, path)
            assert not report["invalid"] and not report["conflicted"], report
            assert report["updated"] == int(attempt == 0)
            for field in ("started_at", "ended_at"):
                assert dst.get_session(sid)[field] == src.get_session(sid)[field]
            assert dst.get_set(uid)["ended_at"] == src.get_set(uid)["ended_at"]
            assert dst.get_set(uid)["reps"] == 9


def test_invalid_set_rolls_back_expansion_and_cursor_together(pair):
    src, dst, sid, uid = pair
    src.update_session(sid, {"ended_at": LATE}, base_revision=2)
    src.edit_set(uid, dict(completion_state="completed", reps=9, ended_at=LATE), base_revision=1)
    path = export_training(src.repo, "valid.json")
    broken = json.loads(path.read_text())
    broken["sessions"][0]["exercises"][0]["sets"][0]["ended_at"] = "2026-12-01T00:03:00+08:00"
    path2 = path.with_name("invalid.json")
    path2.write_text(json.dumps(broken))
    version = dst.data_version()
    assert import_training(dst.repo, path2)["invalid"] == 1
    assert dst.data_version() == version
    assert dst.get_session(sid)["ended_at"] == END and dst.get_set(uid)["reps"] is None
    assert import_training(dst.repo, path)["updated"] == 1
    assert dst.get_session(sid)["ended_at"] == LATE and dst.get_set(uid)["reps"] == 9
