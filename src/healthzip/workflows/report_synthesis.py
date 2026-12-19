"""Summaries derived from signed sets and qualified edges, never from prose."""

from collections import defaultdict
from itertools import pairwise

from healthzip.analytics.report_observations import effort_direction, exact_reserve
from healthzip.science.contracts import instant

from .recorded_progress import (
    describe_task,
    execution_note,
    important_task,
    recorded_progress,
    redistribution,
    session_vectors,
)
from .report_attempts import restriction_label


def _numbers(values):
    return "→".join(f"{n:g}" for n in values)


def _date(p):
    return p["date"][5:].replace("-", "/")


def _vectors(points):
    return [p["value"] for p in points]


def _exclusion(points, states=()):
    reasons = [restriction_label(e, points[0]["date"]) for e in states]
    restricted = {e["ref"] for e in states}
    if any(p["value"] is None for p in points):
        reasons.append("实绩未填全")
    if any(p["unit"] != "repetitions" for p in points):
        reasons.append("按原单位逐组看，不合计次数")
    if any(not p["comparison_eligible"] and p["id"] not in restricted for p in points):
        reasons.append("条件待确认或实绩不可比较，按原组查看")
    if reasons:
        return "，".join(reasons)
    if len({p["session_exercise_id"] for p in points}) != 1 or not points[0]["session_exercise_id"]:
        return "动作实例无法唯一对应"
    if len({(p["load"], p["load_unit"], p["load_basis"]) for p in points}) != 1:
        return "组间负荷或口径不同"
    if any(p["condition"] != points[0]["condition"] for p in points):
        return "器械或执行条件不同"
    if [p["set_position"] for p in points] != list(range(1, len(points) + 1)):
        return "工作组位有缺失或重复"
    plans = {p.get("planned_work_sets") for p in points}
    if plans - {None, len(points)}:
        if len(plans) == 1:
            planned = points[0]["planned_work_sets"]
            detail = "缺组" if planned > len(points) else "有额外组"
            return f"计划 {planned} 组，实记 {len(points)} 组（{detail}），合计分开看"
        return "同场组数计划不一致，合计分开看"
    if any(instant(a["occurred_at"]) >= instant(b["occurred_at"]) for a, b in pairwise(points)):
        return "时刻或组序待核对"
    return ""


def _slot_changes(runs, rows):
    """Describe the positions themselves, even when their sum cancels out."""
    first, last = runs[0]["values"], runs[-1]["values"]
    changes = []
    if len({r["total"] for r in runs}) == 1 and (contrast := redistribution(first, last)):
        changes.append(contrast)
    by_end = {r["refs"][-1]: r for r in rows}
    if len(first) > 2 and sum(first[:-1]) != sum(last[:-1]):
        changes.append(f"前 {len(first) - 1} 组合计 {sum(first[:-1]):g}→{sum(last[:-1]):g} 次")
    for i, (a, b) in enumerate(zip(first, last, strict=True)):
        values = [r["values"][i] for r in runs]
        turn = min(values) < min(a, b) or max(values) > max(a, b)
        if not turn and a == b and len(first) > 2:
            continue
        label = "首组" if not i else "末组" if i == len(first) - 1 else f"第 {i + 1} 组"
        item = label + " " + _numbers(values if turn else (a, b)) + " 次"
        row = by_end[runs[-1]["refs"][i]]
        recent = row["recent_refs"]
        if not turn and a > b and len(recent) > 2 and row["direction"] == "fall":
            item += f"（连续 {len(recent) - 1} 次回落）"
        elif a != b and values[-2] == b:
            item += "（最近两场持平）"
        elif not turn and a > b and i == len(first) - 1 and len(values) > 2:
            item += f"（最近 {values[-2]:g}→{b:g}）"
        changes.append(item)
    return "，".join(changes)


def _set_table(rows, inventory, marks, edges, events):
    runs = []
    breaks = {ref: detail for r in rows for ref, detail in r["break_details"].items()}
    previous = None
    for pts in session_vectors(rows, inventory):
        refs = [p["id"] for p in pts]
        positions = [p["set_position"] for p in pts]
        states = [events[ref] for ref in refs if ref in events]
        gaps = [breaks[ref] for ref in refs if ref in breaks]
        invalid = _exclusion(pts, states)
        reason = invalid
        if not states and any(g["restricted_refs"] for g in gaps):
            reason = "。".join(dict.fromkeys(
                g["reason"] for g in gaps if g["restricted_refs"]
            ))
            if invalid:
                reason += "。" + invalid
        if not reason and previous:
            if previous["session_id"] == pts[0]["session_id"]:
                reason = "同场的不同动作实例，分别核对"
            elif positions != previous["positions"]:
                reason = "组位集合不同，整场合计分开看"
            elif previous["total"] is None or not all(
                (a, b) in edges for a, b in zip(previous["refs"], refs, strict=True)
            ):
                reason = next(
                    (r["breaks"][ref] for ref in refs for r in rows if ref in r["breaks"]),
                    "前后条件待核对",
                )
        previous = dict(
            session_id=pts[0]["session_id"],
            session_exercise_id=pts[0]["session_exercise_id"],
            date=pts[0]["date"],
            refs=refs,
            positions=positions,
            restriction_refs=[e["ref"] for e in states],
            restriction_notes=[e["note"] for e in states],
            break_refs=list(dict.fromkeys(i for g in gaps for i in g["refs"])),
            values=_vectors(pts),
            loads=[marks[ref]["load"] for ref in refs],
            rir=[marks[ref]["rir_label"] for ref in refs],
            total=None if invalid else sum(_vectors(pts)),
            reason=reason,
            planned=all(p.get("planned_work_sets") for p in pts),
        )
        runs.append(previous)
    name = rows[0]["name"]
    table = dict(name=name, exercise_id=rows[0]["exercise_id"], rows=runs, note="")
    if not all(r["planned"] for r in runs):
        table["note"] = "仅统计已记录的组，无法确认应做组数。"
    if len(runs) < 2 or any(r["reason"] for r in runs) or len(runs[0]["values"]) < 2:
        return table
    first, last = runs[0]["values"], runs[-1]["values"]
    diff = [b - a for a, b in zip(first, last, strict=True)]
    table.update(delta=diff)
    totals = [r["total"] for r in runs]
    same = len(set(totals)) == 1
    table["constant"] = same
    table["steady"] = all(r["values"] == first for r in runs)
    note = (
        f"{len(runs)} 场每场均为 {totals[0]:g} 次"
        if same
        else f"{len(runs)} 场合计分别为 {_numbers(totals)} 次"
    )
    if table["steady"]:
        note += f"，{len(first)} 组各自持平。"
    else:
        table["contrast"] = _slot_changes(runs, rows)
        note += "。" + table["contrast"] + "。"
        table["changes"] = "各组变化 " + "、".join(f"{v:+g}" if v else "0" for v in diff) + " 次。"
    table["note"] += note
    return table


