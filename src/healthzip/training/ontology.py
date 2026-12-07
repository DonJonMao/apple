"""Stable Phase 1 anatomy targets and Outcome Domain governance.

The registries describe identities and evidence boundaries. They do not infer a
user's goal, promote catalog proposals, or grant scientific claim authority.
"""

from __future__ import annotations

import json
from copy import deepcopy
from datetime import datetime
from functools import lru_cache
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
OUTCOME_PLAN_FIELDS = ("outcome_selection", "muscle_target_ids")
NUMERIC_PROGRESSION_SCOPE = "existing_str_25_26_only"


@lru_cache(maxsize=2)
def _load(filename: str) -> dict:
    return json.loads((Path(__file__).with_name(filename)).read_text(encoding="utf-8"))


def muscle_target_registry() -> dict:
    return deepcopy(_load("muscle_target_registry.json"))


def outcome_domain_registry() -> dict:
    return deepcopy(_load("outcome_domain_registry.json"))


def muscle_target_ids(*, include_retired: bool = False) -> frozenset[str]:
    registry = _load("muscle_target_registry.json")
    entities = registry["entities"]
    if include_retired:
        entities = [*entities, *registry.get("retired_entities", [])]
    return frozenset(item["target_id"] for item in entities)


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
    domain_id = selection.get("domain_id")
    source = selection.get("target_source")
    revision = selection.get("revision")
    if not isinstance(domain_id, str) or not domain_id:
        raise TrainingError("Outcome Domain 缺少 domain_id")
    domain = outcome_domain(domain_id)
    if not isinstance(source, str) or source not in TARGET_SOURCES:
        raise TrainingError("Outcome Domain 目标来源不合法")
    if source == "unspecified" and domain_id != "unspecified":
        raise TrainingError("未指定目标不能绑定具体 Outcome Domain")
    if not (type(revision) is int and revision >= 1 or isinstance(revision, str) and revision.strip()):
        raise TrainingError("Outcome Domain 缺少有效版本")
    if not isinstance(selection.get("effective_from"), str):
        raise TrainingError("Outcome Domain 缺少有效时间")
    effective_from = timestamp(selection["effective_from"])
    end = selection.get("effective_to")
    effective_to = timestamp(end) if end is not None else None
    if effective_to and datetime.fromisoformat(effective_to) <= datetime.fromisoformat(effective_from):
        raise TrainingError("Outcome Domain 有效期顺序不合法")
    registry_version = _load("outcome_domain_registry.json")["registry_version"]
    if selection.get("registry_version", registry_version) != registry_version:
        raise TrainingError("Outcome Domain 注册表版本不受支持")
    if allow_numeric and (domain["domain_evidence_status"] != "supported_for_product_rule"
                          or domain["numeric_advice_scope"] != NUMERIC_PROGRESSION_SCOPE):
        raise TrainingError("该 Outcome Domain 尚无数值处方权限")
    return {
        "domain_id": domain_id,
        "target_source": source,
        "revision": revision,
        "effective_from": effective_from,
        "effective_to": effective_to,
        "domain_evidence_status": domain["domain_evidence_status"],
        "numeric_advice_scope": domain["numeric_advice_scope"],
        "registry_version": registry_version,
    }


def validate_plan_goals(plan: dict) -> dict:
    """Normalize only the supplied additions to the existing exercise plan."""
    result = {}
    if "outcome_selection" in plan:
        result["outcome_selection"] = validate_outcome_selection(plan["outcome_selection"])
    if "muscle_target_ids" in plan:
        targets = plan["muscle_target_ids"]
        if not isinstance(targets, list) or any(not isinstance(target, str) for target in targets):
            raise TrainingError("Muscle Target 必须提供稳定解剖 ID 列表")
        if set(targets) - muscle_target_ids() or len(targets) != len(set(targets)):
            raise TrainingError("Muscle Target 包含未登记或重复的解剖 ID")
        result["muscle_target_ids"] = list(targets)
    return result


def validate_scoped_goals(goals: dict | None) -> dict:
    """Validate a declaration for a session or template plan."""
    if goals is None:
        return {}
    if not isinstance(goals, dict) or set(goals) - set(OUTCOME_PLAN_FIELDS):
        raise TrainingError("场次目标只能包含独立的结局域和解剖目标字段")
    return validate_plan_goals(goals)


def session_plan_goals(session: dict) -> dict:
    """Resolve explicitly declared defaults from a frozen session plan."""
    plan = session.get("plan_snapshot") or {}
    return {**plan.get("template_goals", {}), **plan.get("session_goals", {})}


def progression_domain_refusal(context: dict, *, as_of: str | None) -> str | None:
    """An explicit goal can narrow the existing progression authority."""
    if "outcome_selection" not in context:
        return None  # Legacy plans retain their existing authority checks.
    try:
        selection = validate_outcome_selection(context["outcome_selection"])
        if as_of is None:
            return "outcome_effective_time_unknown"
        cutoff = datetime.fromisoformat(timestamp(as_of))
    except TrainingError:
        return "outcome_selection_invalid"
    end = selection["effective_to"]
    if cutoff < datetime.fromisoformat(selection["effective_from"]) or (
        end is not None and cutoff >= datetime.fromisoformat(end)
    ):
        return "outcome_selection_outside_effective_time"
    if (selection["domain_evidence_status"] != "supported_for_product_rule"
            or selection["numeric_advice_scope"] != NUMERIC_PROGRESSION_SCOPE):
        return "outcome_domain_numeric_use_unsupported"
    return None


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
