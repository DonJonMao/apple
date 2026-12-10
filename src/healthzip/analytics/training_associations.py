"""Versioned, bounded body and performance observations for frozen analysis."""

from __future__ import annotations

import json
from collections import defaultdict
from copy import deepcopy
from datetime import timedelta
from functools import lru_cache
from importlib.resources import files
from statistics import median
from zoneinfo import ZoneInfo

from healthzip.db.temporal_schema import samples_as_of
from healthzip.normalize import quantity_value
from healthzip.science.contracts import Window, canonical_hash, finite, instant
from healthzip.science.observations import evaluate as source_observation
from healthzip.science.state import physiology_stream_key, record_conditions, stream_key

from .body_metrics import _metadata, analyze_body_metric, change_layers
from .sleep_strength import build_sleep_strength

VERSION = "training-body-associations-1.3.0"
PHYSIOLOGY = {
    "resting_heart_rate_bpm": ("resting_heart_rate_before_strength", "count/min", None),
    "hrv_sdnn_ms": ("sdnn_before_strength", "ms", "SDNN"),
    "hrv_rmssd_ms": ("rmssd_before_strength", "ms", "RMSSD"),
}
BODY_FIELDS = ("body_mass_kg", "body_fat_fraction", "lean_body_mass_kg", "oxygen_saturation_fraction")
BODY_CONDITIONS = (
    "instrument", "scale_id", "device_model", "method", "measurement_context", "body_position",
    "posture", "hydration", "diet", "food", "fasting_status", "exercise", "activity_context",
    "software", "software_version", "algorithm_version", "prediction_equation", "calibration_id",
    "measurement_region",
)
TRAINING_CONDITIONS = ("raw_rir", "rir", "rir_interval", "rpe", "rest_seconds", "quality", "pain_flag")
BAD_SAMPLE_QUALITY = frozenset({"artifact", "invalid", "rejected", "poor", "unusable"})


@lru_cache(maxsize=1)
def _specs():
    return json.loads(files("healthzip.science").joinpath("association_specs.json").read_text(encoding="utf-8"))


def association_specs():
    """Return the finite versioned scope without allowing mutation of the registry."""
    return deepcopy(_specs())


def _time(value):
    try:
        return instant(value)
    except ValueError:
        return None


def _known(value):
    return isinstance(value, str) and value.strip().lower() not in {"", "unknown", "unspecified", "unverified"}


def usable_source_observation(row, metadata=None):
    metadata = _metadata(row) if metadata is None else metadata
    return (str(row.get("quality") or metadata.get("quality") or "").strip().lower() not in BAD_SAMPLE_QUALITY
            and metadata.get("artifact") is not True
            and "unknown" not in str(row.get("temporal_provenance") or ""))


def _method(value):
    if not _known(value):
        return None
    return value.strip().lower().replace("-", "_").replace(" ", "_")


def _first(entry, names):
    return next((entry[key] for key in names if entry.get(key) is not None), None)


def _clock_bin(at, zone, minutes):
    local = at.astimezone(zone)
    return (local.hour * 60 + local.minute) // minutes * minutes


def _raw_sources(repo, window, table, types, source_filter, *, start=None, end=None, cutoff=None):
    rows = samples_as_of(
        repo, cutoff or window.cutoff_time, table, canonical_types=types,
        window_start=start or window.start, window_end=end or window.end,
        include_revision_ids=True,
    )
    selected = []
    for row in rows:
        source = _first(row, ("source_name", "source_bundle_id", "source"))
        if source_filter and source not in source_filter:
            continue
        last = _first(row, ("end_utc", "measured_at"))
        if last is None:
            continue
        selected.append({**row, "id": f"{table}:{row['id']}", "source_name": source,
                         "event_start": row.get("start_utc") or last, "event_end": last})
    return selected


def _source_record(row):
    return {"source_record_id": row["id"], "source_revision_id": row.get("source_revision_id"),
            "observed_at": row["event_end"], "available_at": row.get("available_at")}


