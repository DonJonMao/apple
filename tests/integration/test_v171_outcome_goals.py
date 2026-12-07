"""Phase 1 goal declarations across real plans, replay, and progression services."""

import json
from contextlib import closing
from datetime import datetime, timedelta, timezone

import pytest

from healthzip.advice import build_advice_context, save_profile
from healthzip.db.repository import Repository
from healthzip.training.current import current_advice
from healthzip.training.exchange import export_training, import_training
from healthzip.training.ontology import muscle_target_ids, validate_plan_goals
from healthzip.training.semantics import TrainingError
from healthzip.training.service import TrainingService
from tests.integration.test_current_training_flow import fixture
from tests.science.test_contracts_and_strength import (
    CUTOFF,
    START,
    reviewed_muscle_mapping,
    reviewed_principle,
    row,
    run,
)

EXERCISE = "psa.ex.smith_incline_press"
TARGET = {"reps_min": 8, "reps_max": 12, "rir": 2}


def selection(domain, revision=1, **kwargs):
    return {"domain_id": domain, "target_source": "user_explicit", "revision": revision,
            "effective_from": START, **kwargs}


def exercise_plan(domain, revision, *, condition=None, **kwargs):
    return {"exercise_id": EXERCISE, "condition": condition or {},
            "targets": {"sets": [TARGET], "outcome_selection": selection(domain, revision, **kwargs),
                        "muscle_target_ids": ["muscle.pectoralis_major.clavicular_portion"]}}


def options(advice):
    return [item for group in advice["groups"] for item in group["options"]]


def test_current_advice_uses_the_exercise_plan_revision_and_existing_authority(tmp_path, monkeypatch):
    repo, svc, legacy, _, _ = fixture(tmp_path, monkeypatch)
    with closing(repo):
        assert legacy["catalog_id"] == EXERCISE
        save_profile(repo, {"training_goal": "strength"})
        legacy_advice = current_advice(repo, legacy["id"])
        assert "outcome_selection" not in legacy_advice
        assert any(item["load"] == 34 for item in options(legacy_advice))
        svc.end_session(legacy["session_id"])

        first_plan = exercise_plan("maximal_strength", 1, condition=legacy["condition"])
        template = svc.create_template("Synthetic goal versions", [first_plan])
        first = svc.start_session(template_id=template["id"])
        first_action = first["exercises"][0]
        first_advice = current_advice(repo, first_action["id"])
        assert first_advice["outcome_selection"]["revision"] == 1
        assert any(item["load"] == 34 for item in options(first_advice))
        cutoff = datetime.now(timezone.utc).isoformat()

        revised_plan = exercise_plan("power", 2, condition=legacy["condition"])
        with closing(Repository(repo.path)) as other:
            revised = TrainingService(other).update_template(template["id"], template["name"], [revised_plan], base_revision=1)
        assert revised["revision"] == 2
        conflict = svc.update_template(template["id"], template["name"], [first_plan], base_revision=1)
        assert conflict["status"] == "conflicted"
        second = svc.start_session(template_id=template["id"])["exercises"][0]
        second_advice = current_advice(repo, second["id"])
        assert second_advice["outcome_selection"]["revision"] == 2
        assert second_advice["outcome_progression_refusal"] == "outcome_domain_numeric_use_unsupported"
        assert options(second_advice)
        assert all(item["load"] is None and item["reps"] is None for item in options(second_advice))
        assert all("outcome_domain_numeric_use_unsupported" in item["metric"]["reason_codes"]
                   for item in options(second_advice))

        prior = build_advice_context(repo, first["id"], first_action["id"], None, [], None, cutoff_time=cutoff)
        assert prior["context"]["outcome_selection"] == first_advice["outcome_selection"]
        assert prior["context"]["muscle_target_ids"] == second_advice["muscle_target_ids"]
        assert first_action["condition_key"] == second["condition_key"]
        assert json.loads(repo.one("SELECT payload_json FROM current_training_advice WHERE advice_id=?",
                                  (first_advice["advice_id"],))[0]) == first_advice


def test_goal_metadata_round_trips_without_renewing_an_expired_goal(tmp_path):
    end = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
    with closing(Repository(tmp_path / "private-source.sqlite3")) as source:
        svc = TrainingService(source)
        plan = exercise_plan("maximal_strength", 3, effective_to=end)
        template = svc.create_template("Synthetic expired goal", [plan])
        session = svc.start_session(template_id=template["id"])
        expected = session["exercises"][0]["planned"]
        svc.end_session(session["id"])
        saved = svc.save_session_as_template(session["id"], "Synthetic saved goal")
        assert saved["items"][0]["targets"] == expected
        copied = svc.copy_session(session["id"])["exercises"][0]
        assert copied["planned"] == expected
        advice = current_advice(source, copied["id"], knowledge_root=tmp_path / "unavailable")
        assert advice["outcome_progression_refusal"] == "outcome_selection_outside_effective_time"
        export_path = export_training(source, tmp_path / "training.json", session_ids=[session["id"]])

    with closing(Repository(tmp_path / "private-target.sqlite3")) as imported:
        result = import_training(imported, export_path)
        assert result["invalid"] == 0
        restored = TrainingService(imported).get_session(session["session_uuid"])
        assert restored["exercises"][0]["planned"] == expected


