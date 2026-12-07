"""Phase 3 read-only history and optional rule evaluation over real isolated ledgers."""
from datetime import datetime, timedelta, timezone

import pytest

from healthzip.knowledge import KnowledgeWorkbench
from healthzip.training.current import (
    current_advice,
    equipment_settings_signature,
    evaluate_action_review,
    prepare_action_review,
    save_equipment_loads,
)
from tests.integration.test_daily_training_page import ordinary_setup
from tests.integration.test_review_candidate_flow import synthetic_authority

BENCH = "psa.ex.barbell_bench_press"
PROTOCOL = {"protocol_id": "synthetic-comparison", "version": "1",
            "reference_policy_id": "first-work", "effort_protocol": "rir-2",
            "tempo": "controlled", "rest_protocol": "user-fixed"}


def goal(domain="maximal_strength", status="selected"):
    return {"outcome_status": status, "outcome_selection": {"domain_id": domain, "target_source": "user_explicit",
        "revision": 1, "effective_from": "2000-01-01T00:00:00+00:00"}}


def evaluated(repo, service, instance, root, *, cutoff=None, goals=None):
    cutoff = cutoff or datetime.now(timezone.utc).isoformat()
    session = service.session_as_of(instance["session_id"], cutoff_time=cutoff)
    current = next(action for action in session["exercises"] if action["id"] == instance["id"])
    prepared = prepare_action_review(repo, cutoff_time=cutoff, knowledge_root=root)
    return evaluate_action_review(repo, session, current, prepared=prepared, goals=goals or goal())


def numbers(result):
    return [(option["strategy"], option["basis"]["source_set_id"], option["load"], option["load_unit"], option["reps"])
            for group in result["groups"] for option in group["options"] if option["load"] is not None]


def finished(service, monkeypatch, condition, *, age=2):
    import healthzip.training.service as module

    at = datetime.now(timezone.utc) - timedelta(days=age)
    clock = module.timestamp
    with monkeypatch.context() as patch:
        patch.setattr(module, "timestamp", lambda value=None: clock(value) if value else at.isoformat())
        parent = service.start_session("Synthetic later observation")
        exercise = service.add_exercise(parent["id"], BENCH, condition)
        row = service.add_set(exercise["id"], {"completion_state": "completed", "reps": 12, "rir": 2,
            "rpe": 8, "rpe_scale": "rir_rpe10", "load_value": 60, "load_unit": "kg",
            "quality_status": "acceptable", "pain_flag": False, "stop_reason": "target_rir",
            "started_at": at.isoformat(), "ended_at": (at + timedelta(minutes=1)).isoformat()})
        service.end_session(parent["id"], ended_at=(at + timedelta(minutes=2)).isoformat())
    return row


@pytest.mark.parametrize("change", ["equipment", "load_basis", "protocol"])
def test_p3_05_prioritizes_the_latest_eligible_physical_and_protocol_history(tmp_path, monkeypatch, change):
    repo, service, instance, original, previous, _ = ordinary_setup(tmp_path, monkeypatch)
    try:
        condition = dict(instance["condition"])
        if change == "equipment":
            condition["equipment_instance_id"] = service.create_equipment("Synthetic second station", "barbell")["id"]
        elif change == "load_basis":
            condition.update(load_basis="plates_per_side_kg", symmetric_loading=True)
        else:
            condition["reference_protocol"] = PROTOCOL
        mismatch = finished(service, monkeypatch, condition)
        assert mismatch["set_uuid"] not in {row["set_uuid"] for row in original}
        result = evaluated(repo, service, instance, tmp_path / ".local/knowledge")
        assert result["history"]["status"] == "history_available"
        assert result["history"]["latest_session"]["id"] == previous["id"]
        assert result["history"]["latest_session"]["started_at"] == previous["started_at"]
        assert [row["set_uuid"] for row in result["history"]["records"]] == [row["set_uuid"] for row in original]
        assert [row["set_number"] for row in result["history"]["records"]] == [1, 2, 3]
        assert all(row["source_training_event_id"] for row in result["history"]["records"])
        for row in original:
            service.delete_set(row["set_uuid"], base_revision=service.get_set(row["set_uuid"])["revision"])
        different = evaluated(repo, service, instance, tmp_path / ".local/knowledge")
        assert different["history"]["status"] == "history_not_comparable"
        assert [row["set_uuid"] for row in different["history"]["records"]] == [mismatch["set_uuid"]]
        assert different["history"]["records"][0]["rpe"] == 8
        assert different["history"]["reason_codes"] and not numbers(different)
    finally:
        repo.close()