def _reserve(points):
    if len(points) < 2 or points[0]["unit"] != "repetitions":
        return ""
    reps = _vectors(points)
    fixed = len(set(reps)) == 1
    if not fixed and not all(a <= b for a, b in pairwise(reps)):
        return ""
    exact = [v for p in points if (v := exact_reserve(p)) is not None]
    count = len(points)
    if len(exact) != count:
        return f"精确自报余力仅 {len(exact)}/{count} 场，不拼接整段变化。" if fixed else ""
    sequence = _numbers(exact)
    up = all(a <= b for a, b in pairwise(exact))
    down = all(a >= b for a, b in pairwise(exact))
    if up and down:
        return f"次数与自报余力均未见变化（余力 {sequence}）。" if fixed else ""
    if not fixed and exact[-1] >= exact[0]:
        return ""
    note = (
        ("次数持平" if fixed else f"次数 {reps[0]:g}→{reps[-1]:g}")
        + "，自报余力"
        + effort_direction(exact)
    )
    if fixed and (up or down):
        note += "，同样次数可能感觉" + ("更轻松" if up else "更吃力")
    if exact[-1] == exact[-2] and count > 2:
        note += f"，最近两次均为 {exact[-1]:g}"
    return note + f"（{sequence}）。"


def _restriction_lines(table):
    """Use only the original set's timestamp, never the date of an interrupted pair."""
    return [note for row in table["rows"] for note in row["restriction_notes"]]


def _coverage(table):
    runs = table["rows"]
    notes = _restriction_lines(table)
    gaps = defaultdict(list)
    for r in runs:
        if r["reason"] and not r["restriction_refs"]:
            gaps[r["reason"]].append(_date(r))
    if gaps or notes:
        notes.extend(
            table["name"] + "，" + "、".join(dates) + " " + reason for reason, dates in gaps.items()
        )
        return "。".join(notes) + "。"
    if len(runs) == 1:
        return f"{table['name']}仅 1 场（{_date(runs[0])}），暂无月内趋势。"
    return ""


def _local_change(table):
    """An ineligible total in one exercise cannot disqualify another exercise."""
    if gap := _coverage(table):
        return gap
    runs = table["rows"]
    name = table["name"]
    when = f"{_date(runs[0])} 至 {_date(runs[-1])}"
    if table.get("steady"):
        vector = runs[0]["values"]
        actual = f"，{len(vector)}×{vector[0]:g}" if len(set(vector)) == 1 else ""
        return f"{name} {len(runs)} 场各组持平{actual}（至 {_date(runs[-1])}）。"
    if table.get("constant"):
        return f"{name}（{runs[0]['loads'][0]}，{when}）{table['note']}"
    if "delta" in table:
        how = "" if all(r["planned"] for r in runs) else "已记录的"
        return f"{name}（{when}）{how}{table['contrast']}。" + table.get("execution_note", "")
    return f"{name}第 {runs[0]['positions'][0]} 组（{when}）{_numbers([r['total'] for r in runs])} 次。"


