"""Cutoff-visible muscle inputs from persisted normal training and sleep services."""
from __future__ import annotations

from contextlib import closing

from healthzip.analytics.muscle_judgment import prepare_report_judgments, prepare_session_judgments
from healthzip.db.repository import Repository
from healthzip.training.service import TrainingService
from healthzip.training.session_review_facts import build_session_review
from healthzip.workflows.multi_period import build_multi_period
from tests.muscle_judgment_fixture import (
    BACK,
    BENCH,
    CHEST,
    FLY,
    INCLINE,
    MONTH_CUTOFF,
    PULLDOWN,
    ROW,
    SESSION_CUTOFF,
    TRAINING_DAYS,
    UPPER_CHEST,
    WEEK_CUTOFF,
    ZONE,
    append_judgment_followup,
    seed_judgment_back_history,
    seed_judgment_user,
    training_clock,
)


def _prepared_report(repo, cutoff, period, count=2):
    payload = build_multi_period(repo, {"cutoff_time": cutoff, "timezone": ZONE}, period=period, display_count=count,
                                 with_judgment_history=True, knowledge_root=repo.path.parent / "empty-knowledge")
    judgment, = prepare_report_judgments(payload)
    return judgment


def _draft(repo, template, at=SESSION_CUTOFF, duplicate=False):
    with training_clock(at):
        svc = TrainingService(repo)
        session = svc.start_session("isolated fixture plan", template_id=template,
                                    started_at=at, event_id="muscle-judgment-test-draft")
        if duplicate:
            original = svc.get_session(session["id"])["exercises"][0]
            svc.add_exercise(session["id"], original["catalog_id"], original["condition"], targets=original["planned"],
                             event_id="muscle-judgment-test-duplicate-exercise")
        return build_session_review(repo, svc.get_session(session["id"]), cutoff_time=at, dependencies={},
                                    knowledge_root=repo.path.parent / "empty-knowledge", with_judgment=True)


def _by_action(case, exercise):
    return [p for p in case["points"] if p["exercise_id"] == exercise]


def test_narrow_week_month_and_upcoming_plan_use_the_actual_j13_time_scales(tmp_path):
    with closing(Repository(tmp_path / "main.db")) as repo:
        seeded = seed_judgment_user(repo)
        week = _prepared_report(repo, WEEK_CUTOFF, "week")
        month = _prepared_report(repo, MONTH_CUTOFF, "month")
        later = append_judgment_followup(repo)
        prep, = _draft(repo, seeded["templates"][CHEST])["_muscle_judgment_cases"]
        old_week = _prepared_report(repo, WEEK_CUTOFF, "week")
        old_month = _prepared_report(repo, MONTH_CUTOFF, "month")
    assert (week["target_id"], month["target_id"], prep["target_id"]) == (CHEST, CHEST, CHEST)
    assert [p["value"] for p in _by_action(week, BENCH)] == [8, 8, 9, 9, 10, 11]
    assert [p["value"] for p in _by_action(month, BENCH) if p["phase"] == "in_period"] == [9, 9, 10, 11]
    assert {p["id"] for p in week["points"]} == {p["id"] for p in month["points"]}
    assert week["coverage"]["in_period"]["days"] == 1 and month["coverage"]["in_period"]["days"] == 4
    assert week["coverage"]["across_window"]["sessions"] == 6
    assert week["coverage"]["across_window"]["sleep_paired_sessions"] == 6
    assert [p["exercise_position"] for p in _by_action(week, INCLINE)] == [1, 1, 1, 1, 2, 2]
    last = _by_action(prep, INCLINE)[-1]
    assert (last["id"], last["date"], last["exercise_position"]) == (later[INCLINE]["set_uuid"], "2026-12-01", 1)
    assert last["value"] == 10 and last["revision"] == later[INCLINE]["revision"]
    assert last["sleep"][0]["minutes"] == 450 and last["sleep"][0]["record_refs"]
    assert {p["exercise_id"] for p in prep["plan"]} == {BENCH, INCLINE, FLY}
    assert old_week["evidence_digest"] == week["evidence_digest"] and old_month["evidence_digest"] == month["evidence_digest"]


