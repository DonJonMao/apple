"""Ground a muscle-target review in cutoff-visible training without deciding direction."""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import timedelta
from zoneinfo import ZoneInfo

from healthzip.science.contracts import Window, canonical_hash, finite, instant
from healthzip.training.ontology import muscle_target_registry

from .report_observations import exposure_eligible
from .sleep_selection import confirmation_time

VERSION = "muscle-judgment-facts-1.11.0"
BACKGROUND_DAYS = 42
MAX_TRACKS = 12
MAX_POINTS = 96
_SCOPE = "recorded_target_related_training_performance"
_CONDITION_FIELDS = ("equipment_instance_id", "equipment_type", "definition_version", "measurement_mode", "settings",
                     "side", "rom_protocol", "load_basis", "repetition_semantics", "symmetric_loading",
                     "implement_count", "effective_bar_mass_kg", "assistance_method", "variant_id")
_DOMAINS = {"repetitions": "fixed_load_repetitions", "duration": "duration", "distance": "distance"}


def _scope(kind, cutoff, timezone_name, first, last, observed):
    day = instant(cutoff).astimezone(ZoneInfo(timezone_name)).replace(hour=0, minute=0, second=0, microsecond=0)
    baseline = day - timedelta(days=BACKGROUND_DAYS)
    return {"kind": kind, "period_start": first, "period_end": last, "observed_end": observed,
            "background_start": min(baseline, instant(first)).isoformat() if first else baseline.isoformat(),
            "cutoff_time": cutoff, "timezone": timezone_name,
            "partial_period": bool(last and instant(observed) < instant(last))}


def _target_metadata():
    return {row["target_id"]: row for row in muscle_target_registry()["entities"]}


def _condition(row):
    primary = row.get("condition") or {}
    physical = row.get("physical_condition") or {}
    values = {key: primary.get(key, physical.get(key, row.get(key))) for key in _CONDITION_FIELDS}
    protocol = row.get("protocol") or {}
    # analysis_task includes the original ordinal even in the absence of
    # any protocol. That ordinal is already separate from the protocol.
    recorded = any(v is not None for key, v in protocol.items() if key != "set_position")
    values["protocol"] = primary.get("reference_protocol") or (protocol if recorded else None)
    return values


def _point(row, track, scope, lower, upper, day_zero, zone, event_bindings):
    reference = row.get("record_id") or next(iter(row.get("record_refs") or ()), None)
    occurred = row.get("occurred_at") or row.get("set_ended_at")
    session = row.get("session_id")
    if reference is None or session is None or not occurred or not lower <= instant(occurred) < upper:
        return None
    identity = str(reference)
    binding = event_bindings.get(identity, {})
    available = row.get("available_at") or binding.get("available_at") or binding.get("source_event_available_at")
    if available and instant(available) > instant(scope["cutoff_time"]):
        return None
    condition = _condition(row)
    mode = track.get("measurement_mode", "repetitions")
    value = finite(row.get("value"))
    quality = row.get("quality_status") or row.get("quality")
    pain = row.get("pain_flag")
    restrictions = [*row.get("condition_limitations", ()), *row.get("comparison_limitations", ()),
                    *row.get("outcome_limitations", ())]
    if not row.get("comparison_eligible") and not restrictions:
        restrictions.append("original_group_not_uniquely_comparable")
    if value is None:
        restrictions.append("actual_outcome_missing")
    if not track.get("condition_known"):
        restrictions.append("conditions_unknown")
    if pain in (True, 1) or quality in {"restricted", "technique_limited", "invalid"} or row.get("stop_reason") in {
            "pain", "technical_limit", "technique_limited"}:
        restrictions.append("pain_or_quality_restriction")
    restrictions = sorted(set(restrictions))
    date = instant(occurred).astimezone(zone).date()
    in_period = bool(scope["period_start"] and instant(scope["period_start"]) <= instant(occurred))
    onset = row.get("set_started_at")
    return {"id": identity, "revision": row.get("revision") or binding.get("revision"),
            "source_record_id": row.get("source_record_id"), "source_event_id": binding.get("source_event_id"),
            "session_id": session, "session_exercise_id": row.get("session_exercise_id"), "series_id": track["series_id"],
            "date": date.isoformat(), "relative_day": (date - day_zero).days, "occurred_at": occurred, "available_at": available,
            "session_started_at": row.get("training_started_at"),
            "phase": "in_period" if in_period else "before_session" if scope["kind"] == "pretraining" else "reference",
            "exercise_id": track["exercise_id"], "exercise": track["exercise"], "condition": condition,
            "exercise_position": row.get("exercise_position"), "set_position": track.get("position"),
            "planned_work_sets": row.get("planned_work_sets"), "set_started_at": onset,
            "only_work_set": row.get("only_work_set") is True,
            **{k: row.get(k) for k in ("body_mass_kg", "plan_revision", "planned_reps_min", "planned_reps_max",
            "planned_load", "planned_load_unit", "planned_load_basis")},
            "prior_completed_work_sets": row.get("prior_completed_work_sets") if onset else None,
            "mode": mode, "unit": "repetitions" if mode == "repetitions" else track.get("unit"), "value": value,
            "reps": row.get("reps"), "duration_s": row.get("duration_s"), "distance_m": row.get("distance_m"),
            "load": finite(row.get("recorded_load")), "load_unit": row.get("recorded_unit"),
            "normalized_load": finite(row.get("load")), "normalized_unit": row.get("unit"), "load_basis": track.get("load_basis"),
            "rir": row.get("rir"), "rir_interval": row.get("rir_interval"), "rpe": row.get("rpe"),
            "rpe_scale": row.get("rpe_scale"), "rest_seconds": row.get("rest_seconds"), "quality": quality,
            "rest_planned": row.get("rest_planned"), "rest_inferred": row.get("rest_inferred"),
            "rest_recorded_method": row.get("rest_recorded_method"), "rir_qualifier": row.get("rir_qualifier"),
            "pain_flag": bool(pain) if pain is not None else None, "stop_reason": row.get("stop_reason"),
            "is_reference": row.get("reference_set") is True, "comparison_eligible": not restrictions,
            "limitations": restrictions, "sleep": None, "physiology": []}


