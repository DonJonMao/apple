"""Lossless, per-instance reading of the signed work groups.

This is a display projection of recorded tasks. Series, qualified edges, plan
and follow-up eligibility remain with the observation engine. In particular
neither arithmetic totals nor a change of weight creates a comparable edge.
"""

from collections import defaultdict
from itertools import groupby, pairwise

from healthzip.analytics.report_observations import (
    actual_neighbors,
    exact_reserve,
    prior_work_unknown,
)
from healthzip.analytics.work_set_reading import known_changes
from healthzip.science.contracts import instant

from .report_attempts import restriction_events, restriction_label


def session_vectors(rows, inventory):
    """Preserve separate instances, including two identical exercises on one day."""
    sessions = defaultdict(dict)
    for row in rows:
        for ref in row["refs"]:
            p = inventory[ref]
            if p["phase"] == "in_period":
                key = p["session_id"], p["session_exercise_id"] or ref
                sessions[key][ref] = p
    return [
        sorted(group.values(), key=lambda p: (p["set_position"] or 0, instant(p["occurred_at"])))
        for group in sorted(
            sessions.values(), key=lambda g: min(instant(p["occurred_at"]) for p in g.values())
        )
    ]


def _number(n):
    return "未填" if n is None else f"{n:g}"


def _sequence(numbers, *, full=False):
    # A reversal, including a return to the original value, must survive.
    if not full and len(set(numbers)) == 1:
        return _number(numbers[0])
    if not full and None not in numbers:
        moves = {b > a for a, b in pairwise(numbers) if a != b}
        if len(moves) == 1:
            numbers = numbers[0], numbers[-1]
    # Keep all turns. Collapse an identical run only when the explicit run
    # length is more concise than spelling the exact same observation out.
    pieces = []
    for value, run in groupby(numbers):
        count = sum(1 for _ in run)
        literal = "→".join([_number(value)] * count)
        repeated = f"{_number(value)}（连续 {count} 场）"
        pieces.append(min((literal, repeated), key=len))
    return "→".join(pieces)


def _slot(slots):
    return "第 " + "、".join(map(str, slots)) + " 组"


def redistribution(first, last):
    """Summarize both sides of equal totals over the same qualified work slots."""
    shifts = [b - a for a, b in zip(first, last, strict=True)]
    if not any(shifts) or sum(shifts) != 0:
        return ""

    def label(positions):
        if len(positions) == 1:
            return {1: "首组", len(first): "末组"}.get(positions[0], _slot(positions))
        size = len(positions)
        if positions == list(range(1, size + 1)):
            return f"前 {size} 组合计"
        if positions == list(range(len(first) - size + 1, len(first) + 1)):
            return f"后 {size} 组合计"
        return _slot(positions) + "合计"

    gains = [i for i, delta in enumerate(shifts, 1) if delta > 0]
    losses = [i for i, delta in enumerate(shifts, 1) if delta < 0]
    moved = _number(sum(delta for delta in shifts if delta > 0))
    return f"首末场相比，{label(gains)}多 {moved} 次，{label(losses)}少 {moved} 次，总次数不变"


def _outcomes(points):
    values = [p["value"] for p in points]
    if len(set(values)) == 1 and None not in values and len(values) > 1:
        return f"{len(values)}×{_number(values[0])}"
    return "/".join(map(_number, values))


def _rest(points):
    timed = defaultdict(list)
    methods = {"manual": "手记实休", "stopwatch": "秒表实休", "timer": "计时实休"}
    for p in points:
        if p.get("rest_seconds") is not None:
            method = methods.get(p.get("rest_recorded_method"), "实休记录")
            timed[method, p["rest_seconds"]].append(p["set_position"])
    return "，".join(
        f"{_slot(slots)}{method} {_number(value)} 秒" for (method, value), slots in timed.items()
    )


