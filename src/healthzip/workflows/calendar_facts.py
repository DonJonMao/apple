"""Calendar reading projections from the report's single as-of fact inventory."""
import re
from collections import Counter, defaultdict
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from healthzip.analytics.muscle_exposure import COVERAGE_FIELDS, TARGET_ROLES, parent_participation
from healthzip.science.contracts import instant
from healthzip.science.state import local_date_domain
from healthzip.training.ontology import (
    muscle_target_registry,
    outcome_domain_registry,
    resolve_review_goals,
)

VERSION = "calendar-report-facts-2"


def day_window(day, cutoff_time, timezone_name):
    day = date.fromisoformat(day)
    zone = ZoneInfo(timezone_name)
    # Round-trip an imaginary midnight to its actual local clock reading.
    start = instant(datetime.combine(day, time.min, tzinfo=zone)).astimezone(zone)
    end = instant(datetime.combine(day + timedelta(days=1), time.min, tzinfo=zone)).astimezone(zone)
    cutoff = instant(cutoff_time)
    if instant(start) >= instant(end):
        raise ValueError("report_date_does_not_exist")
    if start > cutoff:
        raise ValueError("report_date_is_after_cutoff")
    return {"start": start.isoformat(), "end": end.isoformat(),
            "observed_end": min(end, cutoff).isoformat(), "cutoff_time": cutoff_time,
            "timezone": timezone_name, "closure": "[start,end)"}


def month_window(month, cutoff_time, timezone_name):
    """A selected calendar month is independent of the evidence visibility clock."""
    if not isinstance(month, str) or not re.fullmatch(r"\d{4}-\d{2}", month):
        raise ValueError("report_month_requires_yyyy_mm")
    try:
        first = date.fromisoformat(month + "-01")
        following = (first.replace(day=28) + timedelta(days=4)).replace(day=1)
    except (ValueError, OverflowError) as exc:
        raise ValueError("invalid_report_month") from exc
    zone = ZoneInfo(timezone_name)
    start = datetime.combine(first, time.min, tzinfo=zone)
    end = datetime.combine(following, time.min, tzinfo=zone)
    cutoff = instant(cutoff_time).astimezone(zone)
    if start > cutoff:
        raise ValueError("report_month_is_after_cutoff")
    return {"report_month": month, "start": start.isoformat(), "end": end.isoformat(),
            "observed_end": min(end, cutoff).isoformat(), "cutoff_time": cutoff_time,
            "timezone": timezone_name, "closure": "[start,end)", "complete": end <= cutoff}


def _allocated(row):
    return row.get("ended_at") or row.get("started_at")


def _observed(row):
    return _allocated(row) and row.get("completion_state") in {"completed", "in_progress", "aborted"}


def _counts(rows, *, zone):
    actual = [row for row in rows if row.get("completion_state") == "completed" and not row.get("conflicted")]
    work = [row for row in actual if row.get("set_type") == "work"]
    sessions = list(dict.fromkeys(row["session_id"] for row in work))
    targets = list(dict.fromkeys(row["set_uuid"] for row in work))
    actions = list(dict.fromkeys(row.get("session_exercise_id") for row in actual if row.get("session_exercise_id")))
    return {"actual_session_count": len(sessions), "work_set_count": len(targets), "action_count": len(actions),
            "actual_training_day_count": len({day for row in work if (day := _legacy_day(row, zone, "ended_at", "started_at"))}),
            "warmup_set_count": sum(row.get("set_type") == "warmup" for row in actual),
            "actual_session_ids": sessions, "work_set_ids": targets, "action_instance_ids": actions,
            "conflicted_set_ids": list(dict.fromkeys(row["set_uuid"] for row in rows if row.get("conflicted"))),
            "set_attribution": "completed_set_endpoint", "frequency_unit": "distinct_sessions_with_work_in_window"}


