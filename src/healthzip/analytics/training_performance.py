"""Task-specific longitudinal training observations and reliability gates."""

import json
from collections import defaultdict
from math import sqrt
from statistics import correlation
from zoneinfo import ZoneInfo

from healthzip.knowledge.measurement_reliability import IDENTITY_FIELDS
from healthzip.knowledge.rights import usage_rejection
from healthzip.science.contracts import canonical_hash, finite, instant
from healthzip.science.semantics import (
    analysis_task,
    flatten_record,
    load_change,
    load_components,
    outcome_series,
)
from healthzip.science.statistics import classify_interval, linear_trend, theil_sen, typical_error
from healthzip.science.strength import equivalence_reasons, reference_rows
from healthzip.training.ontology import (
    muscle_target_ids,
    muscle_target_registry,
    outcome_domain_registry,
    resolve_review_goals,
    session_plan_goals,
    validate_outcome_selection,
)
from healthzip.training.semantics import TrainingError
from healthzip.workflows.longitudinal import ordinary_review, with_work_positions

VERSION = "training-performance-1.1.0"
ENDPOINTS = {"repetitions": ("reps", "repetitions"), "duration": ("duration_s", "s"),
             "distance": ("distance_m", "m")}
ASSUMPTIONS = ("linear_mean", "independent_observations", "equal_error_variance", "approximate_gaussian_errors")
MECHANICS = ("machine_model", "grip", "grip_width", "grip_orientation", "bench_angle", "stance",
             "body_position", "execution", "execution_version")


def _time(value):
    try:
        return instant(value)
    except (TypeError, ValueError):
        return None


def _record_id(row):
    return row.get("set_uuid") or row.get("set_id") or row.get("id")


def _series(row):
    task = analysis_task(row)
    mode = row.get("measurement_mode")
    if mode == "repetitions":
        identity = outcome_series(row)
        return task, identity
    if mode not in ENDPOINTS:
        return task, {"eligible": False, "reason_codes": ["measurement_mode_unknown"]}
    field, unit = ENDPOINTS[mode]
    components = load_components(row)
    normalized = components["normalized_kg"]
    load = normalized if normalized is not None else finite(row.get("load_value"))
    load_unit = "kg" if normalized is not None else row.get("load_unit")
    basis = row.get("load_basis")
    reasons = []
    if not task["condition_key"] or not task["protocol_complete"]:
        reasons.append("outcome_series_condition_or_protocol_unknown")
    if row.get("quality") != "acceptable":
        reasons.append("outcome_series_quality_restricted_or_unknown")
    if row.get("pain_flag") is True or row.get("stop_reason") in {"pain", "technical_limit", "technique_limited"}:
        reasons.append("outcome_series_observation_restricted")
    if not finite(row.get(field)) or finite(row[field]) <= 0:
        reasons.append("outcome_series_measurement_missing")
    if basis == "bodyweight_no_external" and row.get("load_value") is None:
        load_unit = None  # No external loads are inferred from body mass.
    elif load is None or row.get("load_unit") not in {"kg", "lb", "level", "stack_level"} or basis == "unknown":
        reasons.append("outcome_series_load_unknown")
    identity = {"task_id": task["task_id"], "load_basis": basis, "normalized_load": load,
                "normalized_unit": load_unit, "outcome_unit": unit,
                "outcome_definition": f"observed_reference_{mode}_v1",
                "observation_segment": row.get("observation_segment")}
    return task, {**identity, "outcome_series_id": canonical_hash(identity),
                  "eligible": not reasons, "reason_codes": reasons}


def _selection(selection, when):
    try:
        value = validate_outcome_selection(selection)
    except (TrainingError, TypeError, ValueError):
        return None
    if _time(value["effective_from"]) > when or (
            value["effective_to"] and _time(value["effective_to"]) <= when):
        return None
    return value


def _historical_goal(service, row, cache, historical_sessions, *, resolve_multiple=False):
    when = _time(row.get("event_start") or row.get("event_end"))
    session_id = row.get("session_id")
    result = {"domain_id": "unspecified", "target_source": "unspecified", "revision": None,
              "target_ids": [], "target_assignment": "unspecified", "reason_codes": []}
    if when is None or session_id is None or row.get("session_exercise_id") is None:
        result["reason_codes"].append("historical_goal_visibility_unknown")
        return result
    key = (session_id, when.isoformat())
    if key not in cache:
        try:
            # This cache and _planned_exercises only read session snapshots.
            # Output goals are rebuilt by validators and fresh target lists.
            cache[key] = (historical_sessions(*key) if historical_sessions is not None else
                          service.session_as_of(session_id, cutoff_time=key[1], _share_report_readonly=True))
        except TrainingError:
            cache[key] = None
    session = cache[key]
    instance = next((item for item in (session or {}).get("exercises", [])
                     if item["id"] == row["session_exercise_id"] and not item.get("deleted_at")), None)
    if instance is None:
        result["reason_codes"].append("historical_goal_visibility_unknown")
        return result
    defaults = session_plan_goals(session)
    explicit = instance.get("planned") or {}
    selected = explicit.get("outcome_selection", defaults.get("outcome_selection"))
    if resolve_multiple and ("outcome_selections" in explicit or "outcome_selections" in defaults):
        resolved = resolve_review_goals(session, instance, {}, cutoff_time=when.isoformat())
        selected = resolved["outcome_selection"]
        result.update({field: resolved[field] for field in ("outcome_status", "outcome_scope", "outcome_options")})
        result["reason_codes"].extend(resolved["reason_codes"])
    if selected is not None:
        effective = _selection(selected, when)
        if effective is None:
            result["reason_codes"].append("historical_goal_outside_effective_time_or_invalid")
        else:
            result.update(effective)
    targets = explicit.get("muscle_target_ids", defaults.get("muscle_target_ids")) or []
    target_ids = [target for target in targets if target in muscle_target_ids(include_retired=True)]
    if "muscle_target_ids" not in explicit and len(target_ids) > 1:
        result.update(target_assignment="target_assignment_ambiguous", possible_target_ids=target_ids)
        result["reason_codes"].append("session_has_multiple_targets_without_exercise_assignment")
    elif target_ids:
        result.update(target_ids=target_ids, target_assignment="exercise_explicit" if
                      "muscle_target_ids" in explicit else "session_single_target")
    return result