def _distribution(scope, tables, active, facts):
    candidates = [
        t
        for t in tables
        if t.get("constant") and not t["steady"] and all(r["planned"] for r in t["rows"])
    ]
    if not candidates:
        return
    # Keep the actual rows with each supplementary observation. The recent
    # decline and another exercise's monthly total may share a section only.
    parts = scope["distribution_parts"] = []
    for table in candidates:
        if peak := scope.get("highlight"):
            if peak["refs"][-1] not in table["rows"][-1]["refs"]:
                continue
        refs = [ref for visit in table["rows"] for ref in visit["refs"]]
        parts.append(dict(text=_local_change(table), refs=refs, exercise_id=table["exercise_id"]))
    # Keep the specific run, position change or execution restriction in front.
    # A turn in one slot still needs its high/low point and recent direction.
    rows = scope["rows"]
    if (
        scope.get("highlight") or scope.get("order") or scope.get("notes")
        or scope["guide"].get("execution_change")
        or len({t["name"] for t in tables}) != len(tables)
        or any(facts[r["series_id"]]["in_period"]["pattern"] == "fluctuating" for r in rows)
    ):
        # The complete companion task is already in the highlight reader.
        if parts:
            scope["notes"]["month"] = scope["notes"].get("month", "") + "".join(
                part["text"] for part in parts
            )
        scope["synthesis"] = "supplement"
        return
    falling = [
        r for r in rows
        if r["direction"] == "fall" and len(r["refs"]) >= 2
        and r["refs"][-2:] == r["recent_refs"][-2:]
        and not r["ambiguous"] and not r["unconfirmed"]
    ]
    if not falling:
        scope["notes"]["month"] = "".join(part["text"] for part in parts)
        scope["synthesis"] = "supplement"
        return
    primary = next(
        (t for t in candidates if t["exercise_id"] == active["exercise_id"]), candidates[0]
    )
    runs = primary["rows"]
    scope["titles"]["month"] = (
        f"{primary['name']}（{runs[0]['loads'][0]}）{len(runs)} 场每场均为 "
        f"{runs[0]['total']:g} 次，组间分布有变化"
    )
    scope["notes"]["month"] = (
        f"{_date(runs[0])} 至 {_date(runs[-1])}，{primary['contrast']}。"
        + primary.get("execution_note", "")
        + "".join(_local_change(t) for t in tables if t is not primary)
    )
    primary["show_changes"] = True
    scope["action_refs"] = [ref for r in falling for ref in r["refs"][-2:]]
    watch = "、".join(f"{r['name']}第 {r['position']} 组" for r in falling)
    scope["guide"].update(
        check_series=[r["series_id"] for r in falling],
        next=f"计划允许时，记录{watch}的实际休息和动作执行，看前面几组完成量相近时能否回升。",
        change="同条件回升会削弱相应组的回落判断，不能据此判断局部肌肉增长或流失。",
    )
    scope["synthesis"] = "distribution"


def _task_summary(scope, inventory, actions):
    """Bind a compact reading only when it preserves every active question."""
    progress = scope["progress"]
    if (not progress or scope.get("order") or scope.get("highlight") or scope.get("latest_tied_refs")
            or any(a.get("prior_observation") or a.get("stopped_refs") for a in actions)):
        return
    if len(progress) > 1:
        if scope.get("synthesis") == "distribution" and not any(
            item["execution_changed"] or item["kind"] in {"load","slots"} for item in progress
        ):
            return
        # A completed task keeps its own original references and conditions
        # even when a neighbouring task has a different load or fewer visits.
        if any(important_task(item) for item in progress):
            titles, notes = [], []
            for item in progress:
                if item["kind"] == "restricted":
                    titles.append(f"{item['name']} {item['sessions']} 场，受限组单列")
                    notes.append(item["restriction_note"] + item["short_note"])
                    continue
                title = item["title"]
                if item["execution_changed"] and item["kind"] not in {"load", "slots"}:
                    title += "。" + item["short_note"].rstrip("。")
                elif item["short_note"]:
                    notes.append(item["name"] + " · " + item["short_note"])
                titles.append(title)
            scope["titles"]["month"] = "。".join(titles)
            scope["notes"]["month"] = "".join(notes)
            scope["synthesis"] = "progress"
            return
        # Identical gaps are one limitation with an explicit affected list.
        # The per-exercise readings and all original groups remain in progress.
        if not all(p["missing"] for p in progress):
            return
        missing = defaultdict(list)
        for p in progress:
            missing[tuple(p["missing"])].append(p["name"])
        scope["titles"]["month"] = f"{scope['sessions']} 场、{len(progress)} 个动作、" + str(
            len({ref for p in progress for ref in p["refs"]})
        ) + " 组"
        scope["notes"]["month"] = "".join(
            "、".join(names) + "的" + "、".join(gaps) + "待确认。" for gaps, names in missing.items()
        ) + "暂不比较同条件表现。"
        scope["synthesis"] = "progress"
        return
    item, = progress
    points = [inventory[ref] for ref in item["refs"]]
    kind = item["kind"]
    multi = len(item["rows"][0]["refs"]) > 1
    if kind == "restricted":
        return
    if item["sessions"] == 1:
        if not multi or kind != "recorded" or scope.get("pending"):
            return
        scope["titles"]["month"] = item["title"]
        scope["notes"]["month"] = item["note"]
        scope["synthesis"] = "progress"
        return
    varied_load = len({p["load"] for p in points}) > 1
    devices = {p["condition"].get("equipment_instance_id") for p in points}
    varied_equipment = len(devices - {None, "", "unknown"}) > 1
    rows = scope["rows"]
    uniform_change = (
        multi and kind in {"rise", "fall"} and not item["missing"]
        and not scope["guide"].get("execution_change")
        and len({tuple(inventory[i]["value"] for i in r["refs"]) for r in rows}) == 1
        and all(len(r["recent_refs"]) == item["sessions"] for r in rows)
    )
    # A non-uniform change has a full-task reading too. Its synopsis must
    # retain the exact positions, their recent plateaus and the same span.
    qualified_change = (
        item["execution_changed"] and multi and not scope.get("synthesis")
        and kind in {"rise", "fall", "split", "recorded"}
        and not item["missing"] and "delta" in scope["tables"][0]
    )
    if not (
        kind in {"load", "slots"} or uniform_change or qualified_change
        or kind == "split" and any(t.get("constant") and not t.get("steady") for t in scope["tables"])
            and not any(r.get("planned") for t in scope["tables"] for r in t["rows"])
        or multi and kind == "separate" and (varied_load or varied_equipment)
        or multi and kind == "steady" and not item["prior_unknown"]
        or multi and all(r["unconfirmed"] for r in scope["rows"])
        or kind == "split" and not any("delta" in t for t in scope["tables"])
        or any(p.get("body_mass_kg") is not None or p["unit"] != "repetitions" for p in points)
        or multi and scope["guide"].get("execution_change")
    ):
        return
    scope["titles"]["month"] = item["title"]
    scope["notes"]["month"] = item["note"]
    scope["synthesis"] = "progress"
    if uniform_change:
        a, b = (inventory[i]["value"] for i in rows[0]["refs"][-2:])
        verb = "多做" if b > a else "少做"
        scope["titles"]["month"] += f"，最近各{verb} {abs(b - a):g} {rows[0]['unit']}"
        if not item["prior_unknown"]:
            return
    if qualified_change:
        return
    if kind == "load":
        # Keep the original last-run references, not a cross-weight delta.
        latest = item["rows"][-1]["refs"]
        earlier = item["rows"][-2]["refs"]
        scope["action_refs"] = latest if inventory[latest[0]]["load"] != inventory[earlier[0]]["load"] else earlier + latest
    if not scope["guide"].get("execution_change"):
        from .monthly_actions import task_check_refs

        selected = [] if item["missing"] and kind != "separate" else task_check_refs(item, inventory)
        scope["action_refs"] = selected
        scope["guide"].update(
            check_refs=selected,
            next=item["next"],
            change="同一条件下再次完成才能核实，换重、换器械或缺项时分开看。",
        )