def day_attention(training, sessions, activities):
    if training.get("work_set_count"):
        return ["下次可核对相同动作条件和原组的实际记录。"]
    if training.get("warmup_set_count"):
        return ["当天保留已记录热身，工作组尚无合格完成事实。"]
    if sessions:
        return ["当天已有力量场次记录，已完成的工作组尚不可用。"]
    if any(row.get("count_exclusion_reason") for row in activities):
        return ["可核对运动原始记录的来源，疑似重复条目暂不计入已确认次数。"]
    if activities:
        return ["可按运动类型和来源核对当天的运动实绩。"]
    return ["当天未找到可用训练记录。"]


def _exposure(observations, labels, window, *, versions):
    """Slice the already reviewed Phase 2 parents at their original anchor."""
    coverage = dict.fromkeys(COVERAGE_FIELDS, 0)
    targets = defaultdict(lambda: defaultdict(list))
    baseline = Counter()
    for row in observations:
        labels_for_parent = row.get("coverage_labels", ())
        for category in labels_for_parent:
            coverage[category] += 1
        if "eligible_completed_work_parent_sets" not in labels_for_parent:
            continue
        default_role = parent_participation(row, None)
        baseline[default_role] += 1
        for target in row.get("target_roles", {}):
            targets[target][parent_participation(row, target)].append((row, default_role))
    denominator = coverage["eligible_completed_work_parent_sets"]
    profiles = []
    zone = ZoneInfo(window["timezone"])

    def days(rows):
        return sorted({instant(row["parent_anchor_at"]).astimezone(zone).date().isoformat() for row in rows})

    for target, selected in sorted(targets.items()):
        direct = [row for row, _ in selected.get("direct", ())]
        indirect = [row for row, _ in selected.get("indirect", ())]
        classified = len(direct) + len(indirect)
        role_counts = {role: baseline[role] for role in TARGET_ROLES}
        for role, entries in selected.items():
            role_counts[role] += len(entries)
            for _, default_role in entries:
                role_counts[default_role] -= 1
        profiles.append({"target_id": target, "label": labels.get(target, target),
            "status": ("available" if classified == denominator else "partial") if classified else "unavailable",
            "direct_count": len(direct) if classified else None, "indirect_count": len(indirect) if classified else None,
            "direct_session_ids": list(dict.fromkeys(row["session_id"] for row in direct)),
            "indirect_session_ids": list(dict.fromkeys(row["session_id"] for row in indirect)),
            "direct_training_day_ids": days(direct),
            "indirect_training_day_ids": days(indirect),
            "direct_parent_set_ids": [row["parent_set_id"] for row in direct],
            "indirect_parent_set_ids": [row["parent_set_id"] for row in indirect],
            "parent_set_ids_by_role": {role: [row["parent_set_id"] for row, _ in entries]
                for role, entries in selected.items()},
            "role_counts": role_counts,
            "target_reviewed_parent_sets": sum(role_counts[role] for role in (
                "direct", "indirect", "context_only", "unknown", "not_applicable")),
            "covered_parent_sets": classified, "eligible_parent_sets": denominator,
            "reasons": sorted({reason for entries in selected.values() for row, _ in entries
                               for reason in row.get("reason_codes", ())})})
    status = "available" if any(item["direct_count"] is not None for item in profiles) else "unavailable"
    return {"window": window, "status": status,
            "reason_codes": sorted({reason for row in observations for reason in row.get("reason_codes", ())})
                or (["no_eligible_work_sets"] if not denominator else []),
            "profiles": profiles, "coverage": coverage, "coverage_scope": "global_completed_work_parent_sets",
            "parent_sets": observations, "versions": versions}


def _record_summary(record):
    keys = ("set_uuid", "set_number", "session_id", "session_exercise_id", "revision", "completion_state", "set_type",
            "load_value", "load_unit", "reps", "rir", "rir_interval", "rpe", "rpe_scale", "duration_s", "distance_m",
            "started_at", "ended_at", "available_at", "recorded_at", "notes", "conflicted", "planned", "condition",
            "stop_reason", "quality_status", "pain_flag", "source_training_event_id", "source_training_event_at")
    return {key: record[key] for key in keys if key in record}