def _reference_outcomes(observations, window):
    """Retain at most one distinct reference for each declared session and endpoint."""
    candidates, exclusions = defaultdict(list), []
    cutoff = instant(window.cutoff_time)
    begin, stop = instant(window.start), min(instant(window.end), cutoff)
    for row in observations:
        at, visible = _time(row.get("event_end")), _time(row.get("available_at"))
        start = _time(row.get("session_started_at"))
        sid, series = row.get("session_id"), row.get("outcome_series_id")
        # record_id is the stable work-set reference used by report trajectories.
        # source_record_id addresses the original storage row, not that reference.
        identity = row.get("record_id")
        if at is not None and not begin <= at < stop:
            continue
        reason = None
        if not identity or sid is None or not series:
            reason = "reference_original_identity_missing"
        elif start is None or at is None or at < start:
            reason = "reference_training_time_unverified"
        elif visible is None or visible > cutoff:
            reason = "reference_not_visible_at_report_cutoff"
        elif finite(row.get("value")) is None:
            reason = "reference_outcome_value_missing"
        if reason:
            exclusions.append({"session_id": sid, "outcome_series_id": series, "record_id": identity,
                               "source_record_id": row.get("source_record_id"), "reason": reason})
            continue
        group = candidates[(series, str(sid))]
        if row not in group:
            group.append(row)
    outcomes = []
    for (series, sid), candidates_in_session in sorted(candidates.items()):
        if len(candidates_in_session) != 1:
            exclusions.append({"session_id": sid, "outcome_series_id": series,
                               "record_ids": sorted({str(candidate["record_id"]) for candidate in candidates_in_session}),
                               "source_record_ids": sorted({str(candidate["source_record_id"]) for candidate in
                                                            candidates_in_session if candidate.get("source_record_id") is not None}),
                               "reason": "multiple_references_for_same_session_and_outcome"})
            continue
        row = candidates_in_session[0]
        outcomes.append({
            "session_id": sid, "training_started_at": row["session_started_at"],
            "outcome_series_id": series, "exercise_id": row.get("exercise_id"),
            "exercise_definition_version": row.get("exercise_definition_version"),
            "observed_at": row["event_end"], "available_at": row["available_at"],
            "value": finite(row["value"]), "unit": row.get("outcome_unit"),
            "record_id": row["record_id"], "source_record_id": row.get("source_record_id"),
            "source_event_id": row.get("source_event_id"), "revision": row.get("revision"),
            "measurement_mode": row.get("measurement_mode"),
            "condition_key": row.get("condition_key"), "normalized_load": row.get("normalized_load"),
            "normalized_unit": row.get("normalized_unit"), "protocol": row.get("protocol"),
            "set_position": row.get("set_position"),
            **{key: row.get(key) for key in TRAINING_CONDITIONS},
        })
    return outcomes, exclusions


def _physiology_identity(row, zone, bin_minutes):
    canonical = row["canonical_type"]
    method_info = _metadata(row)
    method = _method(_first(method_info, ("measurement_method", "method", "sensor_modality")))
    method = {"electrocardiography": "ecg", "photoplethysmography": "ppg"}.get(method, method)
    source, device, declared_protocol, version = stream_key(row)
    if (not _known(row.get("source_name")) or not _known(device) or not _known(declared_protocol)
            or method not in {"ecg", "ppg"}):
        return None
    _, _, metric_name = PHYSIOLOGY[canonical]
    conditions = record_conditions(row)
    declared_metric = conditions["metric_identity"]["value"]
    if metric_name and declared_metric is not None and str(declared_metric).upper() != metric_name:
        return None
    algorithm = method_info.get("algorithm_version")
    duration = finite(conditions["recording_duration_seconds"]["value"])
    os_version = conditions["os_version"]["value"]
    return (source, device, physiology_stream_key(row)[2], version, method,
            algorithm if _known(algorithm) else None, duration, os_version if _known(os_version) else None,
            _clock_bin(instant(row["event_end"]), zone, bin_minutes))


