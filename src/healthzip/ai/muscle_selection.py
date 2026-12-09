"""Resolve model-selected comparisons into the existing frozen judgment format."""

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
from .muscle_selection_action import selection_action

_KEYS = ("evidence", "recent", "transition", "change", "sensitivity", "direction", "confidence",
         "observe")
_EVIDENCE_KEYS = ("comparison", "pattern", "weight", "method")
_PATTERN_TEXT = {"up": "较晚的实绩高于较早记录", "down": "较晚的实绩低于较早记录",
                 "steady": "多日实绩维持在相近水平", "mixed": "实绩在不同日期有升有降",
                 "incomparable": "这段记录缺少可直接对照的一致条件"}
_WEIGHT_TEXT = {"representative": "这是事先指定的代表动作", "matched": "这些记录的已知比较条件一致",
                "order": "实际动作顺序发生变化，值得在原顺序复测",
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
    "order": {"order"}, "equipment": {"specificity", "representation"}, "effort": {"effort"},
    "limited": set(_METHOD_TEXT),
}
_CHANGE_TEXT = {"unchanged": "新实绩仍与此前判断相符", "strengthened": "本次证据加强了此前的判断",
                "weakened": "本次证据降低了此前判断的把握", "reversed": "本次证据使判断方向改变",
                "incomparable": "新旧判断的证据目前难以直接比较"}
_DIRECTION_TEXT = {"improving": "倾向改善", "stable": "大致持平", "declining": "倾向退步", "indeterminate": "暂无法判定"}
_MEASURE_LABELS = {"reps": "次", "repetitions": "次", "s": "秒", "sec": "秒", "seconds": "秒",
                   "m": "米", "meter": "米", "meters": "米"}


def _label(row):
    name = _public_names()[0].get(row.get("exercise_id"))
    return name if _text(name, ()) else "该动作"


def _varies(rows, field):
    present = [row[field] for row in rows if row.get(field) is not None]
    return bool(present) and any(value != present[0] for value in present[1:])


def _same_conditions(rows):
    return (bool(_condition_signature(rows[0])) and
            all(_condition_signature(row) == _condition_signature(rows[0]) for row in rows) and
            not any(_varies(rows, field) for field in ("load", "load_unit", "set_position", "exercise_position",
                                                       "prior_completed_work_sets", "rir", "rir_interval", "rpe")))


def _observations(rows):
    """One representative value per dated exercise session, even with repeated groups."""
    days = {}
    for row in rows:
        if row.get("date") and row.get("session_id") and row.get("comparison_eligible") and _number(row.get("value")):
            days.setdefault(row["date"], row)
    observations = list(days.values())
    if len({row["session_id"] for row in observations}) != len(observations):
        return []
    return observations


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
    if pattern == "mixed":
        changes = [current - previous for previous, current in zip(values, values[1:])]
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


def _evidence(item, choices, records, methods, companions):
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
    if pattern not in options["patterns"] or weight not in options["weights"]:
        return None
    text = f"{_label(rows[0])}，{_PATTERN_TEXT[pattern]}。{_WEIGHT_TEXT[weight]}。"
    return {"pattern": pattern, "matched": matched, "weight": weight, "points": list(refs),
            "statement": {"text": text, "records": _sample_refs(refs, 12), "sources": companions[method]}}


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
    return {"text": f"{_label(rows[0])}在本月同条件记录中{description}。", "records": points, "sources": []}


def _change_statement(change, prior, records, new_aliases, summary, direction):
    if change is None:
        return None
    if not _has_fields(change, ("status", "original")) or change["status"] not in _CHANGE_TEXT:
        raise ValueError("selection_change")
    ref = change["original"]
    if (ref is not None and ref not in records) or (new_aliases and ref not in new_aliases):
        raise ValueError("selection_change_original")
    if ref is not None and not new_aliases:
        raise ValueError("selection_change_original_not_new")
    if not prior:
        raise ValueError("selection_change_without_prior")
    status = change["status"]
    text = _CHANGE_TEXT[status]
    if ref is None and status == "unchanged":
        text = "这次按当前时间范围重看实绩，方向与此前相同"
    if ref is None and not prior.get("withdrawn_inputs"):
        text += "。所引组均已出现在此前输入中"
    if prior.get("direction") in _DIRECTION_TEXT and direction in _DIRECTION_TEXT and prior["direction"] != direction:
        text += f"。此前为{_DIRECTION_TEXT[prior['direction']]}，本次为{_DIRECTION_TEXT[direction]}"
    return {"status": change["status"], "statement": {"text": text, "records": [ref] if ref else summary["records"],
                                                       "sources": []}}