def _plan(points):
    total = points[0].get("planned_work_sets")
    if not total or not all(p.get("plan_revision") for p in points):
        return ""
    text = f"计划 {total} 组，实记 {len(points)} 组"
    if len(points) != total:
        text += "（缺组）" if total > len(points) else "（含额外组）"
    groups = defaultdict(list)
    for p in points:
        a, b = p.get("planned_reps_min"), p.get("planned_reps_max")
        n = p["value"]
        if (
            p["unit"] != "repetitions"
            or None in (a, b, n)
            or p.get("planned_load") is not None
            and (
                p["planned_load"] != p["load"]
                or p.get("planned_load_unit") != p["load_unit"]
                or p.get("planned_load_basis") != p["load_basis"]
            )
        ):
            continue
        result = (
            f"低于下限 {_number(a - n)} 次"
            if n < a
            else (f"高于上限 {_number(n - b)} 次" if n > b else "在范围内")
        )
        groups[a, b, result].append(p["set_position"])
    for (a, b, result), slots in groups.items():
        label = "各组" if len(slots) == len(points) and len(points) > 1 else _slot(slots)
        text += f"，{label}计划 {_number(a)}–{_number(b)} 次，{result}"
    return text


def _visit(points, marks):
    refs = [p["id"] for p in points]
    samples = [marks[i] for i in refs]
    slots = [p["set_position"] for p in points]
    loads = [m["load"] for m in samples]
    units = [m["unit"] for m in samples]
    reserves = [m["rir_label"] for m in samples]
    same = len(set(zip(loads, units))) == 1 and slots == list(range(1, len(points) + 1))
    if same:
        completed = f"{loads[0]}，{_outcomes(points)} {units[0]}"
        if (
            len(points) > 1
            and len({p["value"] for p in points}) > 1
            and all(p["unit"] == "repetitions" and p["value"] is not None for p in points)
        ):
            completed += f"（共 {_number(sum(p['value'] for p in points))} 次）"
    else:
        completed = "，".join(
            f"{_slot([p['set_position']]) if p['set_position'] else '组位未知'} "
            f"{m['load']} × {_number(p['value'])} {m['unit']}"
            for p, m in zip(points, samples, strict=True)
        )
    labels = list(dict.fromkeys(m["device_label"] for m in samples if m.get("device_label")))
    flags = "、".join(restriction_label(m, points[0]["date"]) for m in samples if m.get("status"))
    rirs = reserves[0] if len(set(reserves)) == 1 else "/".join(reserves)
    mass = [p.get("body_mass_kg") for p in points]
    kg = ""
    if any(v is not None for v in mass):
        kg = (
            "自报体重 "
            + (_number(mass[0]) if len(set(mass)) == 1 else "/".join(map(_number, mass)))
            + " kg"
        )
    when = points[0]
    return dict(
        date=when["date"],
        session_id=when["session_id"],
        session_exercise_id=when["session_exercise_id"],
        refs=refs,
        text=" · ".join(
            filter(
                None,
                [*labels, completed, flags, "自报余力 " + rirs, _rest(points), kg, _plan(points)],
            )
        ),
    )


def _execution(visits, *, task_width=None):
    """Compare direct reports by their original work position and method.

    Group positions only if they have identical histories. A gap in one slot
    cannot imply a change there, or erase a complete neighbouring trace.
    """
    size = len(visits)
    width = task_width or len(visits[0])
    for field in ("rir", "rest_seconds"):
        grouped = defaultdict(list)
        for column in zip(*visits, strict=True):
            slot = column[0]["set_position"]
            if field == "rir":
                values = tuple(exact_reserve(p) for p in column)
                methods = ()
            else:
                values = tuple(p.get(field) for p in column)
                if slot == 1 and not any(v is not None for v in values):
                    # There may be no preceding work before the first set.
                    continue
                methods = tuple(p.get("rest_recorded_method") for p in column)
            grouped[values, methods].append(slot)
        for (values, methods), slots in grouped.items():
            covered = size - values.count(None)
            label = _slot(slots)
            if field == "rir":
                label = ("各组" if len(slots) == width else label) + "自报余力"
                unit = "次"
            else:
                label += "实休"
                unit = "秒"
            if covered < size:
                state = "partial" if covered else "unknown"
                source = "精确值" if field == "rir" else "记录"
                text = (
                    f"{label}{source}覆盖 {covered}/{size} 场，不拼接变化。"
                    if covered
                    else f"{label}缺少{source}。"
                )
            elif methods and (len(set(methods)) != 1 or not all(methods)):
                state = "method"
                text = f"{label}记录方法不同或待核对。"
            elif len(set(values)) > 1:
                state = "changed"
                trend = ""
                if field == "rir" and len({a < b for a, b in pairwise(values) if a != b}) == 1:
                    trend = "增加" if values[-1] > values[0] else "减少"
                text = f"{label}{trend} {_sequence(values)} {unit}。"
            elif field == "rir":
                state = "constant"
                text = f"{label}均为 {_number(values[0])} 次。"
            else:
                continue
            yield dict(
                field=field,
                slots=slots,
                state=state,
                text=text,
                covered=covered,
                visits=size,
                refs=[p["id"] for visit in visits for p in visit if p["set_position"] in slots],
            )


