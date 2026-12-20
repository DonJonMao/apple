"""Synthetic, ledger-backed Phase 2 anatomy tests."""
import json
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest
from test_v171_phase1_governance import EXERCISE, approve, candidate, observation_condition
from test_v171_phase1_governance import evidence as _evidence_fixture

from healthzip.analytics.muscle_exposure import build_muscle_exposure
from healthzip.analytics.v13 import analyze
from healthzip.db.repository import Repository
from healthzip.science.contracts import Window
from healthzip.science.semantics import flatten_record
from healthzip.science.strength import strength_metric
from healthzip.training.anatomy import AnatomyReview, verify_exposure_mapping
from healthzip.training.service import TrainingService
from healthzip.workflows.period_report import create_report, load_report

CHEST = "muscle.pectoralis_major"
CLAVICULAR = "muscle.pectoralis_major.clavicular_portion"
TRICEPS = "muscle.triceps_brachii"
START = "2026-12-07T00:00:00+00:00"
END = "2026-12-08T00:00:00+00:00"
phase1_evidence = _evidence_fixture


@pytest.fixture
def workspace(tmp_path, monkeypatch, phase1_evidence):
    at = datetime.fromisoformat(START) + timedelta(minutes=10)

    def clock(value=None):
        return datetime.fromisoformat(value).isoformat() if value else at.isoformat()

    def advance(minutes=1):
        nonlocal at
        at += timedelta(minutes=minutes)
        return clock()

    monkeypatch.setattr("healthzip.training.service.timestamp", clock)
    monkeypatch.setattr("healthzip.training.anatomy.timestamp", clock)
    repo = Repository(tmp_path / "phase2.sqlite3")
    service = TrainingService(repo)
    review = AnatomyReview(service)

    def register(mapping, **options):
        review.propose(mapping)
        return approve(review, mapping, phase1_evidence, reviewed_at=clock(), effective_from=clock(), **options)

    try:
        yield SimpleNamespace(
            repo=repo, service=service, review=review, condition=observation_condition(service),
            library=phase1_evidence[0], clock=clock, advance=advance, register=register,
        )
    finally:
        repo.close()


def instance(w, *, mapping=None, session=None, condition=None):
    session = session or w.service.start_session("Synthetic exposure")
    return w.service.add_exercise(session["id"], EXERCISE, condition or w.condition,
                                  reviewed_anatomy_snapshot=mapping)


def add(w, action, **changes):
    return w.service.add_set(action["id"], {"completion_state": "completed", "reps": 8, **changes},
                             expected_exercise_revision=action["revision"])


def facts(w, **kwargs):
    return build_muscle_exposure(w.repo, **{
        "cutoff_time": w.clock(), "window_start": START, "window_end": END,
        "knowledge_root": w.library.root, **kwargs,
    })


def profile(fact, target=CHEST, scope="exact"):
    return next(item for item in fact["profiles"] if (item["target_id"], item["target_scope"]) == (target, scope))


def verify(w, mapping, *, condition=None, source_library=True, **overrides):
    return verify_exposure_mapping(w.review, mapping, **{
        "condition": w.condition if condition is None else condition, "exercise_id": EXERCISE,
        "definition_version": 1, "event_time": w.clock(), "cutoff_time": w.clock(),
        "source_library": w.library if source_library else None, "usage_scope": "local_noncommercial",
        **overrides,
    })


def test_proposals_and_navigation_never_allocate_a_target(workspace):
    w = workspace
    assert len(w.service.search_exercises()) == 46
    assert sum(len(item["muscle_participation_proposals"]) for item in w.service.search_exercises()) == 93
    w.review.propose(candidate())
    action = instance(w, condition={**w.condition, "display_regions": ["chest"],
                                    "upstream_muscle_tags": {"primary": [CHEST]}})
    add(w, action, set_type="warmup")
    add(w, action, completion_state="aborted", reps=0)
    visible = add(w, action)
    report = facts(w)
    assert report["coverage"]["eligible_completed_work_parent_sets"] == 1
    assert report["coverage"]["unmapped_parent_sets"] == 1
    assert report["status"] == "unavailable"
    assert report["source_event_ids"] == [visible["event_id"]]
    assert all(item["direct_count"] is None and item["indirect_count"] is None
               and item["reason_codes"] == ["mapping_not_approved"] for item in report["profiles"])
    assert all(not item["target_unresolved_parent_set_ids"] for item in report["profiles"])