def test_prioritized_target_and_incompatible_apparatus_remain_separate_j03(tmp_path):
    with closing(Repository(tmp_path / "main.db")) as repo:
        seed_judgment_user(repo, target=UPPER_CHEST, representative=INCLINE, incline=(12, 11, 10, 9, 8, 7),
                           fly=(12, 12, 11, 11, 10, 9), alternate_bench_after=4, incline_last_after=99,
                           ordinary_order=(INCLINE, BENCH, FLY))
        data = _prepared_report(repo, MONTH_CUTOFF, "month")
    assert data["target_id"] == UPPER_CHEST
    assert {p["unit"] for p in _by_action(data, BENCH)} == {"repetitions"}
    assert len({p["series_id"] for p in _by_action(data, BENCH)}) == 2
    assert len({p["condition"]["equipment_instance_id"] for p in _by_action(data, BENCH)}) == 2
    assert {p["attribution"]["priority"] for p in _by_action(data, INCLINE)} == {1}
    assert {p["exercise_position"] for p in _by_action(data, INCLINE)} == {0}
    assert [p["value"] for p in _by_action(data, INCLINE)] == [12, 11, 10, 9, 8, 7]
    assert "direction" not in data and "cross_exercise_pattern" not in data


def test_month_keeps_the_turning_point_and_morphology_is_not_measured_j05(tmp_path):
    with closing(Repository(tmp_path / "main.db")) as repo:
        seed_judgment_user(repo, bench=(8, 9, 11, 13, 10, 8), incline=(None,) * 6, fly=(None,) * 6)
        data = _prepared_report(repo, MONTH_CUTOFF, "month")
    assert data["coverage"]["across_window"]["actions"] == 1
    assert (data["attribution"]["measured_adaptation"], data["scope"]["partial_period"]) == ("not_measured", True)
    track, = data["tracks"]
    assert track["segments"]["in_period"]["max"] == 13
    assert track["segments"]["in_period"]["last"] == 8
    assert 13 in {point["value"] for point in data["points"]}
    assert set(track["point_ids"]) == {point["id"] for point in data["points"]}


def test_repeated_planned_exercise_and_ui_array_order_do_not_inflate_history_j06():
    cutoff = SESSION_CUTOFF
    condition = {"equipment_instance_id":"exact-tool", "measurement_mode":"repetitions"}
    template = {"exercise_id": BENCH, "exercise_name": "public task", "condition": condition,
                "goals": {"muscle_target_ids": [CHEST]}}
    actions = [{**template, "instance_id": "one", "position": 0}, {**template, "instance_id": "duplicate", "position": 1}]
    track = {"series_id":"exact-task", "set_type":"work", "exercise_id": BENCH, "exercise": "public task", "condition_known": True,
             "measurement_mode":"repetitions", "points":[{"record_id":f"exact-{i}", "revision":2, "session_id":str(i),
                "determination":"not preclassified", "occurred_at":f"{day}T18:00:00+08:00", "comparison_eligible":True,
                "condition":condition, "recorded_load":"60", "recorded_unit":"kg", "value":8+i, "reps":8+i, "rir":2}
                for i, day in enumerate(TRAINING_DAYS, 1)]}
    series = {"one":[track], "duplicate":[track]}
    args = {"cutoff_time":cutoff,"timezone_name":ZONE,"series_by_instance":series}
    first, = prepare_session_judgments(actions=actions, **args)
    second, = prepare_session_judgments(actions=list(reversed(actions)), **args)
    assert first["evidence_digest"] == second["evidence_digest"]
    assert [p["instance_id"] for p in first["plan"]] == ["one", "duplicate"]
    assert first["coverage"]["across_window"]["sessions"] == 5
    assert len(first["points"]) == 5 and first["points"][0]["load"] == 60