def execution_note(item):
    """Just the qualifications, without duplicating the conclusion about repetitions."""
    return "".join(d["text"] for d in item["execution"] if d["state"] != "constant")


def execution_for_refs(item, refs, inventory):
    """Project a shorter cited run without inheriting changes outside its dates or slots."""
    selected = set(refs)
    if not selected or not selected <= set(item["refs"]) or not selected <= inventory.keys():
        return []
    if item["kind"] in {"separate", "restricted"}:
        return []
    if selected == set(item["refs"]):
        return item["execution"]

    # A short run (e.g. a recent decline) must include the same positions in
    # every intervening visit. Respect the original sequence, not caller order.
    visits = []
    previous = None
    for index, row in enumerate(item["rows"]):
        visit = [inventory[ref] for ref in row["refs"] if ref in selected]
        if not visit:
            continue
        if previous is not None and previous + 1 != index:
            return []
        visits.append(visit)
        previous = index
    if len(visits) < 2:
        return []
    slots = [p["set_position"] for p in visits[0]]
    if any([p["set_position"] for p in visit] != slots for visit in visits):
        return []
    if any(not p["comparison_eligible"] for visit in visits for p in visit):
        return []
    for column in zip(*visits, strict=True):
        if (
            prior_work_unknown(*column)
            or len({(p["load"], p.get("prior_completed_work_sets")) for p in column}) != 1
        ):
            return []
    return list(_execution(visits, task_width=len(item["rows"][0]["refs"])))


def _split_reason(visits, points):
    if len({p["session_id"] for p in points}) != len(visits):
        return "同场有多个动作实例，分别核对。"
    if any(not p["session_exercise_id"] or p["value"] is None for p in points):
        return "动作实例或实绩待核对。"
    if any([p["set_position"] for p in v] != list(range(1, len(v) + 1)) for v in visits):
        return "原组位重复或不全。"
    if any(instant(a["occurred_at"]) >= instant(b["occurred_at"]) for a, b in pairwise(points)):
        return "时刻重合或组序待核。"
    first = points[0]
    if any(
        (p["condition"], p["unit"], p["load_basis"], p["load_unit"], p["exercise_position"])
        != (
            first["condition"],
            first["unit"],
            first["load_basis"],
            first["load_unit"],
            first["exercise_position"],
        )
        for p in points
    ):
        changed = dict.fromkeys(
            label for a, b in pairwise(points) for label in known_changes(a, b) if label != "重量"
        )
        return ("、".join(changed) or "执行口径") + "不同或待核，不能跨条件判升降。"
    if len({len(v) for v in visits}) > 1 or any(
        p.get("planned_work_sets") not in (None, len(v)) for v in visits for p in v
    ):
        gaps = [
            f"{v[0]['date'][5:].replace('-', '/')} 计划 {v[0]['planned_work_sets']} 组，实记 {len(v)} 组"
            for v in visits
            if v[0].get("planned_work_sets") not in (None, len(v))
        ]
        return ("。".join(gaps) or "组数不同") + "，分段核对。"
    for a, b in pairwise(visits):
        for left, right in zip(a, b, strict=True):
            if not actual_neighbors(left, right):
                return "中间存在其他记录或顺序待核。"
    return ""