def _physiology_pairs(repo, outcomes, window, sources, specs):
    """Select historical revisions at each training start, including superseded originals."""
    zone = ZoneInfo(window.timezone)
    points, rejected = defaultdict(list), defaultdict(list)
    by_start = defaultdict(list)
    for outcome in outcomes:
        by_start[outcome["training_started_at"]].append(outcome)
    for start_label, session_outcomes in sorted(by_start.items()):
        started = instant(start_label)
        start = started.isoformat()
        config = specs["resting_heart_rate_before_strength"]
        lower = started - timedelta(hours=config["exposure_window"]["lookback_elapsed_hours"])
        rows = _raw_sources(repo, window, "health_sample", tuple(PHYSIOLOGY), sources,
                            start=lower.isoformat(), end=start, cutoff=start)
        streams = defaultdict(list)
        for row in rows:
            at = instant(row["event_end"])
            canonical = row["canonical_type"]
            # An interval beginning before training may overlap the boundary.
            if not lower <= at < started:
                continue
            relationship, unit, _ = PHYSIOLOGY[canonical]
            identity = _physiology_identity(row, zone, specs[relationship]["measurement_protocol"]["local_time_bin_minutes"])
            numeric = quantity_value(row)
            metadata = _metadata(row)
            if (identity is None or numeric["unit"] != unit or numeric["value"] is None
                    or numeric["value"] <= 0 or metadata.get("aggregation") == "summary"
                    or not usable_source_observation(row, metadata)
                    or metadata.get("event_time_precision", "instant") != "instant"):
                rejected[relationship].append({**_source_record(row), "reason": "physiology_protocol_or_value_unverified"})
                continue
            streams[(relationship, identity)].append({
                **_source_record(row), "value": numeric["value"], "unit": unit,
                "recorded_conditions": record_conditions(row),
            })
        for (relationship, identity), members in streams.items():
            most_recent = max(instant(item["observed_at"]) for item in members)
            at_latest = [item for item in members if instant(item["observed_at"]) == most_recent]
            if len(at_latest) != 1:
                rejected[relationship].append({"source_record_ids": [item["source_record_id"] for item in at_latest],
                                               "reason": "ambiguous_latest_measurement_in_stream"})
                continue
            for outcome in session_outcomes:
                points[relationship].append({"outcome": outcome, "exposure": at_latest[0],
                    "source_identity": list(identity), "temporal_precedence": True,
                    "available_before_outcome": True})
    return points, rejected


def _sleep_pair_exclusion(group, row, outcome, window):
    if not outcome:
        return "sleep_work_set_reference_not_selected"
    started = _time(row.get("training_started_at"))
    ended = _time(row.get("sleep_end"))
    if (started is None or ended is None or ended >= started or ended <= started - timedelta(hours=24)
            or started != _time(outcome["training_started_at"])):
        return "sleep_episode_did_not_end_strictly_before_training"
    visible = _time(row.get("sleep_available_at"))
    if ((visible is not None and visible > instant(window.cutoff_time))
            or (row.get("known_before_training") is True and (visible is None or visible > started))):
        return "sleep_exposure_visibility_does_not_match_cutoff"
    for field in ("source_record_id", "revision"):
        if row.get(field) is not None and outcome.get(field) is not None and str(row[field]) != str(outcome[field]):
            return "sleep_work_set_revision_mismatch"
    # Daily reporting and protocol analysis hash conditions under separate
    # contracts. Exact work-set identity and version bind the physical facts.
    for observed, selected in (("position", "set_position"), ("reference_protocol", "protocol")):
        expected = group.get(observed)
        if expected is not None and outcome.get(selected) is not None and expected != outcome[selected]:
            return "sleep_reference_training_protocol_mismatch"
    if group.get("load") is not None and outcome.get("normalized_load") is not None and (
            group["load"], group.get("load_unit")) != (outcome["normalized_load"], outcome.get("normalized_unit")):
        return "sleep_reference_training_load_mismatch"
    if row.get("reps") is not None and finite(row["reps"]) != outcome["value"]:
        return "sleep_work_set_recorded_repetitions_mismatch"
    return None