def _sleep_index(result):
    """Keep later arrivals and incomplete fragments outside pre-training evidence."""
    from .cross_target_report import _known_protocol

    observations, review = defaultdict(dict), defaultdict(dict)
    value = (result or {}).get("value") or {}
    for group in value.get("groups", ()):
        for row in group["rows"]:
            if row.get("sleep_classification") != "main":
                continue
            complete = row.get("sleep_episode_complete") is True
            known = row.get("known_before_training")
            confirmed = row.get("sleep_confirmation_known_before_training")
            episode = row["sleep_episode_id"]
            claim = {"minutes": row["sleep_minutes"], "date": row.get("sleep_date"),
                     "protocol": row.get("sleep_protocol"), "episode_id": episode,
                     "record_refs": row["sleep_source_record_ids"], "revisions": row.get("sleep_source_revisions", ()),
                     "available_at": row.get("sleep_available_at"), "ended_at": row.get("sleep_end")}
            if complete and known is True and confirmed is not False:
                destination = observations
            else:
                destination = review
                # Only a unique, identified, complete night is usable for the
                # late-import comparison. Fragments stay raw, with no pairing.
                declaration = row.get("sleep_declaration") or {}
                usable = (complete and (known is False or (known is True and confirmed is False))
                          and _known_protocol(claim["protocol"], require_device=True)
                          and claim["record_refs"] and claim["revisions"])
                claim.update(complete=row.get("sleep_episode_complete"), known_before_training=known,
                             confirmed_before_training=confirmed, confirmed_at=confirmation_time(declaration),
                             confirmation_id=declaration.get("id"), started_at=row.get("sleep_start"),
                             training_started_at=row["training_started_at"],
                             review_eligible=bool(usable))
            for record in row["record_refs"]:
                destination[(str(record), row.get("revision"))][episode] = claim
    by_original = {key: [group[e] for e in sorted(group)] for key, group in observations.items()}
    # Never select a winner among simultaneous device streams or ambiguous
    # same-protocol candidates. Keep all source facts in STR-12.
    ambiguous = {str(ref) for item in value.get("exclusions", ())
                 if item.get("reason") == "multiple_or_no_main_sleep_events_no_unique_exposure"
                 and item.get("episode_refs") for ref in item["record_refs"]}
    unpaired = {}
    for key, group in review.items():
        if key not in observations and key[0] not in ambiguous and len(group) == 1:
            unpaired[key] = next(iter(group.values()))
    return by_original, unpaired


def _physiology(context, body_revisions):
    findings = {}
    for observation in context.get("physiology", ()):
        reference = observation.get("id") or observation.get("source_record_id")
        if observation.get("known_before_training") is not True or reference is None:
            continue
        metric = observation.get("metric")
        context_key = (metric, tuple(observation.get("source_identity") or ()), str(reference))
        findings[context_key] = {"metric": metric, "value": observation["value"], "unit": observation.get("unit"),
                                 "date": context.get("date"), "record_ref": reference,
                                 "revision": body_revisions.get(reference),
                                 "observed_at": observation.get("end") or observation.get("event_end"),
                                 "available_at": observation.get("available_at"),
                                 "source_protocol": observation.get("source_identity")}
    for observation in context.get("fatigue", ()):
        reference = observation.get("record_ref")
        if observation.get("known_before_training") is not True or reference is None or observation.get("value") is None:
            continue
        findings[("STATE-FATIGUE", str(reference))] = {"metric": "STATE-FATIGUE", "value": observation["value"],
            "unit": None, "date": context.get("date"), "record_ref": reference,
            "revision": body_revisions.get(reference), "observed_at": observation.get("observed_at"),
            "available_at": observation.get("available_at"), "source_protocol": None}
    return [findings[key] for key in sorted(findings, key=str)]


