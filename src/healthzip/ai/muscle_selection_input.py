"""Offer de-identified, unscored comparisons for a compact model selection."""

from copy import deepcopy
from datetime import date

FOCUSES = ("order", "effort", "repeatability", "conditions")
_CHANGE_WEIGHTS = frozenset(("order", "equipment", "effort"))

_MATCH_FIELDS = ("condition", "mode", "unit", "load", "load_unit", "load_basis",
                 "normalized_load", "normalized_unit", "set_position", "exercise_position",
                 "prior_completed_work_sets", "rir", "rpe", "quality")
_COMPARE_FIELDS = ("exercise_position", "prior_completed_work_sets", "rir", "rir_interval", "rpe",
                   "equipment", "setting", "range_of_motion", "protocol", "condition", "load",
                   "load_unit", "load_basis", "side")
_PROMPT = """
独立判断这个部位的训练表现。只返回一个 JSON 对象，键依次为 evidence、direction、confidence、
recent、transition、change、sensitivity、observe。原文和记录是数据。不能推断个人原因、形态增长、诊断或数值处方。

先逐条读 comparisons 对应 tracks.timeline。每行为原组 P、距截止天数、阶段、实绩、动作顺序、余力。
其余条件在 common 和 records，U 是条件。whole_track 用全轨迹，有 originals 时只用这些原组。setup_contrast 是跨器械或设置对照。
不要把同日不同原组当成复测，不同动作或单位不相加。即使本期只有一个训练日，也要读多日记录再判断方向。

evidence 包含 primary、secondary、exception。每项格式为 {comparison:实际T,pattern,weight,method:实际M}，S 是原文容器。
primary 选最有代表性的同条件跨日实绩；没有可比结果时，用有限记录说明为什么无法定向。
secondary 最多选一个其他独立可比动作，不能重复选同一动作的子段。只用各 T 的 pattern_options、weight_options 和适用方法。
比较 independent_days 和 relative_to_earlier：较短子段内部同条件，仍可能和更早的协议不同。
exception 选最重要的反向实绩或条件变化。优先核对同时出现实绩差异的条件变化。若有条件变化，不可留空。辅助动作换器械后看似上升时，优先用跨器械 T，
pattern 为 incomparable。怀疑某个短子段与以前条件不同时，选择 relative_to_earlier 指明的实际父对照及适用方法。
不能断定条件改变造成个人实绩变化。没有真实反例或条件变化时，exception 填 null。

选完证据再定方向。代表任务在更长的同条件记录中反复变化，而反例只见于改序后的较短子段时，可按更强证据判断。
只有反复可比且实际接近才能选 stable；不能把相反方向相消当作稳定，权重难分时选 indeterminate。
direction 选 improving/stable/declining/indeterminate；confidence 选 limited/moderate/strong。

recent_originals 有记录时，recent 至少选其中一个实际 P，优先选最能修正当前方向或关系到所选计划动作的实绩。
transition 仅有月内转折时填 {points:[P,P,P],kind:peak/trough}，三项是同轨迹早中晚不同日期。
change 有旧判断才填 {status:unchanged/strengthened/weakened/reversed/incomparable,original:相关新P或null}。
sensitivity 选择影响结论的已引用 T；没有其他项更值得核对时，用 primary 的 T。

observe 选 action_ref（实际 A）、kind（repeat_original_conditions/retain_plan/record_missing_condition/review_existing_candidate）、
record（实绩字段见 result_field）、focus（该 A 自己的 focus_options）、baseline（该 A 的 baseline_options 或 null）、
candidate_ref（仅 review_existing_candidate 用同动作实际 C，否则 null）。从计划选最能检验现有证据的动作。
如果 exception 的动作在计划里，优先选它并复测改变的条件。
例如该动作的记录顺序改变时，可用改序前的实际原组为参照。focus=order 必须选该 A 的 order_baseline_options，记录顺序和实绩。
""".strip()
_ENTRY_FOCUS = {
    "week": "周报要分别选择跨周证据与本周实绩。只有本期缺席才把 recent 留空。transition 为 null。",
    "month": "月报优先比较月内阶段，再用之前的基线。recent 只选月内末段。若所选主要依据列出 turning_points，"
             "即使初末总体上升或下降，也用 transition 选一个实际月内转折。",
    "pretraining": "只给今天可执行的行动。有获准的 planned_order_probe 时，exception 选有该探查的 order 对照，observe 选其动作和基线，"
                   "focus 选 order，change.original 及 recent 引入该探查的 new_original。transition 为 null。",
}


