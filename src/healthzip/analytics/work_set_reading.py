"""Display a recorded set without granting it permission to anchor a comparison."""

from collections import defaultdict

from healthzip.science.contracts import finite, instant
from healthzip.science.semantics import flatten_record
from healthzip.training.daily_decisions import attempt_limits

from .display_format import outcome_unit_label, rir_label
from .report_observations import actual_neighbors, load_label, prior_work_unknown
from .training_performance import ENDPOINTS, with_work_positions

CONDITIONS = {
    "equipment_instance_id": "器械",
    "load_basis": "重量口径",
    "side": "侧别",
    "repetition_semantics": "重复方式",
    "rom_protocol": "动作幅度",
    "mechanically_relevant_settings": "器械设置",
    "load_unit": "重量单位",
    "load": "重量",
    "settings": "器械设置",
    "definition_version": "动作定义",
    "exercise_position": "动作顺序",
    "measurement_mode": "测量方式",
    "variant_id": "动作变式",
    "protocol": "协议",
    "effective_bar_mass_kg": "杆重",
    "assistance_method": "辅助方式",
    "implement_count": "器具数量",
    "symmetric_loading": "两侧配重",
}


def missing_labels(point):
    codes = set(point.get("limitations", ()))
    fields = (point.get("condition") or {}).get("missing_comparability_fields", ())
    labels = [
        label for k, label in CONDITIONS.items() if "daily_missing_" + k in codes or k in fields
    ]
    if point.get("load_basis") == "unknown":
        labels.append("重量口径")
    if not labels and "conditions_unknown" in codes:
        labels.append("动作条件")
    return list(dict.fromkeys(labels))


def known_changes(left, right):
    """An omitted field is not evidence of a changed setup."""

    def value(point, key):
        condition = point.get("condition") or {}
        v = condition.get(key, point.get(key))
        return None if v in (None, "", "unknown") else v

    changes = []
    for key, label in CONDITIONS.items():
        a, b = value(left, key), value(right, key)
        if a is not None and b is not None and a != b:
            changes.append(label)
    return list(dict.fromkeys(changes))


def comparison_evidence(before, after):
    """Describe adjacent work sets before a reader shortens the explanation.

    A strict week requires the full chain. Descriptive month segments keep
    their separate rule for known recorded values with missing onset times.
    """
    points = (before, after)
    barriers = []
    if not actual_neighbors(before, after):
        barriers.append("interrupted")
    if any(before.get(k) != after.get(k) for k in
           ("series_id", "condition", "load", "load_unit", "load_basis", "unit", "mode")):
        barriers.append("conditions")
    if not all(p.get("comparison_eligible") and p.get("revision") and p.get("session_exercise_id")
               and p.get("set_position") and p.get("value") is not None for p in points):
        barriers.append("eligibility")
    if before.get("exercise_position") != after.get("exercise_position"):
        barriers.append("order")
    unknown = prior_work_unknown(*points)
    if unknown or before.get("prior_completed_work_sets") != after.get("prior_completed_work_sets"):
        barriers.append("prior_work")
    missing = [missing_labels(p) for p in points]
    for p, fields in zip(points, missing):
        if "order" in barriers and p.get("exercise_position") is None:
            fields.append("动作顺序")
        if unknown and p.get("prior_completed_work_sets") is None:
            fields.append("此前完成的工作组数")
    return {
        "endpoints": [[p["id"], p.get("revision")] for p in points],
        "changes": known_changes(*points), "missing": missing, "barriers": barriers,
        "prior_work_unknown": unknown,
    }


def restriction(point):
    return "、".join(attempt_limits(point, include_state=False))


def stop_status(point):
    """An explicit stop reason and a separate limitation can both be present."""
    reason = {
        "fatigue": "疲劳",
        "other": "其他原因",
        "volitional_failure": "力竭",
        "failure": "未能继续",
        "planned_stop": "达到计划目标",
        "target_rir_stop": "达到目标余力",
    }.get(point["stop_reason"])
    details = [text for text in (reason, restriction(point)) if text]
    return "中止，" + ("、".join(details) or "原因未记录")