def test_expiry_invalidates_current_advice_without_rewriting_its_history(tmp_path, monkeypatch):
    from healthzip.training import current

    repo, svc, legacy, _, _ = fixture(tmp_path, monkeypatch)
    with closing(repo):
        captured = datetime.now(timezone.utc)
        expiry = captured + timedelta(minutes=5)
        session = svc.start_session("Synthetic expiry")
        plan = exercise_plan("maximal_strength", 1, effective_to=expiry.isoformat())
        action = svc.add_exercise(session["id"], EXERCISE, legacy["condition"], plan["targets"])
        retrospective = build_advice_context(repo, session["id"], action["id"], None, [], None,
                                            cutoff_time=captured.isoformat(), retrospective=True)
        assert retrospective["context"]["outcome_selection"] is None
        assert "outcome_selection" not in retrospective["effective_targets"]["targets"]

        before = current_advice(repo, action["id"])
        assert any(item["load"] == 34 for item in options(before))

        class AtExpiry(datetime):
            @classmethod
            def now(cls, tz=None):
                return expiry.astimezone(tz)

        monkeypatch.setattr(current, "datetime", AtExpiry)
        after = current_advice(repo, action["id"])
        assert after["advice_id"] != before["advice_id"]
        assert after["outcome_progression_refusal"] == "outcome_selection_outside_effective_time"
        assert all(item["load"] is None for item in options(after))
        assert json.loads(repo.one("SELECT payload_json FROM current_training_advice WHERE advice_id=?",
                                  (before["advice_id"],))[0]) == before


def test_offline_template_uses_the_frozen_goal_even_if_client_omits_it(tmp_path):
    with closing(Repository(tmp_path / "private.sqlite3")) as repo:
        svc = TrainingService(repo)
        template = svc.create_template("Synthetic offline goal", [exercise_plan("power", 1)])
        stored = template["items"][0]["targets"]
        instance_id = "synthetic-offline-instance"
        session = svc.start_session(template_id=template["id"], populate_template=False,
                                    client_plan_slots=[{"set_uuid": "synthetic-offline-set", "targets": stored["sets"][0],
                                                        "exercise_id": EXERCISE, "session_exercise_id": instance_id}])
        with pytest.raises(TrainingError, match="冻结模板"):
            svc.add_exercise(session["id"], EXERCISE, {}, {"outcome_selection": selection("maximal_strength")},
                             session_exercise_id=instance_id, populate_sets=False)
        actual = svc.add_exercise(session["id"], EXERCISE, {}, {"sets": stored["sets"]},
                                  session_exercise_id=instance_id, populate_sets=False)
        assert actual["planned"] == stored


@pytest.mark.parametrize("invalid", [None, {"domain_id": "power"}, selection("power", True),
                                    selection("power", target_source="unspecified"),
                                    selection("maximal_strength", effective_to=START)])
def test_plan_rejects_invalid_explicit_goals(tmp_path, invalid):
    with closing(Repository(tmp_path / "private.sqlite3")) as repo:
        svc = TrainingService(repo)
        session = svc.start_session()
        with pytest.raises(TrainingError):
            svc.add_exercise(session["id"], EXERCISE, {}, {"outcome_selection": invalid})
        with pytest.raises(TrainingError, match="解剖 ID"):
            svc.add_exercise(session["id"], EXERCISE, {}, {"muscle_target_ids": ["chest"]})
        assert not svc.get_session(session["id"])["exercises"]


def test_retired_registry_ids_remain_resolvable_without_becoming_new_plan_targets():
    legacy = {"muscle.rhomboids", "muscle.elbow_flexors", "muscle.scapular_retractors", "muscle.unknown"}
    assert legacy == muscle_target_ids(include_retired=True) - muscle_target_ids()
    for target in legacy:
        with pytest.raises(TrainingError, match="解剖 ID"):
            validate_plan_goals({"muscle_target_ids": [target]})


def test_session_and_exercise_goals_are_independent_and_survive_templates(tmp_path):
    with closing(Repository(tmp_path / "private.sqlite3")) as repo:
        svc = TrainingService(repo)
        goal = selection("power", 3, target_source="task_explicit")
        target = "muscle.pectoralis_major.clavicular_portion"
        template = svc.create_template("Synthetic default", [{"exercise_id": EXERCISE}],
                                       template_goals={"outcome_selection": goal})
        session = svc.start_session(template_id=template["id"], session_goals={"muscle_target_ids": [target]})
        item = session["exercises"][0]
        assert "outcome_selection" not in item["planned"]
        inherited = svc.current_targets(item["id"])["targets"]
        assert inherited["outcome_selection"]["revision"] == 3
        assert inherited["muscle_target_ids"] == [target]

        override = selection("sprint_performance", 4, target_source="profile_explicit")
        explicit = svc.add_exercise(session["id"], EXERCISE, {}, {"outcome_selection": override})
        replaced = svc.replace_exercise(explicit["id"], "psa.ex.barbell_bench_press", {},
                                        reason="Synthetic substitution", base_revision=explicit["revision"])
        assert svc.current_targets(replaced["id"])["targets"]["outcome_selection"]["domain_id"] == "sprint_performance"

        copy = svc.copy_template(template["id"], "Synthetic copied default")
        assert copy["template_goals"] == template["template_goals"]
        updated = svc.update_template(template["id"], template["name"], template["items"], base_revision=1)
        assert updated["template_goals"] == template["template_goals"]
        svc.update_template(template["id"], template["name"], template["items"],
                            template_goals={"outcome_selection": override}, base_revision=2)
        saved = svc.save_session_as_template(session["id"], "Synthetic old goals")
        assert saved["template_goals"] == inherited
        replay = svc.session_as_of(session["id"], cutoff_time=datetime.now(timezone.utc).isoformat())
        assert svc.targets_from_instance(replay["exercises"][0], session=replay)["targets"] == inherited


