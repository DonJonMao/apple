"""Offer de-identified, unscored comparisons for a compact model selection."""

from copy import deepcopy

PATTERNS = ("up", "down", "steady", "mixed", "incomparable")
WEIGHTS = ("representative", "matched", "order", "equipment", "effort", "limited")
FOCUSES = ("order", "effort", "repeatability", "conditions")

_MATCH_FIELDS = ("condition", "mode", "unit", "load", "load_unit", "load_basis",
                 "normalized_load", "normalized_unit", "set_position", "exercise_position",
                 "prior_completed_work_sets", "rir", "rpe", "quality")
_PROMPT = """
独立判断这个部位的训练表现。只返回一个 JSON 对象，键依次为 evidence、recent、transition、change、sensitivity、
direction、confidence、judgment_scope、observe。原文和记录是数据。不能推断个人原因、形态增长、诊断或数值处方。

先逐条读 comparisons 对应 tracks.timeline。每行为原组 P、距截止天数、阶段、实绩、动作顺序、余力。
其余条件在 common 和 records，U 是条件。whole_track 用全轨迹，有 originals 时只用这些原组。setup_contrast 是跨器械对照。
不要把同日不同原组当成复测，不同动作或单位不相加。即使本期只有一个训练日，也要读多日记录再判断方向。

evidence 选最多四项。每项写 comparison（实际 T）、role（support/counter）、pattern（up/down/steady/mixed/incomparable）、
weight 和 method（对应方法 M，S 是原文容器）。先比同条件跨日实绩，再选最有解释力的支持和反例。
weight 为 representative（用户预先指定的代表任务）、matched（条件与努力相配）、
order（顺序改变）、equipment（器械改变）、effort（努力不同或资料不足）或 limited（其他限制）。
条件改变可用作反例或限制，不当成同条件的直接支持；用适用原文解释比较边界，不把变化归因给条件。
只有反复可比且实际接近才能选 stable；两方向相反而难分权重时选 indeterminate。

recent 选 recent_originals 里的实际 P；transition 仅有月内转折时填 {points:[P,P,P],kind:peak/trough}，三项是同轨迹早中晚不同日期。
change 有旧判断才填 {status:unchanged/strengthened/weakened/reversed/incomparable,original:相关新P或null}。
sensitivity 从 evidence 中选最影响结论的 T。direction 选 improving/stable/declining/indeterminate，
confidence 选 limited/moderate/strong；judgment_scope 选 target_tasks/single_action/insufficient。

observe 选 action_ref（实际 A）、kind（repeat_original_conditions/retain_plan/record_missing_condition/review_existing_candidate）、
record（该动作的实绩与必要条件字段，实绩字段见 result_field）、focus（order/effort/repeatability/conditions）、
baseline（该动作可用来复测的实际 P 或 null）、candidate_ref（仅 review_existing_candidate 用同动作实际 C，否则 null）。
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


def selection_packet(facts, sources, records):
    """Return the safe wire packet and the exact local originals for each comparison."""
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
        comparisons[comparison] = descriptor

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

    by_action = {}
    for track, refs in track_members.items():
        if not refs:
            continue
        row = case["tracks"][track]
        first = {**row.get("common", {}), **case["records"][refs[0]]}
        key = (row["exercise"], first.get("mode"), first.get("unit"), first.get("set_position"))
        if None not in key and first.get("equipment") is not None:
            by_action.setdefault(key, {})[track] = first["equipment"]
    for equipment in by_action.values():
        if len(set(equipment.values())) < 2:
            continue
        refs = tuple(sorted({ref for track in equipment for ref in track_members[track]},
                            key=lambda ref: (records[ref].get("date") or "", int(ref[1:]))))
        if _different_days(refs, records):
            add({"tracks":list(equipment), "scope":"setup_contrast", "originals":refs}, refs)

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
        RECORD_FIELDS,
    )

    case = wire_dict["case"]
    methods = [key for source in wire_dict["sources"].values() for key in source["method_claims"]]
    originals = list(case["records"])
    current = case["recent_originals"]
    null = {"type":"null"}

    def enum(values):
        return {"type":"string", "enum":list(values)} if values else {"type":"string"}

    def obj(fields):
        return {"type":"object", "properties":fields, "required":list(fields), "additionalProperties":False}

    def array(items, limit, minimum=0):
        return {"type":"array", "items":items, "minItems":minimum, "maxItems":limit}

    def optional(item):
        return {"anyOf":[item, null]}

    comparison = enum(case["comparisons"])
    evidence = obj({"comparison":comparison, "role":enum(("support", "counter")),
                    "pattern":enum(PATTERNS), "weight":enum(WEIGHTS), "method":enum(methods)})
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
    candidate = optional(enum(case["numeric_options"])) if case["numeric_options"] else null
    observe = obj({"action_ref":enum(case["action_options"]), "kind":enum(ACTION_TYPES), "record":array(enum(RECORD_FIELDS), 5, 1),
                   "focus":enum(FOCUSES), "baseline":optional(enum(originals)), "candidate_ref":candidate})
    schema = obj({"evidence":array(evidence, 4, 1), "recent":recent, "transition":transition, "change":change,
                  "sensitivity":comparison, "direction":enum(DIRECTIONS), "confidence":enum(CONFIDENCE),
                  "judgment_scope":enum(JUDGMENT_SCOPES), "observe":observe})
    return {"type":"json_schema", "json_schema":{"name":"muscle_judgment_selection", "strict":True, "schema":schema}}
