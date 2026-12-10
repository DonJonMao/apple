"""Read complete monthly/weekly actuals from the existing frozen strength series."""
from __future__ import annotations

from collections import defaultdict
from datetime import date

from healthzip.analytics.muscle_task_evidence import task_class
from healthzip.science.contracts import canonical_hash, finite, instant

from .report_reading import number, outcome_unit_label

_LOAD_BASIS = {"per_dumbbell_kg": "每只 ", "plates_per_side_kg": "单边片重 ",
               "added_load_kg": "附重 ", "assistance_setting": "辅助负荷 "}
_DYNAMIC = {"rir": "所记余力（RIR）", "rest_seconds": "组前休息", "exercise_position": "动作顺序",
            "prior_completed_work_sets": "前序工作组数"}
_DIRECTION = {"continuous_down": "down", "last_drop": "down", "down_with_ties": "down", "two_down": "down",
              "continuous_up": "up", "up_with_ties": "up", "two_up": "up", "same": "same", "mixed": "mixed"}
_RANK = {"continuous_down": 0, "continuous_up": 0, "mixed": 1, "last_drop": 2, "down_with_ties": 2,
         "up_with_ties": 2, "two_down": 3, "two_up": 3, "same": 4, "one": 5, "unpaired": 6}


def _local_day(value):
    day = date.fromisoformat(value)
    return f"{day.month}/{day.day}"


def _point(row, series):
    condition = {**(row.get("physical_condition") or {}), **(row.get("condition") or {})}
    recorded = finite(row.get("recorded_load"))
    return {**{key: row.get(key) for key in ("record_id", "source_record_id", "revision", "session_id",
            "session_exercise_id", "date", "occurred_at", "value", "exercise_position",
            "rir", "rir_interval", "rpe", "rpe_scale", "rest_seconds", "quality", "pain_flag", "stop_reason")},
            "prior_completed_work_sets": row.get("prior_completed_work_sets") if row.get("set_started_at") else None,
            "comparison_eligible": bool(row.get("comparison_eligible")),
            "limitations": list(dict.fromkeys([*row.get("condition_limitations", ()),
                                                *row.get("outcome_limitations", ())])),
            "set_position": series.get("position"), "load": recorded, "load_unit": row.get("recorded_unit"),
            "load_basis": series.get("load_basis"), "normalized_load": row.get("load"),
            "normalized_unit": row.get("unit"), "condition": condition, "protocol": series.get("protocol"),
            "predeclared_reference": bool(row.get("reference_set"))}


def actual_inventory(multi, window):
    """Actual completed work groups only, clipped to the report's own local window."""
    if not window.get("start") or not window.get("observed_end"):
        return []
    start, stop = (instant(window[key]) for key in ("start", "observed_end"))
    inventory = []
    for series in multi.get("strength", ()):
        if series.get("set_type") != "work":
            continue
        points = [_point(row, series) for row in series["points"]
                  if row.get("value") is not None and row.get("occurred_at")
                  and start <= instant(row["occurred_at"]) < stop]
        if points:
            points.sort(key=lambda row: (instant(row["occurred_at"]), str(row["record_id"])))
            inventory.append((series, points))
    return inventory


def _pattern(points):
    values = [row["value"] for row in points]
    sessions = {row["session_id"] for row in points} - {None}
    if len(values) == 1:
        return "one", 0, 0, 0
    if len(sessions) != len(points) or not all(row["comparison_eligible"] for row in points):
        return "unpaired", 0, 0, 0
    deltas = [right - left for left, right in zip(values, values[1:])]
    up, down = sum(delta > 0 for delta in deltas), sum(delta < 0 for delta in deltas)
    same = len(deltas) - up - down
    if len(values) == 2:
        code = "two_down" if down else "two_up" if up else "same"
    elif not (up or down):
        code = "same"
    elif up and down:
        code = "mixed"
    elif down == len(deltas) or up == len(deltas):
        code = "continuous_down" if down else "continuous_up"
    elif down == 1 and deltas[-1] < 0:
        code = "last_drop"
    else:
        code = "down_with_ties" if down else "up_with_ties"
    return code, up, down, same


def _condition_reading(points):
    # The series already partitions known equipment, setup, load, and set position.
    # Here we retain changes and unknowns in execution during the original sets.
    unknown, varied, equal = [], [], []
    effort = [row["rir"] if row["rir"] is not None else row.get("rir_interval") for row in points]
    for field in _DYNAMIC:
        values = effort if field == "rir" else [row[field] for row in points]
        first = next((value for value in values if value is not None), None)
        if any(value is None for value in values):
            unknown.append(field)
        if any(value is not None and value != first for value in values):
            varied.append(field)
        elif first is not None and field not in unknown and len(points) > 1:
            equal.append(field)
    rpe_values = [(row["rpe"], row["rpe_scale"]) for row in points if row.get("rpe") is not None]
    if len(set(rpe_values)) > 1:
        varied.append("rpe")
    if rpe_values and (len(rpe_values) != len(points) or any(scale is None for _, scale in rpe_values)):
        unknown.append("rpe")
    labels = {**_DYNAMIC, "rpe": "主观用力（RPE）"}
    text = []
    if len(points) > 1:
        if varied:
            text.append("、".join(labels[key] for key in varied) + "有变化。")
        if unknown:
            text.append("、".join(labels[key] for key in unknown) + "记录不全。")
    return {"unknown": unknown, "changed": varied, "consistent": equal}, "".join(text)


