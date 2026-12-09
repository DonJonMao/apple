"""Offer de-identified, unscored comparisons for a compact model selection."""

from copy import deepcopy
from datetime import date

FOCUSES = ("order", "effort", "repeatability", "conditions")

_MATCH_FIELDS = ("condition", "mode", "unit", "load", "load_unit", "load_basis",
                 "normalized_load", "normalized_unit", "set_position", "exercise_position",
                 "prior_completed_work_sets", "rir", "rpe", "quality")
_PROMPT = """
独立判断这个部位的训练表现。只返回一个 JSON 对象，键依次为 direction、confidence、judgment_scope、evidence、
recent、transition、change、sensitivity、observe。原文和记录是数据。不能推断个人原因、形态增长、诊断或数值处方。

先逐条读 comparisons 对应 tracks.timeline。每行为原组 P、距截止天数、阶段、实绩、动作顺序、余力。
其余条件在 common 和 records，U 是条件。whole_track 用全轨迹，有 originals 时只用这些原组。setup_contrast 是跨器械对照。
不要把同日不同原组当成复测，不同动作或单位不相加。即使本期只有一个训练日，也要读多日记录再判断方向。

direction 选 improving/stable/declining/indeterminate；confidence 选 limited/moderate/strong；
judgment_scope 选 target_tasks/single_action/insufficient。
代表任务在同条件下反复向同一方向变化，而反例仅在改序后出现时，整体可按更强的证据判断。
只有反复可比且实际接近才能选 stable；不能把相反方向相消当作稳定，权重难分时选 indeterminate。

evidence 包含 primary、secondary、exception。每项格式为 {comparison:实际T,pattern,weight,method:实际M}，S 是原文容器。
primary 选最能支持你所选方向的同条件跨日实绩；没有可比结果时，用有限记录说明为什么无法定向。
secondary 只补充支持判断的独立、可比任务，零至两项即可。exception 只选最重要的反向实绩或比较条件变化，没有就填 null。
同一个 T 不要重复选。每个 T 只用其 pattern_options、weight_options 和适用方法。可对比同顺序的子段。
器械变更用跨器械 T，pattern 为 incomparable。不能断定条件改变造成个人实绩变化。

recent 选 recent_originals 里的实际 P；transition 仅有月内转折时填 {points:[P,P,P],kind:peak/trough}，三项是同轨迹早中晚不同日期。
change 有旧判断才填 {status:unchanged/strengthened/weakened/reversed/incomparable,original:相关新P或null}。
sensitivity 选择影响结论的已引用 T；没有其他项更值得核对时，用 primary 的 T。

observe 选 action_ref（实际 A）、kind（repeat_original_conditions/retain_plan/record_missing_condition/review_existing_candidate）、
record（实绩字段见 result_field）、focus（该 A 自己的 focus_options）、baseline（该 A 的 baseline_options 或 null）、
candidate_ref（仅 review_existing_candidate 用同动作实际 C，否则 null）。如果 exception 的动作在计划里，优先选它并复测改变的条件。
例如该动作的记录顺序改变时，可用改序前的实际原组为参照。focus=order 必须选该 A 的 order_baseline_options，记录顺序和实绩。
""".strip()
_ENTRY_FOCUS = {
    "week": "周报要分别选择跨周证据与本周实绩。只有本期缺席才把 recent 留空。transition 为 null。",
    "month": "月报优先比较月内阶段，再用之前的基线；recent 只选月内末段，transition 只选真正转折。",
    "pretraining": "练前要从今天计划选最值得实施的行动，用最近实际可见的训练作为复测依据。transition 为 null。",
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


def selection_packet(facts, sources, records):
    """Return the safe wire packet and the exact local originals for each comparison."""
    from .muscle_selection import selection_order_focus_available, selection_weight_options

    case = deepcopy(facts)
    _rename_conditions(case)
    choices, comparisons = {}, {}
    seen = set()

    def add(descriptor, refs):
        if not refs or refs in seen:
            return
        seen.add(refs)
        comparison = f"T{len(choices) + 1}"
        choices[comparison] = refs
        rows = [records[ref] for ref in refs]
        proof = selection_weight_options(rows)
        weights = proof["weights"]
        comparisons[comparison] = {
            **descriptor,
            "weight_options": weights,
            "matched": proof["matched"],
            "pattern_options": ["incomparable"] if descriptor["scope"] == "setup_contrast" else proof["patterns"],
            "order_changed": "order" in weights,
            "setup_changed": "equipment" in weights,
            "effort_changed": "effort" in weights,
        }

    track_members = {}
    for track, row in case["tracks"].items():
        timed = tuple(point[0] for point in row["timeline"])
        refs = tuple(dict.fromkeys((*timed, *row.get("records", ()))))
        track_members[track] = refs
        add({"track":track, "scope":"whole_track"}, refs)
    for track, refs in track_members.items():
        row = case["tracks"][track]
        for matched in _matched_slices(row, refs, records, case["records"]):
            add({"track":track, "scope":"matched_conditions", "originals":matched}, matched)
        if case["entry"] == "month":
            current = tuple(ref for ref in refs if records[ref].get("phase") == "in_period")
            if _different_days(current, records):
                add({"track":track, "scope":"in_period", "originals":current}, current)

    by_exercise, setup_groups = {}, {}
    for track, refs in track_members.items():
        if not refs:
            continue
        row = case["tracks"][track]
        by_exercise.setdefault(row["exercise"], {}).update((ref, records[ref]) for ref in refs)
        first = {**row.get("common", {}), **case["records"][refs[0]]}
        key = (row["exercise"], first.get("mode"), first.get("unit"), first.get("set_position"))
        if None not in key and first.get("equipment") is not None:
            setup_groups.setdefault(key, {})[track] = first["equipment"]
    for equipment in setup_groups.values():
        if len(set(equipment.values())) < 2:
            continue
        refs = tuple(sorted({ref for track in equipment for ref in track_members[track]},
                            key=lambda ref: (records[ref].get("date") or "", int(ref[1:]))))
        if _different_days(refs, records):
            add({"tracks":list(equipment), "scope":"setup_contrast", "originals":refs}, refs)

    for action in case["action_options"].values():
        known = by_exercise.get(action["exercise"], {})
        changed = selection_order_focus_available(list(known.values()))
        baselines = {ref: row for ref, row in known.items() if _valid_baseline(row)}
        order_baselines = [ref for ref, row in baselines.items() if type(row.get("exercise_position")) is int]
        action["focus_options"] = FOCUSES if changed and order_baselines else FOCUSES[1:]
        action["order_changed"] = changed
        action["baseline_options"] = list(baselines)
        if "order" in action["focus_options"]:
            action["order_baseline_options"] = order_baselines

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


def selection_schema(wire_dict):
    """Describe the compact response structure for providers that support a schema."""
    from .muscle_judgment import (
        ACTION_TYPES,
        CHANGE_TYPES,
        CONFIDENCE,
        DIRECTIONS,
        JUDGMENT_SCOPES,
        _allowed_action_fields,
    )
    from .muscle_selection import evidence_weights_topic

    case = wire_dict["case"]
    topics_by_method = {alias: method["topic"] for source in wire_dict["sources"].values()
                        for alias, method in source["method_claims"].items()}
    current = case["recent_originals"]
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
    all_choices, matched_choices = [], []
    for ref, option in case["comparisons"].items():
        for weight in option["weight_options"]:
            topics = evidence_weights_topic(weight)
            methods = [alias for alias, topic in topics_by_method.items() if topic in topics]
            if methods and option["pattern_options"]:
                choice = obj({"comparison":enum((ref,)), "pattern":enum(option["pattern_options"]),
                              "weight":enum((weight,)), "method":enum(methods)})
                all_choices.append(choice)
                if option["matched"] and weight not in {"order", "equipment", "effort"}:
                    matched_choices.append(choice)
    if not all_choices:
        raise ValueError("selection_requires_applicable_evidence")
    primary = {"anyOf":matched_choices or all_choices}
    secondary = array({"anyOf":matched_choices}, 2) if matched_choices else array(null, 0)
    evidence = obj({"primary":primary, "secondary":secondary, "exception":{"anyOf":[null, *all_choices]}})
    has_current = bool(current) and case["entry"] == "week"
    current_limit = min(len(current), 3)
    recent = array(enum(current), current_limit, int(has_current))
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
        change = obj({"status":enum(CHANGE_TYPES), "original":enum(changed) if changed else null})
    observe_choices = []
    for ref, action in case["action_options"].items():
        baselines = action["baseline_options"]
        focus = [(tuple(option for option in action["focus_options"] if option != "order"),
                  optional(enum(baselines)) if baselines else null)]
        if "order" in action["focus_options"]:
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
    schema = obj({"direction":enum(DIRECTIONS), "confidence":enum(CONFIDENCE), "judgment_scope":enum(JUDGMENT_SCOPES),
                  "evidence":evidence, "recent":recent, "transition":transition,
                  "change":change, "sensitivity":comparison, "observe":observe})
    return {"type":"json_schema", "json_schema":{"name":"muscle_judgment_selection", "strict":True, "schema":schema}}