def _historical(action):
    history = action.get("history") or {}
    session = history.get("latest_session") or {}
    records = []
    for row in history.get("records", ()):
        saved = _record_summary(row)
        if comparison := row.get("daily_comparability"):
            saved["daily_comparability"] = {key: comparison[key] for key in (
                "comparable", "reason_codes", "differences") if key in comparison}
        records.append(saved)
    fields = ("match_version", "comparable_set_uuids", "reason_codes", "cutoff_time")
    return {"status": history.get("status", "unavailable"), "limitations": history.get("limitations", []),
            "session": {key: session[key] for key in ("id", "occurred_at", "started_at", "ended_at") if key in session},
            "records": records, **{key: history[key] for key in fields if key in history}}


def _frozen_review(review):
    """Keep historical personal facts and the original reference for licensed details."""
    fields = ("review_id", "schema_version", "cutoff_time", "generated_at", "plan_at", "plan_revision", "goals")
    result = {key: review[key] for key in fields if key in review}
    result["actions"] = [{"instance_id": action["instance_id"], "name": action.get("exercise_name"),
        "condition": action.get("condition"), "plan": action.get("original_plan", []),
        "goals": action.get("goals"), "history": _historical(action),
        "sleep_clues": [{**clue, "series": [series for series in clue["series"] if series.get("training_protocol")]}
            for clue in action.get("clues", ()) if clue.get("kind") == "prior_sleep_pairs"
            and any(series.get("training_protocol") for series in clue.get("series", ()))],
        "numerical_candidate_count": sum(option.get("load") is not None and option.get("reps") is not None
            for group in action.get("groups", ()) for option in group.get("options", ()))
        } for action in review.get("actions", ())]
    result["numerical_candidate_count"] = sum(item["numerical_candidate_count"] for item in result["actions"])
    return result


def _session_fact(repo, service, source, *, cutoff_time, events, history_context):
    from healthzip.training.session_review import binding_as_of, load_review

    identity = source["id"]
    session = service.session_as_of(identity, cutoff_time=cutoff_time, _events=events)
    binding = binding_as_of(repo, identity, cutoff_time=cutoff_time, _events=events)
    selected = binding.get("review_id")
    review = _frozen_review(load_review(repo, identity, selected)) if selected else None
    reviewed = {action["instance_id"]: action for action in review["actions"]} if review else {}
    boundary = binding.get("boundary") or {}
    historical_at = min(cutoff_time, boundary.get("actual_boundary_at") or source["started_at"], key=instant)
    actions = []
    for instance in session["exercises"]:
        if instance.get("deleted_at"):
            continue
        recorded = reviewed.get(instance["id"], {})
        if recorded:
            previous = recorded["history"]
        elif history_context is not None:
            from healthzip.training.daily_history import (
                select_session_review_history,
                session_review_history_facts,
            )

            if historical_at not in history_context:
                history_context[historical_at] = {**session_review_history_facts(service, cutoff_time=historical_at),
                                                  "cutoff_time": historical_at}
            previous = _historical({"history": select_session_review_history(instance, history_context[historical_at])})
        else:
            previous = {"status": "not_frozen_in_review", "records": []}
        definition = instance.get("exercise") or {}
        actions.append({"instance_id": instance["id"], "exercise_id": instance.get("catalog_id"),
                        "name": definition.get("name") or instance.get("exercise_name") or "动作名称待核对",
                        "definition_version": instance.get("definition_version"), "position": instance.get("position"),
                        "condition": instance.get("condition"), "display_regions": definition.get("display_regions", []),
                        "goals": resolve_review_goals(session, instance, {}, cutoff_time=historical_at),
                        "plan": [{"set_uuid": row["set_uuid"], "set_number": row["set_number"], "target": row.get("planned")}
                                 for row in instance.get("sets", ()) if not row.get("deleted_at") and row.get("planned")],
                        "history": previous})
    return {"session_id": identity, "session_uuid": session.get("session_uuid"), "name": session.get("name"),
            "session_status": session.get("session_status"), "started_at": session.get("started_at"),
            "ended_at": session.get("ended_at"), "available_at": session.get("available_at"),
            "revision": session.get("revision"), "source_training_event_id": session.get("event_id"),
            "notes": session.get("notes"), "binding": binding,
            "review": review, "actions": actions,
            "goals": resolve_review_goals(session, None, {}, cutoff_time=historical_at)}