def test_persisted_duplicate_draft_does_not_inflate_any_judgment_denominator(tmp_path):
    with closing(Repository(tmp_path / "main.db")) as repo:
        seeded = seed_judgment_user(repo)
        review = _draft(repo, seeded["templates"][CHEST], duplicate=True)
    prep, = review["_muscle_judgment_cases"]
    assert len(review["actions"]) == len(prep["plan"]) == 4
    assert {a["instance_id"] for a in review["actions"]} == {p["instance_id"] for p in prep["plan"]}
    assert len([point for point in prep["points"] if point["exercise_id"] == BENCH]) == 5
    assert prep["coverage"]["across_window"]["sessions"] == 5
    assert all(point["date"] <= "2026-12-01" for point in prep["points"])


def test_other_target_is_selected_only_from_current_plan_and_has_its_own_history_j12(tmp_path):
    with closing(Repository(tmp_path / "main.db")) as repo:
        seeded = seed_judgment_user(repo, through="2026-10-18")
        seed_judgment_back_history(repo)
        back = _prepared_report(repo, WEEK_CUTOFF, "week")
        prep, = _draft(repo, seeded["templates"][BACK])["_muscle_judgment_cases"]
    assert back["target_id"] == prep["target_id"] == BACK
    assert {point["exercise_id"] for point in prep["points"]} == {PULLDOWN, ROW}
    assert {point["exercise_id"] for point in prep["plan"]} == {PULLDOWN, ROW}
    assert all(point["sleep"] is None for point in back["points"])


def test_time_distance_and_load_are_independent_in_persisted_judgment_inputs(tmp_path):
    with closing(Repository(tmp_path / "main.db")) as repo:
        svc = TrainingService(repo)
        with training_clock("2026-11-01T10:00:00+08:00"):
            tool = svc.create_equipment("合成杠铃", "barbell")
            duration = svc.create_exercise("合成持时项目", "duration", "barbell", "external_total_kg")["exercise_id"]
            distance = svc.create_exercise("合成计距项目", "distance", "barbell", "external_total_kg")["exercise_id"]
        condition = {"equipment_instance_id": tool["id"], "load_basis":"external_total_kg", "load_basis_confirmed":True,
                     "settings_confirmed":True, "side":"both", "rom_protocol":"declared_full",
                     "reference_protocol":{"protocol_id":"synthetic-endpoint", "version":"1",
                     "reference_policy_id":"first_work_set", "effort_protocol":"self_report", "tempo":"controlled",
                     "rest_protocol":"120s"}}
        goals = {"muscle_target_ids":[CHEST]}
        refs = {}
        for day, value in ((9,30), (23,45)):
            at = f"2026-11-{day:02d}T18:00:00+08:00"
            with training_clock(at):
                session = svc.start_session("合成端点训练", started_at=at, session_goals=goals)
                for action, quantity in ((duration,"duration_s"),(distance,"distance_m")):
                    instance = svc.add_exercise(session["id"], action, condition, targets=goals)
                    draft = svc.add_set(instance["id"], {"completion_state":"draft"})
                    actual = svc.edit_set(draft["set_uuid"], {"completion_state":"completed", "load_value":60,
                        "load_unit":"kg", quantity:value, "quality_status":"acceptable",
                        "started_at":at, "ended_at":at}, base_revision=draft["revision"])
                    refs[actual["set_uuid"]] = (quantity, value)
                svc.end_session(session["id"], ended_at=at)
        data = _prepared_report(repo, MONTH_CUTOFF, "month")
    assert data["coverage"]["across_window"]["sessions"] == 2
    assert {point["mode"] for point in data["points"]} == {"duration","distance"}
    assert {(row["mode"], row["unit"]) for row in data["tracks"]} == {("duration","s"),("distance","m")}
    assert set(data["outcomes"]) == {"duration","distance"}
    for point in data["points"]:
        quantity, value = refs[point["id"]]
        assert point[quantity] == point["value"] == value
        assert point["load"] == 60 and point["load_unit"] == "kg" and point["reps"] is None
