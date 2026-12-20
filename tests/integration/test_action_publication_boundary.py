"""Real writer/reader clocks, covering the same action across all read surfaces."""
from contextlib import closing
from datetime import datetime, timedelta, timezone

import pytest

from healthzip.analytics.question_context import visible_goal_actions
from healthzip.db.repository import Repository
from healthzip.workflows.actions import followup, list_actions, save_feedback, select_action


def test_choice_and_feedback_cannot_appear_in_a_precommit_view(tmp_path):
    path = tmp_path / "synthetic-action.db"
    selected = datetime.now(timezone.utc) - timedelta(days=1)
    start = selected - timedelta(days=3)
    question = {"id": "W6", "analysis_version": "test", "steps": ["沿用记录条件"], "rows": [],
                "window": {"start": start.isoformat(), "end": selected.isoformat(), "timezone": "UTC"}}
    with closing(Repository(path)) as writer, closing(Repository(path, read_only=True)) as reader:
        def choices(cutoff):
            return visible_goal_actions(reader, start, cutoff, cutoff)[1]

        with writer.transaction(immediate=True):
            action = select_action(writer, question, question["steps"][0], (selected + timedelta(days=5)).isoformat(),
                                   selected_at=selected.isoformat())
            before_choice = datetime.now(timezone.utc)
            assert not list_actions(reader) and not choices(before_choice)
            with pytest.raises(ValueError, match="截止时不可见"):
                followup(reader, action, cutoff_time=before_choice.isoformat())
        assert len(list_actions(reader)) == 1
        assert not choices(before_choice)
        with pytest.raises(ValueError, match="截止时不可见"):
            followup(reader, action, cutoff_time=before_choice.isoformat())

        with writer.transaction(immediate=True):
            save_feedback(writer, action, "executed", "合成执行反馈", None, event_id="synthetic")
            before_feedback = datetime.now(timezone.utc)
            assert list_actions(reader)[0]["status"] is None
            assert choices(before_feedback)[0]["feedback"] is None
            first = followup(reader, action, cutoff_time=before_feedback.isoformat())
            assert first["review"]["execution_status"] == "unreported"
        assert followup(reader, action, cutoff_time=before_feedback.isoformat()) == first
        assert choices(before_feedback)[0]["feedback"] is None
        assert choices(datetime.now(timezone.utc))[0]["feedback"]["status"] == "executed"
        assert followup(reader, action)["review"]["execution_status"] == "executed"
        assert list_actions(reader)[0]["status"] == "executed"
