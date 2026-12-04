"""Candidate, review, freeze and revocation gates for exercise mappings."""

from __future__ import annotations

from copy import deepcopy
from datetime import datetime
from typing import Any

from .ontology import CONDITION_KEYS, PARTICIPATION_ROLES, muscle_target_ids
from .semantics import TrainingError, json_text, timestamp

MAPPING_SCHEMA_VERSION = "exercise-muscle-participation-1.0.0"
REVIEW_STATUSES = {
    "proposed", "unreviewed", "in_review", "under_review", "approved", "rejected", "revoked", "expired"
}
RIGHTS_STATUSES = {
    "approved_for_product", "cleared_for_candidate", "candidate_only", "unresolved", "restricted"
}
EVIDENCE_TYPES = {
    "anatomy", "exercise_biomechanics", "emg_context", "product_record", "proposal_only", "unknown"
}


def _required_text(value: Any, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise TrainingError(f"映射字段 {field} 必须是非空文本")
    return value.strip()


def _json_equal(left: Any, right: Any) -> bool:
    return json_text(left) == json_text(right)


def _condition_value(condition: dict, key: str) -> Any:
    aliases = {
        "equipment": ("equipment", "equipment_type"),
        "machine_model": ("machine_model", "machine"),
        "bench_angle": ("bench_angle", "angle", "bench_angle_degrees"),
        "grip": ("grip", "grip_orientation"),
        "grip_width": ("grip_width",),
        "grip_width_orientation": ("grip_width_orientation", "grip_width", "grip_orientation", "grip"),
        "grip_orientation": ("grip_orientation", "grip"),
        "stance": ("stance",),
        "rom": ("rom", "rom_protocol", "range_of_motion"),
        "body_position": ("body_position",),
        "laterality": ("laterality", "side"),
        "unilateral_bilateral": ("unilateral_bilateral", "laterality", "side"),
        "load_basis": ("load_basis",),
        "execution": ("execution", "execution_version"),
        "exercise_execution_version": ("exercise_execution_version", "execution", "execution_version"),
        "exercise_version": ("exercise_version", "definition_version"),
    }
    for candidate in aliases.get(key, (key,)):
        if candidate in condition:
            return condition[candidate]
    return None


def applicability_matches(mapping: dict, condition: dict | None) -> bool | None:
    """Return True, False, or unknown when a condition is not recorded."""

    restrictions = mapping.get("applicability_conditions") or {}
    if not isinstance(restrictions, dict):
        raise TrainingError("映射适用条件必须是对象")
    condition = condition or {}
    unknown = False
    for key, expected in restrictions.items():
        if key not in CONDITION_KEYS:
            raise TrainingError(f"未知映射适用条件: {key}")
        if expected in (None, "", "unknown", "any"):
            continue
        actual = _condition_value(condition, key)
        if actual in (None, "", "unknown"):
            unknown = True
        elif not _json_equal(actual, expected):
            return False
    return None if unknown else True


def resolve_mapping_applicability(mapping: dict, condition: dict | None) -> dict:
    """Expose the analysis-facing unknown boundary for missing or mismatched conditions."""

    matched = applicability_matches(mapping, condition)
    if matched is True:
        return {"status": "applicable", "reason": None}
    if matched is False:
        return {"status": "unknown", "reason": "mapping_condition_mismatch"}
    return {"status": "unresolved", "reason": "mapping_condition_missing"}


def validate_candidate_mapping(
    mapping: dict,
    exercise_id: str,
    definition_version: int,
    *,
    condition: dict | None = None,
    require_approval: bool = False,
) -> dict:
    """Validate the versioned Phase 1 mapping contract without promotion."""

    if not isinstance(mapping, dict):
        raise TrainingError("候选映射必须是对象")
    result = deepcopy(mapping)
    result.setdefault("mapping_schema_version", MAPPING_SCHEMA_VERSION)
    if result["mapping_schema_version"] != MAPPING_SCHEMA_VERSION:
        raise TrainingError("映射合同版本不受支持")
    for field in ("mapping_id", "exercise_id", "participation_role", "evidence_type", "rights_status", "review_status"):
        _required_text(result.get(field), field)
    if result["exercise_id"] != exercise_id:
        raise TrainingError("映射动作身份不匹配")
    if result.get("exercise_definition_version") != definition_version:
        raise TrainingError("映射动作定义版本不匹配")
    version = result.get("mapping_version")
    if isinstance(version, bool) or version in (None, ""):
        raise TrainingError("映射缺少 mapping_version")
    if result["participation_role"] not in PARTICIPATION_ROLES:
        raise TrainingError("映射参与角色不合法")
    target_id = result.get("target_id")
    if target_id is not None and target_id not in muscle_target_ids():
        raise TrainingError("映射 target_id 不在稳定 Muscle Target 注册表")
    if result["participation_role"] == "unknown" and target_id is not None:
        raise TrainingError("unknown 映射不能携带已确定的 target_id")
    if result["participation_role"] != "unknown" and not target_id:
        raise TrainingError("非 unknown 映射必须提供 target_id")
    conditions = result.get("applicability_conditions")
    if not isinstance(conditions, dict):
        raise TrainingError("映射缺少 applicability_conditions")
    for key in conditions:
        if key not in CONDITION_KEYS:
            raise TrainingError(f"未知映射适用条件: {key}")
    evidence_refs = result.get("evidence_refs")
    if not isinstance(evidence_refs, list):
        raise TrainingError("映射 evidence_refs 必须是列表")
    if any(not isinstance(item, (str, dict)) or not item for item in evidence_refs):
        raise TrainingError("映射 evidence_refs 含有无效引用")
    if result["evidence_type"] not in EVIDENCE_TYPES:
        raise TrainingError("映射 evidence_type 不合法")
    if result["rights_status"] not in RIGHTS_STATUSES:
        raise TrainingError("映射 rights_status 不合法")
    if result["review_status"] not in REVIEW_STATUSES:
        raise TrainingError("映射 review_status 不合法")
    for field in ("reviewer_id", "reviewed_at", "effective_from", "effective_to"):
        if field not in result:
            raise TrainingError(f"映射缺少 {field}")
    reviewed_at = timestamp(result["reviewed_at"]) if result.get("reviewed_at") else None
    effective_from = timestamp(result["effective_from"]) if result.get("effective_from") else None
    effective_to = timestamp(result["effective_to"]) if result.get("effective_to") else None
    if effective_to and effective_from and datetime.fromisoformat(effective_to) < datetime.fromisoformat(effective_from):
        raise TrainingError("映射有效期顺序不合法")
    if condition is not None:
        result["applicability_status"] = applicability_matches(result, condition)
        if result["applicability_status"] is False:
            raise TrainingError("映射适用条件与动作条件不匹配")
    else:
        result.setdefault("applicability_status", "unresolved")
    if require_approval:
        if result["review_status"] != "approved":
            raise TrainingError("只有 approved 映射可以冻结")
        if not result.get("reviewer_id") or not reviewed_at:
            raise TrainingError("approved 映射必须有 reviewer_id 和 reviewed_at")
        if not evidence_refs:
            raise TrainingError("approved 映射必须有 evidence_refs")
        if result["rights_status"] != "approved_for_product":
            raise TrainingError("rights unresolved 的映射不能进入生产冻结")
        if not effective_from:
            raise TrainingError("approved 映射必须有 effective_from")
        if result.get("applicability_status") is None:
            raise TrainingError("映射适用条件未确定，不能冻结")
    result.update(reviewed_at=reviewed_at, effective_from=effective_from, effective_to=effective_to)
    return result


def review_candidate_mapping(
    mapping: dict,
    *,
    reviewer_id: str,
    reviewed_at: str,
    decision: str,
    rights_status: str,
    evidence_refs: list,
    effective_from: str | None = None,
    effective_to: str | None = None,
    condition: dict | None = None,
) -> dict:
    """Apply an explicit review decision. No catalog proposal is changed here."""

    if decision not in {"approved", "rejected", "in_review"}:
        raise TrainingError("审核 decision 不合法")
    result = deepcopy(mapping)
    result.update(
        review_status=decision,
        reviewer_id=reviewer_id,
        reviewed_at=reviewed_at,
        rights_status=rights_status,
        evidence_refs=deepcopy(evidence_refs),
        effective_from=effective_from,
        effective_to=effective_to,
    )
    return validate_candidate_mapping(
        result,
        result.get("exercise_id"),
        result.get("exercise_definition_version"),
        condition=condition,
        require_approval=decision == "approved",
    )


def revoke_mapping(mapping: dict, *, reviewer_id: str, revoked_at: str, reason: str) -> dict:
    """Return a revoked copy and leave all historical snapshots untouched."""

    if mapping.get("review_status") != "approved":
        raise TrainingError("只有 approved 映射可以撤销")
    if not reason or not reason.strip():
        raise TrainingError("撤销必须记录原因")
    result = deepcopy(mapping)
    result.update(
        review_status="revoked",
        reviewer_id=_required_text(reviewer_id, "reviewer_id"),
        reviewed_at=timestamp(revoked_at),
        effective_to=timestamp(revoked_at),
        revocation_reason=reason.strip(),
    )
    return result


def mapping_is_countable(mapping: dict, *, condition: dict | None = None) -> bool:
    """Only approved direct/indirect mappings can contribute to exposure counts."""

    if mapping.get("review_status") != "approved":
        return False
    if mapping.get("rights_status") != "approved_for_product":
        return False
    if mapping.get("participation_role") not in {"direct", "indirect"}:
        return False
    status = applicability_matches(mapping, condition) if condition is not None else mapping.get("applicability_status")
    return status is True


def count_exposure_sets(mappings: list[dict], *, condition: dict | None = None) -> dict:
    """Count one completed set once while preserving target-level labels."""

    direct = []
    indirect = []
    unknown = []
    for mapping in mappings:
        target_id = mapping.get("target_id")
        if not mapping_is_countable(mapping, condition=condition):
            if mapping.get("participation_role") == "context_only":
                continue
            if target_id and target_id not in unknown:
                unknown.append(target_id)
            continue
        role = mapping["participation_role"]
        target = direct if role == "direct" else indirect
        if target_id and target_id not in target:
            target.append(target_id)
    return {
        "direct_targets": sorted(direct),
        "indirect_targets": sorted(indirect),
        "unknown_targets": sorted(unknown),
        "countable_set_count": 1 if direct or indirect else 0,
        "mapping_status": "approved" if direct or indirect else "mapping_not_approved",
    }