def actual_label(p):
    if p.get("value") is None:
        return {"s": "时长", "m": "距离", "repetitions": "次数"}.get(p["unit"], "数值") + "未填"
    return f"{p['value']:g} {outcome_unit_label(p['unit'])}".strip()


def work_point(raw, zone):
    from healthzip.training.daily_history import daily_identity

    row = flatten_record(raw)
    mode = row.get("measurement_mode")
    field, unit = ENDPOINTS.get(mode, (None, None))
    at = row.get("ended_at") or row.get("started_at")
    local = instant(at).astimezone(zone) if at else None
    identity = daily_identity(row)
    point = {
        **row,
        "occurred_at": at,
        "date": local.date().isoformat() if local else None,
        "local_time": local.strftime("%H:%M") if local else None,
        "load": finite(row.get("load_value")),
        "value": finite(row.get(field)),
        "unit": unit,
        "limitations": identity["reason_codes"],
    }
    blocked = row.get("completion_state") == "aborted"
    point["status"] = stop_status(point) if blocked else restriction(point)
    if row.get("conflicted"):
        point["status"] += " 有待核对的修订冲突"
    point["actual_label"] = actual_label(point)
    point["load_label"] = load_label(point["load"], point.get("load_unit"), point.get("load_basis"))
    point["reserve"] = rir_label(row)
    point["missing"] = missing_labels(point)
    return point


def describe(point):
    at = (point["date"] + " " + point["local_time"]) if point["date"] else "时间未填"
    group = f"第 {point['set_position']} 组" if point.get("set_position") else "组位未知"
    side = {"left": "左侧", "right": "右侧"}.get(point.get("side"))
    return " · ".join(
        s
        for s in (
            at,
            side,
            group,
            point["load_label"],
            point["actual_label"],
            point["status"],
            "RIR " + point["reserve"],
        )
        if s
    )


def selected_tie_recording(before, after):
    """A manual selection identifies two raw values, never a unique progression edge."""
    previous_time = after.get("previous_actual_time")
    if (not previous_time or before["at"] != instant(previous_time)
            or not (before.get("time_tied") or after.get("time_tied"))
            or any(p.get("status") or p.get("reps") is None for p in (before, after))):
        return None
    return (f"第 {after['set_position']} 组所选原始次数 {before['reps']} → {after['reps']} 次。"
            "存在并列记录，不判连续升降。")


def progress_instances(svc, catalog_id, zone):
    """Use one revision snapshot for navigation, comparisons and source links."""
    from .weekly_observations import bind_neighbors

    with svc.repo.transaction():
        entries = {r["id"]: dict(r, sets=[], points=[]) for r in svc.recorded_exercises(catalog_id)}
        records = svc._current_sets(exercise_ids=entries) if entries else []
    slots, originals = defaultdict(list), {}
    for row in with_work_positions(records):
        if row.get("deleted_at"):
            continue
        entry = entries[row["session_exercise_id"]]
        entry["sets"].append(row)
        if row["completion_state"] not in ("completed", "aborted") or row["set_type"] != "work":
            continue
        point = work_point(row, zone)
        point.update(at=instant(point["occurred_at"]) if point["occurred_at"] else None,
                     exercise_position=entry["position"])
        entry["points"].append(point)
        slots[point["set_position"]].append(point)
        originals[point["set_uuid"]] = point
    # Resolve actual neighbors before the user selects two visits. In
    # particular, an aborted attempt can have no entry in the completed list.
    timeline = {ref: dict(p, id=ref) for ref, p in originals.items() if p["at"]}
    bind_neighbors(timeline, ())
    undated = {p["set_position"] for p in originals.values() if not p["at"]}
    for ref, point in timeline.items():
        originals[ref].update(previous_actual_ref=point["previous_actual_ref"],
            previous_actual_time=point.get("previous_actual_time"),
            time_tied="ambiguous_time" in point["limitations"],
            previous_uncertain=(point.get("previous_uncertain") or point.get("comparison_eligible") is False
                                or point["set_position"] in undated))
    for entry in entries.values():
        for row in entry["sets"]:
            if point := originals.get(row["set_uuid"]):
                row.update(previous_actual_ref=point.get("previous_actual_ref"),
                           previous_uncertain=point.get("previous_uncertain", True))
        points = entry["points"]
        done = [p for p in points if p["completion_state"] == "completed"]
        entry.update(completed=bool(done), done_at=max((p["at"] for p in done if p["at"]), default=None),
                     last_at=max((p["at"] for p in points if p["at"]), default=None))
    return list(entries.values()), slots, originals