def _goal_replay(service, events):
    session_events = defaultdict(list)
    for event in events:
        row = event.get("after") or {}
        kind = event["entity_type"]
        if event["status"] != "applied" or kind not in {"session", "session_exercise"}:
            continue
        sid = row.get("id") if kind == "session" else row.get("session_id")
        if sid is not None:
            session_events[sid].append(event)

    def historical_session(session_id, cutoff):
        return service.session_as_of(session_id, cutoff_time=cutoff, _events=session_events[session_id],
                                     _share_report_readonly=True)

    return historical_session


def _source_event(row):
    return row.get("source_training_event_id") or row.get("source_event_id") or row.get("event_id")


def _point(row, task, series, goal):
    """Keep the stable work-set reference, storage row, event and revision separate."""
    mode = row["measurement_mode"]
    field, unit = ENDPOINTS[mode]
    raw_actual = row.get("actual") or {}
    observed_rir = row.get("rir")
    if observed_rir is None and row.get("rir_qualifier") == "at_least":
        observed_rir = (row.get("rir_interval") or {}).get("lower")
    return {"record_id": _record_id(row), "source_record_id": row.get("id"),
            "source_event_id": _source_event(row), "session_id": row.get("session_id"),
            "session_exercise_id": row.get("session_exercise_id"),
            "session_started_at": row.get("session_started_at"),
            "event_start": row.get("event_start"), "event_end": row.get("event_end"),
            "available_at": row.get("available_at"), "revision": row.get("revision"),
            "exercise_id": row.get("exercise_id"), "exercise_definition_version": row.get("definition_version"),
            "exercise": task["exercise_name"], "condition_key": task["condition_key"],
            "task_id": task["task_id"], "outcome_series_id": series["outcome_series_id"],
            "outcome_unit": unit, "measurement_mode": mode, "value": finite(row.get(field)),
            "load_basis": series["load_basis"], "normalized_load": series["normalized_load"],
            "normalized_unit": series["normalized_unit"],
            "recorded_load": row.get("load_value"), "recorded_load_unit": row.get("load_unit"),
            "physical_condition": {key: row.get(key) for key in (
                "equipment_instance_id", "equipment_type", "machine_model", "side", "rom_protocol",
                "settings", "repetition_semantics", "execution", "body_position", "grip", "bench_angle", "stance",
            )}, "protocol": task["protocol"], "set_position": row.get("set_position"),
            "completion": row.get("status"), "quality": row.get("quality"), "pain_flag": row.get("pain_flag"),
            "stop_reason": row.get("raw_stop_reason"), "rest_seconds": row.get("rest_recorded_s"),
            "raw_rir": raw_actual.get("rir", observed_rir),
            "rir_qualifier": row.get("rir_qualifier"), "rir": row.get("rir"),
            "rir_interval": row.get("rir_interval"), "rpe": row.get("rpe"), "rpe_scale": row.get("rpe_scale"),
            "goal": goal}


def _compare(first, later, points):
    left, right = points
    change = load_change(first, later)
    difficulty = change["entered_change"]
    if difficulty is not None and left["load_basis"] == "assistance_setting":
        difficulty = -difficulty
    if (difficulty is None and left["outcome_series_id"] == right["outcome_series_id"]
            and left["load_basis"] == "bodyweight_no_external"):
        difficulty = 0
    endpoint = right["value"] - left["value"]
    effort_a, effort_b = finite(left["rir"]), finite(right["rir"])
    effort_delta = effort_b - effort_a if effort_a is not None and effort_b is not None else None
    ordered = [difficulty, endpoint]
    if left["measurement_mode"] == "repetitions":
        ordered.append(effort_delta)
    if any(part is None for part in ordered):
        status = "component_missing"
    elif all(part >= 0 for part in ordered) and any(part > 0 for part in ordered):
        status = "observed_improvement"
    elif all(part <= 0 for part in ordered) and any(part < 0 for part in ordered):
        status = "observed_decline"
    elif all(part == 0 for part in ordered):
        status = "observed_unchanged"
    else:
        status = "component_tradeoff"
    return {**change, "from_record_id": left["record_id"], "to_record_id": right["record_id"],
            "outcome_unit": left["outcome_unit"], "outcome_change": endpoint,
            "difficulty_change": difficulty, "rir_change": effort_delta, "status": status}