def _apply_context(rows, sleep, context=(), body_revisions=None, body_series=()):
    from bisect import bisect_left
    from statistics import median

    by_original, review = _sleep_index(sleep)
    sessions = (context or {}).get("sessions", {})
    body_revisions = body_revisions or {}
    # Calendar facts already separate sources/protocols and daily observations.
    # Parse each visibility timestamp once, then reuse a session's reference for
    # all original groups. Neither model budgets nor display ordering limit it.
    wanted = {(o.get("metric"), tuple(o.get("source_identity") or ()))
              for visible in sessions.values() for o in visible.get("physiology", ())
              if o.get("known_before_training") is True and (o.get("id") or o.get("source_record_id")) is not None}
    streams = defaultdict(list)
    for series in body_series:
        key = (series.get("metric"), tuple(series.get("source_identity") or ()))
        if key not in wanted:
            continue
        for point in series.get("points", ()):
            observed = []
            for item in point.get("observations", ()):
                ended, available = item.get("end") or item.get("event_end"), item.get("available_at")
                if ended and available:
                    observed.append((instant(ended), instant(available), item))
            if observed:
                streams[key].append((point["date"], observed))
    for points in streams.values():
        points.sort(key=lambda item: item[0])
    stream_days = {key: [day for day, _ in points] for key, points in streams.items()}
    physiology_cache, reference_cache, start_cache = {}, {}, {}
    for row in rows:
        if exposure_eligible(row):
            key = row["id"], row["revision"]
            row["sleep"] = by_original.get(key)
            if row.get("phase") == "in_period" and key in review:
                row["retrospective_sleep"] = review[key]
        sid = str(row["session_id"])
        if visible := sessions.get(sid):
            if sid not in physiology_cache:
                physiology_cache[sid] = _physiology(visible, body_revisions)
                started = visible.get("training_started_at")
                start_cache[sid] = instant(started) if started else None
            started = start_cache[sid]
            # Late observations remain distinguishable in the local audit,
            # without becoming inputs to a pre-training comparison.
            row["late_body"] = [
                {"metric": o.get("metric", default), "available_at": o["available_at"],
                 "observed_at": end, "value": o.get("value"), "unit": o.get("unit"),
                 "record_ref": ref, "record_refs": o.get("source_record_ids") or ([ref] if ref else []),
                 "revision": body_revisions.get(ref), "source_protocol": o.get("source_identity") or o.get("protocol")}
                for default, items in (("physiology", visible.get("physiology", ())),
                                       ("STATE-FATIGUE", visible.get("fatigue", ())),
                                       ("main_sleep_minutes", (event for group in visible.get("sleep", ())
                                                               for event in group.get("events", ()))))
                for o in items if started and o.get("available_at") and instant(o["available_at"]) > started
                and (end := o.get("end") or o.get("event_end") or o.get("observed_at"))
                and instant(end) <= started
                for ref in (o.get("id") or o.get("record_ref") or o.get("source_record_id"),)]
            if (row.get("phase") == "in_period" and not row.get("sleep") and not row.get("retrospective_sleep")
                    and any(e.get("classification") == "unclassified" for group in visible.get("sleep", ())
                            for e in group.get("events", ()))):
                row["unclassified_sleep"] = True
            row["physiology"] = []
            for observed in physiology_cache[sid]:
                stream = (observed["metric"], tuple(observed.get("source_protocol") or ()))
                key = (sid, row["date"], *stream)
                if key not in reference_cache:
                    reference = {}
                    started = start_cache[sid]
                    if started is not None:
                        points = streams.get(stream, ())
                        end = bisect_left(stream_days.get(stream, ()), row["date"])
                        for day, observations in points[:end]:
                            eligible = [p for ended, available, p in observations
                                        if available <= started and ended < started]
                            if eligible:
                                reference[day] = {"value": median(p["value"] for p in eligible),
                                    "record_refs": [p.get("id") or p["source_record_id"] for p in eligible]}
                    reference_cache[key] = {"kind": "prior_visible_recorded_days_same_source_protocol",
                        "days": len(reference), "median": median(p["value"] for p in reference.values()) if reference else None,
                        "date_range": [min(reference), max(reference)] if reference else [],
                        "record_refs": [ref for p in reference.values() for ref in p["record_refs"]]}
                row["physiology"].append({**observed, "personal_reference": reference_cache[key]})


def _rows(series, scope, event_bindings, inventory):
    """Bind the cutoff-visible sequence once, before plan or muscle selection."""
    from healthzip.training.positions import with_work_positions

    from .weekly_observations import bind_neighbors

    zone = ZoneInfo(scope["timezone"])
    day_zero = instant(scope["cutoff_time"]).astimezone(zone).date()
    lower, upper = (instant(scope[key]) for key in ("background_start", "observed_end"))
    points = {}
    for track in series:
        if track.get("set_type") != "work":
            continue
        for row in track["points"]:
            item = _point(row, track, scope, lower, upper, day_zero, zone, event_bindings or {})
            if item is None:
                continue
            if current := points.get(item["id"]):
                # One immutable group per target even when repeated planned instances share history.
                if current["comparison_eligible"] or not item["comparison_eligible"]:
                    continue
            points[item["id"]] = item
    bind_neighbors(points, with_work_positions(inventory), end=scope["observed_end"])
    return points


def _approved_membership(exposure, *, applicable_now=False):
    by_original = defaultdict(dict)
    for parent in exposure:
        target_roles = parent.get("target_roles") or {}
        bindings = {pair["target_id"]: pair for pair in parent.get("mapping_version_bindings", ())
                    if not applicable_now or pair.get("revoked_after_exposure") is not True}
        for target, role in target_roles.items():
            if role not in {"direct", "indirect"} or target not in bindings:
                continue
            basis = {"basis": "reviewed_anatomical_participation", "role": role,
                     "mapping_version": bindings[target].get("mapping_version"),
                     "mapping_id": bindings[target].get("mapping_id")}
            for identity in parent["source_record_ids"]:
                by_original[str(identity).removeprefix("strength_set:")][target] = basis
    return by_original


def _priority(goal):
    matched = [choice["priority"] for choice in goal.get("outcome_options", ()) if choice.get("priority") is not None
               and choice.get("domain_id") == goal.get("domain_id") and choice.get("revision") == goal.get("revision")]
    return min(matched, default=goal.get("priority"))


def _declared(goal, assigned):
    return {"basis": "declared_training_target", "assignment": assigned,
            "domain": goal.get("domain_id") or "unspecified", "goal_revision": goal.get("revision"),
            "goal_source": goal.get("target_source"), "goal_effective_from": goal.get("effective_from"),
            "goal_effective_to": goal.get("effective_to"), "priority": _priority(goal)}