def _describe(code, values, n, unit, up, down, same):
    if code == "one":
        return f"本期这组有 1 条实际记录，完成 {number(values[0])} {unit}。"
    if code == "unpaired":
        return f"有 {len(values)} 条实际记录，暂无法按场唯一对照。"
    if code == "same":
        return f"{n} 场均完成 {number(values[0])} {unit}。"
    if code in {"continuous_down", "continuous_up"}:
        rate = f"{down} 次相邻下降" if down else f"{up} 次相邻增加"
        return f"按这 {n} 场记录逐次{'减少' if down else '增加'}，共 {rate}。"
    if code in {"last_drop", "two_down", "two_up"}:
        delta = values[-1] - values[-2]
        last = f"末次{'减少' if delta < 0 else '增加'} {number(abs(delta))} {unit}。"
        return f"前 {n - 1} 场相同，" + last if code == "last_drop" else f"两次可比组位的记录中，{last}"
    if code == "mixed":
        where = "低于" if values[-1] < values[0] else "高于" if values[-1] > values[0] else "等于"
        return f"期间有升有降，末次{where}首次。"
    return f"{n} 场中有 {down or up} 次相邻{'下降' if down else '增加'}、{same} 次相同。"


def _track(series, points, roles):
    values = [row["value"] for row in points]
    unit = outcome_unit_label(series.get("unit"))
    code, up, down, same = _pattern(points)
    sessions = len({row["session_id"] for row in points} - {None})
    conditions, condition_reading = _condition_reading(points)
    names = [series["exercise"]]
    load = points[-1]["load"]
    load_basis = series.get("load_basis")
    if load is not None and points[-1]["load_unit"] == "level":
        names.append(f"器械刻度 {number(load)}")
    elif load is not None and points[-1]["load_unit"]:
        names.append(f"{_LOAD_BASIS.get(load_basis, '')}{number(load)} {points[-1]['load_unit']}")
    elif load_basis == "bodyweight_no_external":
        names.append("自重")
    names.append(f"原第 {series['position']} 组" if series.get("position") is not None else "原组位未记录")
    if not series.get("condition_known"):
        condition_reading += "器械或动作设置记录不足，暂不能按相同条件对照。"
    dates = [_local_day(row["date"]) for row in points]
    dates_label = "、".join(dict.fromkeys(dates)) if len(dates) <= 8 else f"{dates[0]} 至 {dates[-1]}，共 {sessions} 场"
    originals = [[point["record_id"], point["revision"]] for point in points]
    description = _describe(code, values, sessions, unit, up, down, same)
    sequence = ("→".join(number(value) for value in values) + f" {unit}。") if code not in {"same", "one"} else ""
    if code in {"same", "one"}:
        overview = f"{sessions} 场均为 {number(values[0])} {unit}" if code == "same" else f"{number(values[0])} {unit}"
    elif code in {"mixed", "last_drop", "unpaired"}:
        overview = sequence + description
    else:
        overview = sequence.rstrip("。")
    comparison_status = ("unpaired" if code == "unpaired" else "condition_changed" if conditions["changed"]
                         else "condition_unknown" if conditions["unknown"] else "recorded_conditions_agree")
    last = points[-1]
    return {"id": "coach-track:" + canonical_hash([series["series_id"], originals, sorted(roles)]),
            "series_id": series["series_id"], "exercise_id": series.get("exercise_id"), "exercise": series["exercise"],
            "definition_version": last["condition"].get("definition_version"), "position": series.get("position"),
            "mode": series.get("measurement_mode", "repetitions"), "unit": unit, "load": load,
            "load_unit": last["load_unit"], "load_basis": load_basis, "condition_key": series.get("condition_key"),
            "protocol": series.get("protocol"), "condition_known": bool(series.get("condition_known")),
            "pattern": code, "pattern_basis": "all_current_actuals_unique_original_group_per_session",
            "adjacent_changes": {"up": up, "down": down, "same": same}, "comparison_status": comparison_status,
            "target_roles": sorted(roles), "conditions": conditions, "condition_reading": condition_reading,
            "label": " · ".join(names), "dates_label": dates_label, "observation": sequence + description,
            "overview": overview,
            "values": values, "originals": originals, "points": points, "session_count": sessions,
            "predeclared_reference": any(point["predeclared_reference"] for point in points),
            "record": {key: last[key] for key in ("date", "session_id", "record_id", "revision")}}