def progress_followups(points):
    """Keep the last limitation per physical task apart from the selected pair.

    Matching later evidence updates this descriptive check only. It never
    authorizes a harder plan, and a different side or load cannot clear it.
    """
    from collections import defaultdict

    from healthzip.science.contracts import canonical_hash
    from healthzip.training.daily_history import daily_comparability

    def task(p):
        return (p["set_position"], p.get("condition_key"), p.get("exercise_position"),
                canonical_hash(p.get("reference_protocol")), p["load"], p.get("load_unit"))

    by_task, last_stop, last_completed = defaultdict(list), {}, {}
    for point in points:
        at, position = point["at"], point["set_position"]
        key = task(point)
        if point["status"]:
            # Unknown times cannot be ordered against any dated attempt.
            k = (key, at is None)
            if k not in last_stop or at and at > last_stop[k][0]["at"]:
                last_stop[k] = [point]
            elif at == last_stop[k][0]["at"]:
                last_stop[k].append(point)
        if point["completion_state"] == "completed" and at:
            by_task[key].append(point)
            last_completed[position] = max(at, last_completed.get(position, at))

    for (key, _), stops in last_stop.items():
        for stop in stops:
            at, position = stop["at"], stop["set_position"]
            newer = at and position in last_completed and last_completed[position] > at
            match = None
            if newer and not stop.get("conflicted") and position and (
                stop.get("load_basis") == "bodyweight_no_external"
                or (stop["load"] is not None and stop.get("load_unit"))
            ):
                candidates = [p for p in by_task[key] if p["at"] > at
                              and p["session_id"] != stop["session_id"] and p.get("ended_at")]
                latest = max((p["at"] for p in candidates), default=None)
                recent = [p for p in candidates if p["at"] == latest]
                if (len(recent) == 1 and not recent[0]["status"] and recent[0]["value"] is not None
                        and daily_comparability(stop, recent[0])["comparable"]):
                    match = recent[0]
            yield stop, match, bool(newer)


