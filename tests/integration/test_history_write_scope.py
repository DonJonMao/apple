"""A history correction belongs to the version shown, not the one seen on submit."""

from contextlib import closing

import pytest
from streamlit.testing.v1 import AppTest

from healthzip.db.repository import Repository
from healthzip.training import TrainingService


@pytest.fixture()
def history(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    path = tmp_path / "history.db"
    with closing(Repository(path)) as repo:
        svc = TrainingService(repo)
        start = svc.start_session("周一", started_at="2026-11-30T23:50:00+08:00")

        def page():
            app = AppTest.from_string(
                f"""
from contextlib import closing
from pathlib import Path
from healthzip.ui.training_page import _history
from healthzip.db.repository import Repository
from healthzip.training import TrainingService
with closing(Repository(Path({str(path)!r}))) as repo:
    _history(TrainingService(repo))
""",
                default_timeout=30,
            ).run()
            assert not app.exception
            return app

        yield svc, start, page


def save(app):
    next(b for b in app.button if b.label == "保存训练信息").click().run()
    assert not app.exception


def test_stale_session_form_must_not_write_over_the_current_record(history):
    svc, start, page = history
    app = page()
    svc.update_session(start["id"], {"name": "练后订正"}, base_revision=1)
    app.text_input(key=f"history_session_name_{start['id']}").set_value("旧页面")
    save(app)
    assert svc.get_session(start["id"])["name"] == "练后订正"
    assert app.warning or app.error


def test_correct_closed_interval_before_replaying_rejected_set(history):
    svc, start, page = history
    move = svc.add_exercise(start["id"], "psa.ex.smith_incline_press", {})
    original = svc.add_set(move["id"])
    svc.end_session(start["id"], ended_at="2026-11-30T23:59:00+08:00", notes="保留反馈")
    app = page()
    time = "2026-12-01T00:04:00+08:00"
    app.text_input(key=f"history_session_end_{start['id']}").set_value(time)
    save(app)
    check = svc.get_session(start["id"])
    assert (check["ended_at"], check["notes"], check["started_at"]) == (
        time,
        "保留反馈",
        start["started_at"],
    )
    svc.edit_set(
        original["id"],
        dict(completion_state="completed", reps=9, ended_at="2026-12-01T00:02:00+08:00"),
        base_revision=1,
    )
    app.text_input(key=f"history_session_end_{start['id']}").set_value("2026-11-30T23:59:00+08:00")
    save(app)
    assert app.error and svc.get_session(start["id"])["ended_at"] == time


def test_undo_empty_session_retires_the_form_until_restored(history):
    svc, start, page = history
    app = page()
    app.button(key="undo_" + start["event_id"]).click().run()
    assert not app.exception and svc.get_session(start["id"])["deleted_at"]
    assert any("这场训练已删除" in w.value for w in app.warning)
    assert all("已在别处更新" not in w.value for w in app.warning)
    assert not any(b.label in {"保存训练信息", "重新读取训练信息"} for b in app.button)
    undo_id = svc.repo.one("SELECT event_id FROM training_event WHERE action='undo_event'")[0]
    app.button(key="undo_" + undo_id).click().run()
    assert not app.exception and not svc.get_session(start["id"])["deleted_at"]
    assert any(b.label == "保存训练信息" for b in app.button)
