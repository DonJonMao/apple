from contextlib import closing
from datetime import datetime, timedelta, timezone

import pytest
from test_v171_phase1_governance import EXERCISE, candidate
from test_v171_phase2_muscle_exposure import add, facts, instance, phase1_evidence, workspace

from healthzip.db.repository import Repository
from healthzip.training import current, session_review
from healthzip.training import service as service_module
from healthzip.training.ontology import resolve_review_goals
from healthzip.training.semantics import timestamp
from healthzip.training.service import TrainingService
from healthzip.training.session_review_facts import (
    _muscle_coverage,
    _order_clues,
    _sleep_clues,
    build_session_review,
)
from healthzip.ui.training_bridge import _session_body_reading
from healthzip.workflows.calendar_facts import read_report_day
from healthzip.workflows.period_report import create_report
from tests.integration.test_multi_period_boundaries import clock, revision
from tests.sleep_strength_fixture import import_sleep

CHEST = "muscle.pectoralis_major"
BACK = "muscle.latissimus_dorsi"
ROW = "psa.ex.barbell_bent_over_row"
PRESS = "psa.ex.barbell_overhead_press"
GOAL_START = "2026-11-01T00:00:00+00:00"

# Reuse the real Phase 2 review/approval fixture in this module.
_fixtures = (phase1_evidence, workspace)


def goal(domain, **extra):
    return {"domain_id": domain, "target_source": "user_explicit", "revision": 1,
            "effective_from": GOAL_START, **extra}


def test_phase3_goals_preserve_scope_priority_default_and_unresolved_states(tmp_path):
    cutoff = "2026-12-07T00:00:00+00:00"
    personal = {"fields": {"training_goal": "strength"}, "recorded_at": GOAL_START, "revision": 3}
    with closing(Repository(tmp_path / "specific-goals.sqlite3")) as repo:
        service = TrainingService(repo)
        template = service.create_template("Synthetic multi-domain plan", [{"exercise_id": ROW}],
            template_goals={"outcome_selections": [goal("hypertrophy", priority=1), goal("maximal_strength", priority=2)],
                            "muscle_target_ids": [CHEST, BACK]})
        session = service.start_session(template_id=template["id"])
        first = session["exercises"][0]
        resolved = resolve_review_goals(session, first, personal, cutoff_time=cutoff)
        assert resolved["outcome_selection"]["domain_id"] == "hypertrophy"
        assert resolved["outcome_scope"] == "template"
        assert resolved["muscle_target_ids"] == [] and resolved["possible_muscle_target_ids"] == [CHEST, BACK]
        second = service.add_exercise(session["id"], EXERCISE, {}, {
            "outcome_selection": goal("maximal_strength"), "muscle_target_ids": [CHEST]})
        override = resolve_review_goals(session, second, personal, cutoff_time=cutoff)
        assert override["outcome_selection"]["domain_id"] == "maximal_strength"
        assert override["muscle_target_ids"] == [CHEST]
        assert "outcome_selections" not in service.current_targets(second["id"])["targets"]

        blocked = {"planned": {"outcome_selections": [goal("maximal_strength"), goal("power")]}}
        expired = {"planned": {"outcome_selection": goal("maximal_strength", effective_to=cutoff)}}
        assert resolve_review_goals(session, blocked, personal, cutoff_time=cutoff)["outcome_status"] == "ambiguous"
        assert resolve_review_goals(session, expired, personal, cutoff_time=cutoff)["outcome_status"] == "expired"
        fallback = resolve_review_goals({}, {}, personal, cutoff_time=cutoff)
        assert fallback["outcome_selection"]["target_source"] == "profile_explicit"
        assert fallback["outcome_selection"]["revision"] == 3
        assert resolve_review_goals({}, {}, {}, cutoff_time=cutoff)["outcome_status"] == "unspecified"


