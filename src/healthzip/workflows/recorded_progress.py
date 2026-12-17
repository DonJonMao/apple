"""Lossless, per-instance reading of the signed work groups.

This is a display projection of recorded tasks. Series, qualified edges, plan
and follow-up eligibility remain with the observation engine. In particular
neither arithmetic totals nor a change of weight creates a comparable edge.
"""

from collections import defaultdict
from itertools import groupby, pairwise

from healthzip.analytics.report_observations import exact_reserve, prior_work_unknown
from healthzip.analytics.work_set_reading import known_changes
from healthzip.science.contracts import instant

from .report_attempts import restriction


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
    return "→".join(map(_number, numbers))


def _slot(slots):
    return "第 " + "、".join(map(str, slots)) + " 组"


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
    flags = "、".join(f"第 {m['set_position']} 组{m['status']}" for m in samples if m.get("status"))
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


def _effort(visits):
    reports = [[exact_reserve(p) for p in v] for v in visits]
    values = [v for row in reports for v in row]
    if None in values:
        count = len(values) - values.count(None)
        return (
            f"精确自报余力覆盖 {count}/{len(values)} 组，不推断整段变化。"
            if count
            else "缺少精确自报余力。"
        )
    if len(set(values)) == 1:
        return f"各组自报余力均为 {_number(values[0])} 次。"
    if all(len(set(row)) == 1 for row in reports):
        trace = [row[0] for row in reports]
        trend = ""
        if len({b > a for a, b in pairwise(trace) if a != b}) == 1:
            trend = "增加" if trace[-1] > trace[0] else "减少"
        return f"各组自报余力{trend} {_sequence(trace)} 次。"
    return "各组自报余力不同，逐组核对。"


def _rest_change(visits):
    aligned = defaultdict(list)
    for group in zip(*visits, strict=True):
        values = tuple(p.get("rest_seconds") for p in group)
        if None in values or len(set(values)) == 1:
            continue
        methods = {p.get("rest_recorded_method") for p in group}
        if len(methods) != 1 or None in methods:
            return "实休记录方法不同或待核对。"
        aligned[values].append(group[0]["set_position"])
    return "".join(
        f"{_slot(slots)}实休 {_sequence(values)} 秒。" for values, slots in aligned.items()
    )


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
            if (
                right.get("previous_uncertain")
                or right.get("previous_actual_ref", left["id"]) != left["id"]
            ):
                return "中间存在其他记录或顺序待核。"
    return ""


def _visit_summary(visits, marks):
    # Never link points across a missing slot, device or side change.
    lines = []
    for v in visits:
        sample = marks[v[0]["id"]]
        label = sample.get("device_label") or ""
        date = sample["date"][5:].replace("-", "/")
        if all(marks[p["id"]]["load"] == sample["load"] and p["unit"] == v[0]["unit"] for p in v):
            lines.append(
                f"{date} {label + ' · ' if label else ''}{sample['load']}，{_outcomes(v)} {sample['unit']}"
            )
        else:
            lines.append(f"{date} {label}{len(v)} 组，逐组看")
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
    detail = ""
    if count == 1:
        detail = f"{current} 在所列场次中仅 1 场。"
    elif any(w != loads[-1] for w in loads[loads.index(loads[-1]) :]):
        detail = f"最近回到{current}，同重记录不连续。"
    if (
        all(row == values[0] for row in values)
        and len(set(values[0])) == 1
        and len({a < b for a, b in pairwise(loads) if a != b}) == 1
    ):
        task = f"{_outcomes(visits[0])}" + (f" {unit}" if n == 1 or unit != "次" else "")
        title = f"{task}，{_load_span(firsts)}"
        delta = loads[-1] - loads[0]
        detail = f"{len(visits)} 场均完成 {task}。" + detail
        if (
            firsts[0]["load_unit"] in {"kg", "lb"}
            and firsts[0]["load_basis"] != "assistance_setting"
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
    return title, detail + "跨负荷不判同重升降。"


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
        return kind, f"{label}，{prefix}{seq} {unit}", ""
    parts = []
    for i, values in enumerate(columns):
        if len(set(values)) == 1:
            continue
        slot = "首组" if i == 0 else "末组" if i == count - 1 else f"第 {i + 1} 组"
        parts.append(f"{slot} {_sequence(values)} {unit}")
    totals = [sum(v) for v in vectors]
    if unit == "次" and len(set(totals)) == 1:
        title = f"{label}，每场实记 {_number(totals[0])} 次"
        if count > 2:
            before = _sequence([sum(v[:-1]) for v in vectors])
            parts.insert(0, f"前 {count - 1} 组记录合计 {before} 次")
        return "split", title, "，".join(parts) + "。"
    return kind, label + "，" + "，".join(parts), ""


def _describe(visits, marks, item):
    points = [p for v in visits for p in v]
    first = marks[points[0]["id"]]
    name = item["name"]
    if any(restriction(p) for p in points):
        p = next(p for p in reversed(points) if restriction(p))
        return (
            "restricted",
            f"第 {p['set_position']} 组 {_number(p['value'])} {marks[p['id']]['unit']}，{restriction(p)}",
            "保留实绩，受限组不作新基准。",
            "先核对相关限制，按当前安排记录动作执行。",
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
        title, note = _weight_runs(visits, marks)
    else:
        kind, title, note = _values(visits, first)
    if first["load_basis"] in {"bodyweight_no_external", "added_load_kg"} and all(
        p.get("body_mass_kg") is not None for p in points
    ):
        masses = [v[0]["body_mass_kg"] for v in visits]
        if all(len({p["body_mass_kg"] for p in v}) == 1 for v in visits):
            note += f"自报体重 {_sequence(masses)} kg，不能据此折算实际负荷。"
    note += _effort(visits) + _rest_change(visits)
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
            next_step = f"按计划再练{name}时，关注{_slot(positions)}的{quantity}和实际休息。"
    if item["missing"]:
        next_step = "有安排时先确认" + "、".join(item["missing"][:2]) + "，再按组位核对实绩。"
    if item["prior_unknown"]:
        next_step += "可点“开始本组”留下实际开始时刻。"
    return kind, title, note, next_step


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
        rows=[_visit(v, marks) for v in visits],
    )
    kind, title, note, check = _describe(visits, marks, item)
    limits = []
    if item["prior_unknown"]:
        limits.append("缺组开始时刻，前序完成量待核。")
    elif kind not in {"separate", "restricted"} and any(
        len({p.get("prior_completed_work_sets") for p in slot}) > 1
        for slot in zip(*visits, strict=True)
    ):
        limits.append("组前已完成的工作组数不同，仅列实绩。")
    if missing:
        limits.append("、".join(missing) + "尚未确认，暂不比较同条件表现。")
    item.update(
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
    return describe_task(points[0]["exercise_id"], name, aligned, marks)
