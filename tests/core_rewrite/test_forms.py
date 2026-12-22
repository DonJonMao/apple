"""Streamlit callbacks run before app.py's workspace check. Use real widgets and connections."""
from contextlib import closing
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from healthzip.db import workspace
from healthzip.db.repository import Repository
from healthzip.preferences import load_preferences
from healthzip.training import TrainingService
from tests import strength_ui_harness as ui
from tests.app_navigation import go


@pytest.fixture
def opened(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    path = tmp_path / "private.db"
    workspace.activate(path, create=True)
    ui.install(monkeypatch)
    with closing(Repository(path)) as repo:
        svc = TrainingService(repo)
        raw = dict(fingerprint="first", exercise_name="Bench", weight_kg=60.25, reps=8, rir=0)
        assert repo.insert_external("strength_set", raw, raw.keys())
        svc.start_session(session_id="A")
        svc.add_exercise("A", "psa.ex.barbell_bench_press", {}, session_exercise_id="bench")
        svc.add_set("bench", {"completion_state": "completed", "reps": 8}, set_id="first")
    app = AppTest.from_file(str(Path(__file__).resolve().parents[2] / "app.py"), default_timeout=60).run()
    go(app, "训练")
    assert not app.exception
    return path, app


@pytest.mark.parametrize("same", [True, False])
@pytest.mark.parametrize("legacy", [True, False])
def test_retired_tab_keeps_input_without_writing_to_either_database(opened, same, legacy):
    path, app = opened
    if legacy:
        ui.management(app, "导入导出")
        app.text_input(key="legacy_1_notes").set_value("核对此条")
        submit = app.button(key="legacy_1_save").click()
    else:
        ui.legacy(app, "set_details", set_id="first")
        submit = app.text_input(key="set_first_reps").set_value("11")
    with closing(Repository(path)) as repo:
        original = TrainingService(repo).audit_events()
        target = path if same else path.with_name("another.db")
        workspace.activate(target, expected=repo.activation_id, create=not same)
    submit.run()
    for _ in range(2):
        assert app.error and not app.exception
        assert any(("核对此条" if legacy else "11") in item.value for item in app.code)
        app.run()
    with closing(Repository(path, read_only=True)) as repo:
        assert tuple(repo.one("SELECT reps,revision FROM strength_set WHERE set_uuid='first'")) == (8, 1)
        assert tuple(repo.one("SELECT reps,revision FROM strength_set WHERE id=1")) == (8, 1)
        assert TrainingService(repo, initialize=False).audit_events() == original
    if not same:
        with closing(Repository(target)) as repo:
            assert not repo.one("SELECT * FROM strength_set")
            assert not repo.one("SELECT * FROM training_event")


def test_old_legacy_edit_proposes_only_user_delta_then_confirms(opened):
    path, app = opened
    ui.management(app, "导入导出")
    with closing(Repository(path)) as repo:
        TrainingService(repo).edit_legacy_set(1, {"reps": 11}, base_revision=1)
    app.text_input(key="legacy_1_notes").set_value("补记")
    app.button(key="legacy_1_save").click().run()
    assert not app.exception
    with closing(Repository(path)) as repo:
        svc = TrainingService(repo)
        assert (svc.get_set(1)["reps"], svc.get_set(1)["revision"]) == (11, 2)
        proposal, = svc.list_conflicts()
        assert proposal["proposed"] == {"notes": "补记"} and proposal["base_revision"] == 1
    app.selectbox(key="strength_management_view").set_value("历史冲突").run()
    key = proposal["id"] + "_2"
    app.selectbox(key="conflict_choice_" + key).set_value("apply_proposed")
    app.button(key="conflict_resolve_" + key).click().run()
    assert not app.exception and not app.error
    with closing(Repository(path)) as repo:
        assert tuple(repo.one("SELECT reps,rir,weight_kg,notes,revision FROM strength_set WHERE id=1")) == (
            11, 0, 60.25, "补记", 3)
        assert not TrainingService(repo).list_conflicts()


def test_stale_delete_does_not_borrow_new_revision(opened):
    path, app = opened
    ui.management(app, "导入导出")
    with closing(Repository(path)) as repo:
        TrainingService(repo).edit_legacy_set(1, {"reps": 11}, base_revision=1)
    app.button(key="legacy_1_delete").click().run()
    assert not app.exception
    with closing(Repository(path)) as repo:
        assert tuple(repo.one("SELECT reps,revision,deleted_at FROM strength_set WHERE id=1")) == (11, 2, None)


def test_legacy_noop_explicit_clear_and_zero(opened):
    path, app = opened
    ui.management(app, "导入导出")
    app.button(key="legacy_1_save").click().run()
    app.text_input(key="legacy_1_rir").set_value("")
    app.text_input(key="legacy_1_rpe").set_value("0")
    app.button(key="legacy_1_save").click().run()
    assert not app.exception and not app.error
    with closing(Repository(path)) as repo:
        assert tuple(repo.one("SELECT rir,rpe,revision FROM strength_set WHERE id=1")) == (None, 0, 2)


def test_retired_view_preference_callback_does_not_change_new_activation(tmp_path):
    path = tmp_path / "private.db"
    state = workspace.activate(path, create=True)
    app = AppTest.from_string(f"""
import streamlit as st
from healthzip.ui.preferences import persist_widget
st.session_state.setdefault("activation_id", {state['activation_id']!r})
st.checkbox("周期", key="cycle", on_change=persist_widget, args=({str(path)!r}, "cycle", "cycle_enabled"))
""").run()
    workspace.activate(path, expected=state["activation_id"])
    app.checkbox(key="cycle").check().run()
    assert not app.exception
    assert "cycle_enabled" not in load_preferences(path)


def test_stale_restore_cannot_restore_another_deletion(opened):
    path, app = opened
    with closing(Repository(path)) as repo:
        TrainingService(repo).delete_set(1, base_revision=1, event_id="original-deletion")
    ui.management(app, "导入导出")
    with closing(Repository(path)) as repo:
        svc = TrainingService(repo)
        svc.undo_event("original-deletion", base_revision=2)
        svc.delete_set(1, base_revision=3)
    app.button(key="legacy_1_restore").click().run()
    assert not app.exception
    with closing(Repository(path)) as repo:
        row = TrainingService(repo).get_set(1)
        assert row["deleted_at"] and row["revision"] == 4


@pytest.mark.parametrize("legacy", [True, False])
def test_deletion_then_undo_does_not_destroy_unsubmitted_input(opened, legacy):
    path, app = opened
    if legacy:
        ui.management(app, "导入导出")
        key, identity = "legacy_1_notes", 1
    else:
        ui.legacy(app, "set_details", set_id="first")
        key, identity = "set_first_note", "first"
    app.text_input(key=key).set_value("待核对输入")
    with closing(Repository(path)) as repo:
        TrainingService(repo).delete_set(identity, base_revision=1, event_id="removed")
    app.run()
    assert not app.exception and any("待核对输入" in item.value for item in app.code)
    with closing(Repository(path)) as repo:
        TrainingService(repo).undo_event("removed", base_revision=2)
    app.run()
    assert not app.exception and app.warning
    assert app.text_input(key=key).value == "待核对输入"
    with closing(Repository(path)) as repo:
        assert TrainingService(repo).get_set(identity)["revision"] == 3


@pytest.mark.parametrize("retire", [True, False])
def test_details_edit_keeps_original_session_version(opened, retire):
    path, app = opened
    ui.legacy(app, "session_details", session_id="A")
    next(t for t in app.text_input if t.label == "训练名称").set_value("旧版修改")
    with closing(Repository(path)) as repo:
        svc = TrainingService(repo)
        svc.update_session("A", {"name": "新版"}, base_revision=svc.get_session("A")["revision"])
        if retire:
            workspace.activate(path, expected=repo.activation_id)
    next(b for b in app.button if b.label == "保存训练信息").click().run()
    assert not app.exception
    with closing(Repository(path)) as repo:
        assert TrainingService(repo).get_session("A")["name"] == "新版"
    assert any("旧版修改" in item.value for item in app.code)
    if retire:
        new = AppTest.from_file(str(Path(__file__).resolve().parents[2] / "app.py"), default_timeout=60).run()
        assert not new.exception and all("旧版修改" not in item.value for item in new.code)
    else:
        next(b for b in app.button if b.label == "重新读取训练信息").click().run()
        field = next(t for t in app.text_input if t.label == "训练名称")
        assert field.value == "新版"
        field.set_value("核对后")
        next(b for b in app.button if b.label == "保存训练信息").click().run()
        assert not app.exception and not app.error
        with closing(Repository(path)) as repo:
            assert TrainingService(repo).get_session("A")["name"] == "核对后"


def test_callback_interrupted_publication_checks_the_original_request(opened, monkeypatch):
    from healthzip.db import publication

    path, app = opened
    ui.legacy(app, "set_details", set_id="first")
    confirm = publication._confirm
    missed = []

    def interrupt(conn, **kwargs):
        event = conn.execute("SELECT event_id FROM training_event WHERE action='edit_set'").fetchone()
        if not missed and event:
            missed.append(event[0])
            return False
        return confirm(conn, **kwargs)

    monkeypatch.setattr(publication, "_confirm", interrupt)
    app.text_input(key="set_first_reps").set_value("11").run()
    assert not app.exception and len(missed) == 1
    for _ in range(2):
        assert any("待确认" in item.value for item in app.warning)
        assert any(missed[0] in item.value and "first" in item.value and "11" in item.value
                   and "base_revision" in item.value for item in app.code)
        app.run()
    assert not any(b.key == "set_first_save_fields" for b in app.button)
    app.button(key="set_first_check_request").click().run()
    assert not app.exception and not app.error
    assert app.text_input(key="set_first_reps").value == "11"
    with closing(Repository(path)) as repo:
        assert [r[0] for r in repo.rows("SELECT event_id FROM training_event WHERE action='edit_set'")] == missed
        assert tuple(repo.one("SELECT reps,revision FROM strength_set WHERE set_uuid='first'")) == (11, 2)
        assert not TrainingService(repo).list_conflicts()


def test_history_set_named_session_does_not_replace_session_binding(opened):
    path, app = opened
    with closing(Repository(path)) as repo:
        TrainingService(repo).add_set("bench", {"reps": 10}, set_id="session")
    ui.management(app, "历史记录与撤销")
    app.text_input(key="history_session_reps").set_value("12").run()
    assert not app.exception
    with closing(Repository(path)) as repo:
        assert TrainingService(repo).get_set("session")["reps"] == 12
        assert not TrainingService(repo).list_conflicts()
