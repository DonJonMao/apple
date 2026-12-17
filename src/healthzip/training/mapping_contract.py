"""Versioned exercise participation contracts shared by review and snapshot binding."""

from copy import deepcopy
from datetime import datetime
from math import isfinite

from .ontology import PARTICIPATION_ROLES, muscle_target_ids
from .semantics import TrainingError, json_text, timestamp

MAPPING_SCHEMA_VERSION = "exercise-muscle-participation-1.0.0"
REVIEW_STATUSES = {"proposed", "unreviewed", "in_review", "approved", "rejected", "revoked", "expired"}
RIGHTS_STATUSES = {"approved_for_product", "cleared_for_candidate", "unresolved", "restricted"}
EVIDENCE_TYPES = {"anatomy", "exercise_biomechanics", "emg_context", "product_record", "proposal_only", "unknown"}
USAGE_SCOPES = {"local_noncommercial", "commercial"}
CONDITION_ALIASES = {
    "equipment": ("equipment_type", "equipment"),
    "machine_model": ("machine_model",),
    "bench_angle": ("bench_angle", "bench_angle_degrees"),
    "grip": ("grip",),
    "grip_width": ("grip_width",),
    "grip_orientation": ("grip_orientation",),
    "stance": ("stance",),
    "rom": ("rom_protocol", "rom", "range_of_motion"),
    "body_position": ("body_position",),
    "laterality": ("laterality",),
    "load_basis": ("load_basis",),
    "execution": ("execution", "execution_version"),
    "exercise_version": ("definition_version", "exercise_version"),
}
MECHANICAL_SETTINGS = {"bench_angle", "grip", "grip_width", "grip_orientation", "stance", "body_position", "execution"}


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def _version(value):
    return (type(value) is int and value > 0) or _text(value)


def mapping_identity(mapping):
    """Canonical key for an immutable version in the existing training event ledger."""
    if (not isinstance(mapping, dict) or not _text(mapping.get("mapping_id"))
            or not _version(mapping.get("mapping_version"))):
        raise TrainingError("映射缺少 mapping_id 或 mapping_version")
    return json_text([mapping["mapping_id"], str(mapping["mapping_version"])])


def is_versioned_mapping(value):
    return isinstance(value, dict) and bool({
        "mapping_schema_version", "mapping_version", "exercise_definition_version",
        "target_id", "participation_role", "applicability_conditions", "participations",
    }.intersection(value))


def _condition_value(condition, key):
    if key in MECHANICAL_SETTINGS and condition.get("settings_confirmed") is not True:
        return None
    if key == "load_basis" and condition.get("load_basis_confirmed") is not True:
        return None
    places = [condition]
    if key in MECHANICAL_SETTINGS and isinstance(condition.get("settings"), dict):
        places.append(condition["settings"])
    observed = [values[name] for values in places for name in CONDITION_ALIASES[key] if name in values]
    if key == "laterality":
        if condition.get("side") in ("left", "right"):
            observed.append("unilateral")
        elif condition.get("side") == "both" and condition.get("repetition_semantics") == "simultaneous":
            observed.append("bilateral")
    if not observed or not all(_known(value) and value == observed[0] for value in observed):
        return None
    return observed[0]


def _known(value):
    if isinstance(value, str):
        return bool(value.strip()) and value.strip().lower() not in {"any", "unknown", "unresolved"}
    return type(value) is int or type(value) is float and isfinite(value)


def resolve_mapping_applicability(mapping, condition):
    """An unknown restriction or unrecorded operating condition cannot match."""
    restrictions = mapping.get("applicability_conditions")
    if not isinstance(restrictions, dict) or not restrictions or not isinstance(condition, dict):
        return {"status": "unresolved", "reason": "mapping_condition_missing"}
    missing = False
    for key, expected in restrictions.items():
        if key not in CONDITION_ALIASES:
            raise TrainingError(f"未知映射适用条件: {key}")
        actual = _condition_value(condition, key)
        if not _known(actual) or not _known(expected):
            missing = True
        elif actual != expected:
            return {"status": "unknown", "reason": "mapping_condition_mismatch"}
    if missing:
        return {"status": "unresolved", "reason": "mapping_condition_missing"}
    return {"status": "applicable", "reason": None}