def test_phase3_one_cutoff_excludes_inputs_inserted_between_three_actions(tmp_path, monkeypatch):
    now = datetime(2026, 12, 7, 12, tzinfo=timezone.utc)
    at = now - timedelta(days=3)
    monkeypatch.setattr(service_module, "timestamp", lambda value=None: timestamp(value) if value else at.isoformat())
    with closing(Repository(tmp_path / "same-cutoff.sqlite3")) as repo:
        service = TrainingService(repo)
        machine = service.create_equipment("Synthetic bar", "barbell")
        condition = {"equipment_instance_id": machine["id"], "load_basis": "external_total_kg",
            "load_basis_confirmed": True, "settings_confirmed": True, "side": "both",
            "repetition_semantics": "simultaneous", "rom_protocol": "full"}

        def historic_session(day, reps):
            old = service.start_session("Synthetic earlier visit", started_at=day.isoformat())
            for exercise in (EXERCISE, ROW, PRESS):
                item = service.add_exercise(old["id"], exercise, condition)
                service.add_set(item["id"], {"completion_state": "completed", "load_value": 60, "load_unit": "kg",
                    "reps": reps, "ended_at": (day + timedelta(minutes=8)).isoformat()})
            service.end_session(old["id"], ended_at=(day + timedelta(minutes=10)).isoformat())

        historic_session(at, 8)
        at = now - timedelta(minutes=10)
        draft = service.start_session("Synthetic three action plan")
        originals = []
        for exercise in (EXERCISE, ROW, PRESS):
            originals.append(service.add_exercise(draft["id"], exercise, condition, {
                "outcome_selection": goal("maximal_strength"),
                "sets": [{"reps_min": 8, "reps_max": 8, "load_value": 60, "load_unit": "kg"}]}))
        body_at = (now - timedelta(hours=2)).isoformat()
        revision(repo, 1, "resting_heart_rate_bpm", 58, body_at)
        revision(repo, 3, "active_energy_kcal", 0, body_at, unit="kcal")
        repo.conn.commit()
        real_evaluate = current.evaluate_action_review
        seen = []

        def advance(*args, **kwargs):
            nonlocal at
            result = real_evaluate(*args, **kwargs)
            seen.append(kwargs["prepared"]["cutoff_time"])
            if len(seen) == 1:
                at = now + timedelta(minutes=3)
                historic_session(now - timedelta(days=1), 12)
                revision(repo, 1, "resting_heart_rate_bpm", 71, body_at, available=at.isoformat())
                revision(repo, 2, "sleep_stage", "asleepcore", (now - timedelta(hours=5)).isoformat(),
                         start=(now - timedelta(hours=12)).isoformat(), available=at.isoformat(), unit="category")
                repo.conn.commit()
                old = originals[-1]
                service.replace_exercise(old["id"], PRESS, condition, reason="Synthetic goal revision",
                    targets={"outcome_selection": goal("hypertrophy", revision=2)}, base_revision=old["revision"])
            return result

        monkeypatch.setattr(current, "evaluate_action_review", advance)
        session = service.session_as_of(draft["id"], cutoff_time=now.isoformat())
        review = build_session_review(repo, session, cutoff_time=now.isoformat(), dependencies={},
                                      knowledge_root=tmp_path / "no-knowledge")
        assert seen == [review["cutoff_time"]] * 3
        assert [action["history"]["records"][0]["reps"] for action in review["actions"]] == [8, 8, 8]
        assert [action["goals"]["outcome_selection"]["domain_id"] for action in review["actions"]] == ["maximal_strength"] * 3
        assert review["body"]["metrics"]["STATE-RHR"]["value"] is not None
        assert review["body"]["metrics"]["STATE-SLEEP-24H"]["value"] is None
        assert review["recent_training"]["session_count"] == 1
        assert review["muscle_coverage"]["coverage"]["eligible_completed_work_parent_sets"] == 3
        assert review["muscle_coverage"]["status"] == "unavailable"
        assert review["muscle_coverage"]["comparable_exercises"] == []
        next_session = service.session_as_of(draft["id"], cutoff_time=at.isoformat())
        next_review = build_session_review(repo, next_session, cutoff_time=at.isoformat(), dependencies={},
                                           knowledge_root=tmp_path / "no-knowledge")
        assert [action["history"]["records"][0]["reps"] for action in next_review["actions"]] == [12, 12, 12]
        assert next_review["body"]["metrics"]["STATE-SLEEP-24H"]["value"]["observed_minutes"] == 420
        assert [action["goals"]["outcome_selection"]["domain_id"] for action in next_review["actions"]] == [
            "maximal_strength", "maximal_strength", "hypertrophy"]

        def daily(cutoff):
            day = "2026-12-07"
            report = create_report(repo, {"cutoff_time": cutoff, "timezone": "Asia/Shanghai"}, period="day",
                                   report_date=day, knowledge_root=tmp_path / "no-knowledge")
            assert report["cutoff_time"] == cutoff
            return read_report_day(repo, report, day)

        before = daily(review["cutoff_time"])
        after = daily(next_review["cutoff_time"])
        earlier_body = {row["canonical_type"]: row["normalized_value"] for row in before["body"]["records"]}
        later_body = {row["canonical_type"]: row["normalized_value"] for row in after["body"]["records"]}
        assert earlier_body == {"resting_heart_rate_bpm": 58, "active_energy_kcal": 0}
        assert later_body == {"resting_heart_rate_bpm": 71, "active_energy_kcal": 0, "sleep_stage": None}