def test_approved_parent_chain_is_counted_once_and_frequency_uses_sessions(workspace):
    w = workspace
    root_map = candidate()
    child_map = candidate(mapping_id="synthetic.clavicular", target_id=CLAVICULAR)
    context_map = candidate(mapping_id="synthetic.context", target_id=TRICEPS,
                            participation_role="context_only", evidence_type="emg_context")
    approvals = [w.register(mapping) for mapping in (root_map, child_map, context_map)]
    bundle = {"participations": [root_map, child_map, context_map]}
    session = w.service.start_session()
    action = instance(w, mapping=bundle, session=session)
    first = add(w, action)
    middle = add(w, action, relation_kind="drop", relation_group_id="drop", parent_set_uuid=first["set_uuid"])
    last = add(w, action, relation_kind="drop", relation_group_id="drop", parent_set_uuid=middle["set_uuid"])
    same_session = add(w, instance(w, mapping=root_map, session=session))
    w.advance(90)
    other_session = add(w, instance(w, mapping=root_map))
    report = facts(w)
    parent_ids = {first["set_uuid"], same_session["set_uuid"], other_session["set_uuid"]}
    assert report["coverage"]["eligible_completed_work_parent_sets"] == 3
    assert report["coverage"]["approved_mapped_parent_sets"] == 3
    assert report["coverage"]["context_only_parent_sets"] == 1
    assert set(profile(report)["direct_parent_set_ids"]) == parent_ids
    assert set(profile(report, scope="parent_inclusive")["direct_parent_set_ids"]) == parent_ids
    assert profile(report, CLAVICULAR)["direct_parent_set_ids"] == [first["set_uuid"]]
    assert profile(report, TRICEPS)["context_only_parent_set_ids"] == [first["set_uuid"]]
    assert profile(report, TRICEPS)["indirect_count"] is None
    assert profile(report)["distinct_direct_sessions"] == 2
    assert profile(report)["inter_direct_exposure_intervals"][0]["interval_seconds"] == 90 * 60
    assert {approval["event_id"] for approval in approvals} <= set(report["source_event_ids"])
    assert {last["event_id"], middle["event_id"]} <= set(report["source_event_ids"])
    assert len(report["fact_id"]) == 64


@pytest.mark.parametrize(("field", "value", "reason"), [
    ("review_event_id", None, "mapping_review_event_missing"),
    ("review_event_id", "forged-event", "mapping_review_event_mismatch"),
    ("reviewer_id", None, "mapping_review_metadata_missing"),
    ("evidence_refs", [], "mapping_evidence_missing"),
    ("evidence_type", "exercise_biomechanics", "mapping_content_hash_mismatch"),
    ("rights_status", "unresolved", "mapping_rights_not_cleared"),
    ("exercise_definition_version", 2, "mapping_exercise_version_mismatch"),
    ("exercise_id", "psa.ex.push_up", "mapping_exercise_version_mismatch"),
    ("mapping_version", "unapproved", "mapping_not_approved_at_exposure"),
    ("mapping_schema_version", "unknown", "mapping_schema_mismatch"),
    ("target_id", "chest", "mapping_target_unregistered"),
    ("frozen_at", "2026-12-08T00:00:00+00:00", "mapping_review_or_freeze_after_exposure"),
])
def test_approval_is_not_a_snapshot_string(workspace, field, value, reason):
    w = workspace
    mapping = candidate()
    w.register(mapping)
    snapshot = instance(w, mapping=mapping)["reviewed_anatomy_snapshot"]
    result = verify(w, {**snapshot, field: value})
    assert result == {"role": "unresolved", "target_id": None, "reason": reason, "binding": None}