def _visit_summary(visits, marks):
    # Never link points across a missing slot, device or side change.
    def description(v):
        sample = marks[v[0]["id"]]
        label = sample.get("device_label") or ""
        if all(marks[p["id"]]["load"] == sample["load"] and p["unit"] == v[0]["unit"] for p in v):
            return (
                f"{label + ' · ' if label else ''}{sample['load']}，{_outcomes(v)} {sample['unit']}"
            )
        return f"{label}{len(v)} 组，逐组看"

    lines = []
    for _, block in groupby(
        visits,
        key=lambda v: [
            (
                p["condition"],
                p.get("exercise_position"),
                p["load"],
                p["unit"],
                p["value"],
                p["set_position"],
            )
            for p in v
        ],
    ):
        items = list(block)
        dates = [v[0]["date"][5:].replace("-", "/") for v in items]
        if len(dates) > 1:
            span = dates[0] if dates[0] == dates[-1] else dates[0] + " 至 " + dates[-1]
            lines.append(f"{span} 共 {len(items)} 条记录均为 " + description(items[0]))
        else:
            lines.append(f"{dates[0]} " + description(items[0]))
    return "。".join(lines) + "。"


def _load_span(points):
    a = points[0]
    unit, basis = a["load_unit"], a["load_basis"]
    values = _sequence([p["load"] for p in points])
    if unit in {"level", "stack_level"}:
        return ("助力 " if basis == "assistance_setting" else "") + values + " 档"
    prefix = {
        "plates_per_side_kg": "每侧片重 ",
        "per_dumbbell_kg": "每只 ",
        "per_hand_kg": "每只 ",
        "added_load_kg": "附重 ",
        "single_implement_kg": "单件 ",
        "dumbbells_total_kg": "哑铃合计 ",
        "assistance_setting": "助力 ",
    }.get(basis, "")
    return f"{prefix}{values} {unit}"


def _weight_runs(visits, marks):
    n = len(visits[0])
    label = f"{n} 组各 " if n > 1 else ""
    firsts = [v[0] for v in visits]
    loads = [p["load"] for p in firsts]
    values = [[p["value"] for p in v] for v in visits]
    unit = marks[firsts[0]["id"]]["unit"]
    current = marks[firsts[-1]["id"]]["load"]
    count = loads.count(loads[-1])
    if count == 1:
        latest = f"{current} 在所列场次中仅 1 场。"
    elif any(w != loads[-1] for w in loads[loads.index(loads[-1]) :]):
        latest = f"最近回到{current}，同重记录不连续。"
    else:
        latest = f"最近连续 {count} 场使用{current}。"
    detail = latest
    if all(row == values[0] for row in values):
        # A repeated non-uniform vector keeps its actual order (e.g. 10/9/8).
        # _load_span preserves reversals, which must not become one net change.
        task = _outcomes(visits[0])
        if n == 1 or unit != "次" or len(set(values[0])) != 1:
            task += f" {unit}"
        title = f"{task}，{_load_span(firsts)}"
        delta = loads[-1] - loads[0]
        detail = f"{len(visits)} 场均完成 {task}。" + detail
        if (
            firsts[0]["load_unit"] in {"kg", "lb"}
            and firsts[0]["load_basis"] != "assistance_setting"
            and len({a < b for a, b in pairwise(loads) if a != b}) == 1
        ):
            detail += f"记录重量{'增加' if delta > 0 else '减少'} {_number(abs(delta))} {firsts[0]['load_unit']}。"
    else:
        runs = []
        for _, group in groupby(visits, key=lambda v: v[0]["load"]):
            block = list(group)
            load = marks[block[0][0]["id"]]["load"]
            if all(len({p["value"] for p in v}) == 1 for v in block):
                reps = _sequence([v[0]["value"] for v in block], full=True)
                runs.append(f"{load}，{label}{reps} {unit}")
            else:
                runs.append(load + "，" + "、".join(_outcomes(v) for v in block) + f" {unit}")
        title = runs[-1]
        detail = "此前" + "。再换至".join(runs[:-1]) + "。" + detail
    return title, detail + "跨负荷不判同重升降。", latest