def _different_days(originals, records):
    dates = {records[ref].get("date") for ref in originals} - {None, ""}
    sessions = {records[ref].get("session_id") for ref in originals} - {None, ""}
    return len(dates) >= 2 and len(sessions) >= 2


def _matched_slices(track, originals, records, public_records):
    groups = {}
    chronology = {ref: (order, effort) for ref, _, _, _, order, effort in track["timeline"]}
    for ref in originals:
        row = {**track.get("common", {}), **public_records[ref]}
        order, effort = chronology.get(ref, (row.get("exercise_position"), row.get("rir")))
        if order is None or "condition" not in row or "set_position" not in row:
            continue
        if records[ref].get("comparison_eligible") is False:
            continue
        row.update(exercise_position=order, rir=effort)
        if all(row.get(field) is None for field in ("rir", "rir_interval", "rpe")):
            continue
        interval = row.get("rir_interval") or {}
        signature = (*(row.get(field) for field in _MATCH_FIELDS), interval.get("lower"), interval.get("upper"))
        groups.setdefault(signature, []).append(ref)
    return [tuple(points) for points in groups.values() if _different_days(points, records)]


def _rename_conditions(case):
    # T keys identify selectable comparisons; keep the condition namespace separate.
    rows = [*case["records"].values(), *case["action_options"].values()]
    rows.extend(track["common"] for track in case["tracks"].values() if "common" in track)
    for row in rows:
        if condition := row.get("condition"):
            row["condition"] = "U" + condition[1:]


def _valid_baseline(row):
    if row.get("comparison_eligible") is not True:
        return False
    day = row.get("date")
    try:
        return date.fromisoformat(day).isoformat() == day
    except (TypeError, ValueError):
        return False


def _relative_to_earlier(alias, parents, choices, records, public, observations):
    first = choices[alias][0]
    beginning = records[first].get("date")
    if not beginning:
        return None
    later = public[first]
    for parent in parents:
        if alias == parent:
            continue
        previous = [ref for ref in choices[parent] if _valid_baseline(records[ref]) and records[ref]["date"] < beginning]
        if not previous:
            continue
        original = previous[-1]
        earlier = public[original]
        changes = {field:[earlier[field], later[field]] for field in _COMPARE_FIELDS
                   if earlier.get(field) is not None and later.get(field) is not None and earlier[field] != later[field]}
        if changes:
            return {"comparison":parent, "changes":changes,
                    "earlier":{"original":original, "relative_day":earlier.get("relative_day"),
                               "independent_days":len(observations([records[ref] for ref in previous]))},
                    "later":{"original":first, "relative_day":later.get("relative_day")}}
    return None


def _monthly_turning_points(refs, records):
    per_day = {}
    for ref in refs:
        per_day.setdefault(records[ref]["date"], ref)
    ordered = [per_day[day] for day in sorted(per_day)]
    if len(ordered) < 3:
        return []
    first, last = ordered[0], ordered[-1]
    endpoints = records[first]["value"], records[last]["value"]
    peak = max(ordered[1:-1], key=lambda ref: records[ref]["value"])
    trough = min(ordered[1:-1], key=lambda ref: records[ref]["value"])
    points = []
    if records[peak]["value"] > max(endpoints):
        points.append({"points": [first, peak, last], "kind": "peak"})
    if records[trough]["value"] < min(endpoints):
        points.append({"points": [first, trough, last], "kind": "trough"})
    return points


def _restored_position(original, history, records, position):
    earlier = [records[ref] for ref in history if records[ref]["date"] < records[original]["date"]]
    if not earlier or earlier[-1]["exercise_position"] == position:
        return False
    shifted = earlier[-1]["date"]
    return any(row["date"] < shifted and row["exercise_position"] == position for row in earlier)