def _calibration_error(evidence, identity, points, cutoff, source_library, usage_scope, repeats):
    if not isinstance(evidence, dict):
        return None, None, ["matching_measurement_error_evidence_missing"]
    if any(evidence.get(key) != identity.get(key) for key in IDENTITY_FIELDS):
        return None, None, ["measurement_error_task_protocol_mismatch"]
    available = _time(evidence.get("available_at"))
    if available is None or available > cutoff:
        return None, None, ["measurement_error_availability_unknown_or_future"]
    bias_bound = finite(evidence.get("maximum_absolute_bias"))
    if bias_bound is None or bias_bound < 0:
        return None, None, ["measurement_bias_bound_missing"]
    if evidence.get("design") == "dedicated_test_retest":
        return _repeat_error(evidence, identity, points, available, bias_bound, repeats)
    if evidence.get("design") != "matched_external":
        return None, None, ["dedicated_or_external_repeat_design_required"]
    sd, error, reasons = _external_error(evidence, source_library, usage_scope, bias_bound)
    if error and evidence.get("authority_receipt"):
        error["authority_receipt"] = evidence["authority_receipt"]
    return sd, error, reasons


def _repeat_error(evidence, identity, points, available, bias_bound, repeats):
    pairs, sessions = [], {point["session_id"] for point in points}
    declared = _time(evidence.get("declared_at"))
    if declared is None or not evidence.get("declaration_id") or not evidence.get("dedicated_protocol_provenance"):
        return None, None, ["repeat_measurement_design_not_preregistered"]
    repeat_sessions = set()
    for pair in evidence.get("repeat_pairs") or []:
        if not isinstance(pair, dict):
            return None, None, ["repeat_pair_provenance_incomplete"]
        scores = []
        for key in ("first_record_id", "second_record_id"):
            raw = repeats.get(str(pair.get(key)))
            if not isinstance(raw, dict):
                return None, None, ["repeat_pair_provenance_incomplete"]
            row = _normalize(raw)
            _, series = _series(row)
            sid = row.get("session_id")
            when = _time(row.get("event_end") or row.get("ended_at"))
            visible = _time(row.get("available_at"))
            started = _time(row.get("event_start") or row.get("started_at")) or when
            if (sid is None or sid in sessions or sid in repeat_sessions or not all((declared, when, visible))
                    or not declared < when <= visible <= available or row.get("status") != "completed"
                    or row.get("role") != "work" or row.get("conflicted") or row.get("deleted_at")
                    or not series["eligible"] or series["outcome_series_id"] != identity["outcome_series_id"]):
                return None, None, ["repeat_pair_task_visibility_or_independence_mismatch"]
            design_id = (row.get("planned") or {}).get("repeat_measurement_design_id")
            registered = [registration for registration in row["repeat_preregistrations"]
                          if registration["design_id"] == design_id and declared <= registration["at"] <= started]
            if design_id != evidence["declaration_id"] or not registered:
                return None, None, ["repeat_measurement_design_not_preregistered"]
            repeat_sessions.add(sid)
            scores.append((when, row[ENDPOINTS[identity["measurement_mode"]][0]], _record_id(row),
                           _source_event(row), registered[0]["event_id"]))
        if scores[0][0] >= scores[1][0]:
            return None, None, ["repeat_test_retest_order_invalid"]
        pairs.append({"first": scores[0][1], "second": scores[1][1],
                      "record_ids": [scores[0][2], scores[1][2]], "event_ids": [scores[0][3], scores[1][3]],
                      "preregistration_event_ids": [scores[0][4], scores[1][4]]})
    repeat = typical_error(pairs, {"task_id": identity["task_id"], "protocol_id": identity["protocol"]["reference_protocol_id"],
                                  "unit": identity["outcome_unit"], "same_task_protocol_confirmed": True,
                                  **{key: evidence.get(key) is True for key in (
                                      "independent_repeats", "equal_variance", "no_systematic_change")}})
    value = repeat["value"]
    if not value or repeat["reason_codes"]:
        return None, None, repeat["reason_codes"]
    if abs(value["mean_difference"]) > bias_bound:
        return None, None, ["repeat_measurement_learning_or_systematic_bias"]
    mdc = value["MDC95_two_scores"] if evidence.get("approximately_gaussian_differences") is True else None
    return value["TE"], {"kind": "TE", "design": "dedicated_test_retest", **value,
                         "MDC95_two_scores": mdc,
                         "declaration_id": evidence["declaration_id"],
                         "repeat_record_ids": [rid for pair in pairs for rid in pair["record_ids"]],
                         "repeat_event_ids": [eid for pair in pairs for eid in pair["event_ids"] if eid is not None],
                         "preregistration_event_ids": [eid for pair in pairs for eid in pair["preregistration_event_ids"]]}, []