def _by_slot(visits, marks):
    tasks = defaultdict(list)
    for group in zip(*visits, strict=True):
        tasks[tuple((p["load"], p["value"]) for p in group)].append(group[0]["set_position"])
    lines = []
    for trace, slots in tasks.items():
        loads, outcomes = zip(*trace, strict=True)
        points = [v[slots[0] - 1] for v in visits]
        mark = marks[points[0]["id"]]
        if len(set(loads)) == 1:
            label = mark["load"] + "，" + ("各 " if len(slots) > 1 else "")
            task = label + _sequence(outcomes) + " " + mark["unit"]
        elif len(set(outcomes)) == 1:
            task = f"{_load_span(points)}，均为 {_number(outcomes[0])} {mark['unit']}"
        else:
            task = "、".join(
                f"{marks[p['id']]['load']} × {_number(p['value'])} {mark['unit']}" for p in points
            )
        lines.append(_slot(slots) + " " + task)
    return "。".join(lines)


def _values(visits, mark):
    vectors = [[p["value"] for p in v] for v in visits]
    count = len(vectors[0])
    label, unit = mark["load"], mark["unit"]
    if all(v == vectors[0] for v in vectors):
        return "steady", f"{label}，{_outcomes(visits[0])} {unit}持平", ""
    columns = list(zip(*vectors, strict=True))
    falling = any(c[-1] < c[-2] for c in columns)
    rising = any(c[-1] > c[-2] for c in columns)
    kind = (
        "split" if falling and rising else "fall" if falling else "rise" if rising else "recorded"
    )
    if all(c == columns[0] for c in columns):
        prefix = f"{count} 组各 " if count > 1 else ""
        seq = _sequence(columns[0], full=unit != "次")
        title = f"{label}，{prefix}{seq} {unit}"
        if kind == "recorded":
            # An earlier increase need not have continued into recent visits.
            last = columns[0][-1]
            count_flat = next(i for i, n in enumerate(reversed(columns[0])) if n != last)
            title += f"，最后 {count_flat} 场均为 {_number(last)} {unit}"
        return kind, title, ""
    parts = []
    for i, values in enumerate(columns):
        if len(set(values)) == 1:
            continue
        slot = "首组" if i == 0 else "末组" if i == count - 1 else f"第 {i + 1} 组"
        change = f"{slot} {_sequence(values)} {unit}"
        if values[-1] == values[-2]:
            change += "（最近两场持平）"
        parts.append(change)
    totals = [sum(v) for v in vectors]
    if unit == "次" and len(set(totals)) == 1:
        title = f"{label}，每场实记 {_number(totals[0])} 次"
        if count > 2:
            before = _sequence([sum(v[:-1]) for v in vectors])
            parts.insert(0, f"前 {count - 1} 组记录合计 {before} 次")
        if contrast := redistribution(vectors[0], vectors[-1]):
            parts.insert(0, contrast)
        return "split", title, "，".join(parts) + "。"
    detail = ""
    if unit == "次" and len(parts) > 1:
        # Several different changes must not imply that every slot improved.
        unchanged = [
            f"第 {i} 组均为 {_number(values[0])} 次"
            for i, values in enumerate(columns, 1)
            if len(set(values)) == 1
        ]
        detail = "，".join([*unchanged, f"各场实记合计 {_sequence(totals, full=True)} 次"]) + "。"
    return kind, label + "，" + "，".join(parts), detail