def _sleep_pairs(metric, outcomes, window):
    value = (metric or {}).get("value") or {}
    selected = defaultdict(list)
    for outcome in outcomes:
        selected[(outcome["session_id"], str(outcome["record_id"]))].append(outcome)
    pairs, exclusions = [], []
    for group in value.get("groups", ()):
        for row in group["rows"]:
            refs = {str(ref) for ref in row.get("record_refs", ()) if ref}
            sid = str(row["session_id"])
            found = [outcome for ref in refs for outcome in selected.get((sid, ref), ())]
            outcome = found[0] if len(found) == 1 else None
            if not refs:
                reason = "sleep_work_set_reference_missing"
            elif len(refs) != 1 or len(found) > 1:
                reason = "sleep_work_set_reference_ambiguous"
            else:
                reason = _sleep_pair_exclusion(group, row, outcome, window)
            if reason:
                exclusions.append({"session_id": row["session_id"], "record_refs": sorted(refs),
                                   "sleep_episode_id": row.get("sleep_episode_id"), "reason": reason})
                continue
            pairs.append({"outcome": outcome, "temporal_precedence": True,
                "available_before_outcome": row.get("known_before_training"),
                "exposure": {"value": row["sleep_minutes"], "unit": "min", "observed_at": row["sleep_end"],
                    "available_at": row.get("sleep_available_at"), "episode_id": row["sleep_episode_id"],
                    "source_record_ids": row["sleep_source_record_ids"], "source_revisions": row["sleep_source_revisions"],
                    "classification": row["sleep_classification"], "complete": row["sleep_episode_complete"],
                    "reference_position": row["classification"], "reference": row["reference"],
                    "declaration_known_before_outcome": row.get("sleep_confirmation_known_before_training")},
                "source_identity": [row["sleep_protocol"], row["sleep_classification"], row["sleep_episode_complete"]]})
    # The legacy STR-12 stream is per original position. Competing positions
    # or protocols do not add training-session observations to this contract.
    selected_pairs = []
    for series in _bound_pairs(pairs):
        rows = series["pairs"]
        typical = [pair["outcome"]["value"] for pair in rows
                   if pair["exposure"]["reference_position"] == "typical"]
        reference = median(typical) if typical else None
        previous_typical = {}
        latest_typical = None
        for pair in sorted(rows, key=lambda item: instant(item["outcome"]["training_started_at"])):
            exposure = pair["exposure"]
            eligible = (reference is not None and exposure["classification"] == "main"
                        and exposure["complete"] is True and exposure["reference_position"] == "shorter")
            pair["comparison_support"] = eligible and pair["outcome"]["value"] < reference
            if eligible:
                pair["comparison_reference"] = {"median_repetitions": reference, "typical_session_count": len(typical)}
                if not pair["comparison_support"]:
                    pair["comparison_counterexample"] = "shorter_sleep_without_lower_performance"
                if latest_typical and (
                    (pair["outcome"]["value"] < latest_typical["outcome"]["value"]) == pair["comparison_support"]
                ):
                    pair["comparison_previous"] = {key: latest_typical[key] for key in (
                        "outcome", "exposure", "available_before_outcome")}
            if (exposure["classification"] == "main" and exposure["complete"] is True
                    and exposure["reference_position"] == "typical"):
                previous = previous_typical.get(exposure["value"])
                if previous and pair["outcome"]["value"] < previous["outcome"]["value"]:
                    pair["comparison_counterexample"] = "lower_performance_with_same_sleep_duration"
                    pair["comparison_previous"] = {key: previous[key] for key in (
                        "outcome", "exposure", "available_before_outcome")}
                previous_typical[exposure["value"]] = pair
                latest_typical = pair
            selected_pairs.append(pair)
    return selected_pairs, [*value.get("exclusions", ()), *exclusions]


def _body_point(raw, processed, metric, protocol, zone):
    meta = _metadata(raw)
    conditions = {name: meta[name] for name in BODY_CONDITIONS if name in meta}
    method = _method(meta.get("method"))
    method = {"bioimpedance": "bia", "dexa": "dxa", "computed_tomography": "ct"}.get(method, method)
    source, device, stream_protocol, version = stream_key(raw)
    scale = _first(conditions, ("scale_id", "instrument")) or device
    explicit_context = any(_known(conditions.get(key)) for key in ("posture", "measurement_context", "body_position"))
    known = (_known(raw["source_name"]) and _known(stream_protocol) and (
        _known(scale) if metric == "body_mass_kg" else
        _known(device) and method in protocol.get("accepted_methods", ()) and explicit_context
    ))
    return {**_source_record(raw), "value": processed["value"], "unit": processed["unit"],
            "method": method, "conditions": conditions, "protocol_eligible_for_comparison": known,
            "source_identity": [source, device, stream_protocol, version, method, conditions,
                _clock_bin(instant(raw["event_end"]), zone, protocol["local_time_bin_minutes"])]}


def _body_streams(results, sources, spec, time_bounds, zone):
    groups, exclusions, observations = defaultdict(list), [], []
    for metric, result in results.items():
        for series in ((result.get("value") or {}).get("streams") or ()):
            for point in series["points"]:
                for item in point["observations"]:
                    identifier = _first(item, ("source_record_id", "id"))
                    if identifier not in sources:
                        continue
                    obs = _body_point(sources[identifier], item, metric, spec["measurement_protocol"], zone)
                    obs["canonical_type"] = metric
                    observations.append(obs)
                    if not obs["protocol_eligible_for_comparison"]:
                        exclusions.append({"source_record_id": identifier, "reason": "body_measurement_protocol_incomplete"})
                        continue
                    groups[(metric, canonical_hash(obs["source_identity"]))].append(obs)
        exclusions.extend(result.get("exclusions", ()))
    streams = []
    for (metric, identity), points in groups.items():
        points.sort(key=lambda point: (instant(point["observed_at"]), point["source_record_id"]))
        first, latest = points[0], points[-1]
        change = latest["value"] - first["value"] if len(points) > 1 and first["observed_at"] != latest["observed_at"] else None
        streams.append({"series_id": identity, "canonical_type": metric, "source_identity": first["source_identity"],
                        "window": time_bounds, "observations": points,
                        "change_layers": change_layers(change, {}, current=latest["value"], identity=identity, unit=latest["unit"])})
    return streams, observations, exclusions