def peak_reading(row, inventory):
    point, end = inventory[row["peaks"][0]], inventory[row["refs"][-1]]
    return (
        f"{row['name']}第 {row['position']} 组在 {_date(point)} 达到月内高点 "
        f"{point['value']:g} {row['unit']}，{_date(end)} 为 {end['value']:g} {row['unit']}。"
    )


def _month(scope, facts, inventory, marks, active, permitted):
    tasks = defaultdict(list)
    edges = set()
    effort = defaultdict(list)
    for row in scope["rows"]:
        tasks[row["exercise_id"]].append(row)
        points = [inventory[ref] for ref in row["refs"]]
        fact = facts[row["series_id"]]
        if fact.get("prior_work_unknown"):
            scope["notes"]["month"] = (
                "按实记次数列出。缺组开始时刻，前序完成量待核，不能确认同条件走势。"
            )
            continue
        edges.update((p["from_ref"], p["to_ref"]) for p in fact["in_period"]["transitions"])
        if not row["breaks"] and len(fact["in_period"]["transitions"]) == len(points) - 1:
            if note := _reserve(points):
                effort[note].append(row)
    events = {event["ref"]: event for event in scope["restrictions"]}
    tables = scope["tables"] = [
        _set_table(rows, inventory, marks, edges, events) for rows in tasks.values()
    ]
    by_exercise = {table["exercise_id"]: table for table in tables}
    for item in scope["progress"]:
        table = by_exercise[item["exercise_id"]]
        if item["kind"] == "restricted":
            # Keep both the dated event and later comparison interruptions.
            item["restriction_note"] = _coverage(table)
        elif "delta" in table and item["execution_changed"]:
            # This table spans the same complete, qualified visits as the task.
            # Reuse the execution evidence only, not the separate slot narrative.
            table["execution_note"] = execution_note(item)
            table["note"] += table["execution_note"]
    if not permitted or not active:
        return
    rows = scope["rows"]
    if scope.get("highlight"):
        peak = active["peaks"]
        if len(peak) == 1:
            scope["notes"]["month"] = peak_reading(active, inventory)
            scope["peak_note"] = scope["notes"]["month"]
            scope["synthesis"] = "supplement"
    _distribution(scope, tables, active, facts)
    if scope.get("order") or scope.get("highlight"):
        return
    if not scope.get("synthesis") and not scope["notes"]:
        gaps = [dict(text=text, exercise_id=t["exercise_id"],
                     refs=[i for r in t["rows"] for i in r["refs"]]) for t in tables
                if any(len(r["refs"]) > 1 for r in t["rows"]) and (text := _coverage(t))]
        if gaps:
            scope["coverage_parts"] = gaps
            scope["notes"]["month"] = "".join(g["text"] for g in gaps)
            scope["synthesis"] = "supplement"
    for note, group in effort.items():
        if (
            len(group) == len(rows)
            and len({tuple(r["sessions"]) for r in group}) == 1
            and len(tasks) == 1
        ):
            if not scope.get("synthesis"):
                subject = group[0]["name"]
                if len(group) > 1:
                    subject += f" {len(group)} 组"
                else:
                    subject += f"第 {group[0]['position']} 组"
                scope["titles"]["month"] = subject + " · " + note.rstrip("。")
                scope["notes"]["month"] = "自报感受受动作幅度和休息影响，不能直接决定调重。"
                scope["synthesis"] = "effort"
                if len(group) == 1:
                    reps = _vectors([inventory[ref] for ref in group[0]["refs"]])
                    if len(set(reps)) > 1:
                        scope["guide"]["next"] = (
                            "按计划核对相近努力程度和执行条件下能否保持，记录实际休息。"
                        )
        else:
            for r in group:
                r["context"] = note
                table = next(t for t in tables if t["exercise_id"] == r["exercise_id"])
                reserves = {exact_reserve(inventory[i]) for i in r["refs"]}
                if not table.get("execution_note") and (len(reserves) > 1 or None in reserves):
                    table["note"] += r["label"] + "，" + note