def build_calendar_facts(repo, service, *, windows, cutoff_time, timezone_name, period, history, events, sessions,
                         body, workouts, subjective, exposure_rows, exposure_versions):
    """Freeze the same physically allocated work, body and reviewed parent IDs at every calendar grain."""
    zone = ZoneInfo(timezone_name)
    labels = {row["target_id"]: row["label_zh"] for row in muscle_target_registry()["entities"]}
    cutoff = instant(cutoff_time)
    start = instant(windows[0]["start"])
    end = min(instant(windows[-1]["end"]), cutoff)
    by_date = defaultdict(list)
    session_days = defaultdict(set)
    body_days, activity_days, parent_days, subjective_days = (defaultdict(list) for _ in range(4))

    def local_day(at):
        return instant(at).astimezone(zone).date().isoformat()

    def allocate(at):
        return local_day(at) if at and start <= instant(at) < end else None

    for row in history:
        if _observed(row) and (day := allocate(_allocated(row))):
            by_date[day].append(row)
            session_days[row["session_id"]].add(day)
    for items, target, endpoint in ((body, body_days, "event_end"), (workouts, activity_days, "start_utc"),
                                    (subjective, subjective_days, "observed_at"),
                                    (exposure_rows, parent_days, "parent_anchor_at")):
        for row in items:
            if day := allocate(row.get(endpoint)):
                target[day].append(row)
    for row in sessions:
        if day := allocate(row.get("started_at")):
            session_days[row["id"]].add(day)
    # Index each report-visible session's existing event stream once.
    relevant = defaultdict(list)
    for event in events:
        after = event.get("after") or {}
        identity = after.get("id") if event["entity_type"] == "session" else after.get("session_id")
        if identity in session_days:
            relevant[identity].append(event)
    daily_sessions = defaultdict(list)
    history_context = {} if period == "day" else None
    for session in sessions:
        if not (dates := session_days.get(session["id"])):
            continue
        frozen = _session_fact(repo, service, session, cutoff_time=cutoff_time, events=relevant[session["id"]],
                               history_context=history_context)
        for day in dates:
            groups = defaultdict(list)
            for row in by_date[day]:
                if row["session_id"] == session["id"]:
                    groups[row.get("session_exercise_id")].append(_record_summary(row))
            daily_sessions[day].append({**frozen, "actions": [{**action, "groups": groups.pop(action["instance_id"], [])}
                for action in frozen["actions"]], "unassigned_groups": [row for rows in groups.values() for row in rows]})

    dates = local_date_domain(start, end, timezone_name)
    if period == "day" and start == end:
        dates.add(local_day(start))
    days = {}
    for day in sorted(dates):
        window = day_window(day, cutoff_time, timezone_name)
        training = _counts(by_date[day], zone=zone)
        visible = daily_sessions[day]
        activities = activity_days[day]
        pending = sum(bool(row.get("count_exclusion_reason")) for row in activities)
        days[day] = {"date": day, "window": window, "training": training, "sessions": visible,
            "exposure": _exposure(parent_days[day], labels, window, versions=exposure_versions),
            "body": {"status": "available" if body_days[day] or subjective_days[day] else "unavailable",
                     "records": body_days[day], "subjective_records": subjective_days[day],
                     "record_count": len(body_days[day]) + len(subjective_days[day]),
                     "reason_codes": [] if body_days[day] or subjective_days[day] else ["no_visible_measurements"]},
            "activities": activities, "activity_counts": {"confirmed_count": len(activities) - pending,
                "pending_record_count": pending}, "attention": day_attention(training, visible, activities)}
        if period == "day":
            recent_start = (datetime.fromisoformat(window["start"]) - timedelta(days=28)).isoformat()
            recent = [row for row in exposure_rows
                      if instant(recent_start) <= instant(row["parent_anchor_at"]) < instant(window["start"])]
            days[day]["recent_exposure"] = _exposure(recent, labels,
                {**window, "start": recent_start, "end": window["start"], "observed_end": window["start"]},
                versions=exposure_versions)
    periods = []
    for index, bounds in enumerate(windows):
        a, b = instant(bounds["start"]), instant(bounds["observed_end"])
        period_rows = [row for rows in by_date.values() for row in rows if a <= instant(_allocated(row)) < b]
        parent_rows = [row for rows in parent_days.values() for row in rows if a <= instant(row["parent_anchor_at"]) < b]
        fair = instant(bounds.get("fair_end", bounds["observed_end"]))
        window = {key: bounds[key] for key in ("start", "end", "observed_end", "timezone")}
        periods.append({"window": window, "role": "current" if index == len(windows) - 1 else
                        "comparison" if index == len(windows) - 2 else "history",
                        "fair_end": fair.isoformat(), "training": _counts(period_rows, zone=zone),
                        "fair_training": _counts([row for row in period_rows if instant(_allocated(row)) < fair], zone=zone),
                        "exposure": _exposure(parent_rows, labels, window, versions=exposure_versions)})
    return {"version": VERSION, "timezone": timezone_name, "period": period, "cutoff_time": cutoff_time,
            "day_index": [{"date": key, **{field: day["training"][field] for field in ("actual_session_count", "work_set_count")},
                           "visible_sessions": len(day["sessions"])} for key, day in days.items()],
            "days": days, "periods": periods, "mapping_version": muscle_target_registry()["registry_version"],
            "outcome_version": outcome_domain_registry()["registry_version"]}