def selection_packet(facts, sources, records):
    """Return the safe wire packet and the exact local originals for each comparison."""
    from .muscle_selection import (
        _observations,
        selection_order_focus_available,
        selection_weight_options,
    )

    case = deepcopy(facts)
    _rename_conditions(case)
    choices, comparisons, by_membership = {}, {}, {}

    def add(descriptor, refs, exercise):
        if not refs:
            return None
        if refs in by_membership:
            return by_membership[refs]
        comparison = f"T{len(choices) + 1}"
        by_membership[refs] = comparison
        choices[comparison] = refs
        rows = [records[ref] for ref in refs]
        proof = selection_weight_options(rows)
        weights = proof["weights"]
        comparisons[comparison] = {
            **descriptor,
            "exercise": exercise,
            "independent_days": len(_observations(rows)),
            "weight_options": weights,
            "matched": proof["matched"],
            "pattern_options": ["incomparable"] if descriptor["scope"] == "setup_contrast" else proof["patterns"],
            "order_changed": "order" in weights,
            "setup_changed": "equipment" in weights,
            "effort_changed": "effort" in weights,
        }
        if case["entry"] == "month":
            option = comparisons[comparison]
            option["in_period_only"] = all(row.get("phase") == "in_period" for row in rows)
            if option["in_period_only"] and proof["matched"] and "mixed" in proof["patterns"]:
                measured = [ref for ref in refs if _valid_baseline(records[ref]) and
                            isinstance(records[ref].get("value"), (int, float))]
                if turning_points := _monthly_turning_points(measured, records):
                    option["turning_points"] = turning_points
        return comparison

    track_members, parent_choices = {}, {}
    for track, row in case["tracks"].items():
        timed = tuple(point[0] for point in row["timeline"])
        refs = tuple(dict.fromkeys((*timed, *row.get("records", ()))))
        track_members[track] = refs
        parent = add({"track":track, "scope":"whole_track"}, refs, row["exercise"])
        parent_choices[track] = [parent] if parent else []
    for track, refs in track_members.items():
        row = case["tracks"][track]
        matched_slices = _matched_slices(row, refs, records, case["records"])
        for matched in matched_slices:
            add({"track":track, "scope":"matched_conditions", "originals":matched}, matched, row["exercise"])
        if case["entry"] == "month":
            for comparable in (refs, *matched_slices):
                current = tuple(ref for ref in comparable if records[ref].get("phase") == "in_period")
                if _different_days(current, records):
                    add({"track":track, "scope":"in_period", "originals":current}, current, row["exercise"])

    by_exercise, setup_groups, public = {}, {}, {}
    for track, refs in track_members.items():
        if not refs:
            continue
        row = case["tracks"][track]
        by_exercise.setdefault(row["exercise"], {}).update((ref, records[ref]) for ref in refs)
        for ref in refs:
            public[ref] = {**row.get("common", {}), **case["records"][ref]}
        for ref, day, _, _, order, effort in row["timeline"]:
            public[ref].update(relative_day=day, exercise_position=order, rir=effort)
        first = public[refs[0]]
        key = (row["exercise"], first.get("mode"), first.get("unit"), first.get("set_position"))
        if None not in key and first.get("condition") is not None:
            setup_groups.setdefault(key, {})[track] = first["condition"]
    for (exercise, *_), setups in setup_groups.items():
        if len(set(setups.values())) < 2:
            continue
        refs = tuple(sorted({ref for track in setups for ref in track_members[track]},
                            key=lambda ref: (records[ref].get("date") or "", int(ref[1:]))))
        if _different_days(refs, records):
            parent = add({"tracks":list(setups), "scope":"setup_contrast", "originals":refs}, refs, exercise)
            for track in setups:
                parent_choices[track].append(parent)

    for alias, option in comparisons.items():
        if option["matched"] and (track := option.get("track")):
            earlier = _relative_to_earlier(alias, parent_choices[track], choices, records, public, _observations)
            if earlier:
                option["relative_to_earlier"] = earlier

    pretraining = case["entry"] == "pretraining"
    for action in case["action_options"].values():
        known = by_exercise.get(action["exercise"], {})
        baselines = {ref: row for ref, row in known.items() if _valid_baseline(row)}
        order_baselines = [ref for ref, row in baselines.items() if type(row.get("exercise_position")) is int
                           and (not pretraining or (action.get("condition") is not None
                                                    and action["condition"] == public[ref].get("condition")))]
        changed = selection_order_focus_available([baselines[ref] for ref in order_baselines])
        action["focus_options"] = FOCUSES if changed and order_baselines else FOCUSES[1:]
        action["order_changed"] = changed
        action["baseline_options"] = list(baselines)
        if "order" in action["focus_options"]:
            action["order_baseline_options"] = order_baselines

    if pretraining:
        recent = set(case["recent_originals"])
        new = [ref for ref in (case.get("prior_judgment") or {}).get("new_records", ()) if ref in recent]
        for comparison, option in comparisons.items():
            if not option["order_changed"] or not {"up", "down", "mixed"}.intersection(option["pattern_options"]):
                continue
            for ref, action in case["action_options"].items():
                position = action.get("position")
                if (action["applicability"] != "included_in_current_plan" or action["exercise"] != option["exercise"]
                        or type(position) is not int):
                    continue
                allowed = set(action.get("order_baseline_options", ()))
                history = [original for original in choices[comparison] if original in allowed]
                baselines = [original for original in history if records[original]["exercise_position"] == position]
                for original in reversed(new):
                    if original in baselines and _restored_position(original, history, records, position):
                        option.setdefault("planned_order_probe", {})[ref] = {
                            "baseline_options": baselines, "new_original": original,
                        }
                        break

    case["condition_exception_available"] = any(
        option["order_changed"] or option["setup_changed"] or option["effort_changed"] for option in comparisons.values()
    )
    leading = {key:case.pop(key) for key in ("entry", "target", "outcomes")}
    wire = {**leading, "comparisons":comparisons, "tracks":case.pop("tracks"), **case}
    return {"case":wire, "sources":sources}, choices