def _week_title(rows, mode):
    # One latest set per slot. Never erase an equipment or side distinction.
    if len({(r["exercise_id"], r["position"]) for r in rows}) != len(rows) or any(
        not r["position"] for r in rows
    ):
        return ""
    if len({r["name"] for r in rows}) != len({r["exercise_id"] for r in rows}):
        return ""
    if (
        mode == "aligned"
        and len(rows) > 1
        and len({r["exercise_id"] for r in rows}) == 1
        and len({tuple(r["sessions"]) for r in rows}) == 1
        and all(r[mode]["sizes"] == [0, len(r["sessions"])] and not r["unconfirmed"] for r in rows)
    ):
        return f"{rows[0]['name']}的 {len(rows)} 个工作组暂无同期对照"
    deltas = [r[mode]["delta"] for r in rows]
    if any(d is None for d in deltas) or len({r["unit"] for r in rows}) != 1:
        return ""
    same_period = len({tuple(r[mode].get("sizes", ())) for r in rows}) == 1
    if not same_period or len({tuple(r["sessions"]) for r in rows}) != 1:
        return ""
    unit = rows[0]["unit"]
    more, less = ("多", "少") if mode == "last" else ("高", "低")

    def change(n):
        return "持平" if not n else (more if n > 0 else less) + f" {abs(n):g} {unit}"

    exercises = defaultdict(list)
    for r in rows:
        exercises[r["exercise_id"]].append(r)
    if not any(len(group) > 1 for group in exercises.values()):
        return ""
    if len(set(deltas)) == 1:
        subject = rows[0]["name"] if len(exercises) == 1 else f"{len(exercises)} 个动作"
        comparison = "上次" if mode == "last" else "上周同期"
        return (
            f"{subject}的 {len(rows)} 个工作组均"
            + ("比" if deltas[0] else "与")
            + comparison
            + change(deltas[0])
        )
    parts = []
    for group in exercises.values():
        changes = []
        for r in sorted(group, key=lambda r: r["position"]):
            if d := r[mode]["delta"]:
                slot = r["position"]
                label = "首组" if slot == 1 else f"第 {slot} 组"
                changes.append(label + change(d))
        if changes:
            parts.append(group[0]["name"] + "，".join(changes))
    if count := deltas.count(0):
        parts.append(f"其余 {count} 组持平")
    return "，".join(parts)


def _last_task(scope, inventory, marks):
    """A cross-week pair is a separate reading, never part of this week's count."""
    rows = scope["rows"]
    if len(scope["progress"]) != 1 or any(
        r["last"].get("tied") or len(r["last"]["refs"]) != 2
        or r["last"].get("display_before") is None
        or r["unconfirmed"] or not r["position"] for r in rows
    ):
        return
    pairs = [r["last"]["refs"] for r in sorted(rows, key=lambda r: r["position"])]
    exercise = rows[0]["exercise_id"]
    visits = [[inventory[i] for i in ids] for ids in zip(*pairs, strict=True)]
    if any(len({p["session_exercise_id"] for p in v}) != 1 for v in visits):
        return
    refs = {p["id"] for v in visits for p in v}
    sessions = {v[0]["session_id"] for v in visits}
    if any(p["id"] not in refs for p in inventory.values()
           if p["exercise_id"] == exercise and p["session_id"] in sessions):
        return
    task = describe_task(exercise, rows[0]["name"], visits, marks)
    if task["kind"] not in {"load", "slots"} or not any(
        a["load"] != b["load"] for a, b in zip(*visits, strict=True)
    ):
        return
    scope["prior_task"] = task
    dates = " 至 ".join(_date(v[0]) for v in visits)
    scope["titles"]["last"] = "最近两场 · " + task["title"]
    scope["notes"]["last"] = f"{dates}，按原组位核对。" + task["note"]
    scope["action_refs"] = task["refs"]
    scope["synthesis"] = "progress"


def _week(scope, inventory, active, permitted):
    rows = scope["rows"]
    for mode in ("last", "aligned"):
        ordered = sorted(
            rows, key=lambda r: (
                r[mode]["delta"] == 0 or r[mode].get("recorded_delta") == 0,
                r[mode]["delta"] is None and not r[mode].get("record_change"), r != active
            )
        )
        for i, r in enumerate(ordered):
            r.setdefault("order_index", {})[mode] = i
            r.setdefault("fold", {})[mode] = (
                r[mode]["delta"] == 0
                and len(rows) > 1
                and any(x[mode]["delta"] not in (0, None) for x in rows)
            )
        if title := _week_title(rows, mode):
            scope["titles"][mode] = title
    if not active:
        return
    pair = active["last"]
    same = [r for r in rows if r["exercise_id"] == active["exercise_id"]]
    same.sort(key=lambda r: r["position"] or 0)
    if all(r["last"]["delta"] is not None for r in same) and len(same) > 1:
        ends = [[inventory[r["last"]["refs"][i]] for r in same] for i in (0, 1)]
        if all(len({p["session_id"] for p in pts}) == 1 and not _exclusion(pts) for pts in ends):
            a, b = ends
            changes = [
                f"第 {p['set_position']} 组 {p['value']:g}→{q['value']:g}"
                for p, q in zip(a, b, strict=True)
                if p["value"] != q["value"]
            ]
            if len(changes) <= 2 and changes:
                left, right = sum(_vectors(a)), sum(_vectors(b))
                total = f"均为 {left:g}" if left == right else f"{left:g}→{right:g}"
                kind = (
                    ""
                    if a[0].get("planned_work_sets") and b[0].get("planned_work_sets")
                    else "已记录的"
                )
                dates = (
                    [_date(p) for p in (a[0], b[0])]
                    if a[0]["date"][:4] == b[0]["date"][:4]
                    else [a[0]["date"], b[0]["date"]]
                )
                note = (
                    f"{dates[0]} 至 {dates[1]}，{active['name']}"
                    + "、".join(changes)
                    + f" 次，{kind}{len(a)} 组合计{total} 次。"
                )
                if scope["sessions"] == 1:
                    note += "本周只记录 1 场，无周内走势。"
                scope["notes"]["last"] = note
                if (
                    permitted
                    and all(r["last"]["delta"] is not None for r in rows)
                    and len(same) >= 3
                    and any(r["last"]["delta"] > 0 for r in same)
                    and any(r["last"]["delta"] < 0 for r in same)
                ):
                    scope["synthesis"] = "split"
    if (
        pair.get("reason")
        and len(pair["refs"]) == 2
        and all(r["last"]["delta"] is None for r in rows)
        and not any(r["unconfirmed"] for r in rows)
    ):
        a, b = [inventory[ref] for ref in pair["refs"]]
        if pair.get("display_before") is not None and b["value"] is not None:
            scope["titles"]["last"] = (
                f"{active['name']}第 {active['position']} 组 · {pair['reason']}，分开看"
            )
            scope["notes"]["last"] = (
                f"{_date(a)} {pair['previous_load']} × {a['value']:g} {active['unit']}，{_date(b)} {active['load']} × {b['value']:g} {active['unit']}。"
            )
    if active["aligned"]["delta"] is not None:
        item = active["aligned"]
        a, b = item["sizes"]
        scope["notes"]["aligned"] = (
            f"{active['name']}第 {active['position']} 组 · 上周同期 {a} 场与本周 {b} 场中位数 {item['before']:g}→{item['after']:g} {active['unit']}。下一步依据最近实绩。"
        )