def _legacy_day(row, zone, *instants):
    for field in instants:
        if value := row.get(field):
            try:
                return instant(value).astimezone(zone).date().isoformat()
            except ValueError:
                continue
    for field in ("date", "day", "local_date"):
        if value := row.get(field):
            try:
                return date.fromisoformat(value).isoformat()
            except (TypeError, ValueError):
                continue
    return None


def _legacy_zone(report, multi):
    return ZoneInfo((multi.get("window") or {}).get("timezone")
                    or (report.get("current") or {}).get("timezone") or "Asia/Shanghai")


def report_day_dates(report, *, repo=None):
    """Only return dates demonstrably present in the frozen report."""
    calendar = report.get("calendar_facts") or {}
    if calendar.get("day_index"):
        return [item["date"] for item in calendar["day_index"]]
    if report.get("report_date"):
        return [report["report_date"]]
    multi = report.get("multi_period") or {}
    if repo is not None:
        from .report_objects import read_multi_period

        multi = read_multi_period(repo, report)
    zone = _legacy_zone(report, multi)
    days = {_legacy_day(point, zone, "occurred_at", "observed_at")
            for item in (*multi.get("strength", ()), *multi.get("body", ())) for point in item.get("points", ())}
    for key, fields in (("raw_training_records", ("ended_at", "started_at")),
                        ("raw_body_records", ("event_end", "end_utc", "measured_at")),
                        ("raw_subjective_records", ("observed_at",)), ("raw_workout_records", ("event_start", "start_utc"))):
        days.update(_legacy_day(row, zone, *fields) for row in multi.get(key, ()))
    return sorted(day for day in days if day)