def test_p3_05_conflicts_do_not_become_reference_and_empty_actions_remain_recordable(tmp_path, monkeypatch):
    repo, service, instance, original, _, _ = ordinary_setup(tmp_path, monkeypatch)
    try:
        row = service.get_set(original[0]["set_uuid"])
        assert service.edit_set(row["set_uuid"], {"reps": 1}, base_revision=0)["status"] == "conflicted"
        result = evaluated(repo, service, instance, tmp_path / ".local/knowledge")
        assert [r["set_uuid"] for r in result["history"]["records"]] == [r["set_uuid"] for r in original[1:]]
        assert {"set_uuid": row["set_uuid"], "reason": "history_record_conflicted"} in result["history"]["exclusions"]
        assert not numbers(result)
        first = service.add_exercise(instance["session_id"], "psa.ex.barbell_back_squat", {})
        service.add_set(first["id"], planned={"reps_min": 8, "reps_max": 8})
        new = evaluated(repo, service, first, tmp_path / ".local/knowledge")
        assert new["history"]["status"] == "no_history"
        assert not numbers(new) and new["effective_targets"]["sets"][0]["target"]["reps_min"] == 8
    finally:
        repo.close()


@pytest.mark.parametrize("dated_history", [False, True])
def test_p3_05_untimed_completed_group_cannot_be_taken_for_first_training_or_used_in_a_candidate(
    tmp_path, monkeypatch, dated_history,
):
    repo, service, instance, _, _, _ = ordinary_setup(tmp_path, monkeypatch, history=dated_history)
    try:
        previous = service.start_session("Synthetic incomplete timestamps")
        action = service.add_exercise(previous["id"], BENCH, instance["condition"])
        row = service.add_set(action["id"], {"completion_state": "completed", "reps": 8, "ended_at": None})
        service.end_session(previous["id"])
        previous = service.get_session(previous["id"])
        service.update_session(previous["id"], {"started_at": None}, base_revision=previous["revision"])
        result = evaluated(repo, service, instance, tmp_path / ".local/knowledge")
        history = result["history"]
        assert [item["set_uuid"] for item in history["unranked_records"]] == [row["set_uuid"]]
        assert row["set_uuid"] not in history["comparable_set_uuids"]
        assert history["status"] == ("history_available" if dated_history else "history_visibility_unknown")
        assert not numbers(result)
    finally:
        repo.close()


def test_p3_06_uses_old_rule_calculation_and_per_action_refusals_without_writes(tmp_path, monkeypatch):
    repo, service, instance, _, _, _ = ordinary_setup(tmp_path, monkeypatch)
    try:
        root = tmp_path / ".local/knowledge"
        expected = current_advice(repo, instance["id"], knowledge_root=root)
        persisted = repo.one("SELECT COUNT(*) FROM current_training_advice")[0]
        workflow_count = repo.one("SELECT COUNT(*) FROM workflow_run")[0]
        revision = service.current_targets(instance["id"])
        accepted = evaluated(repo, service, instance, root)
        assert numbers(accepted) == numbers(expected) != []
        authority = next(option["basis"]["rules"][0] for group in accepted["groups"] for option in group["options"]
                         if option["load"] is not None)
        assert authority["authority_receipts"][0]["receipt_id"]
        assert authority["evidence_spans"][0]["source_version_available_at"]
        assert not numbers(evaluated(repo, service, instance, root, goals=goal("hypertrophy")))
        assert not numbers(evaluated(repo, service, instance, root, goals=goal(status="ambiguous")))
        missing = evaluated(repo, service, instance, tmp_path / "missing-knowledge")
        assert not numbers(missing) and "local_knowledge_store_missing" in missing["reason_codes"]
        assert not (tmp_path / "missing-knowledge").exists()
        cutoff = datetime.now(timezone.utc).isoformat()
        prepared = prepare_action_review(repo, cutoff_time=cutoff, knowledge_root=root, knowledge_signature_override=None)
        assert prepared["knowledge_reason"] == "knowledge_authority_unavailable"
        signature = equipment_settings_signature(repo)
        before = datetime.now(timezone.utc).isoformat()
        save_equipment_loads(repo, instance["id"], [], load_unit=None)
        assert equipment_settings_signature(repo) != signature
        unavailable = evaluated(repo, service, instance, root)
        assert not numbers(unavailable) and "confirmed_equipment_steps_required" in unavailable["reason_codes"]
        assert numbers(evaluated(repo, service, instance, root, cutoff=before)) == numbers(accepted)
        assert service.current_targets(instance["id"]) == revision
        assert repo.one("SELECT COUNT(*) FROM current_training_advice")[0] == persisted
        assert repo.one("SELECT COUNT(*) FROM workflow_run")[0] == workflow_count
    finally:
        repo.close()