def _week_scope(scope, inventory, active, permitted):
    rows = scope["rows"]
    qualified = [r for r in rows if r["last"]["delta"] is not None]
    other = [r for r in rows if r["last"]["delta"] is None]
    if (
        qualified
        and other
        and active in qualified
        and all(r["last"].get("previous_load") for r in other)
    ):
        lead = active["last"]["delta"]
        if lead:
            change = ("多" if lead > 0 else "少") + f" {abs(lead):g} {active['unit']}"
            parts = [f"{active['name']}第 {active['position']} 组{change}"]
            for r in other:
                parts.append(f"{r['name']}第 {r['position']} 组" + r["last"]["reason"])
            if equal := sum(r["last"]["delta"] == 0 for r in qualified):
                parts.append(f"{equal} 组持平")
            if rest := sum(bool(r["last"]["delta"]) for r in qualified) - 1:
                parts.append(f"另有 {rest} 组变化")
            scope["titles"]["last"] = "，".join(parts)
    if (
        not permitted
        or other
        or not _week_title(rows, "last")
        or len({r["exercise_id"] for r in rows}) < 2
    ):
        return
    delta = active["last"]["delta"]
    if not delta or not all(r["last"]["delta"] == delta for r in rows):
        return
    if (
        any(r["context"] or r["unconfirmed"] for r in rows)
        or len({tuple(inventory[i]["session_id"] for i in r["last"]["refs"]) for r in rows}) != 1
    ):
        return
    a, b = [inventory[ref] for ref in active["last"]["refs"]]
    scope["notes"]["last"] = f"{_date(a)} 至 {_date(b)}，逐组对照相同条件的实绩。"
    if scope["sessions"] == 1:
        scope["notes"]["last"] += "本周只记录 1 场，无周内走势。"
    scope["guide"]["next"] = "下次有安排时，按原顺序记录实际休息和努力程度，" + (
        "看同条件下的增加能否保持。" if delta > 0 else "核对回落是否重复。"
    )
    scope["action_refs"] = scope["finding_refs"]["last"]
    scope["synthesis"] = "uniform"


def _raw_focus(scope, actions, inventory, weekly):
    """A single changed count can be the question, even without a qualified trend."""
    if scope.get("order") or scope.get("highlight") or scope.get("synthesis"):
        return
    rows = scope["rows"]
    if weekly:
        changed = [r for r in rows if r["last"].get("recorded_delta")]
        if (len(changed) != 1 or any(r["last"]["delta"] is not None
                or "recorded_delta" not in r["last"] for r in rows)):
            return
        row = changed[0]
        a, b = (inventory[i] for i in row["last"]["refs"])
        subject = f"{row['name']}第 {row['position']} 组"
        scope["titles"]["last"] = (f"{subject}，{_date(a)} {a['value']:g} 次，"
                                   f"{_date(b)} {b['value']:g} 次，{row['last']['record_change']}")
        scope["notes"]["last"] = row["last"]["reason"] + "，不能确认同条件变化。"
        if len(rows) > 1:
            scope["notes"]["last"] += f"其余 {len(rows)-1} 组记录值持平。"
        scope["action_refs"] = list(row["last"]["refs"])
        scope["raw_series"] = [row["series_id"]]
    else:
        if any(len(r["refs"]) != 1 for r in rows):
            return
        pending = {p.get("series_id"): p for p in scope.get("pending", ()) if p.get("receipt")}
        relevant = [r for r in rows if r["series_id"] in pending
                    and len(pending[r["series_id"]]["refs"]) == 2
                    and inventory[pending[r["series_id"]]["refs"][0]]["value"] != inventory[r["refs"][0]]["value"]
                    and r["refs"][0] == pending[r["series_id"]]["refs"][-1]
                    and any(a["series_id"] == r["series_id"] and (a.get("prior_observation") or {}).get("separate_actual")
                            for a in actions)]
        if not relevant:
            return
        scope["raw_series"] = [r["series_id"] for r in relevant]
        scope["action_refs"] = [ref for r in relevant for ref in pending[r["series_id"]]["refs"]]
        subject = "、".join(f"{r['name']}第 {r['position']} 组" for r in relevant)
    scope["guide"].update(next=f"按计划轮到{subject}时，记下组前完成量、实际休息和次数。",
                          change="分别与同动作同位置对照，条件相近时再看次数能否保持。")


