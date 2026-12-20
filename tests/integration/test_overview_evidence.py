"""Contributor sets come from the public creation receipts, never the calendar projection."""

from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from healthzip.analytics import workspace_summary as summaries
from healthzip.db.repository import Repository
from healthzip.training.service import TrainingService
from tests.muscle_judgment_fixture import BENCH, training_clock

APP = Path(__file__).resolve().parents[2] / "app.py"
NOW = "2026-10-23T16:30:00+08:00"


class Clock(datetime):
    @classmethod
    def now(cls, tz=None):
        fixed = datetime.fromisoformat(NOW)
        return fixed.astimezone(tz) if tz else fixed.replace(tzinfo=None)


@pytest.fixture
def training(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(summaries, "datetime", Clock)
    with closing(Repository(tmp_path / "db")) as repo:
        service = TrainingService(repo)
        ids = {}
        for name, at, types in [
            ("热身场", "2026-10-19T22:55:00+08:00", ["warmup"]),
            ("跨日场", "2026-10-19T16:11:00Z", ["warmup", "work", "work"]),
            ("当次场", "2026-10-22T14:00:00+08:00", ["work"]),
        ]:
            with training_clock(at) as now:
                session = service.start_session(name, started_at=at)
                exercise = service.add_exercise(session["id"], BENCH, {}, populate_sets=False)
                for position, kind in enumerate(types, 1):
                    now[0] += timedelta(minutes=1)
                    saved = service.add_set(exercise["id"], actual=dict(
                        set_type=kind, completion_state="completed", reps=9, load_value=30, load_unit="kg",
                        ended_at=now[0].isoformat()))
                    ids[f"{name}{position}"] = "strength_set:" + saved["set_uuid"]
                if name != "当次场":
                    service.end_session(session["id"], ended_at=(now[0] + timedelta(minutes=2)).isoformat())
        yield repo, ids


def test_each_card_lists_only_counted_origins_and_its_own_local_dates(training):
    repo, ids = training
    week, = summaries.workspace_summary(repo, "总览", period="week")["periods"]
    by_label = {row["label"]: row for row in week["facts"]}
    for title, count, expected, dates in [
        ("已完成训练", 2, ["热身场1", "跨日场1", "跨日场2", "跨日场3"], ["2026-10-19", "2026-10-20"]),
        ("已记录工作组", 3, ["跨日场2", "跨日场3", "当次场1"], ["2026-10-20", "2026-10-22"]),
    ]:
        row = by_label[title]
        refs = {ids[key] for key in expected}
        assert row["sample_count"] == row["value"] == count
        assert row["dates"] == dates
        assert set(row["source_record_ids"]) == set(row["source_revisions"]) == refs
        assert all(row["source_revisions"].values())
        assert set(row["candidate_record_ids"]) == set(ids.values())
        assert len(row["session_ids"]) == 2


@pytest.mark.parametrize("title,expected", [("完成训练", ["热身场", "跨日场"]), ("已记录工作组", ["跨日场", "当次场"])])
def test_card_navigation_keeps_scope_and_returns_to_origin(training, title, expected):
    repo, _ = training
    app = AppTest.from_file(str(APP), default_timeout=25)
    app.session_state["database_path"] = str(repo.path)
    app.session_state["overview_period_choice"] = "本月"
    app.query_params["workspace"] = "overview"
    app.run()
    recent = [b.label for b in app.button if (b.key or "").startswith("recent_training:")]
    assert recent == ["2026-10-20 · 跨日场", "2026-10-19 · 热身场"]
    app.button(key="overview_fact:" + title).click().run()
    assert not app.error and not app.exception
    assert app.session_state["training_section"] == "训练明细"
    assert app.session_state["calendar_card"]["period"] == "month"
    visible = [b.label for b in app.button if (b.key or "").startswith("card_session:")]
    assert len(visible) == 2
    assert all(any(x in label for label in visible) for x in expected)
    app.button(key="return_calendar_card").click().run()
    assert app.session_state["overview_period_choice"] == "本月"
    assert app.session_state["main_workspace"] == "总览"


def test_deleting_a_contributor_invalidates_original_card(training):
    repo, _ = training
    app = AppTest.from_file(str(APP), default_timeout=25)
    app.session_state["database_path"] = str(repo.path)
    app.query_params["workspace"] = "overview"
    app.run()
    app.button(key="overview_fact:已记录工作组").click().run()
    assert any((b.key or "").startswith("card_session:") for b in app.button)
    with training_clock("2026-10-23T13:00:00+08:00"):
        service = TrainingService(repo)
        active = service.get_session(repo.one("SELECT id FROM strength_session WHERE name='当次场'")[0])
        service.delete_session(active["id"], base_revision=active["revision"],
                               expected_children=service.get_session(active["id"])["child_digest"])
    app.run()
    assert not app.error and not app.exception
    assert not any((b.key or "").startswith("card_session:") for b in app.button)
    assert any("原卡片" in note.value and "变化" in note.value for note in app.warning)
    app.button(key="return_calendar_card").click().run()
    assert next(m for m in app.metric if m.label == "已记录工作组").value == "2 组"