def _spo2_context(metric, source_rows):
    observations, exclusions = [], []
    for stream in (metric["value"] or {}).get("streams", ()):
        for point in stream["points"]:
            for item in point["observations"]:
                raw = source_rows.get(item["id"])
                if raw is None:
                    continue
                matched = item.get("sleep_interval_match") or {}
                observation = {**_source_record(raw), "value": item["value"], "unit": item["unit"],
                               "source_identity": list(stream_key(raw)), "sleep_interval_match": matched,
                               "scope": "recorded_measurement_timepoint"}
                episodes = matched.get("episodes") or []
                if not episodes or any(ep.get("conflicts") or ep.get("source_conflicts") for ep in episodes):
                    exclusions.append({**observation, "reason": "spo2_sleep_interval_missing_or_conflicted"})
                else:
                    observations.append(observation)
    return observations, [*metric.get("exclusions", ()), *exclusions]


def _vo2_identity(row, methods):
    meta = _metadata(row)
    method = _method(_first(meta, ("measurement_method", "method")))
    method = {"lab_direct": "laboratory_direct", "portable_gas_analysis": "portable_metabolic_analyzer",
              "wearable": "wearable_estimate"}.get(method, method)
    source, device, protocol, version = stream_key(row)
    algorithm = meta.get("algorithm_version")
    if (method not in methods or meta.get("event_time_precision", "instant") != "instant"
            or not _known(row["source_name"]) or not _known(device)
            or not _known(protocol) or not _known(algorithm)):
        return None
    return [source, device, protocol, version, method, algorithm, meta.get("calibration_id"), meta.get("estimate_definition")]


def _cardio_outcomes(activity_profiles):
    for profile in activity_profiles:
        if profile.get("modality") not in {"running", "swimming", "elliptical"}:
            continue
        observations = {item["record_id"]: item for item in profile.get("observations", ())}
        for series in profile.get("series", ()):
            endpoint = "duration_seconds" if profile["modality"] == "elliptical" else "pace"
            if not series.get("series_id") or series.get("endpoint") != endpoint:
                continue
            for point in series.get("observations", ()):
                observed = observations.get(point.get("record_id"))
                if observed and _time(observed.get("start_utc")) is not None:
                    yield {**observed, "value": point["value"], "unit": series["unit"], "endpoint": endpoint,
                           "outcome_series_id": series["series_id"], "modality": profile["modality"]}


def _vo2_streams(raw_rows, window, spec):
    registry_result = source_observation("OBS-VO2-REPORTED", raw_rows, cutoff_time=window.cutoff_time,
        window_start=window.start, window_end=window.end, context={"timezone": window.timezone})
    sources = {row["id"]: row for row in raw_rows}
    streams, observed, exclusions = defaultdict(list), [], list(registry_result.get("exclusions", ()))
    methods = spec["measurement_protocol"]["accepted_methods"]
    for stream in (registry_result.get("value") or {}).get("streams", ()):
        for point in stream["observations"]:
            row = sources[point["source_record_id"]]
            identity = _vo2_identity(row, methods)
            meta = _metadata(row)
            conditions = {key: meta[key] for key in ("method", "measurement_method", "calibration_id", "algorithm_version",
                "recording_duration_seconds", "environment", "estimate_definition") if key in meta}
            obs = {**_source_record(row), "value": point["value"], "unit": point["unit"], "source_identity": identity,
                   "value_identity": point["value_identity"], "conditions": conditions}
            observed.append(obs)
            if identity is None:
                exclusions.append({"source_record_id": row["id"], "reason": "vo2_source_method_or_protocol_unverified"})
                continue
            streams[canonical_hash(identity)].append(obs)
    return streams, observed, exclusions


