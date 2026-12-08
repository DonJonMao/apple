from datetime import datetime, timedelta, timezone

from test_v171_phase1_governance import EXERCISE, candidate
from test_v171_phase2_muscle_exposure import (
    CHEST,
    TRICEPS,
    add,
    facts,
    instance,
    phase1_evidence,
    workspace,
)

from healthzip.training import session_review
from healthzip.ui.training_bridge import _add_exercises
from healthzip.workflows.calendar_facts import _exposure, read_report_day
from healthzip.workflows.period_report import create_report

_fixtures = (phase1_evidence, workspace)


def test_r3_calendar_counts_roles_and_distinct_sessions_and_days(workspace):
    w = workspace
    direct, context, other, na, mismatch = [
        candidate(mapping_id="synthetic.role." + role, **changes)
        for role, changes in (
            ("direct", {}), ("context", {"participation_role": "context_only", "evidence_type": "emg_context"}),
            ("other", {"target_id": TRICEPS}), ("na", {"participation_role": "not_applicable"}),
            ("condition", {}),
        )
    ]
    for mapping in (direct, context, other, na, mismatch):
        w.register(mapping)
    session = w.service.start_session()
    bound = instance(w, mapping={"participations": [direct, other]}, session=session)
    root = add(w, bound)
    add(w, bound, relation_kind="drop", relation_group_id="original-parent", parent_set_uuid=root["set_uuid"])
    add(w, instance(w, mapping=context, session=session))
    add(w, instance(w, mapping=na, session=session))
    add(w, instance(w, session=session))
    # The exercise was bound with an applicable approved range. An imported
    # original measurement carries a distinct simultaneously recorded condition.
    mismatch_group = add(w, instance(w, mapping=mismatch, session=session))
    add(w, instance(w, mapping=other, session=session))
    w.advance(90)
    add(w, instance(w, mapping=direct))
    history = w.service.history_as_of(cutoff_time=w.clock(), include_source_events=True)
    changed = next(row for row in history if row["set_uuid"] == mismatch_group["set_uuid"])
    changed["condition"] = {**changed["condition"], "rom_protocol": "synthetic_other_rom"}
    evidence = facts(w, history=history)
    parents = evidence["parent_set_observations"]
    projection = _exposure(parents, {CHEST: "胸大肌", TRICEPS: "肱三头肌"}, {"timezone": "UTC"}, versions={})
    chest, triceps = projection["profiles"]
    assert chest["role_counts"] == {"direct": 2, "indirect": 0, "context_only": 1, "unknown": 0,
        "not_applicable": 1, "condition_pending": 1, "other_target": 1, "unmapped": 1, "unresolved": 0}
    assert chest["eligible_parent_sets"] == triceps["eligible_parent_sets"] == 7
    assert len(chest["direct_training_day_ids"]) == 1 and len(chest["direct_session_ids"]) == 2
    assert root["set_uuid"] in chest["direct_parent_set_ids"] and root["set_uuid"] in triceps["direct_parent_set_ids"]
    assert triceps["direct_count"] == 2
    background = _exposure([row for row in parents if row["target_roles"].get(CHEST) == "context_only"],
                           {CHEST: "胸大肌"}, {"timezone": "UTC"}, versions={})["profiles"][0]
    assert background["direct_count"] is None and background["indirect_count"] is None
    assert background["role_counts"]["context_only"] == 1