def summarize(scope, facts, inventory, marks, actions, weekly, detail):
    rows = scope["rows"]
    scope["progress"] = recorded_progress(rows, inventory, marks)
    lookup = {r["series_id"]: r for r in rows}
    active = next((lookup[a["series_id"]] for a in actions if a["series_id"] in lookup), rows[0])
    if scope.get("highlight"):
        active = lookup[scope["highlight"]["series_id"]]
    if scope.get("order"):
        active = lookup[(scope["order"].get("series_ids") or [scope["order"]["series_id"]])[0]]
    scope["notes"] = {}
    scope["action_refs"] = (
        (active["last"].get("evidence_refs") or active["last"]["refs"])
        if weekly
        else active["refs"][-2:]
    )
    falling = [r for r in rows if r["direction"] == "fall"]
    if scope.get("order"):
        scope["action_refs"] = scope["order"]["refs"]
    elif (
        len(falling) > 1
        and scope["guide"].get("next")
        and all(r["position"] == active["position"] for r in falling)
    ):
        scope["action_refs"] = [
            ref for r in falling for ref in (r["last"]["refs"] if weekly else r["refs"][-2:])
        ]
    modes = ("last", "aligned") if weekly else ("month",)
    scope["finding_refs"] = {
        m: list(
            dict.fromkeys(
                ref
                for row in rows
                for ref in (
                    row["refs"] if m == "month" else row[m].get("evidence_refs") or row[m]["refs"]
                )
            )
        )
        for m in modes
    }
    permitted = all(
        a["plan_status"] in {"selected", "not_selected"} and not a.get("stopped_refs")
        for a in actions
    )
    if weekly:
        _week(scope, inventory, active, permitted)
        if not detail and not any(a.get("prior_observation") for a in actions):
            _week_scope(scope, inventory, active, permitted)
            if permitted:
                _last_task(scope, inventory, marks)
        if detail:
            scope["followup_focus"] = detail
            scope["titles"]["last"] = detail["title"]
            scope["notes"]["last"] = detail["reason"]
            scope["action_refs"] = detail["refs"]
            scope["finding_refs"]["last"] = list(detail["refs"])
            if detail["after"] is None:
                scope["finding_refs"]["last"].extend(
                    ref for row in rows for ref in row["refs"] if row["position"] == 1
                )
            else:
                scope["finding_refs"]["last"].extend(
                    ref
                    for row in rows
                    if row["position"] and row["position"] < detail["position"]
                    for ref in row["last"]["refs"]
                    if inventory[ref]["session_id"]
                    in {inventory[i]["session_id"] for i in detail["refs"]}
                )
            if permitted:
                scope["guide"].update(next=detail["action"])
            if detail.get("revisit"):
                scope["guide"]["change"] = detail["revisit"] + (
                    "未记录的组不按零次计算。" if detail["after"] is None else "")
            scope["synthesis"] = "followup"
    else:
        _month(scope, facts, inventory, marks, active, permitted)
        if permitted:
            _task_summary(scope, inventory, actions)
        if (
            not scope["notes"]
            and len(falling) > 1
            and all(len(r["peaks"]) == 1 and not r["breaks"] for r in falling)
        ):
            ref = falling[0]
            aligned = ref["aligned"]
            trace = [(_date(inventory[i]), inventory[i]["value"]) for i in ref["refs"]]
            if aligned["delta"] is not None and all(
                r["sessions"] == ref["sessions"]
                and r["unit"] == ref["unit"]
                and [(_date(inventory[i]), inventory[i]["value"]) for i in r["refs"]] == trace
                and r["aligned"]["delta"] == aligned["delta"]
                and r["aligned"]["sizes"] == aligned["sizes"]
                for r in falling
            ):
                peak = inventory[ref["peaks"][0]]
                scope["notes"]["month"] = (
                    f"回落的 {len(falling)} 项均在 {_date(peak)} 达到 {peak['value']:g} {ref['unit']}，"
                    f"{trace[-1][0]} 为 {trace[-1][1]:g} {ref['unit']}。全月中位数 {aligned['after']:g} {ref['unit']}，"
                    f"较此前 {aligned['sizes'][0]} 场 {aligned['delta']:+g} {ref['unit']}。"
                )

    if permitted and not detail:
        _raw_focus(scope, actions, inventory, weekly)


def bind_month_context(graph, brief):
    """Keep an unscaled self-report attached to the cited work set, never a fatigue score."""
    if len(graph["scopes"]) != 1:
        return
    scope = graph["scopes"][0]
    if scope.get("latest_tied_refs"):
        return
    refs = set(scope["action_refs"]).intersection(scope["proofs"]["body"])
    if not refs:
        return
    point = max((graph["marks"][ref] for ref in refs), key=lambda p: instant(p["occurred_at"]))
    if point["date"] != scope["dates"][-1]:
        return
    observations = [o for o in point["observations"] if o["metric"] == "STATE-FATIGUE"]
    if len(observations) != 1 or observations[0]["protocol"]:
        return
    value = observations[0]["value"]
    if not isinstance(value, (float, int)):
        return
    note = (
        f"{_date(point)} 练前自报疲劳为 {value:g}。量表未确认，不能按数值判断疲劳程度，"
        "下次核对实际感受和热身表现。"
    )
    brief["body"] += note
    if scope["guide"].get("sleep"):
        scope["guide"]["sleep"] += note


