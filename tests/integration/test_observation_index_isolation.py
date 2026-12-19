"""A damaged history index cannot become a question or block a fresh issue."""

import json
from contextlib import closing

import pytest

from healthzip.db.repository import Repository
from healthzip.training.service import TrainingService
from healthzip.workflows.period_report import load_report
from tests.integration.test_followup_conditions import _visit, _week
from tests.integration.test_weekly_action_binding import _issue
from tests.muscle_judgment_fixture import BENCH, EQUIPMENT, training_clock


@pytest.mark.parametrize("damage", [
    "scalar", "array", "missing", "null_entry", "target", "cutoff_time", "observed_end", "history_time",
])
def test_broken_index_isolated_from_next_week_and_next_valid_source(tmp_path, monkeypatch, damage):
    monkeypatch.chdir(tmp_path)
    with closing(Repository(tmp_path / "history.db")) as repo:
        key, kind, *_ = EQUIPMENT[BENCH]
        with training_clock("2026-10-01T12:00:00+08:00"):
            TrainingService(repo).create_equipment(key, kind, equipment_id=key)
        # A previous intact issue must not be revived past a damaged one.
        _visit(repo, 10, 7)
        older, _ = _issue(repo, "2026-11-10T20:00:00+08:00", period="week", week_start="2026-11-09")
        _visit(repo, 11, 8)
        previous, _ = _week(repo, 9)
        _visit(repo, 18, 9)
        sql = "SELECT payload_json FROM joint_period_report WHERE report_id=?"
        manifest = json.loads(repo.one(sql, (previous,))[0])
        index = manifest["observation_index"]
        if damage == "scalar":
            manifest["observation_index"] = "broken"
        elif damage == "array":
            manifest["observation_index"] = []
        elif damage == "missing":
            del index["entries"]
        elif damage == "null_entry":
            index["entries"].append(None)
        elif damage == "history_time":
            manifest["history"]["cutoff_time"] = "invalid"
        elif damage == "target":
            index["entries"][0]["target_id"] = []
        else:
            index["entries"][0][damage] = "invalid"
        bad = json.dumps(manifest, ensure_ascii=False)
        repo.conn.execute(
            "UPDATE joint_period_report SET payload_json=? WHERE report_id=?", (bad, previous)
        )
        repo.conn.commit()
        with pytest.raises(ValueError, match="frozen_report_"):
            load_report(repo, previous)

        new, summary = _week(repo, 16)
        assert "未通过核验" in summary["brief"]["safety"]
        assert summary["actions"] and all("prior_observation" not in a for a in summary["actions"])
        assert "9 次" in load_report(repo, new)["markdown"]
        _visit(repo, 25, 10)
        _, later = _week(repo, 23)
        assert "未通过核验" not in later["brief"]["safety"]
        assert load_report(repo, older)["markdown"]
        action, = later["actions"]
        assert action["prior_observation"]["source_id"] == new
        assert (action["followup"]["before"], action["followup"]["after"]) == (9, 10)
        assert repo.one(sql, (previous,))[0] == bad
