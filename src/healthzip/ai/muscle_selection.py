"""Resolve model-selected comparisons into the existing frozen judgment format."""

from .muscle_body_selection import resolve_body_selection
from .muscle_change import CHANGE_BASES, direction_change
from .muscle_judgment import (
    _condition_signature,
    _descriptively_stable,
    _has_fields,
    _number,
    _public_names,
    _refs,
    _text,
    _validation,
)
from .muscle_selection_action import (
    observation_decision_reading,
    selected_observation,
    selection_action,
)
from .muscle_synthesis import assign_task_roles, target_assessment

_KEYS = ("evidence", "recent", "transition", "change", "sensitivity", "direction", "confidence", "judgment_scope",
         "observe")
_EVIDENCE_KEYS = ("comparison", "pattern", "weight", "method")
_PATTERN_TEXT = {
    "up": "末次实绩高于首次", "down": "末次实绩低于首次",
    "continuous_up": "所引各训练日实绩连续上升", "continuous_down": "所引各训练日实绩连续下降",
    "steady": "多日实绩维持在相近水平", "mixed": "所引训练日实绩有升有降",
    "incomparable": "各实绩只适合按原条件分别核对",
}
_WEIGHT_TEXT = {"representative": "这是事先指定的代表动作", "matched": "这些记录的已知比较条件一致",
                "order": "实际动作顺序发生变化，值得在原顺序复测",
                "load": "所引实绩的负荷有变化，须按实际负荷分别查看",
                "equipment": "器械或设置有变化，跨条件差异的解释有限",
                "effort": "记录的努力程度有变化，解释需考虑这一差异",
                "limited": "这段记录只支持有限范围的观察"}
_METHOD_TEXT = {
    "specificity": "先对齐动作和实际执行条件，再比较训练实绩。",
    "representation": "核对动作与已声明目标的关系，判断限定在有记录的任务。",
    "order": "动作顺序与训练协议影响比较条件，个人出现变化的原因仍需复测。",
    "effort": "已记录的主观努力有测量局限，可为可比性提供背景。",
    "reliability": "复测依据受任务和测量协议限制。",
    "volume": "组数和任务结局有不同的计算口径。",
    "sleep": "睡眠作为训练前背景，解释受研究对象和测量条件限制。",
    "missingness": "覆盖和缺失可能改变对所见轨迹的解释。",
}
_WEIGHT_TOPICS = {
    "representative": {"specificity", "representation"}, "matched": {"specificity", "reliability", "effort"},
    "order": {"order"}, "equipment": {"specificity", "representation"}, "load": {"specificity", "reliability"},
    "effort": {"effort"},
    "limited": set(_METHOD_TEXT),
}
_DIRECTION_SUPPORT = {
    "improving": {"up", "continuous_up"},
    "declining": {"down", "continuous_down"},
    "stable": {"steady"},
}
_MEASURE_LABELS = {"reps": "次", "repetitions": "次", "s": "秒", "sec": "秒", "seconds": "秒",
                   "m": "米", "meter": "米", "meters": "米"}


def _label(row):
    name = _public_names()[0].get(row.get("exercise_id"))
    return name if _text(name, ()) else "该动作"


def _varies(rows, field):
    present = [row[field] for row in rows if row.get(field) is not None]
    return bool(present) and any(value != present[0] for value in present[1:])


_CONDITION_FIELDS = ("mode", "unit", "load", "load_unit", "load_basis", "normalized_load", "normalized_unit",
                     "set_position", "exercise_position", "prior_completed_work_sets", "rir", "rir_interval",
                     "rpe", "rpe_scale", "rest_seconds")


def _same_conditions(rows):
    signature = _condition_signature(rows[0])
    return (bool(signature) and all(_condition_signature(row) == signature for row in rows)
            and not any(_varies(rows, field) for field in _CONDITION_FIELDS)
            and not any(row.get("set_position") is None for row in rows))