def test_phase3_exposure_projects_phase2_partial_and_true_zero(workspace):
    w = workspace
    mapping = candidate()
    approved = w.register(mapping)
    action = instance(w, mapping=mapping)
    root = add(w, action)
    add(w, action, relation_kind="drop", relation_group_id="one-parent", parent_set_uuid=root["set_uuid"])
    add(w, instance(w))
    w.advance()
    projection = _muscle_coverage(w.service, facts(w), {"muscle_target_ids": [CHEST]}, w.clock())
    assert projection["status"] == "partial" and projection["approved_mapping_count"] == 1
    assert projection["coverage"]["eligible_completed_work_parent_sets"] == 2
    assert projection["targets"][0]["direct_parent_set_ids"] == [root["set_uuid"]]
    assert projection["targets"][0]["direct_count"] == 1 and projection["targets"][0]["indirect_count"] == 0
    w.review.revoke(mapping, base_revision=approved["revision"], reviewer_id="synthetic", reason="verified history")
    w.advance()
    after = _muscle_coverage(w.service, facts(w), {"muscle_target_ids": [CHEST]}, w.clock())
    assert after["approved_mapping_count"] == 0 and after["targets"][0]["direct_count"] == 1
    assert "revoked_after_exposure" in after["targets"][0]["reason_codes"]


def test_phase3_clues_keep_counterexamples_and_deduplicate_sessions():
    def points(position):
        return [dict(session_id=idx, date=f"2026-12-0{idx}", value=reps, comparison_eligible=True,
                     exercise_position=idx, record_refs=[f"set-{position}-{idx}"],
                     prior_completed_work_sets=idx, rir=None) for idx, reps in [(1, 8), (2, 7), (3, 8)]]

    series = [{"series_id": f"series-{position}", "exercise": "Synthetic press", "exercise_id": EXERCISE,
              "condition_key": "fixture", "position": position, "title": "Synthetic press", "load": 60,
              "load_basis": "external_total_kg", "condition_known": True, "points": points(position),
              "training_protocol": {"tempo": "controlled"}}
              for position in (1, 2, 3)]
    order = _order_clues(series, [], "UTC")
    assert len(order["support"]) == 1 and len(order["counterexamples"]) == 1
    assert order["distinct_comparison_sessions"] == 2
    assert order["observed_session_count"] == 3
    assert order["missing_condition_sessions"] == {"exercise_position": 0, "prior_completed_work_sets": 0,
                                                   "rir": 3, "rest_seconds": 3}
    assert len(order["support"][0]["observations"][0]["current"]) == 3
    sleep_rows = [{"session_id": sid, "record_refs": [ref], "sleep_classification": "main",
                   "sleep_episode_complete": True, "sleep_confirmation_known_before_training": True,
                   "known_before_training": known} for sid, ref, known in (
                      (1, "set-1-1", True), (2, "set-1-2", True), (2, "set-1-2", True),
                      (3, "set-1-3", False), (4, "other-set", True))]
    sleep = _sleep_clues({"fact_id": "synthetic", "value": {"groups": [
        {"series_id": "series-1", "sleep_source_identity": ["synthetic"], "rows": sleep_rows},
    ]}}, series)
    assert sleep["distinct_sessions"] == 2
    assert [row["session_id"] for row in sleep["series"][0]["observations"]] == [1, 2]
    assert "不推断个人规律" in sleep["limitations"][0]