@pytest.mark.parametrize(("change", "status", "reason"), [
    ({"equipment_type": "dumbbell"}, "unknown", "mapping_condition_mismatch"),
    ({"rom_protocol": "partial"}, "unknown", "mapping_condition_mismatch"),
    ({"settings": {"bench_angle": 45}}, "unknown", "mapping_condition_mismatch"),
    ({"settings": {"bench_angle": 0, "grip_width": "wide"}}, "unknown", "mapping_condition_mismatch"),
    ({"settings_confirmed": False}, "unresolved", "mapping_condition_missing"),
    ({"settings": {"bench_angle": 0}}, "unresolved", "mapping_condition_missing"),
])
def test_matching_approval_still_checks_set_conditions(workspace, change, status, reason):
    w = workspace
    mapping = candidate()
    w.register(mapping)
    action = instance(w, mapping=mapping)
    result = verify(w, action["reviewed_anatomy_snapshot"], condition={**action["condition"], **change})
    assert result == {"role": status, "target_id": CHEST, "reason": reason, "binding": None}


def test_event_time_revocation_expiration_and_frozen_cutoff(workspace):
    w = workspace
    mapping = candidate()
    original_review = w.register(mapping)
    action = instance(w, mapping=mapping)
    w.advance()
    first = add(w, action)
    before = facts(w)
    before_time = before["cutoff_time"]
    revision = w.review.revision()
    w.advance()
    revoke = w.review.revoke(mapping, base_revision=2, reviewer_id="Synthetic reviewer", reason="test")
    assert w.review.revision() > revision
    w.advance()
    second = add(w, action)
    expired = candidate(mapping_id="synthetic.expired")
    w.register(expired, effective_to=(datetime.fromisoformat(w.clock()) + timedelta(seconds=1)).isoformat())
    danger = instance(w, mapping=expired)
    w.advance()
    add(w, danger)
    later = facts(w)
    assert facts(w, cutoff_time=before_time) == before
    assert profile(later)["direct_parent_set_ids"] == [first["set_uuid"]]
    binding, = later["mapping_version_bindings"]
    assert binding["review_event_id"] == original_review["event_id"]
    assert binding["revocation_event_id"] == revoke["event_id"]
    assert binding["revoked_after_exposure"] is True
    assert "mapping_revoked_before_exposure" in later["reason_codes"]
    assert "mapping_expired_before_exposure" in later["reason_codes"]
    assert second["event_id"] in later["source_event_ids"]


def test_current_source_depth_permission_and_usage_can_close_counting(workspace, tmp_path):
    w = workspace
    mapping = candidate()
    w.register(mapping)
    action = instance(w, mapping=mapping)
    add(w, action)
    snapshot = action["reviewed_anatomy_snapshot"]
    assert verify(w, snapshot, condition=action["condition"])["role"] == "direct"
    assert verify(w, snapshot, condition=action["condition"], usage_scope="commercial")["reason"] == "mapping_usage_scope_mismatch"
    assert facts(w)["status"] == "available"
    missing = tmp_path / "no-library"
    assert facts(w, knowledge_root=missing)["status"] == "unavailable"
    assert not missing.exists()
    ref = snapshot["evidence_refs"][0]
    with w.library.sources:
        w.library.sources.execute("UPDATE version SET rights_json=? WHERE version_id=?",
                                  (json.dumps({"index_allowed": False}), ref["version_id"]))
    restricted = facts(w)
    assert restricted["status"] == "unavailable"
    assert "mapping_evidence_or_rights_unverifiable" in restricted["reason_codes"]


def test_parent_role_conflict_never_averages_and_unknown_never_assigns(workspace):
    w = workspace
    direct = candidate()
    indirect = candidate(mapping_id="synthetic.indirect-child", target_id=CLAVICULAR, participation_role="indirect")
    unknown = candidate(mapping_id="synthetic.unknown", target_id=None, participation_role="unknown")
    for row in (direct, indirect, unknown):
        w.register(row)
    actual = add(w, instance(w, mapping={"participations": [direct, indirect, unknown]}))
    report = facts(w)
    assert profile(report)["direct_parent_set_ids"] == [actual["set_uuid"]]
    assert profile(report, CLAVICULAR)["indirect_parent_set_ids"] == [actual["set_uuid"]]
    merged = profile(report, scope="parent_inclusive")
    assert merged["direct_count"] is None and merged["indirect_count"] is None
    assert merged["target_unresolved_parent_set_ids"] == [actual["set_uuid"]]
    assert "parent_child_participation_role_conflict" in merged["reason_codes"]
    assert report["coverage"]["unknown_role_parent_sets"] == 1
    assert all(not row["unknown_parent_set_ids"] for row in report["profiles"])