def test_r3_workbench_add_uses_licensed_approval_and_respects_changes(workspace, tmp_path, monkeypatch):
    w = workspace
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".local").mkdir()
    (tmp_path / ".local/knowledge").symlink_to(w.library.root)
    mapping = candidate()
    approved = w.register(mapping)
    original = instance(w)  # prior conditions have been confirmed without an explicit mapping
    add(w, original)

    def ordinary_add():
        w.advance()
        session = w.service.start_session()
        receipt = _add_exercises(w.service, {"session_id": session["id"], "base_revision": session["revision"],
            "exercises": [EXERCISE]}, f"r3-add-{session['id']}")
        return w.service.get_session_exercise(receipt["added_instance_ids"][0])

    bound = ordinary_add()
    assert bound["reviewed_anatomy_snapshot"]["review_event_id"] == approved["mapping"]["review_event_id"]
    assert bound["reviewed_anatomy_snapshot"]["mapping_version"] == "1"
    work = add(w, bound)
    w.advance()
    report = create_report(w.repo, {"cutoff_time": w.clock(), "timezone": "UTC"},
                           period="day", report_date=w.clock()[:10], knowledge_root=w.library.root)
    profile, = read_report_day(w.repo, report, w.clock()[:10])["exposure"]["profiles"]
    assert profile["direct_count"] == 1 and profile["direct_parent_set_ids"] == [work["set_uuid"]]

    competing = candidate(mapping_id="synthetic.competing")
    alternate = w.register(competing)
    assert ordinary_add()["reviewed_anatomy_snapshot"] is None
    w.review.revoke(competing, base_revision=alternate["revision"], reviewer_id="synthetic", reason="fixture")
    adopted = ordinary_add()
    changed = w.service.update_condition(adopted["id"], {**w.condition, "rom_protocol": "different"},
                                         base_revision=adopted["revision"])
    assert changed["reviewed_anatomy_snapshot"] is None
    assert add(w, changed)["completion_state"] == "completed"
    assert ordinary_add()["reviewed_anatomy_snapshot"] is None
    instance(w)  # applicable condition is again the most recently confirmed one
    w.review.revoke(mapping, base_revision=approved["revision"], reviewer_id="synthetic", reason="fixture")
    revoked = ordinary_add()
    assert revoked["reviewed_anatomy_snapshot"] is None and add(w, revoked)["completion_state"] == "completed"


def test_r3_frozen_day_reader_displays_context_and_original_groups(workspace):
    from streamlit.testing.v1 import AppTest

    w = workspace
    direct = candidate()
    context = candidate(mapping_id="synthetic.background", participation_role="context_only", evidence_type="emg_context")
    w.register(direct)
    w.register(context)
    session = w.service.start_session()
    measured = add(w, instance(w, session=session, mapping=direct), load_value=60, load_unit="kg", rir=2,
                   quality_status="acceptable", pain_flag=False)
    add(w, instance(w, session=session, mapping=context), load_value=30, load_unit="kg")
    w.advance()
    report = create_report(w.repo, {"cutoff_time": w.clock(), "timezone": "UTC"},
                           period="day", report_date=w.clock()[:10], knowledge_root=w.library.root)
    day = read_report_day(w.repo, report, w.clock()[:10])
    view = AppTest.from_string(
        "from healthzip.ui.phase4_report import _exposure\n"
        f"_exposure({day['exposure']!r}, sessions={day['sessions']!r}, key='frozen')"
    ).run()
    assert not view.exception
    assert any("直接 1 组 · 间接 0 组 · 仅作背景 1 组 · 已标记未知 0 组" in text.value for text in view.markdown)
    view.button(key="read:exposure_groups:frozen").click().run()
    assert not view.exception
    assert any(measured["set_uuid"] in text.value for text in view.markdown)
    assert any("60 kg" in text.value and "RIR 2" in text.value for text in view.markdown)
    assert any("质量 合格 · 明确无疼痛" in text.value for text in view.caption)


def test_r5_focus_preferences_are_nullable_and_frozen_without_rule_effect(workspace, monkeypatch):
    w = workspace
    at = datetime.now(timezone.utc) + timedelta(minutes=5)
    monkeypatch.setattr("healthzip.training.session_review.timestamp",
                        lambda value=None: value or at.isoformat())
    action = instance(w)
    session_id = action["session_id"]
    previous = session_review.capture_request(w.repo, session_id, request_id="r5-empty")
    first = session_review.issue_review(w.repo, previous)["review"]
    assert first["focus_preferences"] is None
    preferences = {"topic": "synthetic-only"}
    request = session_review.capture_request(w.repo, session_id, request_id="r5-reserved",
                                             focus_preferences=preferences)
    current = session_review.issue_review(w.repo, request)["review"]
    assert current["review_id"] != first["review_id"] and current["focus_preferences"] == preferences
    assert current["actions"][0]["groups"] == first["actions"][0]["groups"]