@pytest.mark.parametrize("tempos", [("slow", "regular"), ("regular", "slow")])
@pytest.mark.parametrize("slow_sleep", [True, False])
def test_phase3_frozen_sleep_pairs_stay_with_each_actions_protocol(tmp_path, monkeypatch, tempos, slow_sleep):
    cutoff = datetime.fromisoformat("2026-11-25T12:00:00+08:00")
    knowledge = tmp_path / "no-knowledge"
    observations = {"slow": (10, 7, 400 if slow_sleep else None), "regular": (17, 11, 480)}
    monkeypatch.setattr(session_review, "timestamp",
                        lambda value=None: timestamp(value) if value else cutoff.isoformat())
    with closing(Repository(tmp_path / "protocol-sleep.sqlite3")) as repo:
        service = TrainingService(repo)
        with clock((cutoff - timedelta(days=20)).isoformat()):
            equipment = service.create_equipment("Synthetic barbell", "barbell")
        conditions = {tempo: {"equipment_instance_id": equipment["id"], "load_basis": "external_total_kg",
                      "load_basis_confirmed": True, "settings_confirmed": True, "side": "bilateral",
                      "repetition_semantics": "full_repetitions", "rom_protocol": "synthetic-full",
                      "reference_protocol": {"protocol_id": "synthetic-bench", "version": "1",
                          "reference_policy_id": "first_work_set", "effort_protocol": "rir-2",
                          "rest_protocol": "user-180s", "tempo": tempo}} for tempo in tempos}
        records = {}
        for tempo, (day, reps, minutes) in observations.items():
            at = cutoff.replace(day=day, hour=18)
            if minutes is not None:
                import_sleep(repo, at, minutes)
            with clock((at + timedelta(hours=1)).isoformat()):
                history = service.start_session(tempo, started_at=at.isoformat())
                exercise = service.add_exercise(history["id"], EXERCISE, conditions[tempo])
                row = service.add_set(exercise["id"], {
                    "completion_state": "completed", "set_type": "work", "load_value": 60, "load_unit": "kg",
                    "reps": reps, "rir": 2, "started_at": (at + timedelta(minutes=3)).isoformat(),
                    "ended_at": (at + timedelta(minutes=4)).isoformat()})
                service.end_session(history["id"], ended_at=(at + timedelta(minutes=30)).isoformat())
            records[tempo] = (history["id"], row["set_uuid"], reps, minutes)

        planned_at = (cutoff - timedelta(minutes=1)).isoformat()
        with clock(planned_at):
            plan = service.start_session("Synthetic two-tempo bench", started_at=planned_at)
            exercise_ids = [service.add_exercise(plan["id"], EXERCISE, conditions[tempo])["id"] for tempo in tempos]
        request = session_review.capture_request(repo, plan["id"], request_id="pair-by-tempo", knowledge_root=knowledge)
        receipt = session_review.issue_review(repo, request)
        assert receipt["status"] == "ready"
        review_id = receipt["review"]["review_id"]

    with closing(Repository(tmp_path / "protocol-sleep.sqlite3")) as reopened:
        loaded = session_review.load_review(reopened, plan["id"], review_id)
        assert [action["instance_id"] for action in loaded["actions"]] == exercise_ids
        assert loaded["muscle_coverage"]["comparable_exercises"] == [
            {"exercise_id": EXERCISE, "exercise_name": loaded["actions"][0]["exercise_name"]},
        ]
        for tempo, action in zip(tempos, loaded["actions"], strict=True):
            session_id, record_id, reps, minutes = records[tempo]
            prior, = action["history"]["records"]
            assert (prior["session_id"], prior["set_uuid"], prior["reps"]) == (session_id, record_id, reps)
            clues = [clue for clue in action["clues"] if clue["kind"] == "prior_sleep_pairs"]
            if minutes is None:
                assert not clues
                continue
            clue, = clues
            stream, = clue["series"]
            sleep, = stream["observations"]
            assert (sleep["session_id"], sleep["record_refs"], sleep["reps"], sleep["sleep_minutes"]) == (
                session_id, [record_id], reps, minutes)
            assert stream["training_protocol"] == action["condition"]["reference_protocol"]
            assert sleep["sleep_episode_id"] and sleep["sleep_source_record_ids"] and sleep["sleep_source_revisions"]


def test_phase3_body_reading_shows_timestamp_and_only_same_stream_baseline():
    protocol = ["Synthetic Source", "Synthetic Device", "Synthetic Protocol", "Synthetic Version"]
    reading_at = "2026-12-07T07:00:00+08:00"
    point = {"value": 72, "date": reading_at[:10], "protocol": protocol,
             "observations": [{"local_time": reading_at}]}
    reference = {"stream": "current", "protocol": protocol, "protocol_known": True,
                 "baseline_daily_n": 2, "baseline_median": 68, "current_daily_value": 72,
                 "current_date": reading_at[:10]}
    review = {"body": {"metrics": {"STATE-RHR": {"value": {"current": [point], "other": [point]}, "unit": "bpm"},
                                  "STATE-REFERENCE-MEDIAN": {"value": {"streams": [reference]}}}}}
    current_reading, other_reading = _session_body_reading(review)[0]["observations"]
    assert current_reading["at"] == other_reading["at"] == reading_at
    assert "Synthetic Device" in current_reading["description"]
    assert "此前 2 个记录日中位数 68" in current_reading["description"]
    assert "中位数" not in other_reading["description"]
