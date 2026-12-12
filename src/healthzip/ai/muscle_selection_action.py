"""Resolve a model's training observation against its supplied action and originals."""

from __future__ import annotations

from datetime import date

_FIELDS = frozenset(("action_ref", "kind", "record", "focus", "baseline", "candidate_ref", "reason", "alternative", "method"))
_REASON_READING = {
    "matched_difference": "可比实绩存在差异，今天可核对相同条件下是否重现。",
    "matched_stability": "所引可比实绩相近，继续记录可检验这一观察能否维持。",
    "restored_difference": "恢复计划位置后仍出现与此前同位置实绩的差异，单凭位置变化不足以解释，仍值得同条件复测。",
    "restored_reference": "恢复计划位置后，所引实绩回到较早同位置记录的水平。",
    "order_difference": "同一器械和设置有不同动作顺序的实绩，今天可核对原位置下的结果。",
    "limited_comparison": "既往记录仍有可比性限制，补齐执行条件后再判断。",
    "measure_on_plan": "沿用原安排并收集今天的实际记录，再判断是否有可比变化。",
    "existing_candidate": "本次已有可核对的单组候选，先检查作用组和适用条件，再决定是否确认。",
}
_PRIORITY_READING = {
    "test_unresolved_result": "先分清实绩差异会重现还是会消退，再决定是否继续专项核对。",
    "confirm_reference": "今天先复核这项可比参照，再用它看后续实绩。",
    "collect_missing_condition": "今天先取得可用于后续比较的记录。",
    "check_existing_candidate": "今天优先核对现有候选是否适用于计划中的作用组。",
}
_ALTERNATIVE_READING = {
    "already_repeated": "已有重复核对，这次可先作常规记录。",
    "returned_to_reference": "先随计划记录恢复后的表现能否维持。",
    "comparison_limited": "本次先记录执行条件，需要专项复测时再核对可比原组。",
    "still_open": "也值得核对，留作另一项观察。",
}


def _decision_bases(code, kind):
    if kind == "review_existing_candidate":
        priority = "check_existing_candidate"
    elif kind in {"record_missing_condition", "retain_plan"}:
        priority = "collect_missing_condition"
    elif code in {"matched_stability", "restored_reference"}:
        priority = "confirm_reference"
    else:
        priority = "test_unresolved_result"
    alternative = {"matched_stability": "already_repeated", "restored_reference": "returned_to_reference",
                   "limited_comparison": "comparison_limited", "measure_on_plan": "comparison_limited"}.get(code)
    return {"priority_bases": [priority], "alternative_bases": [alternative] if alternative else ["still_open"]}


def action_reason_methods(code, topics):
    if code in {"measure_on_plan", "existing_candidate"}:
        return [None]
    applicable = ({"order"} if code in {"order_difference", "restored_difference", "restored_reference"}
                  else {"specificity", "reliability"})
    return [ref for ref, topic in topics.items() if topic in applicable]


def observation_options(case, comparisons, records):
    """Offer coherent observation identities before the model chooses its priorities."""
    options = {}
    pretraining = case["entry"] == "pretraining"
    for ref, action in case["action_options"].items():
        if pretraining and action.get("applicability") != "included_in_current_plan":
            continue
        fields = [action.get("result_field") or "reps", "rir", "exercise_position"]

        def add(reason, kind, focus, baseline, candidate=None):
            if action.get("applicability") == "observed_action_only":
                kind = "record_missing_condition"
            key = f"V{len(options) + 1}"
            options[key] = {"action_ref": ref, "kind": kind, "focus": focus, "baseline": baseline,
                            "record": [*fields, "equipment", "settings"] if focus == "conditions" else fields,
                            "candidate_ref": candidate, "reason": {key: reason[key] for key in ("code", "comparison")},
                            "method": reason["method_options"][0]}
            if pretraining:
                options[key].update(_decision_bases(reason["code"], kind))

        def latest(members):
            from .muscle_judgment import _actual_order

            ordered = sorted(members, key=lambda original: _actual_order(records[original]))
            if not ordered or (len(ordered) > 1 and _actual_order(records[ordered[-2]]) == _actual_order(records[ordered[-1]])):
                return None
            return ordered[-1]

        for reason in action["reason_options"]:
            code = reason["code"]
            points = comparisons.get(reason["comparison"], ())
            baseline = latest(original for original in action["baseline_options"] if original in points)
            if code == "measure_on_plan":
                add(reason, "retain_plan", "conditions", None)
            elif code == "existing_candidate":
                for candidate, data in case["numeric_options"].items():
                    if data["action"] == ref:
                        add(reason, "review_existing_candidate", "repeatability", latest(action["baseline_options"]),
                            candidate)
            elif code == "limited_comparison" or baseline is None:
                add(reason, "record_missing_condition", "conditions", baseline)
            elif code in {"restored_difference", "restored_reference", "order_difference"}:
                baseline = latest(original for original in action["order_baseline_options"] if original in points)
                if baseline:
                    add(reason, "repeat_original_conditions", "order", baseline)
            else:
                add(reason, "repeat_original_conditions", "repeatability", baseline)
                if pretraining and code == "matched_difference":
                    add(reason, "record_missing_condition", "effort", baseline)
    return options


