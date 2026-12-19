"""Keep attempts outside the series of completed work, but inside the signed reading."""

from collections import defaultdict
from zoneinfo import ZoneInfo

from healthzip.analytics.training_performance import ENDPOINTS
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


def restriction_label(point, visit_date):
    """A set can finish after midnight even when its session began the day before."""
    slot = point.get("set_position")
    group = f"第 {slot} 组" if slot else "组位待确认"
    when = point["date"][5:].replace("-", "/") + " " if point["date"] != visit_date else ""
    return when + group + point["status"]


def restriction_events(points):
    """Project signed set states independently of any incoming or outgoing edge."""
    affected = [(p, status) for p in points if (status := restriction(p))]
    if not affected:
        return []
    visits = defaultdict(set)
    for p in points:
        visits[p["exercise_id"], p["date"]].add((p["session_id"], p["session_exercise_id"]))
    events = []
    for p, status in affected:
        when = p["date"][5:].replace("-", "/")
        if len(visits[p["exercise_id"], p["date"]]) > 1:
            when += " " + p["local_time"]
        position = f"第 {p['set_position']} 组" if p.get("set_position") else "组位待确认"
        event = {k: p.get(k) for k in (
            "revision", "date", "local_time", "occurred_at", "set_position", "session_id",
            "session_exercise_id", "exercise_id", "exercise", "source_event_id", "phase",
        )}
        event.update(
            ref=p["id"], refs=[p["id"]], status=status, when=when, position=position,
            note=f"{p['exercise']}，{when} {position}{status}",
        )
        events.append(event)
    return sorted(events, key=lambda e: instant(e["occurred_at"]))


def stopped_sets(raw, window, *, service=None):
    from healthzip.analytics.muscle_judgment import _condition
    from healthzip.analytics.training_performance import _historical_goal

    cache = {}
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
        mode = row.get("measurement_mode")
        field, unit = ENDPOINTS.get(mode, (None, None))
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
                "raw_stop_reason",
                "rir_interval",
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
            mode=mode,
            condition=_condition(row),
            display_exercise=row["exercise_name"],
            phase="attempt",
            target_ids=_historical_goal(
                service, dict(row, event_start=row.get("started_at"), event_end=when), cache, None
            )["target_ids"] if service else [],
            unit=unit,
            value=finite(row.get(field)),
            load=finite(row.get("load_value")),
            rest_seconds=finite(row.get("rest_recorded_s")),
            rir=finite(row.get("rir")),
            comparison_eligible=False,
            completion_state="aborted",
        )
        point["status"] = stop_status(point)
        point["actual_label"] = actual_label(point)
        yield point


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
    from .report_reading import outcome_unit_label

    if p.get("value") is None:
        return {"s": "时长", "m": "距离", "repetitions": "次数"}.get(p["unit"], "数值") + "未填"
    return f"{p['value']:g} {outcome_unit_label(p['unit'])}".strip()


def _when(p, same_day=False):
    _, m, d = map(int, p["date"].split("-"))
    return f"{m}/{d}" + (" " + p["local_time"] if same_day else "")


def _describe(p):
    value = p.get("actual_label") or actual_label(p)
    group = f"第 {p['set_position']} 组" if p.get("set_position") else "组位待确认"
    return f"{p['exercise']}{group}，{p['load']}，{value}，{p['status']}。"


def _task(point):
    return tuple(
        point.get(k)
        for k in ("exercise_id", "set_position", "side", "equipment_instance_id", "load_basis")
    )


def _later_completion(event, actual):
    """A valid later result must prove the very same mechanical task."""
    return bool(
        actual["comparison_eligible"]
        and actual["value"] is not None
        and event["set_position"] is not None
        and actual["condition_id"] == event["condition_id"]
        and (event["load_basis"] != "plates_per_side_kg" or event["external_total_kg"] is not None)
        and actual["load_value"] == event["load_value"]
        and actual["load_unit"] == event["load_unit"]
        and instant(actual["occurred_at"]) > instant(event["occurred_at"])
    )