def order_only_contrast(before, shifted):
    """Check that restoring the order is an interpretable observation."""
    order = {"exercise_position", "prior_completed_work_sets"}
    return (before.get("series_id") == shifted.get("series_id")
            and before.get("session_id") != shifted.get("session_id")
            and _condition_signature(before) == _condition_signature(shifted)
            and before.get("exercise_position") != shifted.get("exercise_position")
            and all(before.get(key) == shifted.get(key) for key in _CONDITION_FIELDS if key not in order))


def _observations(rows):
    """Select one original per local date, preserving the order of distinct sessions."""
    days = {}
    for row in rows:
        if row.get("date") and row.get("session_id") and row.get("comparison_eligible") and _number(row.get("value")):
            days.setdefault(row["date"], row)
    observations = [days[day] for day in sorted(days)]
    if len({row["session_id"] for row in observations}) != len(observations):
        return []
    return observations


class InvalidComparison(ValueError):
    """An assertion about a particular set of frozen originals failed."""

    def __init__(self, comparison, assertion, rows, allowed):
        super().__init__("assertion_conflicts_with_original_sets")
        self.receipt = {
            "comparison": comparison,
            "assertion": assertion,
            "allowed_patterns": allowed,
            "originals": [{key: row.get(key) for key in ("id", "revision", "date", "value", "unit")} for row in rows],
        }


def _pattern_matches(pattern, rows, observed, matched):
    single_series = len({row.get("series_id") for row in rows}) == 1
    if pattern == "incomparable":
        few_equal = len(observed) == 2 and observed[0]["value"] == observed[-1]["value"]
        return len(observed) < 2 or not single_series or not matched or few_equal
    if (len(observed) < 2 or not single_series or not observed[0].get("series_id")
            or len({(row.get("mode"), row.get("unit")) for row in observed}) != 1):
        return False
    values = [row["value"] for row in observed]
    if pattern == "up":
        return values[-1] > values[0]
    if pattern == "down":
        return values[-1] < values[0]
    if pattern in ("mixed", "continuous_up", "continuous_down"):
        if len(values) < 3:
            return False
        changes = [current - previous for previous, current in zip(values, values[1:])]
        if pattern == "continuous_up":
            return matched and min(changes) > 0
        if pattern == "continuous_down":
            return matched and max(changes) < 0
        return min(changes) < 0 < max(changes)
    same_day = {row["date"]: [row] for row in observed}
    return pattern == "steady" and matched and _descriptively_stable(same_day)


def _weight_matches(weight, rows, matched):
    if weight == "representative":
        return any(row.get("is_reference") is True for row in rows)
    if weight == "matched":
        return matched
    if weight == "order":
        return selection_order_focus_available(rows)
    if weight == "effort":
        return any(_varies(rows, field) for field in ("rir", "rir_interval", "rpe"))
    if weight == "equipment":
        identifiers = {_condition_signature(row) for row in rows} - {None}
        return len(identifiers) >= 2
    if weight == "load":
        return any(_varies(rows, field) for field in ("load", "load_unit", "load_basis", "normalized_load"))
    return weight == "limited"


def selection_order_focus_available(rows):
    eligible = [row for row in rows if row.get("comparison_eligible") is True]
    return _varies(eligible, "exercise_position") or _varies(eligible, "prior_completed_work_sets")


def selection_weight_options(rows):
    observed = _observations(rows)
    matched = len(observed) >= 2 and all(row.get("comparison_eligible") for row in rows) and _same_conditions(rows)
    return {"matched": matched, "weights": [key for key in _WEIGHT_TEXT if _weight_matches(key, rows, matched)],
            "patterns": [key for key in _PATTERN_TEXT if _pattern_matches(key, rows, observed, matched)]}


def evidence_weights_topic(weight):
    return _WEIGHT_TOPICS[weight]