def selected_observation(choice, options, *, pretraining):
    fields = {"choice", "alternative"}
    if pretraining:
        fields.update(("priority_basis", "alternative_basis"))
    if not isinstance(choice, dict) or choice.keys() != fields:
        return None
    ref, alternate_ref = choice["choice"], choice["alternative"]
    if not isinstance(ref, str) or ref not in options:
        return None
    selected = options[ref]
    if pretraining and choice["priority_basis"] not in selected["priority_bases"]:
        return None
    alternative, alternate = None, None
    if alternate_ref is not None:
        if not isinstance(alternate_ref, str) or alternate_ref not in options:
            return None
        alternate = options[alternate_ref]
        alternative = {"action_ref": alternate["action_ref"], **alternate["reason"]}
    if pretraining and choice["alternative_basis"] not in (alternate["alternative_bases"] if alternate else [None]):
        return None
    return {key: value for key, value in selected.items() if key in _FIELDS} | {"alternative": alternative}


def observation_decision_reading(observe, options, companions):
    """Render the model's verified priorities alongside the existing local evidence."""
    decision = {"priority_basis": observe["priority_basis"], "priority_reason": _PRIORITY_READING[observe["priority_basis"]]}
    if alternate := observe["alternative"]:
        basis = observe["alternative_basis"]
        method = options[alternate]["method"]
        decision.update(alternative_basis=basis, alternative_reason=_ALTERNATIVE_READING[basis],
                        alternative_sources=companions[method] if method else [])
    return decision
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
        "同条件复测重现所引训练实绩的表现。",
        "同条件复测出现与所引训练实绩不同的表现。",
    ),
    "conditions": (
        "沿用可核对的器械和设置，补记仍缺失的动作条件。",
        "补记实际器械、设置及执行条件。",
        "补齐条件后，可比记录仍支持先前的表现判断。",
        "条件相符的记录出现与先前判断不一致的表现。",
    ),
}
_RESULT_CHECK = {
    "matched_difference": ("保持相同器械、设置和组位时，再次出现近期实绩差异。",
                           "条件一致时，表现回到较早记录的水平。"),
    "restored_difference": ("保持原位置和可比条件时，再次出现近期实绩差异。",
                            "保持原位置和可比条件时，表现回到较早记录的水平。"),
    "restored_reference": ("继续以原位置和可比条件训练，仍达到较早记录的水平。",
                           "继续以原位置训练时，实绩再次出现差异。"),
    "measure_on_plan": ("补齐条件后，后续训练能与这次在同器械和组位比较。",
                        "后续仍缺少关键条件或使用不同器械，无法判断差异是否重现。"),
}
_ACTION_INTRO = {
    "retain_plan": "按本次计划完成该动作。",
    "record_missing_condition": "完成计划内的动作，并补齐这次的实际记录。",
    "review_existing_candidate": "核对这个组已有的候选和适用条件，确认后再执行。",
}


def _reason(option, chosen):
    return next((row for row in option["reason_options"]
                 if (row["code"], row["comparison"]) == (chosen["code"], chosen["comparison"])), None)


def _evidence_refs(reason, choices):
    if reason is None or reason["comparison"] is None:
        return []
    refs = reason.get("originals") or choices[reason["comparison"]]
    return list(refs) if len(refs) <= 8 else [refs[0], *refs[-7:]]