def _vo2_pairs(repo, window, source_filter, activity_profiles, spec):
    types = ("vo2_max_ml_kg_min",)
    raw_rows = _raw_sources(repo, window, "health_sample", types, source_filter)
    _, observed, exclusions = _vo2_streams(raw_rows, window, spec)
    pairs = []
    by_start = defaultdict(list)
    for point in _cardio_outcomes(activity_profiles):
        start = instant(point["start_utc"])
        if _in_window(point["start_utc"], window):
            by_start[start].append(point)
    for start, workouts in by_start.items():
        if start == instant(window.start):
            continue
        preceding_window = Window(window.start, start.isoformat(), start.isoformat(), window.timezone)
        rows = _raw_sources(repo, preceding_window, "health_sample", types, source_filter)
        streams, _, _ = _vo2_streams(rows, preceding_window, spec)
        for members in streams.values():
            previous = [obs for obs in members if instant(obs["observed_at"]) < start
                        and _time(obs["available_at"]) is not None and instant(obs["available_at"]) <= start]
            if previous:
                latest = max(instant(obs["observed_at"]) for obs in previous)
                candidates = [obs for obs in previous if instant(obs["observed_at"]) == latest]
                if len(candidates) == 1:
                    pairs.extend({"outcome": workout, "exposure": candidates[0],
                                  "source_identity": candidates[0]["source_identity"], "temporal_precedence": True,
                                  "available_before_outcome": True}
                                 for workout in workouts)
    return observed, pairs, exclusions, len({point["record_id"] for rows in by_start.values() for point in rows})


def _bound_pairs(pairs):
    """A source/outcome stream counts each declared session or workout once."""
    streams = defaultdict(dict)
    for item in pairs:
        outcome = item["outcome"]
        sid = _first(outcome, ("session_id", "record_id"))
        key = (outcome["outcome_series_id"], canonical_hash(item["source_identity"]))
        streams[key][str(sid)] = item
    return [{"outcome_series_id": key[0], "source_identity": rows[0]["source_identity"],
             "distinct_outcomes": len(rows), "pairs": rows}
            for key, observations in sorted(streams.items()) if (rows := list(observations.values()))]


def _outcome_id(pair):
    return _first(pair["outcome"], ("session_id", "record_id"))


def _exposure_id(pair):
    return _first(pair["exposure"], ("episode_id", "source_revision_id", "source_record_id"))


def _relationship(spec, window, *, pairs=(), observations=(), streams=(), alongside=(), exclusions=(),
                  outcome_count=0, interval_count=0):
    series = _bound_pairs(pairs)
    paired_sessions = {_outcome_id(pair) for pair in pairs} - {None}
    paired_exposures = {_exposure_id(pair) for pair in pairs} - {None}
    coverage = {"candidate_outcomes": outcome_count + interval_count,
                "distinct_paired_outcomes": len(paired_sessions) + interval_count,
                "distinct_paired_exposure_facts": len(paired_exposures) + (len(observations) if interval_count else 0),
                "exposure_observations": len(observations), "source_condition_streams": len(series) + len(streams),
                "outcome_counting": "one_observation_per_session_and_declared_series_no_pooling_across_sources"}
    basis = ("time_ordered_pairs" if pairs else "sleep_interval_timepoint" if interval_count else
             "same_window_parallel" if alongside and streams else None)
    reasons = []
    if basis is None:
        if not (observations or any(item.get("source_record_id") for item in exclusions)):
            reasons.append("no_eligible_exposure_observations")
        if not outcome_count:
            reasons.append("no_eligible_outcome_observations")
        if not reasons:
            reasons.append("no_eligible_pair_or_parallel_window")
    scope = spec["relationship_id"]
    result = {"relationship_id": scope, "window": window.as_dict(), "cutoff_time": window.cutoff_time,
        "algorithm_version": VERSION, "spec_version": _specs()["version"],
        "status": "descriptive_only" if observations or pairs else "insufficient_coverage",
        "series": list(series) + list(streams), "observations": list(observations), "alongside": list(alongside),
        "coverage": coverage, "exclusions": list(exclusions), "reason_codes": reasons, "relationship_basis": basis,
        "missingness_policy": spec["missingness_policy"], "limitations": spec["forbidden_interpretation"],
        "exploratory": True, "independent_association_windows_established": False,
        "inference_method": None, "interpretation_scope": spec["allowed_interpretation"]}
    result["fact_id"] = "body-training:" + canonical_hash(result)
    return result