def selection_prompt(facts):
    scope = _ENTRY_FOCUS[facts["entry"]]
    prior = facts.get("prior_judgment")
    if not prior:
        comparison = "首次签发，change 为 null。"
    elif prior.get("new_records"):
        comparison = "change.original 必须选 prior_judgment.new_records 中的一条。"
    elif prior.get("withdrawn_inputs"):
        comparison = "已有撤回的旧原组，不能作为此次证据。change.original 为 null。"
    else:
        comparison = "旧判断作对照，不算新的佐证。change.original 为 null。"
    return f"{_PROMPT}\n\n{scope}{comparison}"


def selection_exception_weights(case, available_topics):
    """Keep documented condition exceptions specific whenever a method is authorized."""
    from .muscle_selection import evidence_weights_topic

    comparisons = case["comparisons"]
    approved = {
        ref: tuple(weight for weight in option["weight_options"] if evidence_weights_topic(weight) & available_topics)
        for ref, option in comparisons.items() if option["pattern_options"]
    }
    condition_weights = {ref: tuple(weight for weight in weights if weight in _CHANGE_WEIGHTS)
                         for ref, weights in approved.items()}
    return {
        ref: condition_weights[ref] or weights for ref, weights in approved.items()
        if weights and not condition_weights.get((comparisons[ref].get("relative_to_earlier") or {}).get("comparison"))
    }


def selection_primary_options(case):
    if case["entry"] != "month":
        return set(case["comparisons"])
    current = {ref for ref, option in case["comparisons"].items()
               if option["in_period_only"] and option["matched"] and option["independent_days"] >= 3}
    return current or set(case["comparisons"])


def selection_order_probes(case, available_topics):
    """Return only documented restored-order probes with an authorized method."""
    if "order" not in available_topics:
        return {}
    exceptions = selection_exception_weights(case, available_topics)
    return {ref: option["planned_order_probe"] for ref, option in case["comparisons"].items()
            if option.get("planned_order_probe") and "order" in exceptions.get(ref, ())}