def _external_error(evidence, source_library, usage_scope, bias_bound):
    refs = evidence.get("evidence_refs") or []
    if source_library is None or not refs or evidence.get("matched_population_and_conditions") is not True:
        return None, None, ["external_measurement_error_provenance_unverified"]
    if any(evidence.get(flag) is not True for flag in ("stable_measurement", "independent_repeats", "equal_variance")):
        return None, None, ["repeat_measurement_design_unconfirmed"]
    for ref in refs:
        if not isinstance(ref, dict) or not all(ref.get(key) for key in ("source_id", "version_id", "span_id")):
            return None, None, ["external_measurement_error_provenance_unverified"]
        span = source_library.span(ref["span_id"], include_metadata=False)
        if (not span or span["source_id"] != ref["source_id"] or span["version_id"] != ref["version_id"]
                or not source_library.eligible(span, "fulltext")[0]
                or usage_rejection(json.loads(span["rights_json"]), usage_scope)):
            return None, None, ["external_measurement_error_provenance_unverified"]
    kind = evidence.get("error_kind")
    value = finite(evidence.get("error_value"))
    mean = finite(evidence.get("mean_difference"))
    if mean is None or abs(mean) > bias_bound:
        return None, None, ["repeat_measurement_learning_or_systematic_bias"]
    if kind in {"TE", "SEM"} and evidence.get("error_definition") == "single_score_absolute_error_sd" and value and value > 0:
        mdc = 1.96 * sqrt(2) * value if evidence.get("approximately_gaussian_differences") is True else None
        return value, {"kind": kind, "design": "matched_external", "error_sd": value,
                       "MDC95_two_scores": mdc, "evidence_refs": refs}, []
    if kind == "LoA" and evidence.get("error_definition") == "gaussian_95_percent_paired_difference_limits":
        lower, upper = finite(evidence.get("lower")), finite(evidence.get("upper"))
        if (lower is not None and upper is not None and lower < mean < upper
                and abs((upper + lower) / 2 - mean) <= 1e-9
                and evidence.get("approximately_gaussian_differences") is True):
            return (upper - lower) / (2 * 1.96 * sqrt(2)), {
                "kind": kind, "design": "matched_external", "lower": lower, "upper": upper,
                "evidence_refs": refs,
            }, []
    return None, None, ["applicable_TE_SEM_or_LoA_required"]


def _model_interval(points, identity, contract, measurement_sd, span_days, coverage, cutoff):
    reasons = []
    limits = contract.get("practical_equivalence")
    decision_at = _time((limits or {}).get("declared_before")) if isinstance(limits, dict) else None
    authority_at = _time((contract.get("authority_receipt") or {}).get("available_at"))
    first_observation = min(_time(p.get("event_start") or p["event_end"]) for p in points)
    if (decision_at is None or decision_at >= first_observation
            or (authority_at is not None and authority_at >= first_observation)):
        reasons.append("practical_equivalence_not_preregistered")
    else:
        try:
            reasons.extend(equivalence_reasons(limits, identity["outcome_unit"]))
        except (TypeError, ValueError):
            reasons.append("practical_equivalence_invalid_or_unit_mismatch")
    design = contract.get("trend_design") or {}
    n, span = design.get("minimum_sessions"), finite(design.get("minimum_span_days"))
    required = finite(design.get("minimum_coverage"))
    if type(n) is not int or n < 4 or not span or span <= 0 or not required or not 0 < required <= 1:
        reasons.append("protocol_specific_coverage_requirements_missing")
    elif len(points) < n or span_days < span or coverage < required:
        reasons.append("protocol_session_span_or_coverage_insufficient")
    assumptions_at = _time(design.get("assessed_at"))
    scenarios = design.get("assumptions") or {}
    if (design.get("method") != "ols_independent_errors" or not design.get("assumption_evidence_refs")
            or assumptions_at is None or assumptions_at > cutoff
            or any(scenarios.get(name) is not True for name in ASSUMPTIONS)):
        reasons.append("ols_time_structure_assumptions_unverified")
    limit = finite(design.get("maximum_abs_lag1_residual_correlation"))
    alpha = finite(design.get("alpha"))
    if limit is None or not 0 <= limit < 1 or alpha is None or not 0 < alpha < 1:
        reasons.append("ols_prespecified_serial_check_or_interval_level_missing")
    if reasons:
        return None, reasons
    trend = linear_trend(points, alpha=alpha, measurement_sd=measurement_sd)
    if not trend["interval"]:
        return None, trend["reason_codes"]
    origin = _time(points[0]["event_end"])
    residuals = [p["value"] - trend["intercept"] - trend["slope_per_day"] *
                 ((_time(p["event_end"]) - origin).total_seconds() / 86400) for p in points]
    # Constant residuals cannot establish independence. Exactly fitted series
    # still require the independent-design evidence checked above.
    if max(residuals) - min(residuals) <= 1e-9:
        lag_correlation = None
    else:
        try:
            lag_correlation = correlation(residuals[:-1], residuals[1:])
        except ValueError:
            return None, ["ols_residual_autocorrelation_unidentifiable"]
    if lag_correlation is not None and abs(lag_correlation) > limit:
        return None, ["ols_residual_autocorrelation_exceeds_protocol_bound"]
    interval = trend["interval"]
    interpretation = classify_interval(interval["lower"], interval["upper"],
                                       float(limits["lower_magnitude"]), float(limits["upper_magnitude"]))
    return {"interval": interval, "classification": interpretation, "lag1_residual_correlation": lag_correlation,
            "span_days": span_days, "change": trend["change"], "evidence_status": "model_conditional",
            "design_evidence_refs": design["assumption_evidence_refs"], "practical_equivalence": limits}, []