def compact_retest(scope, brief, claims, actions, marks, weekly):
    """Collapse repeated single-visit rows only with a complete position-to-reference map."""
    from .observation_handoff import handoff
    from .report_graph import _weekly_table

    rows = scope["rows"]
    if not scope.get("raw_series") or len(rows) < 2 or scope.get("latest_tied_refs"):
        return
    lines = []
    if weekly:
        order = _weekly_table(rows, marks)
        if not order or scope["sessions"] != 1 or len({r["last"]["reason"] for r in rows}) != 1:
            return
        by_id = {r["series_id"]: r for r in rows}
        if [by_id[s]["position"] for s in order] != list(range(1, len(order) + 1)):
            return
        pairs = [by_id[s]["last"]["refs"] for s in order]
        if any(not marks[i]["session_exercise_id"] for pair in pairs for i in pair):
            return
        intro = scope["titles"]["last"] + "。" + scope["notes"]["last"]
        lines.append((intro, order))
        note = f'{scope["label"]}｜本周 1 场，无周内走势。'
        for refs in zip(*pairs, strict=True):
            first = marks[refs[0]]
            values = "、".join(f'{marks[i]["value"]:g}' for i in refs)
            note += f'{_date(first)} {first["load"]}，第 1 至 {len(refs)} 组依次为 {values} 次。'
        lines.append((note, order))
    else:
        tables = scope.get("tables", [])
        if len({t["name"] for t in tables}) != len(tables):
            return
        series = {r["refs"][0]: r["series_id"] for r in rows if len(r["refs"]) == 1}
        seen = []
        for table in tables:
            if len(table["rows"]) != 1:
                return
            entry = table["rows"][0]
            refs = entry["refs"]
            if (entry["total"] is None or entry["reason"] or len(refs) < 2
                    or not set(refs) <= series.keys()):
                return
            seen.extend(refs)
            values = "、".join(f"{n:g}" for n in entry["values"])
            text = (f'{_date(entry)} {table["name"]}（{entry["loads"][0]}）'
                    f'第 1 至 {len(refs)} 组依次为 {values} 次。')
            lines.append((text, [series[i] for i in refs]))
        if len(seen) != len(rows) or set(seen) != set(series):
            return
        lines.insert(0, (f'{scope["label"]}｜本月每项仅 1 场，跨场记录不足。', list(series.values())))
    claims[:] = [c for c in claims if c["role"] != "finding"]
    claims.extend(dict(role="finding", text=t, series_ids=ids) for t, ids in lines)
    brief["finding"] = "".join(t for t, _ in lines) + handoff(
        actions, monthly=not weekly, claims=claims
    )


def scope_finding(scope, mode):
    prefix = scope["label"] + "｜组位分化。" if scope.get("synthesis") == "distribution" else ""
    return prefix + scope["titles"][mode].rstrip("。") + "。" + scope["notes"].get(mode, "")


def bind_summary(scope, brief, claims, references):
    """Bind the same signed choice to navigation, downloadable text and the next issue."""
    weekly = references is not None
    mode = "last" if weekly else "month"
    kind = scope.get("synthesis")
    if scope.get("raw_series"):
        ids = scope["raw_series"]
        brief.update(action=scope["guide"]["next"], update=scope["guide"]["change"])
        claims[:] = [c for c in claims if c["role"] != "action"]
        claims.append(dict(role="action", text=brief["action"], series_ids=ids))
        if weekly:
            references["action"] = ids
            intro = scope["titles"]["last"] + "。" + scope["notes"]["last"]
            brief["finding"] = intro + brief["finding"]
            claims.append(dict(role="finding", text=intro, series_ids=[r["series_id"] for r in scope["rows"]]))
    if kind == "supplement":
        from .work_inventory import supplements

        for part in supplements(scope):
            brief["finding"] += part["text"]
            claims.append(part)
        kind = None
    if not kind:
        # A common action can refer to several equally important work positions.
        # Use its own signed series, preserving a dedicated order or highlight trace.
        if not (scope.get("order") or scope.get("highlight") or scope["guide"].get("next")):
            action_ids = set(
                references["action"]
                if weekly
                else (
                    sid
                    for claim in claims
                    if claim["role"] == "action"
                    for sid in claim["series_ids"]
                )
            )
            subjects = [r for r in scope["rows"] if r["series_id"] in action_ids]
            if len(subjects) > 1 and not weekly:
                scope["action_refs"] = [ref for r in subjects for ref in r["refs"][-2:]]
        return
    detail = scope.get("followup_focus")
    ids = [r["series_id"] for r in scope["rows"] if set(r["refs"]) & set(scope["action_refs"])]
    if detail:
        ids = [detail["series_id"]]
    guide = scope["guide"]
    finding = scope_finding(scope, mode)
    if kind == "split":
        guide["sleep"] = brief["body"]
    if kind == "effort":
        finding += brief["finding"]
    if detail:
        if not references["body"]:
            brief["body"] = "缺少可比的练前身体配对，不能据此判断恢复。"
        if detail["after"] is None:
            brief["update"] = "未记录的组仍待观察，不按零次计算。"
        elif detail["status"] == "observed_under_changed_conditions":
            brief["update"] = "两次记录分开看，同条件判断待核实。"
        if any(r["exercise_id"] != detail["exercise_id"] for r in scope["rows"]):
            finding += brief["finding"]
    for role, text in (("finding", finding), ("action", guide.get("next"))):
        if not text:
            continue
        series = ids if role == "action" or detail else [r["series_id"] for r in scope["rows"]]
        brief[role] = text
        claims[:] = [c for c in claims if c["role"] != role]
        claim = dict(role=role, text=text, series_ids=series)
        if not weekly and role == "action":
            if "check_refs" in guide:
                claim["check_refs"] = guide["check_refs"]
            elif guide.get("check_series"):
                claim["series_ids"] = guide["check_series"]
        if not weekly and role == "finding" and len(scope.get("progress", ())) == 1 and kind in {"distribution","progress"}:
            claim.update(kind="task",run_refs=scope["progress"][0]["refs"])
        claims.append(claim)
        if weekly:
            references[role] = series
    if guide.get("change"):
        brief["update"] = guide["change"]