def _report_membership(longitudinal):
    by_original = _approved_membership(longitudinal.get("muscle_exposure_parent_sets", ()))
    bindings = longitudinal.get("goal_bindings")
    if bindings is not None:
        for identity, goal in bindings.items():
            for target in goal.get("target_ids", ()):
                scope = _declared(goal, goal.get("target_assignment"))
                if mapping := by_original[str(identity)].get(target):
                    scope["reviewed_mapping"] = mapping
                by_original[str(identity)][target] = scope
    else:
        for profile in longitudinal.get("user_intent_target_profiles", ()):
            target = profile.get("target_id")
            if not target or profile.get("possible_target_ids"):
                continue
            basis = _declared({**profile, "domain_id": profile.get("outcome_domain"),
                               "revision": profile.get("goal_revision")}, "historical_plan")
            for action in (*profile.get("included_exercises", ()), *profile.get("excluded_exercises", ())):
                for identity in action.get("source_record_ids", ()):
                    by_original[str(identity)][target] = basis
    return by_original


def extended_judgment_bindings(service, history, events, *, window_start, window_end, cutoff_time, timezone_name, knowledge_root):
    """Recover historical goals for the extra weeks from the same event replay."""
    from .muscle_exposure import build_muscle_exposure
    from .training_performance import _goal_replay, _historical_goal, _ordered_rows, _record_id

    window = Window(window_start, window_end, cutoff_time, timezone_name)
    rows, _ = _ordered_rows(history, window)
    if not rows:
        return {}
    sessions = _goal_replay(service, events)
    cache = {}
    goals = {_record_id(row): _historical_goal(service, row, cache, sessions, resolve_multiple=True) for row in rows}
    exposure = build_muscle_exposure(service.repo, window_start=window_start, window_end=window_end,
                                     cutoff_time=cutoff_time, knowledge_root=knowledge_root, history=rows)
    return {"goal_bindings": goals, "muscle_exposure_parent_sets": exposure["parent_set_observations"],
            "training_records": [{"set_uuid": _record_id(row), "available_at": row.get("available_at"),
                                  "revision": row.get("revision"), "source_event_id": row.get("source_training_event_id")}
                                 for row in rows]}


def _apply_same_task_repeatability(rows, profile):
    """Bind already-verified error bounds only to their own frozen work sets."""
    for action in profile.get("action_performance_profiles", ()):
        for series in action.get("outcome_series", ()):
            comparison = series.get("measurement_error_comparison") or {}
            lower, upper = finite(comparison.get("lower")), finite(comparison.get("upper"))
            if (series.get("reliability_status") != "applicable" or lower is None or upper is None
                    or not lower < 0 < upper or not series.get("fact_id")):
                continue
            originals = [rows.get(str(point["record_id"])) for point in series["points"]]
            matches = [original for point, original in zip(series["points"], originals, strict=True)
                       if original and original["revision"] is not None and original["comparison_eligible"]
                       and (original["revision"], original["unit"], original["value"], original["exercise_id"])
                       == (point["revision"], point["outcome_unit"], point["value"], point["exercise_id"])]
            if (len({row["series_id"] for row in matches}) != 1 or len({row["date"] for row in matches}) < 2):
                continue
            error = series.get("measurement_error") or {}
            binding = {"fact_id": series["fact_id"], "lower": lower, "upper": upper, "unit": series["outcome_unit"],
                       "error_kind": error.get("kind"), "evidence_refs": error.get("evidence_refs", [])}
            for row in matches:
                row["same_task_repeatability"] = binding


def _point_order(point):
    return instant(point["occurred_at"]), point["id"]


def _selected_tracks(rows):
    grouped = defaultdict(list)
    for point in rows:
        grouped[point["series_id"]].append(point)
    # Give more than one independent action room before adding extra original positions.
    by_exercise = defaultdict(list)
    for track in grouped.values():
        track.sort(key=_point_order)
        by_exercise[(track[0]["exercise_id"], track[0]["mode"])].append(track)

    def rank(track):
        eligible = [point for point in track if point["comparison_eligible"]]
        return (not any(point["phase"] == "in_period" for point in track),
                not any(point["is_reference"] for point in eligible), -len({point["date"] for point in eligible}),
                track[0]["set_position"] or 999, track[0]["series_id"])

    for tracks in by_exercise.values():
        tracks.sort(key=rank)
    slots = sorted(by_exercise, key=lambda key: (rank(by_exercise[key][0]), str(key)))
    selected = []
    for index in range(min(max(map(len, by_exercise.values()), default=0), MAX_TRACKS)):
        selected.extend(by_exercise[key][index] for key in slots if len(by_exercise[key]) > index)
        if len(selected) >= MAX_TRACKS:
            break
    return selected[:MAX_TRACKS], len(grouped)