def _compare_with_measurement_error(delta, evidence):
    result = {"status": "unresolved", "compared": "first_and_last_observed_scores", "observed_change": delta}
    if evidence is None or delta is None:
        return result
    if evidence.get("MDC95_two_scores") is not None:
        lower, upper = -evidence["MDC95_two_scores"], evidence["MDC95_two_scores"]
    elif evidence["kind"] == "LoA":
        lower, upper = evidence["lower"], evidence["upper"]
    else:
        return result
    return {**result, "status": "within" if lower <= delta <= upper else "exceeds",
            "lower": lower, "upper": upper}


def _series_profile(selected, contract, eligible_sessions, window, source_library, usage_scope, repeats):
    rows, points = zip(*selected)
    points = list(points)
    first, last = points[0], points[-1]
    times = [_time(p["event_end"]) for p in points]
    elapsed = [(at - times[0]).total_seconds() / 86400 for at in times]
    dates = {at.astimezone(ZoneInfo(window.timezone)).date() for at in times}
    comparisons = [_compare(rows[0], row, (first, point)) for row, point in selected[1:]]
    slope = theil_sen(list(zip(elapsed, (p["value"] for p in points)))) if len(dates) > 1 else None
    signs = {item["status"] for item in comparisons}
    state = "insufficient_data"
    direction = "insufficient_data"
    reasons = []
    if len(dates) < 2:
        reasons.append("distinct_training_days_insufficient")
    elif slope is not None:
        changes = {b["value"] - a["value"] for a, b in zip(points, points[1:])}
        if min(changes) < 0 < max(changes):
            direction = "mixed"
        elif max(changes) > 0:
            direction = "increase"
        elif min(changes) < 0:
            direction = "decrease"
        else:
            direction = "unchanged"
        state = "no_clear_change"
        if slope > 0 and signs <= {"observed_improvement", "observed_unchanged"}:
            state = "progressing_signal"
        elif slope < 0 and signs <= {"observed_decline", "observed_unchanged"}:
            state = "declining_signal"
    cutoff = instant(window.cutoff_time)
    sd, evidence, gate_reasons = _calibration_error((contract or {}).get("measurement_error"), first, points,
                                                     cutoff, source_library, usage_scope, repeats)
    model = None
    coverage = len(points) / len(eligible_sessions)
    if sd is not None:
        if len(dates) != len(points):
            gate_reasons.append("same_day_observations_not_independent_for_interval")
        else:
            model, model_reasons = _model_interval(points, first, contract, sd, elapsed[-1], coverage, cutoff)
            gate_reasons.extend(model_reasons)
    if (model and model["classification"] == "no_material_change_candidate"
            and not signs & {"component_missing", "component_tradeoff"}):
        state = "possible_plateau_supported"
    delta = last["value"] - first["value"] if len(dates) > 1 else None
    result = {"outcome_series_id": first["outcome_series_id"], "task_id": first["task_id"],
              "measurement_mode": first["measurement_mode"], "outcome_unit": first["outcome_unit"],
              "normalized_load": first["normalized_load"], "normalized_unit": first["normalized_unit"],
              "load_basis": first["load_basis"], "condition_key": first["condition_key"], "protocol": first["protocol"],
              "state": state, "points": points, "comparisons": comparisons, "session_count": len(points),
              "distinct_date_count": len(dates), "span_days": elapsed[-1], "coverage": coverage,
              "eligible_task_sessions": len(eligible_sessions), "rir_missing_n": sum(p["raw_rir"] is None for p in points),
              "reliability_status": "applicable" if sd is not None else "unresolved",
              "measurement_error": evidence, "model_conditional_trend": model,
              "measurement_error_comparison": _compare_with_measurement_error(delta, evidence),
              "description": {"method": "theil_sen_descriptive_only", "slope_per_day": slope,
                              "direction": direction, "observed_change": delta},
              "reason_codes": reasons + gate_reasons,
              "limitations": ["Fixed task and load only. Recorded effort has no automatic calibration.",
                              "Descriptive slope is a summary of observations without an uncertainty interval."]}
    return {**result, "fact_id": canonical_hash(result)}


def _exercise_key(row):
    return row.get("exercise_id"), row.get("definition_version"), row.get("measurement_mode")


def _observation_time(row):
    return _time(row.get("ended_at") or row.get("event_end"))


def _normalize(raw):
    row = flatten_record(raw)
    row["event_start"] = row.get("started_at") or row.get("event_start")
    row["event_end"] = row.get("ended_at") or row.get("event_end")
    row["ended_at"] = row["event_end"]
    # Settings are the canonical physical condition. Add explicit fields from
    # older records that supplied mechanics directly on the condition object.
    supplemental = {key: row[key] for key in MECHANICS if key in row}
    if supplemental:
        settings = row.get("settings") or {}
        if any(value in (None, "", "unknown") or key in settings and settings[key] != value
               for key, value in supplemental.items()):
            row["settings_confirmed"] = False
        row["settings"] = {**supplemental, **settings}
    return row