def test_parent_with_outside_window_segment_still_checks_child_conditions(workspace):
    w = workspace
    mapping = candidate()
    w.register(mapping)
    session = w.service.start_session()
    action = instance(w, mapping=mapping, session=session)
    first = add(w, action)
    crossing = w.advance()
    w.advance()
    other = instance(w, session=session, condition={**w.condition, "rom_protocol": "short"})
    add(w, other, relation_kind="drop", relation_group_id="conflict", parent_set_uuid=first["set_uuid"])
    prior = facts(w, window_end=crossing)
    following = facts(w, window_start=crossing)
    assert prior["coverage"]["eligible_completed_work_parent_sets"] == 1
    assert prior["coverage"]["mapping_conflict_parent_sets"] == 1
    assert prior["status"] == "unavailable"
    assert following["coverage"]["eligible_completed_work_parent_sets"] == 0


def test_legacy_exposures_remain_separate_from_stable_target_series(workspace):
    w = workspace
    mapping = candidate()
    w.register(mapping)
    add(w, instance(w, mapping=mapping))
    legacy = add(w, instance(w, mapping={
        "mapping_id": "legacy-synthetic", "version": "1", "exercise_id": EXERCISE,
        "definition_version": 1, "review_status": "approved", "reviewer": "Synthetic test reviewer",
        "reviewed_at": w.clock(), "direct": [CHEST], "indirect": [], "evidence_refs": ["synthetic-old"],
    }))
    report = facts(w)
    assert report["legacy"]["parent_set_ids"] == [legacy["set_uuid"]]
    assert profile(report)["direct_count"] == 1
    rows = [flatten_record(row) for row in w.service.history_as_of(cutoff_time=w.clock())]
    current = strength_metric("STR-05", rows, Window(START, END, w.clock()), {})["value"]
    assert len(current["groups"]) == 1 and current["groups"][0]["sets"] == 1
    assert current["mapping_bindings"][0]["mapping_id"] == "legacy-synthetic"


def test_unmeasurable_parent_is_not_countable(workspace):
    w = workspace
    action = instance(w)
    saved = add(w, action)
    # Historical anomaly limited to a synthesized event, never the live set table.
    with w.repo.conn:
        w.repo.conn.execute("UPDATE training_event SET after_json=json_remove(after_json,'$.reps') WHERE event_id=?",
                            (saved["event_id"],))
    report = facts(w)
    assert report["coverage"]["unmeasurable_completed_work_parent_sets"] == 1
    assert report["coverage"]["eligible_completed_work_parent_sets"] == 0
    assert report["status"] == "unavailable"


def test_frozen_report_keeps_exposure_while_new_freeze_observes_revoke(workspace):
    w = workspace
    mapping = candidate()
    w.register(mapping)
    add(w, instance(w, mapping=mapping))
    fixed_cutoff = (datetime.fromisoformat(w.clock()) + timedelta(minutes=5)).isoformat()
    analysis = analyze(w.repo, cutoff_time=fixed_cutoff, use_cache=False)

    def freeze():
        return create_report(w.repo, analysis, period="week", display_count=2,
                             knowledge_root=w.library.root, include_details=True)

    def exposure(report):
        return report["multi_period"]["training_longitudinal_profile"]

    original = freeze()
    binding, = exposure(original)["mapping_versions"]
    assert binding["revoked_after_exposure"] is False
    old_fact = exposure(original)
    w.advance()
    w.review.revoke(mapping, base_revision=2, reviewer_id="Synthetic reviewer", reason="changed use")
    fresh = freeze()
    assert exposure(fresh)["mapping_versions"][0]["revoked_after_exposure"] is True
    assert fresh["content_signature"] != original["content_signature"]
    reopened = load_report(w.repo, original["report_id"], include_details=True)
    assert exposure(reopened) == old_fact