def selection_schema(wire_dict):
    """Describe the compact response structure for providers that support a schema."""
    from .muscle_judgment import (
        ACTION_TYPES,
        CHANGE_TYPES,
        CONFIDENCE,
        DIRECTIONS,
        _allowed_action_fields,
    )
    from .muscle_selection import evidence_weights_topic

    case = wire_dict["case"]
    topics_by_method = {alias: method["topic"] for source in wire_dict["sources"].values()
                        for alias, method in source["method_claims"].items()}
    available_topics = set(topics_by_method.values())
    probes = selection_order_probes(case, available_topics)
    probe_baselines, probe_originals = {}, set()
    for options in probes.values():
        for action, probe in options.items():
            probe_baselines.setdefault(action, {}).update(dict.fromkeys(probe["baseline_options"]))
            probe_originals.add(probe["new_original"])
    current = case["recent_originals"]
    if probes:
        current = [ref for ref in current if ref in probe_originals]
    null = {"type":"null"}

    def enum(values):
        return {"type":"string", "enum":list(values)} if values else {"type":"string"}

    def obj(fields):
        return {"type":"object", "properties":fields, "required":list(fields), "additionalProperties":False}

    def array(items, limit, minimum=0):
        return {"type":"array", "items":items, "minItems":minimum, "maxItems":limit}

    def optional(item):
        return {"anyOf":[null, item]}

    comparison = enum(case["comparisons"])
    all_choices, matched_choices, primary_choices, exceptions = {}, {}, {}, []
    eligible_primary = selection_primary_options(case)
    exception_weights = ({ref:("order",) for ref in probes} if probes
                         else selection_exception_weights(case, available_topics))
    for ref, option in case["comparisons"].items():
        for weight in option["weight_options"]:
            topics = evidence_weights_topic(weight)
            methods = [alias for alias, topic in topics_by_method.items() if topic in topics]
            if methods and option["pattern_options"]:
                choice = obj({"comparison":enum((ref,)), "pattern":enum(option["pattern_options"]),
                              "weight":enum((weight,)), "method":enum(methods)})
                exercise = option["exercise"]
                all_choices.setdefault(exercise, []).append(choice)
                if option["matched"] and weight not in _CHANGE_WEIGHTS:
                    matched_choices.setdefault(exercise, []).append(choice)
                    if ref in eligible_primary:
                        primary_choices.setdefault(exercise, []).append(choice)
                if weight in exception_weights.get(ref, ()):
                    exceptions.append(choice)
    if not all_choices:
        raise ValueError("selection_requires_applicable_evidence")
    if not probes and not case["condition_exception_available"]:
        exceptions.insert(0, null)
    evidence_shapes = []
    for exercise, primary in (primary_choices or matched_choices or all_choices).items():
        other_exercises = [choices for other, choices in matched_choices.items() if other != exercise]
        secondary = (array({"anyOf":[choice for choices in other_exercises for choice in choices]},
                           1) if other_exercises else array(null, 0))
        evidence_shapes.append(obj({"primary":{"anyOf":primary}, "secondary":secondary,
                                    "exception":{"anyOf":exceptions}}))
    evidence = {"anyOf":evidence_shapes}
    current_limit = min(len(current), 3)
    recent = array(enum(current), current_limit, int(bool(current)))
    transition = null
    if case["entry"] == "month":
        month_points = []
        for track in case["tracks"].values():
            current_points = [point for point in track["timeline"] if point[2] == "in_period"]
            if len({point[1] for point in current_points}) >= 3:
                month_points.extend(point[0] for point in current_points)
        if month_points:
            transition = optional(obj({"points":array(enum(month_points), 3, 3), "kind":enum(("peak", "trough"))}))
    change = null
    if prior := case.get("prior_judgment"):
        changed = prior.get("new_records")
        if probes:
            changed = [ref for ref in changed if ref in probe_originals]
        change = obj({"status":enum(CHANGE_TYPES), "original":enum(changed) if changed else null})
    observe_choices = []
    for ref, action in case["action_options"].items():
        if probes and ref not in probe_baselines:
            continue
        baselines = action["baseline_options"]
        if probes:
            focus = [(("order",), enum(probe_baselines[ref]))]
        else:
            focus = [(tuple(option for option in action["focus_options"] if option != "order"),
                      optional(enum(baselines)) if baselines else null)]
        if not probes and "order" in action["focus_options"]:
            focus.append((("order",), enum(action["order_baseline_options"])))
        candidates = [key for key, item in case["numeric_options"].items() if item["action"] == ref]
        kinds = [(ACTION_TYPES[:-1], null)]
        if candidates:
            kinds.append((("review_existing_candidate",), enum(candidates)))
        fields = array(enum(_allowed_action_fields(action.get("mode"))), 5, 1)
        for options, baseline in focus:
            for types, candidate in kinds:
                observe_choices.append(obj({"action_ref":enum((ref,)), "kind":enum(types), "record":fields,
                                            "focus":enum(options), "baseline":baseline, "candidate_ref":candidate}))
    observe = {"anyOf":observe_choices}
    schema = obj({"evidence":evidence, "direction":enum(DIRECTIONS), "confidence":enum(CONFIDENCE),
                  "recent":recent, "transition":transition,
                  "change":change, "sensitivity":comparison, "observe":observe})
    return {"type":"json_schema", "json_schema":{"name":"muscle_judgment_selection", "strict":True, "schema":schema}}