@pytest.mark.parametrize("file_format", ["json", "csv"])
def test_exchange_keeps_session_goals_and_replays_imported_exercises(tmp_path, file_format):
    with closing(Repository(tmp_path / "source.sqlite3")) as source:
        svc = TrainingService(source)
        goal = selection("jump_performance", 2)
        template = svc.create_template("Synthetic exchange", [{"exercise_id": EXERCISE}],
                                       template_goals={"outcome_selection": selection("power")})
        source_session = svc.start_session(template_id=template["id"], session_goals={"outcome_selection": goal})
        exercise = source_session["exercises"][0]
        expected = svc.current_targets(exercise["id"])["targets"]
        svc.end_session(source_session["id"])
        copied = svc.copy_session(source_session["id"])
        copied_exercise = copied["exercises"][0]
        path = export_training(source, tmp_path / f"training.{file_format}",
                               session_ids=[source_session["id"], copied["id"]])

    with closing(Repository(tmp_path / "destination.sqlite3")) as destination:
        svc = TrainingService(destination)
        for _ in range(2):
            result = import_training(destination, path)
            assert result["invalid"] == 0, result
        for session, item in [(source_session, exercise), (copied, copied_exercise)]:
            cutoff = datetime.now(timezone.utc).isoformat()
            advice = build_advice_context(destination, session["session_uuid"], item["id"], None, [], None,
                                          cutoff_time=cutoff)
            assert advice["context"]["outcome_selection"] == expected["outcome_selection"]
        assert svc.get_template(template["id"])["template_goals"] == template["template_goals"]


@pytest.mark.parametrize("metric_id", ["STR-25", "STR-26"])
def test_progression_metrics_fail_closed_for_unsupported_or_ineffective_domain(metric_id):
    context = {"allowed_trial_actions": ["heavier_lower_reps"],
               "progression_plan": {"available_loads": [50, 52.5], "next_target_reps": 6,
                                    "rep_upper": 12, "target_rir_min": 1, "target_rir_max": 3},
               "reviewed_principles": [reviewed_principle()]}
    observations = [row(load_value=50, reps=12, pain_flag=False)]
    allowed = run(metric_id, observations, {**context, "outcome_selection": selection("maximal_strength")})["value"]
    assert allowed.get("next_load") == 52.5 or allowed["task_trial"]["load_value"] == 52.5
    for selected, reason in [
        (selection("power", numeric_advice_scope="existing_str_25_26_only", domain_evidence_status="supported_for_product_rule"),
         "outcome_domain_numeric_use_unsupported"),
        (selection("maximal_strength", effective_to=CUTOFF), "outcome_selection_outside_effective_time"),
        (selection("maximal_strength", effective_from="2027-01-01T00:00:00+00:00"), "outcome_selection_outside_effective_time"),
        (selection("maximal_strength", registry_version="other-version"), "outcome_selection_invalid"),
    ]:
        metric = run(metric_id, observations, {**context, "outcome_selection": selected, "as_of": START})
        assert metric["value"] is None and reason in metric["reason_codes"]


def test_goal_progression_gate_preserves_reviewed_nonnumeric_discussion():
    discussion = {"strategy": "discuss_rest", "authority": "source_explanation_only",
                  "source_explanation": {"answer_status": "answered_with_support",
                                         "claims": ["synthetic claim"], "citations": ["synthetic citation"]}}
    result = run("STR-26", context={"outcome_selection": selection("power"),
                                    "reviewed_discussion": discussion, "allowed_trial_actions": ["discuss_rest"]})
    assert result["value"]["candidates"] == ["discuss_rest"]
    assert result["value"]["task_trial"] is None


@pytest.mark.parametrize("metric_id", ["STR-05", "STR-06"])
def test_phase1_mapping_cannot_activate_legacy_muscle_accounting(metric_id):
    mapping = {**reviewed_muscle_mapping(), "mapping_schema_version": "exercise-muscle-participation-1.0.0"}
    outcome = run(metric_id, [row(reviewed_anatomy_snapshot=mapping)])
    assert outcome["value"] is None
    assert "mapping_not_approved" in outcome["reason_codes"]