def _ordered_rows(rows, window):
    start, end, cutoff = map(instant, (window.start, window.end, window.cutoff_time))
    observations, exclusions = [], []
    for raw in rows:
        row = _normalize(raw)
        at, visible = _observation_time(row), _time(row.get("available_at"))
        if row.get("status") != "completed" or row.get("role") != "work":
            continue
        if at and (at < start or at >= end or at > cutoff):
            continue
        if row.get("deleted_at") or row.get("session_deleted_at"):
            continue
        if at is None or visible is None or visible > cutoff or row.get("conflicted"):
            exclusions.append({"record_id": _record_id(row), "source_event_id": _source_event(row),
                               "reason_codes": ["record_conflicted" if row.get("conflicted") else "time_or_visibility_unconfirmed"]})
        else:
            observations.append(row)
    observations.sort(key=lambda row: (_observation_time(row), str(_record_id(row))))
    return observations, exclusions


def _reference_observations(inventory, rows, goals, exclusions):
    completed_ids = {_record_id(row) for row in rows}
    by_session = defaultdict(list)
    candidates = [row for row in inventory if _record_id(row) in completed_ids
                  and _time(row.get("reference_declared_at"))]
    context = {"reference_inventory": inventory}
    explicit_candidates = [row for row in candidates
                           if (row.get("reference_selection") or {}).get("origin") == "user_explicit"]
    def scope(row):
        return _exercise_key(row), row.get("session_id")

    explicit_conflicts = []
    explicit = reference_rows(explicit_candidates, context, conflicts=explicit_conflicts)
    explicit_scopes = {scope(row) for row in explicit + explicit_conflicts}
    fallback_conflicts = []
    fallback = reference_rows([row for row in candidates if scope(row) not in explicit_scopes],
                              context, conflicts=fallback_conflicts)
    conflicts = explicit_conflicts + fallback_conflicts
    ambiguous = {scope(row) for row in conflicts}
    exclusions.extend({"record_id": _record_id(row), "source_record_id": row.get("id"),
                       "source_event_id": _source_event(row), "revision": row.get("revision"),
                       "reason_codes": ["multiple_prospective_references_for_exercise_session"]}
                      for row in conflicts)
    for row in explicit + fallback:
        if scope(row) not in ambiguous:
            by_session[scope(row)].append(row)
    selected = []
    for nominated in by_session.values():
        if len(nominated) != 1:
            exclusions.extend({"record_id": _record_id(row),
                               "reason_codes": ["multiple_prospective_references_for_exercise_session"]}
                              for row in nominated)
            continue
        row = nominated[0]
        task, series = _series(row)
        if series["eligible"]:
            selected.append((row, _point(row, task, series, goals[_record_id(row)])))
        else:
            exclusions.append({"record_id": _record_id(row), "reason_codes": series["reason_codes"]})
    selected.sort(key=lambda pair: (_observation_time(pair[0]), str(_record_id(pair[0]))))
    return selected


def _action_state(series, comparisons):
    states = {entry["state"] for entry in series} - {"insufficient_data"}
    movement = {item["status"] for item in comparisons}
    positive, negative = "progressing_signal", "declining_signal"
    if positive in states and negative in states:
        return "no_clear_change"
    if positive in states or negative in states:
        direction = positive if positive in states else negative
        opposite = "observed_decline" if direction == positive else "observed_improvement"
        if opposite not in movement and "component_tradeoff" not in movement:
            return direction
        return "no_clear_change"
    if movement and movement <= {"observed_improvement", "observed_unchanged"} and "observed_improvement" in movement:
        return positive
    if movement and movement <= {"observed_decline", "observed_unchanged"} and "observed_decline" in movement:
        return negative
    if all(entry["state"] == "possible_plateau_supported" for entry in series) and len(series) == 1:
        return "possible_plateau_supported"
    return "no_clear_change" if states or movement else "insufficient_data"