def actual_tracks(inventory, *, members=None, excluded=()):
    rows = []
    for series, originals in inventory:
        groups, roles = defaultdict(list), defaultdict(set)
        for row in originals:
            key = row["record_id"], row["revision"]
            if key in excluded or (members is not None and key not in members):
                continue
            role = members[key] if members is not None else None
            indirect = role == "indirect"
            groups[indirect].append(row)
            if role:
                roles[indirect].add(role)
        rows.extend(_track(series, points, roles[indirect]) for indirect, points in groups.items())
    return sorted(rows, key=lambda row: (str(row["exercise_id"] or row["exercise"]), row["position"] or 0,
                                         row["id"]))


def membership(entry):
    return {(row["id"], row.get("revision")): row.get("attribution_role") or "unassigned"
            for action in entry.get("examined_actions", ()) for row in action["originals"]}


def _direction(track):
    return _DIRECTION.get(track["pattern"])


def _rank(track):
    return (_RANK[track["pattern"]], -track["session_count"], track["position"] or 0, track["id"])


def _subject(row):
    position = row["position"]
    return row["exercise"] + (f"原第 {position} 组" if position is not None else "的工作组")


def _main_finding(tracks):
    direct = [row for row in tracks if set(row["target_roles"]) != {"indirect"}]
    if not direct:
        return "本期有间接参与记录。" if tracks else "本期缺少实际工作组记录。", [], "record_only"
    best = sorted(direct, key=_rank)
    by_class = defaultdict(dict)
    for row in best:
        task = task_class(row["exercise_id"], row["definition_version"])
        if task and row["mode"] == "repetitions" and row["pattern"] in {"continuous_down", "continuous_up"}:
            by_class[(task, row["pattern"])].setdefault(row["exercise_id"], row)
    joint = [sorted(group.values(), key=lambda row: row["exercise_id"]) for group in by_class.values() if len(group) > 1]
    if joint:
        chosen = min(joint, key=lambda group: (_rank(group[0]), -len(group)))
        lead = chosen[0]
        clashing = any(row["exercise_id"] == focus["exercise_id"] and
                       (row["position"] != focus["position"] or _direction(row) != _direction(focus))
                       for focus in chosen for row in best)
        labels = [_subject(row) if clashing else row["exercise"] for row in chosen]
        names = "、".join(labels[:-1]) + "和" + labels[-1]
        verb = "下降" if lead["pattern"] == "continuous_down" else "增加"
        return f"{names}的完成次数连续{verb}。", chosen, lead["pattern"]
    lead = best[0]
    subject = _subject(lead)
    unit = lead["unit"]
    metric = "完成次数" if lead["mode"] == "repetitions" else "实绩"
    code, values = lead["pattern"], lead["values"]
    if code == "one":
        groups = [row for row in best if row["exercise_id"] == lead["exercise_id"]]
        if len(groups) > 1 and len({point["session_id"] for row in groups for point in row["points"]}) == 1:
            count = sum(len(row["points"]) for row in groups)
            return f"{lead['exercise']}本期在 1 场训练中记录了 {count} 个工作组。", groups, "single_session"
    statements = {"continuous_down": f"{metric}在已记录的场次中逐次下降。",
                  "continuous_up": f"{metric}在已记录的场次中逐次增加。",
                  "mixed": f"{metric}期间有升有降。", "same": f"{len(values)} 场的{metric}相同。",
                  "one": "本期有 1 条实绩。", "unpaired": "本期实绩的比较条件尚不能对齐。"}
    if code == "last_drop":
        statements[code] = f"前 {len(values) - 1} 场完成量相同，末次才减少 {number(values[-2] - values[-1])} {unit}。"
    statement = statements.get(code) or _describe(code, values, lead["session_count"], unit,
        lead["adjacent_changes"]["up"], lead["adjacent_changes"]["down"], lead["adjacent_changes"]["same"])
    return subject + statement, [lead], code


def training_finding(target_id, tracks):
    headline, chosen, pattern = _main_finding(tracks)
    track_ids = [row["id"] for row in chosen]
    found = {"id": "coach-finding:" + canonical_hash([target_id, pattern, track_ids]),
             "headline": headline, "pattern": pattern, "track_ids": track_ids,
             "exercise_ids": [row["exercise_id"] for row in chosen]}
    key = dict.fromkeys(track_ids)
    ordered = sorted(tracks, key=_rank)
    for row in ordered:
        if any(row["exercise_id"] == focus["exercise_id"] and _direction(row) not in {None, _direction(focus)}
               for focus in chosen):
            key[row["id"]] = None
    featured = {row["exercise_id"] for row in tracks if row["id"] in key}
    for row in ordered:
        if len(key) >= 4:
            break
        if row["exercise_id"] not in featured:
            key[row["id"]] = None
            featured.add(row["exercise_id"])
    return found, list(key)