def selection_action(observe, records, actions, candidates, *, options, choices, methods, companions, entry):
    """Project a selected observation into the established signed action fields."""
    from .muscle_judgment import ACTION_TYPES, _action, _has_fields
    from .muscle_selection import _label, _reading

    if not isinstance(observe, dict) or observe.keys() != _FIELDS:
        return None
    ref, kind, focus, baseline = (observe[key] for key in ("action_ref", "kind", "focus", "baseline"))
    if not isinstance(ref, str) or ref not in actions or kind not in ACTION_TYPES:
        return None
    action = options[ref]
    pretraining = entry == "pretraining"
    if pretraining and action.get("applicability") != "included_in_current_plan":
        return None
    if not isinstance(focus, str) or focus not in action["focus_options"]:
        return None
    if baseline is not None:
        baseline_key = "order_baseline_options" if focus == "order" else "baseline_options"
        if baseline not in action.get(baseline_key, ()):
            return None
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

    reason_input, alternative_input, method = (observe[key] for key in ("reason", "alternative", "method"))
    if not _has_fields(reason_input, ("code", "comparison")) or not (reason := _reason(action, reason_input)):
        return None
    if method not in reason["method_options"]:
        return None
    if focus == "order" and (method is None or methods[method]["claims"][0]["topic"] != "order"):
        return None
    if (focus == "order" and baseline not in choices[reason["comparison"]]):
        return None
    competitor = None
    other = None
    if alternative_input is not None:
        if not _has_fields(alternative_input, ("action_ref", "code", "comparison")):
            return None
        other = alternative_input["action_ref"]
        if (not isinstance(other, str) or other == ref or other not in options
                or (pretraining and options[other].get("applicability") != "included_in_current_plan")
                or not (competitor := _reason(options[other], alternative_input))):
            return None
    elif pretraining and any(other_ref != ref and option.get("applicability") == "included_in_current_plan"
                             and any(item["comparison"] for item in option["reason_options"])
                             for other_ref, option in options.items()):
        return None

    repeat, observation, support, weaken = _OBSERVATIONS[focus]
    support, weaken = _RESULT_CHECK.get(reason["code"], (support, weaken))
    if kind == "repeat_original_conditions":
        condition = repeat
    elif focus == "order" and kind == "record_missing_condition":
        condition = repeat + observation
    else:
        condition = _ACTION_INTRO[kind] + observation
    if actions[ref].get("applicability") == "observed_action_only":
        condition = "尚未选择当前计划，先确认后续是否安排该动作及当日状态；历史负荷仅作为核对记录。"
        if focus == "order":
            condition += "若后续计划安排该动作、当日状态适合且计划允许，可按参照原组的动作顺序复测。"
    elif entry == "month":
        condition = ("训练当天状态接近平常、无相关不适且热身无明显异常，并且计划允许时，"
                     + condition.removeprefix("在计划允许时"))
    fields = observe["record"]
    if focus == "order" and isinstance(fields, list) and "exercise_position" not in fields:
        fields = [*fields, "exercise_position"]
    if focus in {"order", "effort"} and isinstance(fields, list) and not {"rir", "rpe"}.intersection(fields):
        fields = [*fields, "rir"]
    result = {"action_ref": ref, "kind": kind, "condition": condition, "record": fields,
              "would_support": support, "would_weaken": weaken, "candidate_ref": observe["candidate_ref"]}
    if not _action(result, actions, candidates, ()):
        return None

    def reading(selected, refs):
        text = _REASON_READING[selected["code"]]
        points = [part for item in refs if (part := _reading(records[item]))]
        if points:
            text += "所引实绩为" + "、".join(points) + "。"
        return text

    refs = _evidence_refs(reason, choices)
    context = {"focus":focus, "reason": reading(reason, refs), "reason_records": refs,
               "reason_sources": companions[method] if method else []}
    if competitor:
        other_refs = _evidence_refs(competitor, choices)
        alternate = _label(actions[other])
        context.update(alternative=f"备选为{alternate}。{reading(competitor, other_refs)}",
                       alternative_action_ref=other, alternative_records=other_refs)
    return result, context