def _recover_review_history(repo, day, *, user_id):
    """Read older personal comparisons through the report's immutable binding."""
    from healthzip.training.semantics import TrainingError
    from healthzip.training.session_review import load_review

    def identity(row):
        return tuple(row.get(key) for key in ("session_id", "session_exercise_id", "set_uuid", "revision"))

    def needs_comparison(action):
        return any("daily_comparability" not in row for row in
                   (action.get("history") or {}).get("records", ()))

    def restore(actions, original_actions):
        results = []
        for action in actions:
            if not needs_comparison(action) or action.get("instance_id") not in original_actions:
                results.append(action)
                continue
            original = original_actions[action["instance_id"]]
            comparisons = {identity(row): row["daily_comparability"] for row in original["records"]
                           if row.get("daily_comparability") and all(value is not None for value in identity(row))}
            history = action["history"]
            records = [{**row, "daily_comparability": comparisons[identity(row)]}
                       if "daily_comparability" not in row and identity(row) in comparisons else row
                       for row in history["records"]]
            restored = {**history, "records": records}
            if all(identity(row) in comparisons for row in records) and "comparable_set_uuids" in original:
                known = {row.get("set_uuid") for row in records}
                restored.setdefault("comparable_set_uuids", [key for key in original["comparable_set_uuids"]
                                                              if key in known])
            results.append({**action, "history": restored})
        return results

    sessions = []
    for session in day.get("sessions", ()):
        binding = session.get("binding") or {}
        review = session.get("review") or {}
        review_id = binding.get("review_id")
        actions = session.get("actions", [])
        reviewed = review.get("actions", [])
        if (binding.get("status") != "locked" or not review_id or review_id != review.get("review_id")
                or not any(needs_comparison(action) for action in (*actions, *reviewed))):
            sessions.append(session)
            continue
        try:
            original = load_review(repo, session["session_id"], review_id, user_id=user_id)
        except TrainingError:
            sessions.append(session)
            continue
        original_actions = {action["instance_id"]: _historical(action) for action in original.get("actions", ())}
        sessions.append({**session, "actions": restore(actions, original_actions),
                         "review": {**review, "actions": restore(reviewed, original_actions)}})
    return {**day, "sessions": sessions} if "sessions" in day else day


def read_report_day(repo, report, day, *, user_id="local"):
    from .report_objects import read_multi_period, read_object

    calendar = report.get("calendar_facts") or {}
    value = (calendar.get("days") or {}).get(day)
    if value:
        detail = read_object(repo, value, user_id=user_id) if "$frozen_object" in value else value
        return _recover_review_history(repo, detail, user_id=user_id)
    if calendar:
        raise ValueError("report_day_not_found")
    multi = read_multi_period(repo, report, user_id=user_id)
    zone = _legacy_zone(report, multi)
    training_rows = [row for row in multi.get("raw_training_records", ())
                     if _legacy_day(row, zone, "ended_at", "started_at") == day]
    samples = [row for row in multi.get("raw_body_records", ())
               if _legacy_day(row, zone, "event_end", "end_utc", "measured_at") == day]
    subjective = [row for row in multi.get("raw_subjective_records", ()) if _legacy_day(row, zone, "observed_at") == day]
    activities = [row for row in multi.get("raw_workout_records", ())
                  if _legacy_day(row, zone, "event_start", "start_utc") == day]
    points = [point for item in multi.get("body", ()) for point in item.get("points", ())
              if _legacy_day(point, zone, "observed_at") == day]
    strength = [{**point, "exercise": item.get("exercise") or point.get("exercise")}
                for item in multi.get("strength", ()) for point in item.get("points", ())
                if _legacy_day(point, zone, "occurred_at") == day]
    if not (samples or training_rows or points or strength or subjective or activities or day in report_day_dates(report)):
        raise ValueError("report_day_not_found")
    return {"date": day, "status": "legacy_partial",
            "training": _counts([row for row in training_rows if row.get("session_id") and row.get("set_uuid")], zone=zone),
            "sessions": [], "raw_training_records": training_rows, "saved_strength_points": strength,
            "body": {"records": samples, "subjective_records": subjective, "saved_daily_points": points},
            "exposure": {"status": "not_saved"}, "activities": activities, "attention": [],
            "limitations": ["该版本未保存训练前回顾绑定和完整训练日事实。此处只读取原有冻结记录。"]}
