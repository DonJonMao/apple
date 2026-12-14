"""Keep attempts outside the series of completed work, but inside the signed reading."""

from collections import defaultdict
from zoneinfo import ZoneInfo

from healthzip.science.contracts import finite, instant
from healthzip.science.semantics import flatten_record

from .longitudinal import with_work_positions


def restriction(point):
    reasons = []
    stop = point.get("stop_reason")
    if point.get("pain_flag") or stop == "pain":
        reasons.append("不适")
    if point.get("quality") in {"restricted", "technique_limited", "invalid"} or stop in {
        "technical_limit",
        "technique_limited",
    }:
        reasons.append("动作质量受限")
    return "、".join(reasons)


def stopped_sets(raw, window):
    first, end = map(instant, (window["start"], window["observed_end"]))
    zone = ZoneInfo(window["timezone"])
    for source in with_work_positions(raw):
        if (
            source.get("set_type") != "work"
            or source.get("completion_state") != "aborted"
            or any(source.get(k) for k in ("deleted_at", "session_deleted_at", "conflicted"))
        ):
            continue
        when = source.get("ended_at") or source.get("started_at")
        if not when or not first <= instant(when) < end:
            continue
        row = flatten_record(source)
        local = instant(when).astimezone(zone)
        point = {
            key: row.get(key)
            for key in (
                "set_uuid",
                "revision",
                "exercise_name",
                "session_id",
                "session_exercise_id",
                "ended_at",
                "available_at",
                "set_position",
                "load_basis",
                "load_unit",
                "pain_flag",
                "stop_reason",
                "rest_recorded_method",
                "rir_qualifier",
                "exercise_id",
                "side",
                "equipment_instance_id",
            )
        }
        point.update(
            id=row["set_uuid"],
            exercise=row["exercise_name"],
            occurred_at=when,
            source_event_id=row.get("event_id"),
            quality=row.get("quality_status"),
            date=local.date().isoformat(),
            local_time=local.strftime("%H:%M"),
            unit="repetitions",
            value=finite(row.get("reps")),
            load=finite(row.get("load_value")),
            rest_seconds=finite(row.get("rest_recorded_s")),
            rir=finite(row.get("rir")),
            comparison_eligible=False,
            completion_state="aborted",
        )
        reason = restriction(point) or {
            "fatigue": "疲劳",
            "other": "其他原因",
            "failure": "未能继续",
            "planned_stop": "达到计划目标",
            "target_rir_stop": "达到目标余力",
        }.get(point["stop_reason"], "原因未记录")
        point["status"] = "中止，" + reason
        yield point


def _when(p, same_day=False):
    _, m, d = map(int, p["date"].split("-"))
    return f"{m}/{d}" + (" " + p["local_time"] if same_day else "")


def _describe(p):
    value = f"{p['value']:g} {p['unit']}" if p["value"] is not None else "数值未填"
    group = f"第 {p['set_position']} 组" if p.get("set_position") else "组位待确认"
    return f"{p['exercise']}{group}，{value}，{p['status']}。"


def _task(point):
    return tuple(
        point.get(k)
        for k in ("exercise_id", "set_position", "side", "equipment_instance_id", "load_basis")
    )


def annotate_stopped_sets(summary, attempts, mark):
    """An unresolved attempt takes precedence over an older increase, only for its own task."""
    graph = summary.get("graph")
    brief = summary["brief"]
    notes, active, shown = {}, {}, set()
    if attempts:
        summary["stopped_sets"] = attempts
    for scope in (graph or {}).get("scopes", ()):
        marks = graph["marks"]
        groups = defaultdict(set)
        for row in scope["rows"]:
            for ref in [*row["refs"], *row["last"]["refs"]]:
                groups[_task(marks[ref])].add(ref)
        related = [a for a in attempts if _task(a) in groups]
        for a in related:
            marks[a["id"]] = mark(a)
            groups[_task(a)].add(a["id"])
        alerts = []
        for refs in groups.values():
            ordered = sorted(refs, key=lambda ref: instant(marks[ref]["occurred_at"]), reverse=True)
            latest = instant(marks[ordered[0]]["occurred_at"])
            valid = next(
                (
                    i
                    for i in ordered
                    if marks[i]["comparison_eligible"] and marks[i]["value"] is not None
                ),
                None,
            )
            for ref in ordered:
                p = marks[ref]
                if not p["status"]:
                    continue
                aborted = p.get("completion_state") == "aborted"
                pending = instant(p["occurred_at"]) == latest
                if not aborted and not pending:
                    continue
                shown.add(ref)
                previous = marks.get(valid)
                same = bool(previous and previous["date"] == p["date"])
                note = _when(p, same) + " " + _describe(p)
                if previous:
                    note += f"最近有效完成 {_when(previous, same)}，{previous['value']:g} {previous['unit']}。"
                if pending:
                    active[ref] = p
                notes[ref] = note
                alerts.append(dict(active=pending, refs=[i for i in (ref, valid) if i], note=note))
        if alerts:
            scope["attempts"] = sorted(alerts, key=lambda a: not a["active"])
        if any(a["active"] for a in alerts):
            for mode, title in scope["titles"].items():
                scope["titles"][mode] = "最近尝试受限 · " + title
            scope["latest_attempt"] = max(
                (marks[a["refs"][0]]["date"] for a in alerts if a["active"])
            )
            scope["guide"].update(
                next="先核对标出的尝试与限制，暂不据此前成绩进阶。",
                change="这组有新的可比完成记录后再评估，其他动作分别看。",
            )
    for a in attempts:
        if a["id"] not in shown:
            p = mark(a)
            notes[a["id"]] = _when(p) + " " + _describe(p)
            active[a["id"]] = p
            if graph:
                graph["marks"][a["id"]] = p
                # No completed series in this scope. Preserve the separate session without
                # folding the attempt into a muscle's statistics or selecting a surrogate.
                first = graph["scopes"][0]
                first.setdefault("attempts", []).append(
                    dict(active=True, refs=[a["id"]], note="另有尝试 · " + notes[a["id"]])
                )
                first["guide"].update(
                    next="先核对另列的中止尝试，暂不据此前成绩进阶。",
                    change="有新的可比完成记录后再评估受限组，其他动作分别看。",
                )
    if notes:
        brief["finding"] += " " + " ".join(notes.values())
    if attempts:
        brief["finding"] += "中止不计入完成组或趋势。"
    if active:
        brief["action"] = (
            "先核对"
            + "、".join(
                dict.fromkeys(
                    p["exercise"] + (f"第 {p['set_position']} 组" if p["set_position"] else "")
                    for p in active.values()
                )
            )
            + "的尝试与限制，暂不依据此前成绩进阶。"
        )
        brief["update"] = "有新的可比完成记录后再评估受限组，其他动作分别看。"