def validate_candidate_mapping(
    mapping, exercise_id, definition_version, *, require_approval=False, historical=False,
):
    """Check shape and declared scope. A service verifies source rights before approval."""
    mapping_identity(mapping)
    result = deepcopy(mapping)
    result.setdefault("mapping_schema_version", MAPPING_SCHEMA_VERSION)
    if result["mapping_schema_version"] != MAPPING_SCHEMA_VERSION:
        raise TrainingError("映射合同版本不受支持")
    if not _text(result.get("exercise_id")) or result["exercise_id"] != exercise_id:
        raise TrainingError("映射动作身份不匹配")
    exercise_version = result.get("exercise_definition_version")
    if type(exercise_version) is not int or exercise_version < 1 or exercise_version != definition_version:
        raise TrainingError("映射动作定义版本不匹配")
    for field, options in (
        ("participation_role", PARTICIPATION_ROLES), ("evidence_type", EVIDENCE_TYPES),
        ("rights_status", RIGHTS_STATUSES), ("review_status", REVIEW_STATUSES),
    ):
        if not _text(result.get(field)) or result[field] not in options:
            raise TrainingError(f"映射 {field} 不合法")
    if "target_id" not in result:
        raise TrainingError("映射缺少 target_id")
    target = result["target_id"]
    if target is None and result["participation_role"] != "unknown":
        raise TrainingError("非 unknown 映射必须提供 target_id")
    if target is not None and (not _text(target) or target not in muscle_target_ids(for_mapping=True, include_retired=historical)):
        raise TrainingError("映射 target_id 不在稳定 Muscle Target 注册表")
    conditions = result.get("applicability_conditions")
    if not isinstance(conditions, dict) or conditions.keys() - CONDITION_ALIASES.keys():
        raise TrainingError("映射 applicability_conditions 缺失或包含未知字段")
    if any(value is not None and not _known(value) for value in conditions.values()):
        raise TrainingError("映射适用条件必须是已知值或 null")
    refs = result.get("evidence_refs")
    if not isinstance(refs, list) or any(
        not isinstance(ref, dict) or not _text(ref.get("source_id")) or not _text(ref.get("locator"))
        for ref in refs
    ):
        raise TrainingError("映射 evidence_refs 必须包含来源 ID 与定位")
    if "reviewer_id" not in result or (result["reviewer_id"] is not None and not _text(result["reviewer_id"])):
        raise TrainingError("映射缺少或包含无效 reviewer_id")
    for field in ("reviewed_at", "effective_from", "effective_to", "available_at"):
        if field not in result:
            raise TrainingError(f"映射缺少 {field}")
        if result[field] is not None:
            result[field] = timestamp(result[field])
    start, end = result["effective_from"], result["effective_to"]
    if start and end and datetime.fromisoformat(end) <= datetime.fromisoformat(start):
        raise TrainingError("映射有效期顺序不合法")
    if require_approval and result["review_status"] != "approved":
        raise TrainingError("只有 approved 映射可以冻结")
    if result["review_status"] == "approved":
        if not result["reviewer_id"] or not result["reviewed_at"] or not start or not result["available_at"]:
            raise TrainingError("approved 映射需要审核者、审核时间、有效时间和可见时间")
        if not refs or any(not _text(ref.get("version_id")) or not _text(ref.get("span_id")) for ref in refs):
            raise TrainingError("approved 映射必须引用可定位的来源版本和片段")
        if result["rights_status"] != "approved_for_product":
            raise TrainingError("rights unresolved 的映射不能进入生产冻结")
        if not _text(result.get("usage_scope")) or result["usage_scope"] not in USAGE_SCOPES:
            raise TrainingError("approved 映射需要登记已核对的许可用途")
        if not _text(result.get("review_event_id")):
            raise TrainingError("approved 映射必须保存审核事件 review_event_id")
        if "equipment" not in conditions or "rom" not in conditions or not all(map(_known, conditions.values())):
            raise TrainingError("approved 映射必须明确器械、ROM 及所有适用条件")
        evidence = result["evidence_type"]
        if evidence in {"proposal_only", "unknown"} or (
            result["participation_role"] in {"direct", "indirect"}
            and evidence not in {"anatomy", "exercise_biomechanics"}
        ):
            raise TrainingError("此证据类型不能批准选定的参与角色")
    return result