def _representatives(track):
    eligible = [point for point in track if point["comparison_eligible"]]
    comparable = eligible or track
    current = [point for point in comparable if point["phase"] == "in_period"]
    recent = track[-2:]
    selected = [track[-1], comparable[0], comparable[-1], *recent]
    if current:
        selected.extend((current[0], current[-1], current[len(current) // 2]))
    if eligible:
        selected.extend((min(eligible, key=lambda row: row["value"]), max(eligible, key=lambda row: row["value"])))
    if len(comparable) >= 3:
        selected.append(comparable[len(comparable) // 2])
    for before, after in zip(comparable, comparable[1:]):
        if any(before[key] is not None and after[key] is not None and before[key] != after[key]
               for key in ("exercise_position", "prior_completed_work_sets", "rir", "rir_interval")):
            selected.extend((before, after))
            break
    if excluded := next((point for point in reversed(track) if not point["comparison_eligible"]), None):
        selected.append(excluded)
    selected.extend(comparable)
    return list({point["id"]: point for point in selected}.values())


def _trajectory_summary(track, selected):
    valid = [point for point in track if point["comparison_eligible"]]
    counts = _counts(track)
    summaries = {}
    last_dates = set(sorted({p["date"] for p in valid})[-2:])
    for label, segment in (("reference", [p for p in valid if p["phase"] != "in_period"]),
                           ("in_period", [p for p in valid if p["phase"] == "in_period"]),
                           ("last_two_dates", [p for p in valid if p["date"] in last_dates]),
                           ("last_four_weeks", [p for p in valid if p["relative_day"] >= -28]), ("whole_window", valid)):
        values = [p["value"] for p in segment]
        if values:
            summaries[label] = {"first_day": segment[0]["relative_day"], "last_day": segment[-1]["relative_day"],
                                "first": values[0], "last": values[-1], "min": min(values), "max": max(values),
                                "days": len({point["date"] for point in segment})}
    return {"id": track[0]["series_id"], "exercise_id": track[0]["exercise_id"], "mode": track[0]["mode"],
            "unit": track[0]["unit"], "set_position": track[0]["set_position"], "coverage": counts,
            "omitted_points": len(track) - len(selected), "point_ids": [p["id"] for p in selected],
            "date_scope": {"oldest_relative_day": track[0]["relative_day"], "latest_relative_day": track[-1]["relative_day"]},
            "segments": summaries}


def _counts(rows):
    eligible = [row for row in rows if row["comparison_eligible"]]
    return {"records": len(rows), "sessions": len({row["session_id"] for row in rows}),
            "days": len({row["date"] for row in rows}), "actions": len({row["exercise_id"] for row in rows}),
            "comparable_records": len(eligible), "comparable_sessions": len({row["session_id"] for row in eligible}),
            "comparable_days": len({row["date"] for row in eligible}),
            "sleep_paired_sessions": len({row["session_id"] for row in eligible if row["sleep"]}),
            "rir_recorded": sum(row["rir"] is not None or row["rir_interval"] is not None for row in rows)}


def _questions(rows, tracks, scope, target):
    questions = {"specificity", "reliability"}
    if any(len({p[key] for p in group if p[key] is not None}) > 1 for group in tracks
           for key in ("exercise_position", "prior_completed_work_sets")):
        questions.add("order")
    if any(row["rir"] is not None or row["rpe"] is not None or row["rir_interval"] is not None for row in rows):
        questions.add("effort")
    if any(row["sleep"] for row in rows):
        questions.add("sleep")
    if target.get("parent_id") or len({row["exercise_id"] for row in rows}) > 1:
        questions.add("representation")
    if len({r["date"] for r in rows if r["comparison_eligible"]}) < 3 or any(not r["comparison_eligible"] for r in rows):
        questions.add("missingness")
    if scope["kind"] == "month":
        questions.add("volume")
    return sorted(questions)


def _case(meta, scope, rows, plan, declarations, *, body=(), priority_missing=False, corrections=()):
    from .report_observations import ambiguity, describe_case

    references, bounded_rows = {}, []
    for row in rows:
        physiology = []
        for observation in row.get("physiology", ()):
            reference = observation.get("personal_reference")
            if reference:
                identity = canonical_hash(reference)
                references[identity] = reference
                observation = {**observation, "personal_reference": {
                    **{key: value for key, value in reference.items() if key != "record_refs"},
                    "fact_id": identity, "source_record_count": len(reference.get("record_refs", ()))}}
            physiology.append(observation)
        bounded_rows.append({**row, "physiology": physiology})
    rows = sorted(bounded_rows, key=_point_order)
    by_series = defaultdict(list)
    zone = ZoneInfo(scope["timezone"])
    for row in rows:
        row["local_time"] = instant(row["occurred_at"]).astimezone(zone).strftime("%H:%M")
        by_series[row["series_id"]].append(row)
    for track in by_series.values():
        barriers = ambiguity(track)
        for row in track:
            if reason := barriers.get(row["id"]):
                row["comparison_eligible"] = False
                row["limitations"] = sorted(set(row["limitations"]) | {reason})
    selected, total_tracks = _selected_tracks(rows)
    per_track = max(1, MAX_POINTS // max(len(selected), 1))
    chosen = [sorted(_representatives(track)[:per_track], key=_point_order) for track in selected]
    points = sorted((point for chunk in chosen for point in chunk), key=_point_order)
    tracks = [_trajectory_summary(track, picked) for track, picked in zip(selected, chosen, strict=True)]
    current = [row for row in rows if row["phase"] == "in_period"]
    prior = [row for row in rows if row["phase"] != "in_period"]
    dates = sorted({row["date"] for row in rows})
    unique = {canonical_hash(value): value for value in declarations}
    bases = {entry["basis"] for entry in unique.values()}
    if any(entry.get("reviewed_mapping") for entry in unique.values()):
        bases.add("reviewed_anatomical_participation")
    fingerprint_fields = ("id", "revision", "series_id", "session_id", "session_exercise_id", "occurred_at",
                          "exercise_id", "set_position", "condition", "mode", "load", "load_unit", "unit",
                          "rest_seconds", "rest_recorded_method", "rir_qualifier", "rir_interval",
                          "quality", "pain_flag", "limitations", "comparison_eligible", "available_at", "date", "value", "rir",
                          "exercise_position", "set_started_at", "only_work_set", "prior_completed_work_sets", "attribution", "sleep", "physiology", "late_body",
                          "same_task_repeatability")
    if scope["kind"] in {"week", "month"}:
        fingerprint_fields += ("body_mass_kg", "plan_revision", "planned_reps_min", "planned_reps_max",
            "planned_load", "planned_load_unit", "planned_load_basis", "interrupted_by_missing_slot",
            "retrospective_sleep", "unclassified_sleep", "planned_work_sets", "rest_planned", "rest_inferred",
            "stop_reason", "previous_actual_ref", "previous_actual_time", "previous_uncertain")
    else:
        fingerprint_fields += ("previous_actual_ref", "previous_actual_time", "previous_uncertain",
                               "interrupted_by_missing_slot")
    if any("exposure_exclusion" in row for row in rows):
        fingerprint_fields += ("exposure_exclusion",)
    case = {"version": VERSION, "target_id": meta["target_id"], "target_label": meta["label_zh"], "scope": scope,
            "attribution": {"basis": sorted(bases),
                            "declarations": [unique[key] for key in sorted(unique)],
                            "priority_without_current": priority_missing, "target_kind": meta["kind"],
                            "measured_adaptation": "not_measured"},
            "outcomes": sorted({*(_DOMAINS[row["mode"]] for row in rows if row["mode"] in _DOMAINS),
                                *(entry["domain"] for entry in unique.values() if entry.get("domain") not in {None, "unspecified"})}),
            "coverage": {"across_window": _counts(rows), "in_period": _counts(current), "reference": _counts(prior),
                         "dates": dates, "in_period_dates": sorted({row["date"] for row in current}),
                         "recent_dates": dates[-2:], "candidate_tracks": total_tracks, "presented_tracks": len(tracks),
                         "presented_points": len(points), "omitted_points": len(rows) - len(points),
                         "limitations": dict(sorted(Counter(reason for row in rows for reason in row["limitations"]).items())),
                         "denominator": "distinct_sessions_and_local_days_not_independent_sets"},
            "judgment_scope": _SCOPE, "points": points, "tracks": tracks, "plan": plan, "body": list(body),
            "questions": _questions(rows, selected, scope, meta)}
    descriptive, actions = describe_case(rows, plan, scope)
    case.update(all_points=sorted(rows, key=_point_order), descriptive_facts=descriptive,
                observation_actions=actions, focus_exercise_ids=sorted({a["exercise_id"] for a in actions}),
                body_reference_facts=references)
    facts = sorted(([row.get(key) for key in fingerprint_fields] for row in rows), key=lambda item: item[0])
    inputs = [VERSION, facts, *[case[key] for key in ("scope", "attribution", "plan", "body")]]
    if corrections:
        case["target_attribution_changes"] = sorted(corrections, key=lambda row: (row["recorded_at"], row["set_uuid"]))
        inputs.append(case["target_attribution_changes"])
    case["evidence_digest"] = canonical_hash(inputs)
    return case


def _planned_action(action):
    """Bind the selected session's current work sets, never substitute historical values."""
    targets = dict(action.get("recorded_plan_definition") or action.get("planned") or action.get("targets") or {})
    meta = {k: action[k] for k in ("session_id", "session_revision", "template_id", "template_version",
                                    "target_version", "plan_recorded_at", "local_applicability") if k in action}
    if "original_plan" in action:
        work_ids = action.get("plan_work_set_ids")
        rows = [r for r in action["original_plan"] if work_ids is None or r["set_uuid"] in work_ids]
        targets["sets"] = [r.get("target") or {} for r in rows]
        meta.update(work_sets=[{k: row.get(k) for k in ("set_uuid", "revision", "set_number", "completion_state")}
                               for row in rows], has_explicit_targets=any(targets["sets"]))
    return {"exercise_id": action["exercise_id"], "exercise": action["exercise_name"],
            "instance_id": action["instance_id"], "position": action.get("position"), "condition": _condition(action),
            "targets": targets, **meta, "applicability": "included_in_current_plan"}


def _observed_actions(rows):
    chosen = {}
    for row in sorted(rows, key=_point_order):
        chosen[row["exercise_id"]] = row
    return [{"exercise_id": item["exercise_id"], "exercise": item["exercise"], "position": item["exercise_position"],
             "condition": item["condition"], "applicability": "observed_action_only"}
            for item in sorted(chosen.values(), key=lambda row: row["exercise_id"])]


def _corrected_basis(basis, change, reviewed_mapping=None):
    # The prior target's anatomical mapping cannot carry over to the new target.
    return {**{key: value for key, value in basis.items() if key != "reviewed_mapping"},
            "basis": "declared_training_target", "assignment": "user_attribution_correction",
            "correction_event_id": change["event_id"], "correction_recorded_at": change["recorded_at"],
            "correction_from_target_id": change["from_target_id"],
            **({"reviewed_mapping": reviewed_mapping} if reviewed_mapping else {})}


def _report_target_corrections(rows, memberships, corrections):
    changes, historical = defaultdict(list), defaultdict(list)
    for identity in sorted(rows.keys() & corrections.keys()):
        correction = corrections[identity]
        original = memberships.get(identity, {})
        revised = dict(original)
        for target, change in correction["changes"].items():
            changes[target].append(change)
            if change["change_kind"] == "moved_out":
                historical[target].append(revised.pop(target, None) or _declared({}, "user_attribution_correction"))
        for old, target in correction["assignments"].items():
            change = correction["changes"].get(target)
            if change and change["change_kind"] == "moved_in":
                anchor = original.get(old) or _declared({}, "user_attribution_correction")
                known = original.get(target, {})
                reviewed = known.get("reviewed_mapping") or (
                    known if known.get("basis") == "reviewed_anatomical_participation" else None)
                revised[target] = _corrected_basis(anchor, change, reviewed)
        memberships[identity] = revised
    return changes, historical


def prepare_report_judgments(multi, *, with_observed_ids=False):
    cases, observed, _ = prepare_report_inputs(multi, include_ordinary=False)
    return (cases, observed) if with_observed_ids else cases


def prepare_report_inputs(multi, *, include_ordinary=True):
    """Share one as-of inventory without adding undeclared sets to any muscle case."""

    windows = multi.get("periods") or []
    window = multi.get("window") or {}
    if window.get("period") not in {"week", "month"} or not windows:
        return [], set(), {}
    bounds = windows[-1]
    scope = _scope(window["period"], window["cutoff_time"], window["timezone"], bounds["start"],
                   bounds["end"], bounds["observed_end"])
    # The calendar report already loaded this complete visible history. A
    # separate 42-day model convenience bound must not erase October records.
    scope["background_start"] = min(scope["background_start"], window["start"], key=instant)
    if scope["kind"] == "week":
        prior = windows[-2]
        scope["previous_progress"] = {"start": prior["start"], "end": prior["fair_end"]}

    profile = multi["training_longitudinal_profile"]
    history = multi.get("judgment_history") or multi
    earlier = history.get("extended_bindings") or {}
    refs = {str(row["set_uuid"]): row for row in (*profile["source_bindings"]["training_records"],
                                                  *earlier.get("training_records", ()))}
    lookup = scope
    if scope["kind"] == "week" and history.get("start"):
        lookup = {**scope, "background_start": history["start"]}
    rows = _rows(history["strength"], lookup, refs, multi.get("raw_training_records", ()))
    if scope["kind"] == "week":
        # A distant predecessor is needed only for an actual this week. Do
        # not add an unrelated late import to another target's model input.
        lower = instant(scope["background_start"])
        needed = {row["previous_actual_ref"] for row in rows.values() if row["phase"] == "in_period"}
        rows = {ref: row for ref, row in rows.items() if ref in needed or instant(row["occurred_at"]) >= lower}
        for row in rows.values():
            if row["phase"] != "in_period" and row["previous_actual_ref"] not in rows:
                row.update(previous_actual_ref=None, previous_actual_time=None)
                row.pop("previous_uncertain", None)
    _apply_context(rows.values(), history.get("sleep_strength"), history.get("context", multi.get("context")),
                   history.get("body_source_revisions", multi.get("body_source_revisions")),
                   history.get("body", multi.get("body", ())))
    _apply_same_task_repeatability(rows, profile)
    memberships = _report_membership(profile)
    memberships.update(_report_membership(earlier))
    changes, historical = _report_target_corrections(rows, memberships, multi.get("target_attribution_corrections") or {})
    targets = defaultdict(list)
    meta = _target_metadata()
    for key, row in rows.items():
        for target, basis in memberships.get(key, {}).items():
            if target in meta:
                targets[target].append({**row, "attribution": basis})
    output = []
    cutoff = instant(scope["cutoff_time"])
    for target in sorted((targets.keys() | changes.keys()) & meta.keys()):
        observations = targets.get(target, ())
        has_current = any(row["phase"] == "in_period" for row in observations)
        priority = any(entry.get("priority") == 1
                       and (not entry.get("goal_effective_to") or cutoff < instant(entry["goal_effective_to"]))
                       for entry in (row["attribution"] for row in observations))
        if has_current or priority or changes[target]:
            declarations = [p["attribution"] for p in observations] or historical[target]
            plan = (multi.get("report_plan") or {}).get("actions")
            target_scope = scope
            if scope["kind"] == "week" and observations:
                oldest = min((p["occurred_at"] for p in observations), key=instant)
                if instant(oldest) < instant(scope["background_start"]):
                    target_scope = {**scope, "background_start": oldest}
            output.append(_case(meta[target], target_scope, observations, plan or _observed_actions(observations),
                                declarations, priority_missing=priority and not has_current, corrections=changes[target]))
    ordinary = {}
    if include_ordinary:
        from .report_observations import describe_case

        # Declarations partition the display only. Adjacency was established
        # before partitioning, so an omitted intervening group is a barrier.
        covered = {p["id"] for case in output for p in case["all_points"]}
        unassigned = [p for p in rows.values() if p["id"] not in covered]
        if unassigned and (scope["kind"] == "week" or any(p["phase"] == "in_period" for p in unassigned)):
            zone = ZoneInfo(scope["timezone"])
            for point in unassigned:
                point["local_time"] = instant(point["occurred_at"]).astimezone(zone).strftime("%H:%M")
            facts, actions = describe_case(unassigned, (multi.get("report_plan") or {}).get("actions", []), scope)
            ordinary = {"descriptive_facts": facts, "observation_actions": actions}
    return output, set(rows), ordinary


def _session_body(body, *, cutoff_time=None, timezone_name="Asia/Shanghai"):
    from healthzip.training.daily_decisions import session_state_observations

    result = session_state_observations(body, cutoff_time, timezone_name) if cutoff_time else []
    baseline = (body or {}).get("review_baselines", {})
    if (main := baseline.get("main_sleep")) and main.get("current_source_ids") and main.get("status") != "incomplete_episode":
        result.append({"metric": "previous_main_sleep", "value": main.get("value"), "unit": "min",
                       "record_refs": main["current_source_ids"], "source_protocol": main.get("protocol"),
                       "baseline_median": main.get("baseline_median"), "status": main["status"], "date": main.get("date")})
    metrics = (body or {}).get("metrics", {})
    for name, unit in (("STATE-RHR", "count/min"), ("STATE-SDNN", "ms")):
        metric = metrics.get(name, {})
        value = metric.get("value")
        if isinstance(value, dict):
            continue  # Day aggregates cannot be reinterpreted as a point-in-time personal measurement.
        if value is not None and metric.get("source_record_ids"):
            result.append({"metric": name, "value": value, "unit": unit, "record_refs": metric["source_record_ids"][:4]})
    return result


def session_observations(series, history, cutoff_time, timezone_name, *, start=None):
    """Use the same original set identities and chronology as calendar reports."""
    scope = _scope("pretraining", cutoff_time, timezone_name, None, None, cutoff_time)
    if start is not None:
        scope["background_start"] = start.isoformat()
    bindings = {str(row["set_uuid"]): {"source_event_id": row.get("source_training_event_id"),
                "available_at": row.get("available_at"), "revision": row.get("revision")} for row in history}
    points = _rows(series, scope, bindings, history)
    for point in points.values():
        # End-only quick entries preserve their original session layout in
        # reports. A plan cannot confirm execution order at an unknown onset.
        if not point.get("set_started_at"):
            point["exercise_position"] = None
    return points


def prepare_session_judgments(*, cutoff_time, timezone_name, actions, series_by_instance,
                              exposure=None, sleep=None, body=None, session_goals=None, history=(),
                              corrections=None, observations=None):
    """Use only today's chosen targets and the already prepared per-instance history."""
    scope = _scope("pretraining", cutoff_time, timezone_name, None, None, cutoff_time)
    meta = _target_metadata()
    approved = _approved_membership((exposure or {}).get("parent_set_observations", ()), applicable_now=True)
    if observations is None:
        observations = session_observations(
            (track for tracks in series_by_instance.values() for track in tracks), history, cutoff_time, timezone_name)
    earliest = instant(scope["background_start"])
    by_target, plans, declarations = defaultdict(dict), defaultdict(dict), defaultdict(list)
    correction_by_target = defaultdict(dict)
    corrections = corrections or {}
    for action in sorted(actions, key=lambda value: (value.get("position", 0), str(value["instance_id"]))):
        goals = action.get("goals") or {}
        selected = goals.get("muscle_target_ids", ())
        state = goals.get("outcome_selection") or {}
        declaration = _declared({**state, "outcome_options": goals.get("outcome_options", ())}, goals.get("muscle_scope"))
        original = {}
        for track in series_by_instance.get(action["instance_id"], ()):
            for point in track["points"]:
                key = str(point.get("record_id") or point["record_refs"][0])
                row = observations.get(key)
                if row is None or instant(row["occurred_at"]) < earliest:
                    continue
                limits = sorted(set(row["limitations"]).union(point.get("comparison_limitations", ())))
                original[key] = {**row, "limitations": limits,
                                 "comparison_eligible": row["comparison_eligible"] and point["comparison_eligible"]}
        existing_targets = {target for key, point in original.items() if point["comparison_eligible"]
                            for target in approved.get(key, {})}
        for target in selected or (sorted(existing_targets) if not goals.get("possible_muscle_target_ids") else ()):
            if target not in meta:
                continue
            plan = _planned_action(action)
            # Each planned instance owns a distinct set list and version. History
            # remains deduplicated by original record below.
            plans[target][plan["instance_id"]] = plan
            if selected:
                declarations[target].append(declaration)
            for key, point in original.items():
                change = (corrections.get(key) or {}).get("changes", {}).get(target)
                if change:
                    correction_by_target[target][key] = change
                    if change["change_kind"] == "moved_out":
                        continue
                basis = declaration if selected else approved.get(key, {}).get(target)
                if basis is None:
                    continue
                mapping = approved.get(key, {}).get(target)
                if change:
                    basis = _corrected_basis(basis, change, mapping)
                    declarations[target].append(basis)
                elif selected and mapping:
                    basis = {**basis, "reviewed_mapping": mapping}
                    declarations[target].append(basis)
                if not selected:
                    declarations[target].append(basis)
                saved = by_target[target].get(key)
                if saved is None or (point["comparison_eligible"] and not saved["comparison_eligible"]):
                    by_target[target][key] = {**point, "attribution": basis}
    summaries = []
    reading = _session_body(body, cutoff_time=cutoff_time, timezone_name=timezone_name)
    for target in sorted(plans):
        points = list(by_target[target].values())
        _apply_context(points, sleep)
        # A legacy source can contain several answers. Do not bring a
        # different body area's answer into this target via a shared row ID.
        relevant = [r for r in reading if not r.get("local_only")]
        local = {(r["metric"], tuple(r["record_refs"])): r
                 for p in plans[target].values()
                 for r in (p.get("local_applicability") or {}).get("observations", ())}
        relevant.extend(local.values())
        summaries.append(_case(meta[target], scope, points, list(plans[target].values()), declarations[target],
                               body=relevant, corrections=correction_by_target[target].values()))
    return summaries