def _local_reading(result, records, response):
    """Attach original values only after all model-selected evidence passes the gate."""
    exception = next(iter(result["counterevidence"]), None)
    groups = [*result["support"], *result["counterevidence"]]
    for statement in groups:
        if statement is exception:
            weight = response["evidence"]["exception"]["weight"]
            if note := _condition_reading([records[ref] for ref in statement["records"]], weight):
                statement["text"] += note
                continue
        first, last = (records[ref] for ref in (statement["records"][0], statement["records"][-1]))
        readings = [_reading(first), _reading(last)]
        if all(readings) and readings[0] != readings[1]:
            statement["text"] += f"原组对照为{readings[0]}和{readings[1]}。"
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
                change["statement"]["text"] += f"。新增或更正的参照为{_label(row)} {reading}。"
    if baseline := response["observe"]["baseline"]:
        original = records[baseline]
        result["personal_refs"][baseline] = original
        result["next_step"]["baseline_record_ref"] = baseline
        sentence = f"参照 {original['date']} 的实际训练。"
        position = original.get("exercise_position")
        if response["observe"]["focus"] == "order" and type(position) is int and position >= 0:
            sentence = f"参照 {original['date']} 的实际动作顺序，当时排在第 {position + 1} 项。"
        result["next_step"]["condition"] += sentence


def _condition_reading(rows, weight):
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


def _selected_evidence(raw, choices, records, sources, companions, exception_weights):
    if not _has_fields(raw, ("primary", "secondary", "exception")) or not isinstance(raw["secondary"], list):
        raise ValueError("selection_evidence_roles")
    if len(raw["secondary"]) > 1:
        raise ValueError("selection_evidence_count")
    selected = [raw["primary"], *raw["secondary"]]
    if raw["exception"] is not None:
        selected.append(raw["exception"])
    evidence = {}
    for item in selected:
        choice = _evidence(item, choices, records, sources, companions)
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
    if not counter and any({"order", "equipment", "effort"}.intersection(
            selection_weight_options([records[ref] for ref in refs])["weights"]) for refs in choices.values()):
        raise ValueError("selection_unaddressed_changed_conditions")
    return evidence, support, counter


def resolve_selection(response, *, choices, comparisons, exception_weights, primary_options, order_probes,
                      records, sources, actions, candidates, prior, excerpts, companions, kind, new_aliases,
                      recent_aliases):
    if not _has_fields(response, _KEYS):
        return None
    evidence, support, counter = _selected_evidence(response["evidence"], choices, records, sources, companions,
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
    if direction in ("improving", "declining", "stable"):
        required = {"improving": "up", "declining": "down", "stable": "steady"}[direction]
        if (support[0]["pattern"] != required or any(not item["matched"] or item["pattern"] not in (required, "steady")
                                                      for item in support)):
            return None
        if any(item["matched"] and item["pattern"] == required and item["weight"] != "limited" for item in counter):
            return None
    lead = (support or counter)[0]["statement"]
    summary_refs = list(dict.fromkeys(ref for item in (support or counter) for ref in _sample_refs(item["points"], 3)))
    summary = {**lead, "records": summary_refs}
    if support and counter:
        summary["text"] += "仍需核对反向或条件不同的实绩。"
    adjustment = evidence[response["sensitivity"]]["statement"]
    sensitivity = {**adjustment, "text": "改变观察范围后，需要重新核对这项比较的证据和适用条件。"}
    methods_used = list(dict.fromkeys(ref for item in evidence.values() for ref in item["statement"]["sources"]))
    action = selection_action(response["observe"], records, actions, candidates)
    if action is None:
        return None
    exception = response["evidence"]["exception"]
    if order_probes:
        if not exception or exception["weight"] != "order":
            return None
        probe = order_probes.get(exception["comparison"], {}).get(action["action_ref"])
        if (not probe or response["observe"]["focus"] != "order"
                or response["observe"]["baseline"] not in probe["baseline_options"]
                or (response["change"] or {}).get("original") != probe["new_original"]
                or probe["new_original"] not in response["recent"]):
            return None
    if response["observe"]["focus"] == "order":
        plan = actions[action["action_ref"]]
        exercise = plan.get("exercise_id")
        matching = [row for row in records.values() if row.get("exercise_id") == exercise]
        if kind == "pretraining":
            setup = _condition_signature(plan)
            if not setup or _condition_signature(records[response["observe"]["baseline"]]) != setup:
                return None
            matching = [row for row in matching if _condition_signature(row) == setup]
        if not selection_order_focus_available(matching):
            return None
    supported = {records[ref]["exercise_id"] for item in support for ref in item["points"]
                 if records[ref].get("comparison_eligible")}
    scope = "target_tasks" if len(supported) > 1 else "single_action" if supported else "insufficient"
    legacy = {"direction": direction, "confidence": response["confidence"], "judgment_scope": scope}
    legacy.update(summary=summary, support=[item["statement"] for item in support],
                  counterevidence=[item["statement"] for item in counter], sensitivity=sensitivity,
                  methods=[{"source": ref, "text": _METHOD_TEXT[sources[ref]["claims"][0]["topic"]]} for ref in methods_used],
                  recent=_recent_statement(response["recent"], recent_aliases, records),
                  transition=_transition_statement(response["transition"], records, kind, suggested),
                  change=_change_statement(response["change"], prior, records, new_aliases, summary, direction),
                  next_step=action)
    result = _validation(legacy, records=records, sources=sources, actions=actions, candidates=candidates, prior=prior,
                         excerpts=excerpts, companions=companions, kind=kind, new_aliases=new_aliases)
    if result is not None:
        result["selection_comparisons"] = {ref: choice["points"] for ref, choice in evidence.items()}
        _local_reading(result, records, response)
    return result