def _explanation(identity, pairs, support, contrary, coverage, spec, *, body_facts=(), temporal=None,
                 training_facts=(), basis=None, reasons=()):
    minimum = spec["required_coverage"].get("minimum_distinct_paired_outcomes_for_descriptive_contrasts")
    independent_support = 0
    for series in _bound_pairs(pair for pair in support if "outcome" in pair):
        eligible = [pair for pair in series["pairs"]
                    if pair["temporal_precedence"] and pair.get("available_before_outcome") is True]
        independent_support = max(independent_support, min(len({_outcome_id(pair) for pair in eligible} - {None}),
                                                          len({_exposure_id(pair) for pair in eligible} - {None})))
    level = ("time_ordered_personal_association" if minimum and independent_support >= minimum else
             "co_occurrence" if basis else None)
    result = {"candidate_id": identity, "supporting_observations": support, "contradictory_observations": contrary,
        "temporal_precedence": temporal if temporal is not None else
            all(p["temporal_precedence"] for p in pairs) if pairs else None,
        "data_coverage": {**coverage, "most_independent_previsible_support_pairs_in_one_stream": independent_support},
        "measurement_quality": "protocol_separated_descriptive_records", "relationship_basis": basis,
        "relevant_training_facts": list(training_facts), "relevant_body_facts": list(body_facts),
        "confounders": {"observed_fields": list(TRAINING_CONDITIONS), "unassessed": spec["confounders"]},
        "evidence_level": level, "reason_codes": list(reasons),
        "applicability_limits": [*spec["forbidden_interpretation"], "independent_window_replication_unverified",
                                "observational_direction_and_confounding_unadjusted"]}
    result["fact_id"] = "competing-explanation:" + canonical_hash(result)
    return result


def _competing_explanations(associations, specs, context, outcomes, exposures):
    output = []
    for fact in associations:
        relationship = fact["relationship_id"]
        spec = specs[relationship]
        pairs = [pair for series in fact["series"] for pair in series.get("pairs", ())]
        # A chronology match supports availability/timing only. Higher/lower
        # physiology values have no prespecified directional effect on strength.
        support = [pair for pair in pairs if pair.get("comparison_support")]
        contrary = [pair for pair in pairs if pair.get("comparison_counterexample")]
        output.append(_explanation(relationship, pairs, support, contrary, fact["coverage"], spec,
            body_facts=[fact["fact_id"]] if fact["status"] == "descriptive_only" else [],
            training_facts=list(dict.fromkeys([*fact["alongside"], *(pair["outcome"]["record_id"] for pair in pairs)])),
            basis=fact["relationship_basis"], reasons=fact["reason_codes"]))
    selected = {str(row["record_id"]) for row in outcomes}
    for clue in (context or {}).get("grouped_clues", ()):
        contrasts = [pair for pair in clue["contrasts"]
                     if set(map(str, pair["previous"])) & selected and set(map(str, pair["current"])) & selected]
        increased_work = [pair for pair in contrasts if pair["prior_work_sets_before"] is not None
                          and pair["prior_work_sets_now"] is not None
                          and pair["prior_work_sets_now"] > pair["prior_work_sets_before"]]
        if increased_work:
            output.append(_explanation("prior_work_and_action_order:" + clue["fact_id"], [],
                [pair for pair in increased_work if pair["reps_change"] < 0],
                [pair for pair in increased_work if pair["reps_change"] >= 0],
                {"contrasts": len(contrasts), "prior_work_increase": len(increased_work)},
                specs["sleep_before_strength"], temporal=True, training_facts=[clue["fact_id"]],
                basis="training_order_contrasts"))
    if exposures:
        output.append(_explanation("reviewed_muscle_exposure_coverage", [], [], [],
            {"exposure_profiles": len(exposures)}, specs["body_composition_alongside_exposure"],
            training_facts=[fact["fact_id"] for fact in exposures if fact.get("fact_id")]))
    return output


def _in_window(value, window):
    observed = _time(value)
    return observed is not None and instant(window.start) <= observed < min(instant(window.end), instant(window.cutoff_time))


def _comparable_actions(profiles, window):
    actions, sessions = [], set()
    for profile in profiles:
        actual = {point["session_id"] for series in profile.get("outcome_series", ()) if series.get("outcome_series_id")
                  for point in series.get("points", ()) if point.get("session_id") and point.get("record_id")
                  and finite(point.get("value")) is not None and _in_window(point.get("event_end"), window)
                  and (available := _time(point.get("available_at"))) is not None
                  and available <= instant(window.cutoff_time)}
        if actual and profile.get("fact_id"):
            actions.append(profile["fact_id"])
            sessions.update(actual)
    return actions, len(sessions)


def _reviewed_exposures(profiles, window):
    return [profile for profile in profiles if profile.get("fact_id")
            and profile.get("window_start") == window.start and profile.get("window_end") == window.end
            and profile.get("cutoff_time") == window.cutoff_time
            and profile.get("attribution_basis") == "anatomically_attributed_exposure"
            and profile.get("status") in {"available", "partial"} and profile.get("mapping_version_bindings")
            and (profile.get("direct_parent_set_ids") or profile.get("indirect_parent_set_ids"))]