def _describe(visits, marks, item):
    points = [p for v in visits for p in v]
    first = marks[points[0]["id"]]
    name = item["name"]
    if events := restriction_events(points):
        event = events[-1]
        mark = marks[event["ref"]]
        latest = any(p["id"] == event["ref"] for p in visits[-1])
        period = "末场" if latest else "历史记录"
        return (
            "restricted",
            f"{period}，{event['when']} {event['position']} {_number(mark['value'])} "
            f"{mark['unit']}，{event['status']}",
            "保留实绩，受限组不作新基准。",
            "先核对相关限制，按当前安排记录动作执行。"
            if latest
            else "后续场次单独看，按当前安排记录动作执行。",
        )
    if reason := _split_reason(visits, points):
        return (
            "separate",
            f"{len(visits)} 条动作记录",
            reason + _visit_summary(visits, marks),
            f"按计划再练{name}时，先核对原组的器械、组位和执行条件。",
        )
    if len(visits) == 1:
        return (
            "recorded",
            f"仅 1 场，{first['load']}，{_outcomes(visits[0])} {first['unit']}"
            if len({p["load"] for p in points}) == 1
            else f"仅 1 场，实记 {len(points)} 组",
            "暂不能判断走势。",
            "下次有安排时，核对同组位的实绩。",
        )
    mixed = any(len({p["load"] for p in v}) > 1 for v in visits)
    changed = len({p["load"] for p in points}) > 1
    if changed and (
        item["missing"] or None in {p["load"] for p in points} or not first["load_unit"]
    ):
        return (
            "separate",
            "各场负荷分开看",
            _visit_summary(visits, marks),
            "下次确认器械和负荷口径，再核对同组位实绩。",
        )
    if mixed:
        kind, title = "slots", _by_slot(visits, marks)
        note = "按组位分别看，跨负荷不判同重升降。"
    elif changed:
        kind = "load"
        title, note, item["latest_load_note"] = _weight_runs(visits, marks)
    else:
        kind, title, note = _values(visits, first)
        if kind == "rise":
            item["rebound"] = any(
                values[-1] > values[-2] and any(a > b for a, b in pairwise(values))
                for values in zip(*item["vectors"], strict=True)
            )
        if kind == "split" and first["unit"] == "次":
            totals = {sum(v) for v in item["vectors"]}
            if len(totals) == 1:
                item["equal_total"] = totals.pop()
        if note:
            item["distribution_note"] = note
    if first["load_basis"] in {"bodyweight_no_external", "added_load_kg"} and all(
        p.get("body_mass_kg") is not None for p in points
    ):
        masses = [v[0]["body_mass_kg"] for v in visits]
        if all(len({p["body_mass_kg"] for p in v}) == 1 for v in visits):
            note += f"自报体重 {_sequence(masses)} kg，不能据此折算实际负荷。"
    item["execution"] = list(_execution(visits))
    note += "".join(detail["text"] for detail in item["execution"])
    if any(
        "outcome_series_condition_or_protocol_unknown" in p.get("limitations", ()) for p in points
    ):
        note += "执行协议待核，只看实记。"
    quantity = {"秒": "时长", "米": "距离"}.get(first["unit"], "次数")
    next_step = f"下次按计划再练{name}时，核对实际休息，看各组{quantity}和余力能否保持。"
    if kind == "fall":
        next_step = f"下次按计划再练{name}时，核对相同组位的实际休息，看{quantity}能否回升。"
    if kind == "split":
        positions = [
            v[-1]["set_position"]
            for v in zip(*visits, strict=True)
            if v[-1]["value"] < v[-2]["value"]
        ]
        if positions:
            item["check_positions"] = positions
            next_step = f"按计划再练{name}时，关注{_slot(positions)}的{quantity}和实际休息。"
    if item["missing"]:
        next_step = "有安排时先确认" + "、".join(item["missing"][:2]) + "，再按组位核对实绩。"
    if item["prior_unknown"]:
        next_step += "可点“开始本组”留下实际开始时刻。"
    return kind, title, note, next_step


def important_task(item):
    """Facts lost if a scope falls back to separate weight and slot labels."""
    return item["kind"] in {"load", "slots", "restricted", "split"} or (
        item["kind"] in {"rise", "fall", "recorded", "steady"}
        and (
            item["execution_changed"]
            or any(d["field"] == "rir" and d["state"] == "unknown" for d in item["execution"])
        )
    )


def recorded_progress(rows, inventory, marks):
    tasks = defaultdict(list)
    for row in rows:
        tasks[row["exercise_id"]].append(row)
    output = []
    for exercise_id, group in tasks.items():
        visits = session_vectors(group, inventory)
        if not visits:
            continue
        output.append(describe_task(exercise_id, group[0]["name"], visits, marks))
    return output


