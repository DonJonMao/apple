from datetime import datetime, timedelta, timezone

import pytest

from healthzip.training.anatomy import freeze_mapping
from healthzip.training.mapping_contract import (
    count_exposure_sets,
    mapping_is_countable,
    resolve_mapping_applicability,
    review_candidate_mapping,
    revoke_mapping,
    validate_candidate_mapping,
)
from healthzip.training.ontology import (
    infer_outcome_domain,
    muscle_target_registry,
    outcome_domain_registry,
    validate_outcome_selection,
)
from healthzip.training.semantics import TrainingError

EXERCISE = "psa.ex.barbell_bench_press"
START = (datetime.now(timezone.utc) - timedelta(days=2)).replace(microsecond=0).isoformat()
BOUND = (datetime.now(timezone.utc) - timedelta(days=1)).replace(microsecond=0).isoformat()
CONDITION = {"equipment_type": "barbell", "grip": "standard", "rom_protocol": "full"}


def mapping(*, role="direct", target="muscle.pectoralis_major", status="approved", rights="approved_for_product"):
    return {
        "mapping_schema_version": "exercise-muscle-participation-1.0.0",
        "mapping_id": "phase1.synthetic.bench.pectoralis",
        "mapping_version": "1",
        "exercise_id": EXERCISE,
        "exercise_definition_version": 1,
        "target_id": target,
        "participation_role": role,
        "applicability_conditions": {"equipment": "barbell", "grip": "standard", "rom": "full"},
        "evidence_refs": [{"source_id": "synthetic-approved-source", "locator": "p.1"}],
        "evidence_type": "anatomy",
        "rights_status": rights,
        "review_status": status,
        "reviewer_id": "synthetic_reviewer",
        "reviewed_at": START,
        "effective_from": START,
        "effective_to": None,
    }


def test_phase1_registries_are_stable_and_separate_from_display_regions():
    targets = muscle_target_registry()
    domains = outcome_domain_registry()
    ids = {item["target_id"] for item in targets["entities"]}
    assert "muscle.pectoralis_major" in ids
    assert "muscle.latissimus_dorsi" in ids
    assert "chest" not in ids
    assert {item["domain_id"] for item in domains["domains"]} == {
        "hypertrophy", "maximal_strength", "power", "jump_performance",
        "sprint_performance", "change_of_direction", "local_muscular_endurance",
        "cardiorespiratory_endurance", "unspecified",
    }


def test_unreviewed_candidate_and_non_anatomy_tags_never_count():
    proposed = mapping(status="proposed", rights="cleared_for_candidate")
    assert not mapping_is_countable(proposed, condition=CONDITION)
    assert count_exposure_sets([proposed], condition=CONDITION)["countable_set_count"] == 0
    context_result = count_exposure_sets(
        [{"review_status": "approved", "rights_status": "approved_for_product",
          "participation_role": "context_only", "target_id": "muscle.pectoralis_major",
          "applicability_conditions": {}}],
        condition=CONDITION,
    )
    assert context_result["countable_set_count"] == 0 and context_result["unknown_targets"] == []


def test_phase1_freeze_requires_rights_review_and_matching_conditions():
    with pytest.raises(TrainingError, match="rights"):
        freeze_mapping({**mapping(rights="unresolved")}, EXERCISE, 1, BOUND, condition=CONDITION)
    with pytest.raises(TrainingError, match="不匹配"):
        freeze_mapping(mapping(), EXERCISE, 1, BOUND, condition={"equipment_type": "dumbbell"})
    frozen = freeze_mapping(mapping(), EXERCISE, 1, BOUND, condition=CONDITION)
    assert frozen["mapping_version"] == "1"
    assert frozen["version"] == "1"
    assert frozen["frozen_at"] == BOUND


def test_missing_review_fields_cannot_be_approved():
    candidate = mapping(status="proposed", rights="cleared_for_candidate")
    candidate["evidence_refs"] = []
    with pytest.raises(TrainingError):
        review_candidate_mapping(
            candidate,
            reviewer_id="reviewer",
            reviewed_at=START,
            decision="approved",
            rights_status="approved_for_product",
            evidence_refs=[],
            effective_from=START,
            condition=CONDITION,
        )


def test_definition_versions_and_unknown_conditions_do_not_reuse_old_mapping():
    with pytest.raises(TrainingError, match="版本"):
        validate_candidate_mapping(mapping(), EXERCISE, 2, condition=CONDITION, require_approval=True)
    unknown = validate_candidate_mapping(mapping(), EXERCISE, 1, condition={"equipment_type": "barbell"}, require_approval=False)
    assert unknown["applicability_status"] is None
    assert resolve_mapping_applicability(mapping(), {"equipment_type": "dumbbell"})["status"] == "unknown"
    with pytest.raises(TrainingError, match="不能冻结"):
        freeze_mapping(mapping(), EXERCISE, 1, BOUND, condition={"equipment_type": "barbell"})


def test_multiple_targets_count_one_set_and_revoke_preserves_old_snapshot():
    direct = mapping()
    indirect = mapping(role="indirect", target="muscle.triceps_brachii")
    result = count_exposure_sets([direct, indirect], condition=CONDITION)
    assert result["countable_set_count"] == 1
    assert result["direct_targets"] == ["muscle.pectoralis_major"]
    assert result["indirect_targets"] == ["muscle.triceps_brachii"]
    revoked = revoke_mapping(direct, reviewer_id="reviewer-2", revoked_at=BOUND, reason="scope changed")
    assert direct["review_status"] == "approved"
    assert revoked["review_status"] == "revoked"


def test_outcome_domain_never_infers_and_unsupported_domain_rejects_numeric_advice():
    assert infer_outcome_domain(exercise_name="杠铃平板卧推", muscle_target="upper_chest")["domain_id"] == "unspecified"
    with pytest.raises(TrainingError, match="数值处方"):
        validate_outcome_selection(
            {"domain_id": "power", "target_source": "user_explicit", "revision": "1", "effective_from": START},
            allow_numeric=True,
        )
    selected = validate_outcome_selection(
        {"domain_id": "maximal_strength", "target_source": "user_explicit", "revision": "1", "effective_from": START},
        allow_numeric=True,
    )
    assert selected["domain_evidence_status"] == "supported_for_product_rule"