def build_body_training_associations(repo, *, window_start, window_end, cutoff_time,
        timezone_name="Asia/Shanghai", source_filter=(), strength=(), sessions=(), action_profiles=(),
        reference_observations=(), activity_profiles=(), sleep_strength=None, muscle_exposures=(),
        session_context=None):
    """Build fixed descriptive relationships without turning body support into advice."""
    window = Window(window_start, window_end, cutoff_time, timezone_name)
    specs = {spec["relationship_id"]: spec for spec in _specs()["specs"]}
    outcomes, reference_exclusions = _reference_outcomes(reference_observations, window)
    if sleep_strength is None and strength and outcomes:
        sleep_strength = build_sleep_strength(repo, strength, sessions=sessions, window_start=window.start,
            window_end=window.end, cutoff_time=window.cutoff_time, timezone_name=timezone_name,
            source_filter=source_filter)
    if session_context is None and strength and sleep_strength:
        from healthzip.workflows.multi_period import common_context

        session_context = common_context(strength, (sleep_strength.get("value") or {}).get("sleep_episodes", ()),
                                         (), timezone_name, sessions=sessions)
    sleep_outcomes = [row for row in outcomes if row["measurement_mode"] == "repetitions"
                      and row["unit"] in {"repetitions", "reps", "次"}]
    sleep_pairs, sleep_exclusions = _sleep_pairs(sleep_strength, sleep_outcomes, window)
    physiology_pairs, physiology_exclusions = _physiology_pairs(repo, outcomes, window, source_filter, specs)
    action_ids, action_sessions = _comparable_actions(action_profiles, window)
    reviewed = _reviewed_exposures(muscle_exposures, window)
    reviewed_parents = {parent for profile in reviewed for role in ("direct", "indirect")
                        for parent in profile.get(role + "_parent_set_ids", ())}
    raw_body, body_metrics = {}, {}
    if instant(window.start) < instant(cutoff_time):
        stop = min(instant(window.end), instant(cutoff_time)).isoformat()
        for table in ("health_sample", "body_measurement"):
            raw_body.update({row["id"]: row for row in _raw_sources(repo, window, table, BODY_FIELDS, source_filter, end=stop)})
        for metric in {row["canonical_type"] for row in raw_body.values()}:
            body_metrics[metric] = analyze_body_metric(repo, metric, window_start=window.start,
                window_end=window.end, cutoff_time=cutoff_time, timezone_name=timezone_name, source_filter=source_filter)
    output = []
    for key, spec in specs.items():
        if key == "sleep_before_strength":
            output.append(_relationship(spec, window, pairs=sleep_pairs, exclusions=[*reference_exclusions, *sleep_exclusions],
                                        outcome_count=len(sleep_outcomes)))
        elif key in {value[0] for value in PHYSIOLOGY.values()}:
            output.append(_relationship(spec, window, pairs=physiology_pairs[key],
                exclusions=[*reference_exclusions, *physiology_exclusions[key]], outcome_count=len(outcomes)))
        elif key == "sleep_interval_spo2":
            observations, exclusions = _spo2_context(body_metrics.get("oxygen_saturation_fraction", {"value": None}), raw_body)
            intervals = {episode["episode_id"] for item in observations
                         for episode in item["sleep_interval_match"]["episodes"]}
            output.append(_relationship(spec, window, observations=observations, exclusions=exclusions,
                                        interval_count=len(intervals)))
        elif key in {"body_mass_alongside_strength", "body_composition_alongside_exposure"}:
            metrics = spec["exposure_metric_or_event"]
            if isinstance(metrics, str):
                metrics = [metrics]
            streams, observations, exclusions = _body_streams(
                {metric: body_metrics[metric] for metric in metrics if metric in body_metrics}, raw_body,
                spec, window.as_dict(), ZoneInfo(timezone_name))
            alongside, denominator = ((action_ids, action_sessions) if key == "body_mass_alongside_strength" else
                                      ([item["fact_id"] for item in reviewed], len(reviewed_parents)))
            output.append(_relationship(spec, window, streams=streams, observations=observations,
                                        alongside=alongside if streams else (), exclusions=exclusions,
                                        outcome_count=denominator))
        else:
            observations, pairs, exclusions, outcome_count = _vo2_pairs(repo, window, source_filter, activity_profiles, spec)
            output.append(_relationship(spec, window, pairs=pairs, observations=observations, exclusions=exclusions,
                                        outcome_count=outcome_count))
    return {"associations": output, "competing_explanations": _competing_explanations(
        output, specs, session_context, outcomes, reviewed)}
