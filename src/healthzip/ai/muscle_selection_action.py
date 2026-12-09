"""Resolve a model's training observation against its supplied action and originals."""

from __future__ import annotations

from datetime import date

_FIELDS = frozenset(("action_ref", "kind", "record", "focus", "baseline", "candidate_ref"))
_OBSERVATIONS = {
    "order": (
        "在计划允许时按参照原组的动作顺序复测，沿用相同器械和设置。",
        "记录实际动作顺序、器械条件与表现。",
        "恢复原顺序后，表现更接近先前可比训练的记录。",
        "重现原顺序时，仍出现最近的表现差异。",
    ),
    "effort": (
        "在相同器械和组位复测，记录实际表现与用力程度。",
        "记录实际表现与用力程度。",
        "用力程度相近时，仍观察到同方向的表现变化。",
        "用力程度相近时，先前的表现差异没有重现。",
    ),
    "repeatability": (
        "沿用可比记录中的器械、设置、组位和执行方式复测。",
        "记录相同执行条件下的实际表现。",
        "同条件复测重现先前裁决所依据的表现。",
        "同条件复测出现与先前裁决不一致的表现。",
    ),
    "conditions": (
        "沿用可核对的器械和设置，补记仍缺失的动作条件。",
        "补记实际器械、设置及执行条件。",
        "补齐条件后，可比记录仍支持先前的表现判断。",
        "条件相符的记录出现与先前判断不一致的表现。",
    ),
}
_ACTION_INTRO = {
    "retain_plan": "按本次计划完成该动作。",
    "record_missing_condition": "完成计划内的动作，并补齐这次的实际记录。",
    "review_existing_candidate": "核对这个组已有的候选和适用条件，确认后再执行。",
}


def selection_action(observe, records, actions, candidates):
    """Project a selected observation into the established signed action fields."""
    from .muscle_judgment import ACTION_TYPES, _action

    if not isinstance(observe, dict) or observe.keys() != _FIELDS:
        return None
    ref, kind, focus, baseline = (observe[key] for key in ("action_ref", "kind", "focus", "baseline"))
    if not isinstance(ref, str) or ref not in actions or kind not in ACTION_TYPES:
        return None
    if not isinstance(focus, str) or focus not in _OBSERVATIONS:
        return None
    if baseline is not None:
        original = records.get(baseline) if isinstance(baseline, str) else None
        exercise = actions[ref].get("exercise_id")
        if (not original or not exercise or original.get("exercise_id") != exercise
                or original.get("record_kind") == "body" or original.get("comparison_eligible") is not True):
            return None
        day = original.get("date")
        try:
            if date.fromisoformat(day).isoformat() != day:
                return None
        except (TypeError, ValueError):
            return None
        if focus == "order" and type(original.get("exercise_position")) is not int:
            return None
    elif focus == "order":
        return None

    repeat, observation, support, weaken = _OBSERVATIONS[focus]
    if kind == "repeat_original_conditions":
        condition = repeat
    elif focus == "order" and kind == "record_missing_condition":
        condition = repeat + observation
    else:
        condition = _ACTION_INTRO[kind] + observation
    fields = observe["record"]
    if focus == "order" and isinstance(fields, list) and "exercise_position" not in fields:
        fields = [*fields, "exercise_position"]
    if focus in {"order", "effort"} and isinstance(fields, list) and not {"rir", "rpe"}.intersection(fields):
        fields = [*fields, "rir"]
    result = {"action_ref": ref, "kind": kind, "condition": condition, "record": fields,
              "would_support": support, "would_weaken": weaken, "candidate_ref": observe["candidate_ref"]}
    return result if _action(result, actions, candidates, ()) else None