def _sample_refs(refs, cap):
    if len(refs) <= cap:
        return list(refs)
    return [refs[index * (len(refs) - 1) // (cap - 1)] for index in range(cap)]


def _evidence(item, choices, comparisons, records, methods, companions):
    if not _has_fields(item, _EVIDENCE_KEYS):
        return None
    comparison, pattern, weight, method = (item[key] for key in _EVIDENCE_KEYS)
    if (comparison not in choices or pattern not in _PATTERN_TEXT
            or weight not in _WEIGHT_TEXT or method not in methods):
        return None
    topic = methods[method]["claims"][0]["topic"]
    if topic not in evidence_weights_topic(weight):
        return None
    refs = choices[comparison]
    rows = [records[ref] for ref in refs]
    if not rows or len({row.get("exercise_id") for row in rows}) != 1 or not rows[0].get("exercise_id"):
        return None
    options = selection_weight_options(rows)
    matched = options["matched"]
    # Enforce the same selectable scope as the outbound schema even when a
    # provider accepts an unconstrained JSON object.
    allowed = comparisons[comparison]["pattern_options"]
    if pattern not in allowed or pattern not in options["patterns"]:
        raise InvalidComparison(comparison, pattern, rows, allowed)
    if weight not in options["weights"] or weight not in comparisons[comparison]["weight_options"]:
        return None
    observed = _observations(rows)
    points = observed if pattern != "incomparable" else rows
    proof = _comparison_receipt(pattern, comparisons[comparison]["scope"], points)
    text = f"{_label(rows[0])}，{_PATTERN_TEXT[pattern]}。{_WEIGHT_TEXT[weight]}。"
    return {"pattern": pattern, "matched": matched, "weight": weight, "points": list(refs),
            "proof": proof, "statement": {"text": text, "records": _sample_refs(refs, 12), "sources": companions[method]}}


def _comparison_receipt(pattern, scope, rows):
    identity = ("id", "revision", "source_event_id", "date", "session_id", "value", "unit", "mode", "load",
                "load_unit", "load_basis", "normalized_load", "normalized_unit", "set_position",
                "exercise_position", "prior_completed_work_sets", "condition", "rir", "rir_interval",
                "rpe", "rpe_scale", "rest_seconds")
    return {"pattern": pattern, "scope": scope, "exercise_id": rows[0]["exercise_id"],
            "originals": [{key: row.get(key) for key in identity} for row in rows]}


def _observed_conditions(rows):
    notes = []
    rir = [row.get("rir") for row in rows]
    rest = [row.get("rest_seconds") for row in rows]
    if any(value is None for value in rir):
        notes.append("部分或全部实绩的实际 RIR 未记录")
    elif len(set(rir)) == 1:
        notes.append(f"所引实绩的实际 RIR 均为 {rir[0]:g}")
    if any(value is None for value in rest):
        notes.append("部分或全部休息时长未知")
    elif len(set(rest)) == 1:
        notes.append(f"所引实绩的休息时长均为 {rest[0]:g} 秒")
    return "。".join(notes) + "。" if notes else ""


def _recent_statement(aliases, recent, records):
    if not _refs(aliases, recent, required=bool(recent)):
        raise ValueError("selection_recent_records")
    if not aliases:
        return None
    names = "、".join(dict.fromkeys(_label(records[ref]) for ref in aliases))
    return {"text": f"这一段实际记录涉及{names}。具体组次和条件可在原组核对。",
            "records": aliases, "sources": []}


def selection_month_turns(comparisons):
    turns = {}
    for option in comparisons.values():
        for turn in option.get("turning_points", ()):
            turns.setdefault((turn["kind"], *turn["points"]), turn)
    return list(turns.values())


def _transition_statement(transition, records, kind, suggested):
    if transition is None:
        if suggested:
            raise ValueError("selection_month_turning_point_required")
        return None
    if suggested and transition not in suggested:
        raise ValueError("selection_month_turning_point_not_in_primary")
    if (kind != "month" or not _has_fields(transition, ("points", "kind"))
            or transition["kind"] not in ("peak", "trough")
            or not _refs(transition["points"], records, limit=3) or len(transition["points"]) != 3):
        raise ValueError("selection_transition")
    points = transition["points"]
    rows = [records[ref] for ref in points]
    dates = [row.get("date") or "" for row in rows]
    if not dates[0] < dates[1] < dates[2] or not _same_conditions(rows):
        raise ValueError("selection_transition_dates_or_conditions")
    description = "先升后降" if transition["kind"] == "peak" else "先降后升"
    return {"text": f"{_label(rows[0])}在本月所引的可比实绩中{description}。", "records": points, "sources": []}


def _restored_order_evidence(ref, records):
    """Find local originals on either side of a real order change and return."""
    current = records[ref]
    position = current.get("exercise_position")
    if position is None or not current.get("comparison_eligible"):
        return None
    rows = sorted(((alias, row) for alias, row in records.items()
                   if row.get("date") and row["date"] < current["date"] and row.get("comparison_eligible")
                   and row.get("exercise_id") == current.get("exercise_id")
                   and _condition_signature(row) == _condition_signature(current)
                   and row.get("exercise_position") is not None),
                  key=lambda item: item[1]["date"])
    shifted = next(((alias, row) for alias, row in reversed(rows) if row["exercise_position"] != position), None)
    if shifted is None:
        return None
    for alias, earlier in reversed(rows):
        if (earlier["date"] < shifted[1]["date"] and _same_conditions([earlier, current])
                and order_only_contrast(earlier, shifted[1])):
            if all(_number(row.get("value")) for row in (earlier, shifted[1], current)):
                return [alias, shifted[0], ref]
    return None


def _change_statement(change, prior, records, new_aliases, summary, direction, confidence, scope, exercise_ids):
    if change is None:
        return None
    if (not prior or not _has_fields(change, ("basis", "original")) or change["basis"] not in CHANGE_BASES):
        raise ValueError("selection_change")
    ref, basis = change["original"], change["basis"]
    refs = [ref] if ref else summary["records"]
    if new_aliases:
        if ref not in new_aliases:
            raise ValueError("selection_change_original")
        if basis == "new_observations":
            text = "本次判断纳入新增或更正的这组实绩。"
        elif basis in ("condition_explanation_weakened", "condition_explanation_supported"):
            refs = _restored_order_evidence(ref, records)
            if not refs:
                raise ValueError("selection_change_order_evidence")
            initial, shifted, current = (records[alias]["value"] for alias in refs)
            matches = initial == current
            if initial == shifted or matches != (basis == "condition_explanation_supported"):
                raise ValueError("selection_change_order_pattern")
            text = ("恢复原顺序后，所引实绩回到原水平。顺序值得继续观察。" if matches else
                    "恢复原顺序后，所引实绩仍与原水平不同。仅凭顺序难以解释这次差异。")
        else:
            raise ValueError("selection_change_basis")
    elif ref is not None:
        raise ValueError("selection_change_original_not_new")
    elif prior.get("withdrawn_inputs") and basis == "revised_coverage":
        text = "更正或撤回改变了可用记录的覆盖，以下为当前仍有效的依据。"
    elif basis == "different_window":
        text = "按本次观察窗口重新核对已知实绩。"
    else:
        raise ValueError("selection_change_basis")
    return {**direction_change(prior, direction, confidence, scope=scope, exercise_ids=exercise_ids), "model_basis": basis,
            "statement": {"text": text, "records": refs, "sources": []}}


def _local_reading(result, records, response, observation):
    """Attach original values only after all model-selected evidence passes the gate."""
    exception = next(iter(result["counterevidence"]), None)
    groups = [*result["support"], *result["context_evidence"], *result["counterevidence"]]
    selected = response["evidence"]
    selected_comparisons = [selected["primary"], *selected["secondary"]]
    if selected["exception"]:
        selected_comparisons.append(selected["exception"])
    for statement, item in zip(groups, selected_comparisons, strict=True):
        rows = result["verified_comparisons"][item["comparison"]]["originals"]
        statement["text"] += _observed_conditions(rows)
        if statement is exception:
            weight = response["evidence"]["exception"]["weight"]
            if note := _condition_reading([records[ref] for ref in statement["records"]], weight):
                statement["text"] += note
                continue
        readings = [_reading(rows[0]), _reading(rows[-1])]
        if all(readings) and readings[0] != readings[1]:
            statement["text"] += f"原组对照为{readings[0]}和{readings[1]}。"
    # The user-facing summary uses the same rendered observation as the
    # support panel and Markdown. The model's role is the choice of evidence.
    result["summary"]["text"] = result["support"][0]["text"]
    if exception:
        result["summary"]["text"] += "另有反向或条件受限的实绩，见反证。"
    if result.get("recent"):
        recent = result["recent"]
        facts = [f"{_label(row)} {reading}" for ref in recent["records"] if (reading := _reading(row := records[ref]))]
        if facts:
            recent["text"] = "所引实绩为" + "、".join(facts) + "。"
    if transition := result.get("transition"):
        readings = [_reading(records[ref]) for ref in transition["records"]]
        if all(readings):
            transition["text"] += "所引实绩依次是" + "、".join(readings) + "。"
    if change := result.get("change"):
        if original := (response.get("change") or {}).get("original"):
            row = records[original]
            if reading := _reading(row):
                change["statement"]["text"] += f"新增或更正的参照为{_label(row)} {reading}。"
    if baseline := observation["baseline"]:
        original = records[baseline]
        result["personal_refs"][baseline] = original
        result["next_step"]["baseline_record_ref"] = baseline
        sentence = f"参照 {original['date']} 的实际训练。"
        position = original.get("exercise_position")
        if observation["focus"] == "order" and type(position) is int and position >= 0:
            sentence = f"参照 {original['date']} 的实际动作顺序，当时排在第 {position + 1} 项。"
        result["next_step"]["condition"] += sentence


def _condition_reading(rows, weight):
    if weight == "load":
        sequence = []
        conditions = []
        for row in rows:
            position, load, unit = row.get("exercise_position"), row.get("load"), row.get("load_unit")
            if type(position) is int and _number(load) and unit in {"kg", "lb"} and (actual := _reading(row)):
                conditions.append((position, (load, unit)))
                sequence.append(f"第 {position + 1} 项，{load:g} {unit}，{actual}")
        if not sequence:
            return None
        paired_change = any(left[0] != right[0] and left[1] != right[1]
                            for left, right in zip(conditions, conditions[1:]))
        prefix = "所引原组的负荷与动作顺序同时改变。" if paired_change else ""
        return prefix + "实际记录为" + "、".join(sequence) + "。"
    if weight not in {"order", "equipment"}:
        return None
    groups = {}
    for row in rows:
        reading = _reading(row)
        if weight == "order":
            position, preceding = row.get("exercise_position"), row.get("prior_completed_work_sets")
            key = (position, preceding) if type(position) is int and position >= 0 else None
        else:
            key = _condition_signature(row)
        if key is not None and reading:
            groups.setdefault(key, []).append(reading)
    if len(groups) < 2:
        return None
    views = []
    for index, (key, readings) in enumerate(groups.items(), 1):
        if weight == "order":
            label = f"排在第 {key[0] + 1} 项"
            if type(key[1]) is int and key[1] >= 0:
                label += f"，此前已完成 {key[1]} 组"
        else:
            label = f"第 {index} 套器械与设置"
        observations = "、".join(dict.fromkeys((readings[0], readings[-1])))
        views.append(f"{label}时记录了{observations}")
    return "。".join(views) + "。"


def _reading(row):
    day, value, unit = row.get("date"), row.get("value"), row.get("unit")
    if day and _number(value) and unit in _MEASURE_LABELS:
        return f"{day} {value:g} {_MEASURE_LABELS[unit]}"
    return None


def _selected_evidence(raw, choices, comparisons, records, sources, companions, exception_weights):
    if not _has_fields(raw, ("primary", "secondary", "exception")) or not isinstance(raw["secondary"], list):
        raise ValueError("selection_evidence_roles")
    if len(raw["secondary"]) > 1:
        raise ValueError("selection_evidence_count")
    selected = [raw["primary"], *raw["secondary"]]
    if raw["exception"] is not None:
        selected.append(raw["exception"])
    evidence = {}
    for item in selected:
        choice = _evidence(item, choices, comparisons, records, sources, companions)
        if choice is None or item["comparison"] in evidence:
            raise ValueError("selection_invalid_or_repeated_comparison")
        evidence[item["comparison"]] = choice
    support = [evidence[item["comparison"]] for item in selected[:1 + len(raw["secondary"])]]
    counter = [evidence[raw["exception"]["comparison"]]] if raw["exception"] is not None else []
    if counter and counter[0]["weight"] not in exception_weights.get(raw["exception"]["comparison"], ()):
        raise ValueError("selection_exception_requires_applicable_conditions")
    supported_exercises = {records[item["points"][0]]["exercise_id"] for item in support}
    if len(supported_exercises) != len(support):
        raise ValueError("selection_secondary_requires_distinct_actions")
    if not counter and any({"order", "equipment", "load", "effort"}.intersection(
            selection_weight_options([records[ref] for ref in refs])["weights"]) for refs in choices.values()):
        raise ValueError("selection_unaddressed_changed_conditions")
    return evidence, support, counter


def resolve_selection(response, *, choices, comparisons, exception_weights, primary_options, action_options,
                      observation_options,
                      records, sources, actions, candidates, prior, excerpts, companions, kind, new_aliases,
                      recent_aliases, examined_actions=(), requires_synthesis=False, body_facts=None, judgment_options=None,
                      verdict_options=None):
    fields = (*_KEYS, *(("synthesis",) if requires_synthesis else ()),
              *(("body_relationships",) if body_facts else ()))
    if verdict_options:
        verdict_fields = ("verdict", *(key for key in fields if key not in {"direction", "judgment_scope", "synthesis"}))
        if not _has_fields(response, verdict_fields) or response["verdict"] not in verdict_options:
            return None
        response = {key: value for key, value in response.items() if key != "verdict"} | verdict_options[response["verdict"]]
    if not _has_fields(response, fields):
        return None
    if judgment_options:
        available = judgment_options.get(response["direction"], {}).get(response["judgment_scope"])
        if not available or (requires_synthesis and response["synthesis"] not in available):
            return None
    evidence, support, counter = _selected_evidence(response["evidence"], choices, comparisons, records, sources, companions,
                                                    exception_weights)
    primary = response["evidence"]["primary"]["comparison"]
    if primary not in primary_options:
        return None
    suggested = comparisons[primary].get("turning_points") if support[0]["pattern"] != "steady" else None
    if response["transition"] is not None and response["transition"] not in selection_month_turns(comparisons):
        return None
    if response["sensitivity"] not in evidence:
        return None
    direction = response["direction"]
    scope = response["judgment_scope"]
    # The model can explicitly limit its direction to the primary action. An
    # auxiliary observation still appears, with its own verified scope.
    context_evidence = support[1:] if scope == "single_action" else []
    if context_evidence:
        support = support[:1]
    if direction in ("improving", "declining", "stable"):
        if examined_actions and kind != "pretraining" and comparisons[primary].get("in_period_present") is False and any(
            row["period_records"] > 0 for row in examined_actions
            if row["exercise_id"] == support[0]["proof"]["exercise_id"]
        ):
            return None
        required = _DIRECTION_SUPPORT[direction]
        if support[0]["pattern"] not in required or not support[0]["matched"]:
            comparison = response["evidence"]["primary"]["comparison"]
            rows = [records[ref] for ref in choices[comparison]]
            raise InvalidComparison(comparison, direction, rows, comparisons[comparison]["pattern_options"])
        if any(not item["matched"] or item["pattern"] not in required | {"steady"} for item in support):
            return None
    lead = (support or counter)[0]["statement"]
    summary_refs = list(dict.fromkeys(ref for item in (support or counter) for ref in _sample_refs(item["points"], 3)))
    summary = {**lead, "records": summary_refs}
    if support and counter:
        summary["text"] += "仍需核对反向或条件不同的实绩。"
    adjustment = evidence[response["sensitivity"]]["statement"]
    sensitivity = {**adjustment, "text": "改变观察范围后，需要重新核对这项比较的证据和适用条件。"}
    methods_used = list(dict.fromkeys(ref for item in evidence.values() for ref in item["statement"]["sources"]))
    observation = selected_observation(response["observe"], observation_options, pretraining=kind == "pretraining")
    selected_action = selection_action(observation, records, actions, candidates, options=action_options,
                                       choices=choices, methods=sources, companions=companions, entry=kind,
                                       scoped_report=bool(examined_actions))
    if selected_action is None:
        return None
    action, context = selected_action
    supported = {records[ref]["exercise_id"] for item in support for ref in item["points"]
                 if records[ref].get("comparison_eligible")}
    if (scope in {"target_tasks", "task_class"} and not examined_actions and len(supported) != 2
            or scope == "single_action" and len(supported) != 1):
        return None
    primary_originals = support[0]["proof"]["originals"]
    assessment = target_assessment(examined_actions, scope=scope, direction=direction,
                                   primary_exercise=records[support[0]["points"][0]]["exercise_id"],
                                   primary_originals=primary_originals,
                                   synthesis=response.get("synthesis"), signed=True)
    scoped_ids = (assessment or {}).get("exercise_ids") or supported
    if scope == "task_class" and (not (assessment or {}).get("task_class") or not supported <= set(scoped_ids)):
        return None
    published = {"direction": direction, "confidence": response["confidence"], "judgment_scope": scope}
    published.update(summary=summary, support=[item["statement"] for item in support],
                  counterevidence=[item["statement"] for item in counter], sensitivity=sensitivity,
                  context_evidence=[item["statement"] for item in context_evidence],
                  methods=[{"source": ref, "text": _METHOD_TEXT[sources[ref]["claims"][0]["topic"]]} for ref in methods_used],
                  recent=_recent_statement(response["recent"], recent_aliases, records),
                  transition=_transition_statement(response["transition"], records, kind, suggested),
                  change=_change_statement(response["change"], prior, records, new_aliases, summary, direction, response["confidence"],
                                           scope, scoped_ids),
                  next_step=action)
    result = _validation(published, records=records, sources=sources, actions=actions, candidates=candidates, prior=prior,
                         excerpts=excerpts, companions=companions, kind=kind, new_aliases=new_aliases,
                         scope_exercise_ids=scoped_ids)
    if result is not None:
        if body_facts:
            result["body_relationships"] = resolve_body_selection(response["body_relationships"], body_facts)
        if assessment:
            result.update(target_assessment=assessment, scope_exercise_ids=sorted(scoped_ids),
                          examined_actions=assign_task_roles(examined_actions, assessment, direction))
        result["selection_comparisons"] = {ref: choice["points"] for ref, choice in evidence.items()}
        result["verified_comparisons"] = {ref: choice["proof"] for ref, choice in evidence.items()}
        if kind == "pretraining":
            decision = observation_decision_reading(response["observe"], observation_options, companions)
            context["reason"] = decision["priority_reason"] + context["reason"]
            if "alternative_reason" in decision:
                context["alternative"] += decision["alternative_reason"]
            context.update(decision)
        result["next_step"].update(context)
        for ref in dict.fromkeys((*context["reason_records"], *context.get("alternative_records", ()))):
            result["personal_refs"][ref] = records[ref]
        for ref in dict.fromkeys((*context["reason_sources"], *context.get("alternative_sources", ()))):
            if ref not in result["source_refs"]:
                result["source_refs"][ref] = sources[ref]
                result["methods"].append({"source": ref, "text": _METHOD_TEXT[sources[ref]["claims"][0]["topic"]]})
        _local_reading(result, records, response, observation)
    return result