def describe_task(exercise_id, name, visits, marks):
    """One display contract for a signed period or an explicitly selected pair."""
    points = [p for v in visits for p in v]
    refs = [p["id"] for p in points]
    missing = list(dict.fromkeys(label for ref in refs for label in marks[ref]["missing"]))
    item = dict(
        exercise_id=exercise_id,
        name=name,
        sets=len(refs),
        refs=refs,
        sessions=len({p["session_id"] for p in points}),
        missing=missing,
        prior_unknown=prior_work_unknown(*points),
        execution=[],
        rows=[_visit(v, marks) for v in visits],
        vectors=[[p["value"] for p in v] for v in visits],
    )
    kind, title, note, check = _describe(visits, marks, item)
    limits = []
    if item["prior_unknown"]:
        limits.append("缺组开始时刻，前序完成量待核。")
    elif kind not in {"separate", "restricted"} and any(
        len({p.get("prior_completed_work_sets") for p in slot}) > 1
        for slot in zip(*visits, strict=True)
    ):
        note += "组前已完成的工作组数不同，仅列实绩。"
        item["prior_varied"] = True
    if missing:
        limits.append("、".join(missing) + "尚未确认，暂不比较同条件表现。")
    # The same qualified phrase is reused by the graph, the signed brief
    # and the whole-body directory. Keep the references per execution detail.
    context = execution_note(item)
    full_note = (
        item.get("prior_varied")
        or item.get("distribution_note")
        or kind in {"load", "slots", "split", "restricted", "separate"}
        or any(p.get("body_mass_kg") is not None or p.get("unit") != "repetitions" for p in points)
    )
    if kind == "steady" and len(visits[0]) > 1:
        # A fixed result may have a different effort history from its neighbours.
        context = "".join(d["text"] for d in item["execution"])
    item.update(
        short_note=note if full_note else context,
        execution_changed=any(
            d["state"] in {"changed", "partial", "method"} for d in item["execution"]
        ),
        kind=kind,
        task_note=note,
        title=f"{item['name']} {title}",
        note=note + "".join(limits),
        next=check,
    )
    return item


def selected_work_progress(name, visits):
    """Adapt the progress page's two original instances without assigning comparison eligibility."""
    from .report_reading import outcome_unit_label

    if any(not group for group in visits):
        return None
    points = [p for group in visits for p in group]
    if any(
        not p["occurred_at"]
        or p.get("conflicted")
        or p["status"]
        or p["missing"]
        or p.get("completion_state") != "completed"
        for p in points
    ):
        return None
    marks = {
        p["set_uuid"]: dict(
            load=p["load_label"],
            load_basis=p["load_basis"],
            load_unit=p["load_unit"],
            unit=outcome_unit_label(p["unit"]),
            missing=p["missing"],
            rir_label=p["reserve"],
            date=p["date"],
            status=p["status"],
            set_position=p["set_position"],
        )
        for p in points
    }
    aligned = [
        [
            dict(
                p,
                id=p["set_uuid"],
                rest_seconds=p.get("rest_recorded_s"),
                **({"prior_completed_work_sets": None} if not p.get("started_at") else {}),
            )
            for p in sorted(group, key=lambda p: p.get("set_position") or 0)
        ]
        for group in visits
    ]
    task = describe_task(points[0]["exercise_id"], name, aligned, marks)
    # Manual selection can display the two recorded loads without promoting
    # a gap to a continuous comparison, a rep change, or a next step.
    firsts = [v[0] for v in aligned]
    if (task["kind"] == "separate" and len(aligned) == 2 and firsts[0]["load"] != firsts[1]["load"]
            and all(p.get("load") is not None and p["condition"] == firsts[0]["condition"]
                    and p["load_unit"] == firsts[0]["load_unit"] and p["load"] == group[0]["load"]
                    for group in aligned for p in group)
            and instant(firsts[0]["occurred_at"]) < instant(firsts[1]["occurred_at"])):
        task.update(kind="recorded", title=f"{name} 负荷实记 {_load_span(firsts)}", next="")
    return task