def recent_work_readings(sets, zone):
    """A pair must be adjacent actuals, including attempts that interrupt the series."""
    from collections import Counter, defaultdict

    from healthzip.training.daily_history import daily_comparability

    groups = defaultdict(list)
    for raw in sets:
        if raw.get("set_type") != "work" or raw.get("deleted_at"):
            continue
        if raw.get("completion_state") not in {"completed", "aborted"} or not raw.get("ended_at"):
            continue
        p = work_point(raw, zone)
        groups[p.get("exercise_id"), p.get("set_position")].append(p)
    result = []
    for (exercise, position), points in groups.items():
        points.sort(key=lambda p: instant(p["occurred_at"]))
        last = points[-1]
        name = last.get("exercise_name") or last.get("raw_exercise_name") or exercise
        slot = f"第 {position} 组" if position else "组位不明"
        subject = f"{name} · {slot} · 共 {len(set(p['session_id'] for p in points))} 场"
        stopped = sum(p["completion_state"] == "aborted" for p in points)
        if stopped:
            finished = len({p["session_id"] for p in points if p["completion_state"] == "completed"})
            subject += f"（有完成组的 {finished} 场，中止 {stopped} 组）"
        counts = Counter(p["session_id"] for p in points)
        dates = Counter(instant(p["occurred_at"]) for p in points)
        pair = points[-2:]
        ambiguous = any(
            counts[p["session_id"]] != 1 or dates[instant(p["occurred_at"])] != 1 for p in pair
        )
        reason = []
        if ambiguous:
            reason.append("同场重复或同刻，无法唯一配对")
        missing = list(dict.fromkeys(m for p in pair for m in p["missing"]))
        if missing:
            reason.append("待确认" + "、".join(missing))
        if len(pair) == 1:
            reason.append("没有上次记录")
        else:
            changes = known_changes(*pair)
            if changes:
                reason.append("、".join(changes) + "有变化")
            if not reason and not (
                exercise and position and daily_comparability(*pair)["comparable"]
            ):
                reason.append("组位或动作条件待核对")
        if any(p["status"] for p in pair):
            reason.append("存在受限或中止记录")
        if any(
            p["value"] is None
            or (
                p.get("load_basis") != "bodyweight_no_external"
                and (p.get("load") is None or not p.get("load_unit"))
            )
            for p in pair
        ):
            reason.append("测量或负荷缺项")
        delta = None
        if not reason:
            delta = last["value"] - pair[0]["value"]

        def record(p):
            at = p["date"] + " " + p["local_time"]
            side = {"left": "左侧", "right": "右侧"}.get(p.get("side"), "")
            return f"{at} {side}{p['load_label']} × {p['actual_label']}" + (
                "，" + p["status"] if p["status"] else ""
            )

        text = (
            subject
            + "，"
            + ("该组位最近两条记录 " if len(pair) == 2 and not ambiguous else "实记 ")
            + "、".join(map(record, pair))
        )
        if delta is None:
            text += "。" + "，".join(reason) + "，暂不比较"
        else:
            unit = {"repetitions": "次", "s": "秒", "m": "米"}[last["unit"]]
            text += "，" + (f"最近 {delta:+g} {unit}" if delta else "持平")
        result.append(
            dict(
                type="set_pair",
                exercise=name,
                exercise_id=exercise,
                position=position,
                date=last["ended_at"],
                session_id=last["session_id"],
                first_session_id=pair[0]["session_id"],
                source_record_ids=[p["set_uuid"] for p in pair],
                revisions=[p.get("revision") for p in pair],
                difference=delta,
                unit=last["unit"],
                description=text,
                reason="，".join(reason),
            )
        )
    return result


def after_training_rows(pairs, contexts, zone):
    """Use the same 24 h display interval as the directional sleep pairs."""
    from datetime import timedelta

    rows = []
    nights = set()
    for entry in pairs["after_training"]:
        stop = instant(entry["ended_at"]) if entry.get("ended_at") else None
        date = instant(entry["started_at"]).astimezone(zone).strftime("%m/%d %H:%M")
        links = []
        if stop:

            def gap(at):
                return f"{(instant(at) - stop).total_seconds() / 60:g} 分钟后"

            for sleep in entry["matches"]:
                at = sleep["event_start"]
                nights.add(instant(sleep["event_end"]).astimezone(zone).date())
                links.append(
                    f"{gap(at)}开始睡眠 {sleep['value']:g} 分钟（{sleep['protocol'][0] or '来源未记'}）"
                )
            for item in contexts:
                if item.get("fatigue") is not None and stop <= instant(
                    item["date"]
                ) < stop + timedelta(hours=24):
                    links.append(
                        f"{gap(item['date'])}疲劳 {item['fatigue']}（{item.get('source') or '自报'}）"
                    )
        note = "、".join(links) or ("未见练后睡眠或疲劳记录" if stop else "结束时刻未填，无法核对")
        rows.append(
            dict(
                type="post_training",
                date=entry["started_at"],
                session_id=entry["session_id"],
                matched=bool(links),
                description=date + " 开练 · " + note,
            )
        )
    return rows, len(nights)