def annotate_stopped_sets(summary, attempts, mark):
    """An unresolved attempt takes precedence over an older increase, only for its own task."""
    graph = summary.get("graph")
    brief = summary["brief"]
    notes, active, shown = {}, {}, set()
    if attempts:
        summary["stopped_sets"] = attempts
    stated = {u for c in summary.get("brief_claims", ())
              for u in (c["run_refs"] if c.get("kind") == "event" else c.get("event_refs", ()))}
    for scope in (graph or {}).get("scopes", ()):
        marks = graph["marks"]
        events = {event["ref"]: event for event in scope["restrictions"]}
        # A short title or a different lead task can omit a historical event.
        # Keep it in the signed finding without turning it into a current alert.
        for ref, event in events.items():
            if ref not in stated:
                notes.setdefault(ref, event["note"] + "。")
        groups = defaultdict(set)
        for row in scope["rows"]:
            for ref in [*row["refs"], *row["last"]["refs"]]:
                groups[_task(marks[ref])].add(ref)
        related = [a for a in attempts if _task(a) in groups
                   and scope["target_id"] in (a["target_ids"] or [None])]
        for a in related:
            marks[a["id"]] = mark(a)
            groups[_task(a)].add(a["id"])
        # A stop belongs to its own timestamp, never the next completed set.
        # Keep each stop outside the refs used to compute the trend.
        for a in related:
            candidates = [r for r in scope["rows"]
                          if _task(marks[r["refs"][-1]]) == _task(a)]
            same_load = [r for r in candidates if r["load"] == marks[a["id"]]["load"]]
            if len(same_load or candidates) == 1:
                row = (same_load or candidates)[0]
                row.setdefault("attempt_refs", []).append(a["id"])
                when = instant(a["occurred_at"])
                for left, right in zip(row["refs"], row["refs"][1:]):
                    if instant(marks[left]["occurred_at"]) < when < instant(marks[right]["occurred_at"]):
                        # Only move the gap marker. A genuine change on the next
                        # record still belongs to that record.
                        if row["breaks"].get(right) == "条件或记录受限" and not marks[right]["status"]:
                            row["breaks"].pop(right)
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
                resolved = any(_later_completion(p, marks[i]) for i in ordered)
                historical = not pending and not resolved
                if aborted:
                    pending = not resolved
                if not aborted and (not pending or ref not in events):
                    if historical and ref in events:
                        notes[ref] = notes.get(ref, "") + f"{events[ref]['when']} 的限制尚无同条件完成记录可核对。"
                    continue
                shown.add(ref)
                previous = marks.get(valid)
                same = bool(previous and previous["date"] == p["date"])
                detail = _when(p, same) + " " + _describe(p)
                if historical:
                    detail += "历史尝试待核对，不能据此判断当前仍有不适。"
                finding = detail
                if event := events.get(ref):
                    prefix = event["note"]
                    if ref in stated:
                        prefix = f"{event['exercise']}，{event['when']} {event['position']}"
                    finding = f"{prefix}，实记 {p['load']}，{actual_label(p)}。"
                comparison = ""
                if previous:
                    comparison = f"最近有效完成 {_when(previous, same)}，{previous['load']}，{actual_label(previous)}。"
                    if previous["load"] != p["load"]:
                        comparison += "两次负荷不同，分开看。"
                if pending:
                    active[ref] = p
                notes[ref] = finding + comparison
                alerts.append(dict(active=pending, historical=historical, refs=[i for i in (ref, valid) if i], note=detail + comparison))
        if alerts:
            from .report_graph import _layout_tracks

            scope["tracks"] = _layout_tracks(scope["rows"], marks)
            scope["attempts"] = sorted(alerts, key=lambda a: not a["active"])
        if any(a["active"] for a in alerts):
            # A short highlight replaces the scope title in the reader.
            # Keep the warning visible when a later stop is still unresolved.
            if highlight := scope.pop("highlight", None):
                scope["prior_decline"] = highlight
            scope["unrestricted_titles"] = scope["titles"].copy()
            current = any(a["active"] and not a["historical"] for a in alerts)
            for mode, title in scope["titles"].items():
                scope["titles"][mode] = ("最近尝试受限 · " if current else "历史尝试待核 · ") + title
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
            from healthzip.analytics.muscle_judgment import _target_metadata

            meta = _target_metadata()
            targets = a["target_ids"]
            target = targets[0] if len(targets) == 1 else None
            label = meta.get(target, {}).get("label_zh")
            heading = f"{label} · 仅尝试" if label else "另有尝试"
            notes[a["id"]] = heading + " · " + _when(p) + " " + _describe(p)
            active[a["id"]] = p
            if graph:
                graph["marks"][a["id"]] = p
            summary.setdefault("other_attempts", []).append(
                dict(target_id=target, active=True, refs=[a["id"]], note=notes[a["id"]])
            )
    if notes:
        if not summary.get("brief_claims"):
            summary["before_attempts"] = brief["finding"]
        if summary["period"] == "month":
            summary["_attempt_sources"] = tuple((ref, " " + text) for ref, text in notes.items())
        summary["attempt_notes"] = [{"ref": ref, "text": " " + text} for ref, text in notes.items()]
        brief["finding"] += " " + " ".join(notes.values())
    if attempts:
        brief["finding"] += "中止不计入完成组或趋势。"
    if active:
        brief["action"] = safety_action(active.values())
        brief["update"] = "有新的可比完成记录后再评估受限组，其他动作分别看。"


def safety_action(events):
    subjects = dict.fromkeys(
        p["exercise"] + (f"第 {p['set_position']} 组" if p["set_position"] else "")
        for p in events
    )
    return "先核对" + "、".join(subjects) + "的尝试与限制，暂不依据此前成绩进阶。"