def _action_profiles(rows, selected, *, window, reliability, source_library, usage_scope, repeats):
    by_exercise, by_reference = defaultdict(list), defaultdict(list)
    for row in rows:
        by_exercise[_exercise_key(row)].append(row)
    for row, point in selected:
        by_reference[_exercise_key(row)].append((row, point))
    output = []
    for key, records in by_exercise.items():
        selected_rows = by_reference[key]
        by_series, by_task, task_sessions = defaultdict(list), defaultdict(list), defaultdict(set)
        for row in records:
            if row.get("session_id") is not None:
                task_sessions[analysis_task(row)["task_id"]].add(row["session_id"])
        for pair in selected_rows:
            _, point = pair
            by_series[point["outcome_series_id"]].append(pair)
            by_task[point["task_id"]].append(pair)
        series = [_series_profile(pairs, reliability.get(identity), task_sessions[pairs[0][1]["task_id"]],
                                  window, source_library, usage_scope, repeats)
                  for identity, pairs in by_series.items()]
        comparisons = [_compare(first[0], later[0], (first[1], later[1]))
                       for pairs in by_task.values() for first, later in zip(pairs, pairs[1:])
                       if _observation_time(first[0]).astimezone(ZoneInfo(window.timezone)).date() !=
                       _observation_time(later[0]).astimezone(ZoneInfo(window.timezone)).date()]
        state = _action_state(series, comparisons)
        sustained_decline = (state == "declining_signal" and bool(series) and all(
            entry["description"]["direction"] == "decrease"
            and (entry["model_conditional_trend"] or {}).get("classification") == "decline"
            for entry in series
        ) and all(cmp["status"] in {"observed_decline", "observed_unchanged"} for cmp in comparisons))
        result = {"exercise_id": key[0], "exercise_definition_version": key[1], "measurement_mode": key[2],
                  "exercise": analysis_task(records[-1])["exercise_name"], "state": state,
                  "decline_continuity": "model_supported" if sustained_decline else "unresolved",
                  "window": window.as_dict(), "cutoff_time": window.cutoff_time, "algorithm_version": VERSION,
                  "outcome_series": series, "component_comparisons": comparisons,
                  "source_record_ids": [_record_id(row) for row in records],
                  "source_event_ids": list(dict.fromkeys(event_id for row in records
                      if (event_id := _source_event(row)) is not None)),
                  "observed_work_set_count": len(records),
                  "observation_session_count": len({point["session_id"] for _, point in selected_rows}),
                  "training_session_count": len({row["session_id"] for row in records if row.get("session_id") is not None}),
                  "reason_codes": ["no_unique_prospective_comparable_reference"] if not selected_rows else [],
                  "limitations": ["Observation components retain their physical task and original units."]}
        output.append({**result, "fact_id": canonical_hash(result)})
    return output


def _pattern(actions, comparable, planned):
    recorded_exercises = {action["exercise_id"] for action in actions}
    comparable_exercises = {action["exercise_id"] for action in comparable}
    if len(recorded_exercises | planned) == 1:
        return "single_exercise_only"
    if not comparable_exercises:
        return "insufficient_coverage"
    if len(comparable_exercises) == 1:
        return "single_comparable_exercise"
    if comparable_exercises != recorded_exercises or len(actions) != len(comparable):
        return "insufficient_coverage"
    states = {action["state"] for action in comparable}
    if states == {"progressing_signal"}:
        return "concordant_improvement"
    if states == {"declining_signal"}:
        return ("declining_signal" if all(action["decline_continuity"] == "model_supported" for action in comparable)
                else "concordant_observed_decline")
    if states & {"progressing_signal", "declining_signal"}:
        return "heterogeneous"
    return "concordant_no_clear_change"


def _planned_exercises(records, goal_cache, target, domain, revision):
    exercises, visited = set(), set()
    for row in records:
        when = _time(row.get("event_start") or row.get("event_end"))
        key = (row.get("session_id"), when.isoformat())
        session = goal_cache.get(key) or {}
        snapshot = session.get("plan_snapshot") or {}
        if not snapshot.get("items") or key in visited:
            continue
        visited.add(key)
        defaults = session_plan_goals(session)
        for item in snapshot["items"]:
            goals = item.get("targets") or {}
            targets = goals.get("muscle_target_ids", defaults.get("muscle_target_ids")) or []
            if target not in targets or (len(targets) > 1 and "muscle_target_ids" not in goals):
                continue
            selected = _selection(goals.get("outcome_selection", defaults.get("outcome_selection")), when)
            if ((selected or {}).get("domain_id", "unspecified"), (selected or {}).get("revision")) == (domain, revision):
                exercises.add(item["exercise_id"])
    return exercises


def _target_profiles(rows, selected, goals, *, goal_cache, window, reliability, source_library, usage_scope, repeats):
    groups = defaultdict(list)
    muscle_version = muscle_target_registry()["registry_version"]
    for row in rows:
        goal = goals[_record_id(row)]
        ambiguous = goal["target_assignment"] == "target_assignment_ambiguous"
        for target in [None] if ambiguous else goal["target_ids"]:
            key = (target, tuple(goal.get("possible_target_ids", [])), goal["domain_id"], goal["target_source"],
                   goal["revision"], goal.get("registry_version"), goal.get("effective_from"), goal.get("effective_to"))
            groups[key].append(row)
    output = []
    for identity, records in groups.items():
        target, possible, domain, source, revision, domain_version, effective_from, effective_to = identity
        ids = {_record_id(row) for row in records}
        subset = [(row, point) for row, point in selected if _record_id(row) in ids]
        actions = _action_profiles(records, subset, window=window, reliability=reliability,
                                   source_library=source_library, usage_scope=usage_scope, repeats=repeats)
        comparable = [action for action in actions if action["state"] != "insufficient_data"]
        planned = _planned_exercises(records, goal_cache, target, domain, revision) if target else set()
        planned_without_history = sorted(planned - {action["exercise_id"] for action in actions})
        result = {"target_id": target, "target_registry_version": muscle_version,
                  "possible_target_ids": list(possible), "outcome_domain": domain,
                  "outcome_domain_registry_version": domain_version, "goal_source": source, "goal_revision": revision,
                  "goal_effective_from": effective_from, "goal_effective_to": effective_to,
                  "attribution_basis": "user_selected_plan", "measured_adaptation": "not_measured",
                  "window": window.as_dict(), "cutoff_time": window.cutoff_time, "algorithm_version": VERSION,
                  "cross_exercise_pattern": "target_assignment_ambiguous" if possible else _pattern(actions, comparable, planned),
                  **({"planned_without_observations": planned_without_history} if planned_without_history else {}),
                  "included_exercises": comparable if not possible else [],
                  "excluded_exercises": actions if possible else [item for item in actions if item not in comparable],
                  "reliability_status": {action["fact_id"]: [series["reliability_status"]
                      for series in action["outcome_series"]] for action in actions},
                  "supporting_observation_ids": [cmp["to_record_id"] for action in comparable
                      for cmp in action["component_comparisons"] if cmp["status"] == "observed_improvement"] if not possible else [],
                  "contradictory_observation_ids": [cmp["to_record_id"] for action in comparable
                      for cmp in action["component_comparisons"] if cmp["status"] == "observed_decline"] if not possible else [],
                  "coverage": {"exercise_trajectories": len(actions),
                               "comparable_exercise_trajectories": len(comparable) if not possible else 0},
                  "reason_codes": ["target_assignment_ambiguous"] if possible else [],
                  "limitations": ["Action-specific performance remains separate from local morphology and anatomical exposure."]}
        output.append({**result, "fact_id": canonical_hash(result)})
    return output