def test_p3_09_newest_authority_and_backdated_late_actual_cannot_cross_cutoff(tmp_path, monkeypatch):
    repo, service, instance, original, _, _ = ordinary_setup(tmp_path, monkeypatch)
    try:
        cutoff = datetime.now(timezone.utc).isoformat()
        root = tmp_path / "later-reviewed-rules"
        synthetic_authority(root, "external_total_kg")
        previous = service.get_set(original[0]["set_uuid"])
        service.edit_set(previous["set_uuid"], {"reps": 1}, base_revision=previous["revision"])
        past = evaluated(repo, service, instance, root, cutoff=cutoff)
        assert past["history"]["records"][0]["reps"] == 10 and not numbers(past)
        assert any(rule["reason"] == "rule_or_evidence_availability_unverified_at_cutoff"
                   for strategy in past["rule_authority"].values() for rule in strategy["excluded"])
        latest = evaluated(repo, service, instance, root)
        assert latest["history"]["records"][0]["reps"] == 1 and numbers(latest)
        library = KnowledgeWorkbench(root)
        try:
            library.lib.theory_state("TC-progression-load-repetition-options", "0.1.0", "revoked",
                                     actor="Synthetic local fixture", rationale="authority lifecycle fixture")
        finally:
            library.close()
        assert not numbers(evaluated(repo, service, instance, root))
    finally:
        repo.close()


def test_p3_09_readonly_core_reuses_actual_review_event_rather_than_backdated_declaration(tmp_path):
    from healthzip.knowledge.core import POLICY
    from tests.knowledge.test_v171_phase1_source_rights import REVIEW, source_claim

    root = tmp_path / "core-knowledge"
    library = KnowledgeWorkbench(root, environment_kind="synthetic_test")
    try:
        claim, _ = source_claim(library, article_clear=True, locator="prose")
        library.review_claim(claim, REVIEW)
        before = datetime.now(timezone.utc).isoformat()
        library.review_rule({
            "rule_id": "phase3-synthetic-rule", "rule_version": "1", "requested_capability": "plan_candidate",
            "capability_policy_version": POLICY["version"],
            "claim_refs": [{"claim_id": claim["claim_id"], "version": claim["version"]}],
            "conditions": [{"field": "training_goal", "op": "eq", "value": "strength", "origin": "user_plan"}],
            "implementation_validation_refs": ["isolated phase 3 fixture"], "application_logic": "synthetic bounded trial",
            "limits": ["synthetic fixture"], "exit_conditions": ["user stops"], "followup": "record actual execution",
            "numeric_provenance": {"load": "equipment_constraint"}, "permitted_actions": ["double_progression"],
        }, {**REVIEW, "reviewed_at": "2000-01-01T00:00:00+00:00"})
    finally:
        library.close()
    current = KnowledgeWorkbench(root, environment_kind="synthetic_test", readonly=True)
    try:
        context = {"training_goal": "strength"}
        prior = current.reviewed_principles("progression", context, cutoff_time=before)
        assert not prior["principles"]
        assert any(item["reason"] == "rule_or_evidence_availability_unverified_at_cutoff" for item in prior["excluded"])
        result = current.reviewed_principles("progression", context, cutoff_time=datetime.now(timezone.utc).isoformat())
        assert [receipt["kind"] for receipt in result["principles"][0]["authority_receipts"]] == ["rule", "claim"]
        assert current.lib.sources.total_changes == current.lib.theories.total_changes == 0
    finally:
        current.close()
