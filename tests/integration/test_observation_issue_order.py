"""A later print cannot change when the same question became actionable."""

import json
from contextlib import closing

import pytest

from healthzip.db.repository import Repository
from healthzip.training.service import TrainingService
from healthzip.workflows.period_report import create_report, load_report
from healthzip.workflows.report_objects import read_multi_period
from tests.integration.test_followup_conditions import _visit
from tests.muscle_judgment_fixture import BENCH, EQUIPMENT, report_clock, training_clock


@pytest.fixture
def repo(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    with closing(Repository(tmp_path / "questions.db")) as db:
        key, kind, *_ = EQUIPMENT[BENCH]
        with training_clock("2026-10-01T12:00:00+08:00"):
            TrainingService(db).create_equipment(key, kind, equipment_id=key)
        yield db


def _issue(repo, start, cutoff, signed, mode="strict"):
    analysis = {"cutoff_time": f"2026-11-{cutoff}T12:00:00+08:00", "timezone": "Asia/Shanghai"}
    with report_clock(f"2026-11-{signed}T12:00:05+08:00"):
        doc = create_report(repo, analysis, period="week", mode=mode, week_start=f"2026-11-{start:02}")
    opened = load_report(repo, doc["report_id"])
    assert opened["markdown"] == doc["markdown"]
    summary = read_multi_period(repo, opened, fields=("observation_summary",))["observation_summary"]
    action, = summary["actions"]
    return opened, action


@pytest.mark.parametrize("reprint_cutoff", [None, 16, 22])
def test_reprinting_an_unchanged_anchor_preserves_the_real_retest(repo, reprint_cutoff):
    _visit(repo, 11, 8)
    original, _ = _issue(repo, 9, 16, 16)
    uid, _ = _visit(repo, 18, 9)
    if reprint_cutoff:
        _issue(repo, 9, reprint_cutoff, 22)
    report, action = _issue(repo, 16, 26, 26)
    assert action["status"] == "observed_rise"
    assert action["followup"]["record_ids"] == [uid]
    assert action["prior_observation"]["origin"]["source_id"] == original["report_id"]
    assert "补录不算新一场" not in report["markdown"]
    assert original["markdown"] == load_report(repo, original["report_id"])["markdown"]


@pytest.mark.parametrize("signed", [22, 23, 24])
def test_training_before_first_signature_is_history_even_after_the_cutoff(repo, signed):
    _visit(repo, 11, 8)
    uid, _ = _visit(repo, 18, 9)
    original, _ = _issue(repo, 9, 16, signed)
    if signed >= 23:  # even on the 23rd publication follows cutoff by five seconds
        _, strict = _issue(repo, 16, 23, 26)
        assert "prior_observation" not in strict
    report, action = _issue(repo, 16, 23, 26, mode="retrospective")
    assert action["prior_observation"]["signed_at"] == original["created_at"]
    assert action["status"] == "awaiting_observation" and "followup" not in action
    point, = action["historical_additions"]
    assert point["id"] == uid and point["available_at"] == point["occurred_at"]
    assert "补录不算新一场" not in report["markdown"]
    assert "签发前的训练" in report["markdown"]


@pytest.mark.parametrize("reverse", [True, False])
@pytest.mark.parametrize("damage", ["empty", "retarget", "invalid", "truncated"])
def test_a_newer_damaged_question_blocks_older_reprints_in_either_order(repo, reverse, damage):
    _visit(repo, 10, 7)
    _visit(repo, 11, 8)
    issues = {}
    for signed, cutoff in enumerate((16, 11) if reverse else (11, 16), start=16):
        issues[cutoff], _ = _issue(repo, 9, cutoff, signed)
    rid = issues[16]["report_id"]
    manifest = json.loads(repo.one("SELECT payload_json FROM joint_period_report WHERE report_id=?", (rid,))[0])
    if damage == "invalid":
        manifest["observation_index"] = "broken"
    elif damage == "retarget":
        manifest["observation_index"]["entries"][0]["target_id"] = "muscle.latissimus_dorsi"
    else:
        manifest["observation_index"]["entries"] = []
    payload = "{" if damage == "truncated" else json.dumps(manifest)
    repo.conn.execute("UPDATE joint_period_report SET payload_json=? WHERE report_id=?", (payload, rid))
    repo.conn.commit()
    with pytest.raises(ValueError, match="frozen_report_"):
        load_report(repo, rid)
    _visit(repo, 18, 9)
    fresh, action = _issue(repo, 16, 23, 23)
    assert "未通过核验" in fresh["markdown"]
    assert "prior_observation" not in action
    _visit(repo, 25, 10)
    latest, action = _issue(repo, 23, 30, 30)
    assert "未通过核验" not in latest["markdown"]
    assert action["prior_observation"]["source_id"] == fresh["report_id"]
    assert (action["followup"]["before"], action["followup"]["after"]) == (9, 10)
