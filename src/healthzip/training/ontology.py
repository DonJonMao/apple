"""Stable Phase 1 anatomy targets and Outcome Domain governance.

The registries describe identities and evidence boundaries. They do not infer a
user's goal, promote catalog proposals, or grant scientific claim authority.
"""

from __future__ import annotations

import json
from copy import deepcopy
from datetime import datetime
from pathlib import Path

from .semantics import TrainingError, timestamp

PARTICIPATION_ROLES = {"direct", "indirect", "context_only", "unknown"}
DOMAIN_EVIDENCE_STATUSES = {
    "supported_for_product_rule",
    "research_context_only",
    "not_yet_supported",
    "unspecified",
}
TARGET_SOURCES = {"user_explicit", "profile_explicit", "task_explicit", "unspecified"}
CONDITION_KEYS = {
    "equipment",
    "machine_model",
    "bench_angle",
    "grip",
    "grip_width",
    "grip_orientation",
    "stance",
    "rom",
    "body_position",
    "laterality",
    "load_basis",
    "execution",
    "exercise_version",
    "grip_width_orientation",
    "unilateral_bilateral",
    "exercise_execution_version",
}


def _load(filename: str) -> dict:
    return json.loads((Path(__file__).with_name(filename)).read_text(encoding="utf-8"))


def muscle_target_registry() -> dict:
    return deepcopy(_load("muscle_target_registry.json"))


def outcome_domain_registry() -> dict:
    return deepcopy(_load("outcome_domain_registry.json"))


def muscle_target_ids() -> frozenset[str]:
    return frozenset(item["target_id"] for item in muscle_target_registry()["entities"])


def outcome_domain_ids() -> frozenset[str]:
    return frozenset(item["domain_id"] for item in outcome_domain_registry()["domains"])


def outcome_domain(domain_id: str) -> dict:
    for item in outcome_domain_registry()["domains"]:
        if item["domain_id"] == domain_id:
            return item
    raise TrainingError(f"未知 Outcome Domain: {domain_id}")


def validate_outcome_selection(selection: dict, *, allow_numeric: bool = False) -> dict:
    """Validate an explicit, versioned domain selection without inference."""

    if not isinstance(selection, dict):
        raise TrainingError("Outcome Domain 选择必须是结构化对象")
    required = ("domain_id", "target_source", "revision", "effective_from")
    if any(not selection.get(key) for key in required):
        raise TrainingError("Outcome Domain 缺少 domain、目标来源、版本或有效时间")
    domain = outcome_domain(selection["domain_id"])
    if selection["target_source"] not in TARGET_SOURCES:
        raise TrainingError("Outcome Domain 目标来源不合法")
    if selection["target_source"] == "unspecified" and selection["domain_id"] != "unspecified":
        raise TrainingError("未指定目标不能绑定具体 Outcome Domain")
    effective_from = timestamp(selection["effective_from"])
    effective_to = timestamp(selection["effective_to"]) if selection.get("effective_to") else None
    if effective_to and datetime.fromisoformat(effective_to) < datetime.fromisoformat(effective_from):
        raise TrainingError("Outcome Domain 有效期顺序不合法")
    if allow_numeric and not domain["numeric_advice_scope"]:
        raise TrainingError("该 Outcome Domain 尚无数值处方权限")
    result = deepcopy(selection)
    result.update(
        domain_evidence_status=domain["domain_evidence_status"],
        numeric_advice_scope=domain["numeric_advice_scope"],
        effective_from=effective_from,
        effective_to=effective_to,
        registry_version=outcome_domain_registry()["registry_version"],
    )
    return result


def unspecified_outcome_selection(*, effective_from: str, revision: str = "1") -> dict:
    return validate_outcome_selection(
        {
            "domain_id": "unspecified",
            "target_source": "unspecified",
            "revision": revision,
            "effective_from": effective_from,
        }
    )


def infer_outcome_domain(*, exercise_name=None, muscle_target=None, training_goal=None) -> dict:
    """Return an explicit refusal instead of inferring a domain from labels."""

    del exercise_name, muscle_target, training_goal
    return {
        "domain_id": "unspecified",
        "target_source": "unspecified",
        "reason": "outcome_domain_requires_explicit_goal",
        "numeric_advice_allowed": False,
    }