def _repeat_records(service, reliability, window):
    ids = set()
    for scope in reliability.values():
        evidence = scope.get("measurement_error") or {}
        if evidence.get("design") == "dedicated_test_retest":
            ids.update(str(pair[key]) for pair in evidence.get("repeat_pairs") or []
                       for key in ("first_record_id", "second_record_id")
                       if isinstance(pair, dict) and pair.get(key) is not None)
    if not ids:
        return {}
    events = service.events_as_of(cutoff_time=window.cutoff_time, window_start=window.start,
                                  window_end=window.end, required_set_ids=ids, _replay_only=True)
    registrations = defaultdict(list)
    for event in events:
        value = event.get("after") or {}
        if event["status"] != "applied":
            continue
        candidates = [value] if event["entity_type"] == "set" else value.get("sets", [])
        for row in candidates:
            identity = str(_record_id(row))
            design = (row.get("planned") or {}).get("repeat_measurement_design_id")
            if (identity in ids and design and row.get("completion_state") == "draft"
                    and not row.get("started_at") and not row.get("ended_at") and not row.get("deleted_at")):
                registrations[identity].append({"at": instant(event["published_at"]), "design_id": design,
                                                "event_id": event["event_id"]})
    return {identity: {**row, "repeat_preregistrations": registrations[identity]}
            for row in service.history_as_of(cutoff_time=window.cutoff_time, include_source_events=True, _events=events)
            if (identity := str(_record_id(row))) in ids}


def build_performance_profiles(service, rows, *, window, protocol_reliability=None, historical_sessions=None,
                               training_events=None, reference_inventory=None, source_library=None,
                               usage_scope="local_noncommercial", include_goal_index=False):
    """Build independently scoped performance facts from a temporal training replay."""
    inventory = [_normalize(row) for row in (rows if reference_inventory is None else reference_inventory)]
    records, exclusions = _ordered_rows(rows, window)
    if historical_sessions is None and training_events is not None:
        historical_sessions = _goal_replay(service, training_events)
    goal_cache = {}
    goals = {_record_id(row): _historical_goal(service, row, goal_cache, historical_sessions,
             resolve_multiple=include_goal_index) for row in records}
    selected = _reference_observations(inventory, records, goals, exclusions)
    reliability = protocol_reliability or {}
    settings = {"window": window, "reliability": reliability,
                "source_library": source_library, "usage_scope": usage_scope,
                "repeats": _repeat_records(service, reliability, window)}
    profiles = _action_profiles(records, selected, **settings)
    targets = _target_profiles(records, selected, goals, goal_cache=goal_cache, **settings)
    # Keep ordinary all-set descriptions alongside the prospectively sampled
    # series. These facts carry no reference or plateau inference.
    positions = {_record_id(row): row["set_position"]
                 for row in with_work_positions(rows if reference_inventory is None else reference_inventory)
                 if "set_position" in row}
    descriptive = ordinary_review(
        [{**row, "set_position": positions[_record_id(row)]} if _record_id(row) in positions else row
         for row in records], window.as_dict(),
    )
    return {"algorithm_version": VERSION, "action_performance_profiles": profiles,
            "user_intent_target_profiles": targets, "reference_observations": [point for _, point in selected],
            **({"goal_bindings": goals} if include_goal_index else {}),
            "ordinary_descriptions": descriptive, "exclusions": exclusions,
            "outcome_domain_versions": sorted({outcome_domain_registry()["registry_version"],
                *(goal["registry_version"] for goal in goals.values() if "registry_version" in goal)}),
            "coverage": {"work_set_records": len(records), "independent_reference_observations": len(selected),
                         "action_profiles": len(profiles), "user_intent_target_profiles": len(targets)}}
