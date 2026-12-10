"""Body observations that can be bound to a report target's original records."""

import json
from collections import defaultdict

from healthzip.analytics.body_deviations import POLICIES
from healthzip.science.contracts import canonical_hash, instant
from healthzip.state_log import ANCHORS, SCALE_VERSION

RELATIONSHIPS = {
    "sleep_stage": "sleep_before_strength",
    "resting_heart_rate_bpm": "resting_heart_rate_before_strength",
    "hrv_sdnn_ms": "sdnn_before_strength",
    "hrv_rmssd_ms": "rmssd_before_strength",
}
VERSION = "report-target-body-1.3.0"
_FATIGUE = "subjective_fatigue"
_FATIGUE_LABEL = "练前疲劳自评"
_FATIGUE_PROTOCOL = ("healthzip_pretraining_questionnaire", SCALE_VERSION)
_FATIGUE_UNIT = "级（0–4）"
_FATIGUE_TIMING = {"same_period_only": 0, "late_record": 1, "before_training": 2}
_CONDITIONS = ("exercise_position", "prior_completed_work_sets", "rir", "rir_interval",
               "rpe", "rest_seconds")


def _sleep_original(row):
    refs = row.get("record_refs") or ()
    if len(refs) != 1 or not refs[0] or row.get("revision") is None:
        return None
    return str(refs[0]).removeprefix("strength_set:"), row["revision"]


def _sleep_group_fact(groups, relationship):
    pairs = {(str(row["record_ref"]).removeprefix("strength_set:"), row["revision"], row["exposure_id"])
             for row in relationship.get("pairs", ()) if row.get("record_ref") and row.get("exposure_id")}
    if pairs:
        for group in groups:
            if group.get("series_id") != relationship.get("series_id"):
                continue
            originals = {(*ref, row.get("sleep_episode_id")) for row in group.get("rows", ())
                         if (ref := _sleep_original(row))}
            if pairs <= originals:
                return group.get("fact_id")
    return None


def _record_id(value):
    return str(value).removeprefix("strength_set:")


def _original(rows, refs, revision):
    if len(refs) != 1:
        return None
    row = rows.get(_record_id(refs[0]))
    return row if row and row.get("revision") is not None and row["revision"] == revision else None


def _paired(row, *, value, unit, observed_at, available_at, timing, refs, revisions, exposure_id=None,
            exposure_date=None, training_start=None):
    pair = {
        "record_ref": row["id"], "revision": row["revision"], "series_id": row["series_id"],
        "exercise_id": row["exercise_id"], "exercise": row["exercise"], "session_id": str(row["session_id"]),
        "date": row["date"], "value": value, "unit": unit, "outcome": row["value"],
        "outcome_unit": row["unit"], "body_observed_at": observed_at, "body_available_at": available_at,
        "training_started_at": training_start,
        "timing": timing, "source_record_refs": list(refs), "source_revisions": list(revisions),
        "exposure_id": exposure_id, "exposure_date": exposure_date,
        "condition": {name: row.get(name) for name in _CONDITIONS},
    }
    return {**pair, "pair_id": "body-training-pair:" + canonical_hash(pair)}


def _sleep_streams(result, rows):
    streams = defaultdict(dict)
    for group in ((result or {}).get("value") or {}).get("groups", ()):
        for item in group["rows"]:
            row = _original(rows, item["record_refs"], item.get("revision"))
            if not row or item["sleep_classification"] != "main" or item["sleep_episode_complete"] is not True:
                continue
            observed = item.get("sleep_end")
            started = item.get("training_started_at")
            if not observed or not started or instant(observed) >= instant(started):
                continue
            timing = ("before_training" if item.get("known_before_training") is True
                      and item.get("sleep_confirmation_known_before_training") is not False
                      else "late_record" if item.get("known_before_training") is False
                      or item.get("sleep_confirmation_known_before_training") is False else "unknown_availability")
            pair = _paired(row, value=item["sleep_minutes"], unit="min", observed_at=observed,
                available_at=item.get("sleep_available_at"), timing=timing, refs=item["sleep_source_record_ids"],
                revisions=item["sleep_source_revisions"], exposure_id=item["sleep_episode_id"],
                exposure_date=item.get("sleep_date"), training_start=started)
            streams[(row["series_id"], tuple(item["sleep_protocol"]))][pair["pair_id"]] = pair
    return streams


def _existing_pairs(longitudinal, relationship):
    association = next((row for row in longitudinal.get("body_training_associations", ())
                        if row["relationship_id"] == relationship), {})
    explanation = next((row for row in longitudinal.get("competing_explanations", ())
                        if row["candidate_id"] == relationship), {})
    return association, explanation


def _physiology_streams(association, metric, rows, context, revisions):
    streams, previsible = defaultdict(dict), set()
    for stream in association.get("series", ()):
        for item in stream.get("pairs", ()):
            original = item["outcome"]
            row = _original(rows, [original.get("record_id")], original.get("revision"))
            body = item["exposure"]
            if not row or body.get("source_revision_id") is None or not item.get("temporal_precedence"):
                continue
            timing = ("before_training" if item.get("available_before_outcome") is True
                      else "late_record" if item.get("available_before_outcome") is False
                      else "unknown_availability")
            ref = body["source_record_id"]
            pair = _paired(row, value=body["value"], unit=body["unit"], observed_at=body["observed_at"],
                available_at=body["available_at"], timing=timing, refs=[ref],
                revisions=[body["source_revision_id"]], exposure_id=ref,
                training_start=original.get("training_started_at"))
            streams[(row["series_id"], tuple(stream["source_identity"]))][pair["pair_id"]] = pair
            if timing == "before_training":
                previsible.add((row["id"], ref))
    # A same-day late reading can be shown in a report but cannot take the
    # place of an observation seen at the training start.
    for row in rows.values():
        visible = (context.get("sessions") or {}).get(str(row["session_id"])) or {}
        for body in visible.get("physiology", ()):
            ref = body.get("source_record_id") or body.get("id")
            if (body.get("metric") != metric or not ref or (row["id"], ref) in previsible
                    or body.get("value") is None or body.get("known_before_training") is True):
                continue
            timing = ("late_record" if body.get("timing") == "before_training"
                      and body.get("known_before_training") is False else "same_period_only")
            pair = _paired(row, value=body["value"], unit=body.get("unit") or POLICIES[metric].unit,
                observed_at=body.get("end") or body.get("event_end"), available_at=body.get("available_at"),
                timing=timing, refs=[ref], revisions=[revisions.get(ref)], exposure_id=ref,
                training_start=visible.get("training_started_at"))
            streams[(row["series_id"], ("timing_only",))][pair["pair_id"]] = pair
    return streams


def _native_fatigue(row):
    value = row.get("fatigue")
    if (row.get("scale_version") != SCALE_VERSION or row.get("temporal_provenance") != "locally_observed"
            or not (row.get("fingerprint") or "").startswith("state-event:")
            or isinstance(value, bool) or value not in range(len(ANCHORS))):
        return False
    try:
        return json.loads(row.get("anchors")) == ANCHORS
    except (TypeError, ValueError):
        return False


def _fatigue_streams(rows, context, subjective):
    eligible = {row["id"] for row in subjective if _native_fatigue(row)}
    if not eligible:
        return {}
    candidates = defaultdict(list)
    for session_id, session in (context.get("sessions") or {}).items():
        if not (start := session.get("training_started_at")):
            continue
        started = instant(start)
        ended = instant(end) if (end := session.get("training_ended_at")) else None
        for item in session.get("fatigue", ()):
            ref = item["record_ref"]
            observed, available = item.get("observed_at"), item.get("available_at")
            if ref not in eligible or item.get("source_revision_id") is None or not observed or not available:
                continue
            observed_at, available_at = instant(observed), instant(available)
            if available_at < observed_at:
                continue
            if observed_at < started:
                # A rating first recorded after the session started stays late.
                rank = (1, started - observed_at)
                timing = "before_training" if available_at <= started else "late_record"
            else:
                # A rating observed during a workout belongs with that workout.
                # Other post-start ratings are same-day context if no later workout starts.
                rank = (0 if ended is None or observed_at <= ended else 2, observed_at - started)
                timing = "same_period_only"
            candidates[ref].append((rank, str(session_id), start, observed_at, item, timing))

    by_session = defaultdict(list)
    for choices in candidates.values():
        rank = min(choice[0] for choice in choices)
        nearest = [choice for choice in choices if choice[0] == rank]
        if len(nearest) == 1:
            _, session, start, observed, item, timing = nearest[0]
            by_session[session].append(((_FATIGUE_TIMING[timing], observed), start, item, timing))

    matched = {}
    for session, choices in by_session.items():
        best = max(choice[0] for choice in choices)
        latest = [choice[1:] for choice in choices if choice[0] == best]
        if len(latest) == 1:
            matched[session] = latest[0]

    streams = defaultdict(dict)
    for row in rows.values():
        if row.get("unit") != "repetitions" or row.get("revision") is None:
            continue
        if not (binding := matched.get(str(row["session_id"]))):
            continue
        start, item, timing = binding
        ref = f"subjective_log:{item['record_ref']}"
        pair = _paired(row, value=int(item["value"]), unit=_FATIGUE_UNIT, observed_at=item["observed_at"],
            available_at=item["available_at"], timing=timing, refs=[ref], revisions=[item["source_revision_id"]],
            exposure_id=ref, training_start=start)
        streams[(row["series_id"], _FATIGUE_PROTOCOL)][pair["pair_id"]] = pair
    return streams


def _one_per_session(pairs):
    by_session = defaultdict(list)
    for pair in pairs:
        by_session[pair["session_id"]].append(pair)
    return sorted([values[0] for values in by_session.values() if len(values) == 1],
                  key=lambda row: (row["date"], row["body_observed_at"] or "", row["record_ref"]))


def _compatible(first, latest):
    left, right = first["condition"], latest["condition"]
    return (first["date"] != latest["date"] and first["exposure_id"] != latest["exposure_id"]
            and not any(left[key] != right[key] for key in left if left[key] is not None and right[key] is not None))


def _associations(metric, pairs, deviation_index):
    supporting, contrary = [], []
    for first, latest in zip(pairs, pairs[1:]):
        if not _compatible(first, latest):
            continue
        outcome = latest["outcome"] - first["outcome"]
        if metric == _FATIGUE:
            if latest["value"] > first["value"]:
                relation = ("higher_fatigue_and_lower_repetitions" if outcome < 0
                            else "higher_fatigue_without_lower_repetitions")
                (supporting if outcome < 0 else contrary).append((first, latest, relation))
            elif latest["value"] == first["value"] and outcome < 0:
                contrary.append((first, latest, "same_fatigue_with_lower_repetitions"))
        elif metric == "sleep_stage":
            exposure = latest["value"] - first["value"]
            if exposure < 0 and outcome < 0:
                supporting.append((first, latest, "shorter_sleep_and_lower_repetitions"))
            if exposure < 0 and outcome >= 0:
                contrary.append((first, latest, "shorter_sleep_without_lower_repetitions"))
            if not exposure and outcome < 0:
                contrary.append((first, latest, "same_sleep_duration_with_lower_repetitions"))
        else:
            current = deviation_index.get((latest["source_record_refs"][0], latest["source_revisions"][0]))
            previous = deviation_index.get((first["source_record_refs"][0], first["source_revisions"][0]))
            if current and current["outside"] and previous and not previous["outside"] and outcome:
                supporting.append((first, latest, "personal_deviation_and_changed_performance"))
            elif current and current["outside"] and not outcome:
                contrary.append((first, latest, "personal_deviation_with_same_performance"))
    return supporting, contrary


def _format(value):
    return f"{value:g}"


def unchanged_sleep_duration_reading(sessions, nights, minutes, exercise, first, last):
    return (f"{sessions} 场训练对应 {nights} 个不同夜晚，练前主睡眠均为 {_format(minutes / 60)} 小时。"
            f"{exercise}从 {_format(first)} 次降到 {_format(last)} 次。"
            "「这几晚越睡越少」这一解释缺少支持。睡眠质量和恢复状态仍待核对。")


def _statement(metric, pairs, count, session_count, supporting, contrary):
    label = _FATIGUE_LABEL if metric == _FATIGUE else POLICIES[metric].label
    if not pairs:
        return f"这组训练缺少可比的前置{label}记录。"
    previsible = [row for row in pairs if row["timing"] == "before_training"]
    later = ""
    if metric == _FATIGUE:
        timings = {row["timing"] for row in pairs}
        if "same_period_only" in timings:
            later += "开练时或之后填写的疲劳自评仅作同期背景。"
        if "late_record" in timings:
            later += "开练后才可见的疲劳自评仅作回顾背景。"
    if not previsible:
        return later or f"{label}有同期或事后才可见的记录，练前配对依据不足。"
    first, last = previsible[0], previsible[-1]
    if metric == "sleep_stage":
        sleep_values = {row["value"] for row in previsible}
        if len(sleep_values) == 1 and count >= 2 and len(previsible) >= 2:
            prefix = f"{session_count} 场训练对应 {count} 个不同夜晚，练前主睡眠均为 {_format(first['value'] / 60)} 小时。"
            if contrary and first["outcome"] > last["outcome"] and _compatible(first, last):
                return unchanged_sleep_duration_reading(session_count, count, first["value"], first["exercise"],
                                                        first["outcome"], last["outcome"])
            return prefix
        prefix = f"{first['exercise']}有 {session_count} 场可核对练前主睡眠，来自 {count} 个不同夜晚。"
        contrasts = {
            "shorter_sleep_without_lower_repetitions": "较短睡眠后次数未减少",
            "same_sleep_duration_with_lower_repetitions": "睡眠时长相同但次数减少",
        }
        observed = "、".join(contrasts[reason] for reason in dict.fromkeys(row[2] for row in contrary))
        if supporting and contrary:
            return prefix + f"较短睡眠和次数减少有时一起出现，也有{observed}的对照。"
        if supporting:
            return prefix + "记录中有睡眠时间较短且次数较少的配对。"
        if contrary:
            return prefix + f"有{observed}的对照。"
        return prefix + "这些配对还难以区分次数变化的解释。"
    prefix = f"{first['exercise']}有 {session_count} 场可核对练前{label}。"
    if metric == _FATIGUE:
        contrasts = {
            "higher_fatigue_without_lower_repetitions": "疲劳自评较高时次数未减少",
            "same_fatigue_with_lower_repetitions": "疲劳自评相同但次数减少",
        }
        if supporting:
            prefix += "有疲劳自评较高时次数较少的配对。"
        if contrary:
            outcomes = "、".join(contrasts[reason] for reason in dict.fromkeys(row[2] for row in contrary))
            prefix += f"也有{outcomes}的对照。" if supporting else f"有{outcomes}的对照。"
        return prefix + ("这些自评和次数可一并复查。" if supporting or contrary else "现有配对还难以解释次数变化。") + later
    if supporting and contrary:
        return prefix + "指标偏离时，有实绩变化，也有实绩保持的对照。"
    if supporting:
        return prefix + "相对个人范围的偏离与部分实绩变化同时出现。"
    if contrary:
        return prefix + "有指标偏离时实绩仍保持的对照。"
    return prefix + "这些配对还难以区分训练实绩变化的解释。"


def _deviation_index(deviations, pairs):
    by_ref = defaultdict(list)
    for metric, item in deviations.get("metrics", {}).items():
        if metric == "sleep_stage":
            continue
        for evaluation in item["evaluations"]:
            if evaluation["reference_interval"] is None:
                continue
            day = deviations["daily_facts"][evaluation["daily_fact_id"]]
            for record in day["records"]:
                by_ref[(record["record_ref"], record["revision"])].append((day, evaluation))
    paired = {}
    for pair in pairs:
        if pair["timing"] != "before_training" or not pair["training_started_at"]:
            continue
        key = (pair["source_record_refs"][0], pair["source_revisions"][0])
        for day, evaluation in by_ref[key]:
            # Daily aggregates may incorporate a measurement after training.
            # Treat a point as prospectively paired only when all contributors
            # precede the already matched pretraining measurement.
            limit = instant(pair["training_started_at"])
            if all(instant(record["observed_at"]) < limit and instant(record["available_at"]) <= limit
                   for record in day["records"]):
                paired[key] = {"outside": evaluation["status"] == "outside_range",
                               "deviation_fact_id": evaluation["fact_id"],
                               "daily_fact_id": evaluation["daily_fact_id"],
                               "reference_interval": evaluation["reference_interval"],
                               "reference_valid_days": evaluation["reference_valid_days"],
                               "daily_value": evaluation["value"]}
    return paired


def _frozen_fact(metric, series_id, protocol, row_pairs, association, explanation, deviation_index):
    pairs = _one_per_session(row_pairs)
    visible = [row for row in pairs if row["timing"] == "before_training"]
    supporting, contrary = _associations(metric, visible, deviation_index)
    sessions = len({pair["session_id"] for pair in visible})
    independent = (len({pair["exposure_date"] or pair["exposure_id"] for pair in visible})
                   if metric == "sleep_stage" else len({pair["exposure_id"] for pair in visible}))
    status = ("mixed" if supporting and contrary else "counterexample" if contrary else
              "supports_cooccurrence" if supporting else "paired_only" if visible else
              "retrospective_only" if pairs else "insufficient")
    result = {"version": VERSION, "metric": metric, "status": status, "series_id": series_id,
              "source_protocol": list(protocol), "session_count": sessions, "observation_count": independent,
              "pairs": pairs,
              "supporting": [{"previous": left["pair_id"], "current": right["pair_id"], "relation": reason}
                             for left, right, reason in supporting],
              "counterexamples": [{"previous": left["pair_id"], "current": right["pair_id"], "relation": reason}
                                  for left, right, reason in contrary],
              "personal_ranges": {row["pair_id"]: evaluation for row in visible
                                  if deviation_index and (evaluation := deviation_index.get(
                                      (row["source_record_refs"][0], row["source_revisions"][0])))},
              "association_fact_id": association.get("fact_id"), "explanation_fact_id": explanation.get("fact_id"),
              "body_deviation_fact_ids": sorted({item["deviation_fact_id"] for item in deviation_index.values()}),
              "mechanism": None, "statement": _statement(metric, pairs, independent, sessions, supporting, contrary)}
    return {**result, "fact_id": "report-body-relationship:" + canonical_hash(result)}


def target_body_relationships(multi_period, current_rows):
    """Bind report facts by exact original ID and revision, before any model selection."""
    rows = {_record_id(row["id"]): row for row in current_rows if row.get("phase") == "in_period"
            and row.get("comparison_eligible") and row.get("session_id") and row.get("value") is not None
            and (row.get("attribution") or {}).get("role") != "indirect"}
    if not rows:
        return []
    longitudinal = multi_period.get("training_longitudinal_profile", {})
    context = multi_period.get("context", {})
    result = []
    for metric, relationship in RELATIONSHIPS.items():
        association, explanation = _existing_pairs(longitudinal, relationship)
        if metric == "sleep_stage":
            streams = _sleep_streams(multi_period.get("sleep_strength_current"), rows)
        else:
            streams = _physiology_streams(association, metric, rows, context, multi_period.get("body_source_revisions", {}))
        if not streams:
            result.append(_frozen_fact(metric, None, (), (), association, explanation, {}))
        for (series_id, protocol), values in streams.items():
            pairs = list(values.values())
            index = _deviation_index(multi_period.get("body_deviations", {}), pairs) if metric != "sleep_stage" else {}
            result.append(_frozen_fact(metric, series_id, protocol, pairs, association, explanation, index))
    for (series_id, protocol), pairs in _fatigue_streams(
            rows, context, multi_period.get("raw_subjective_records", ())).items():
        result.append(_frozen_fact(_FATIGUE, series_id, protocol, pairs.values(), {}, {}, {}))
    metrics = [*RELATIONSHIPS, _FATIGUE]
    return sorted(result, key=lambda row: (metrics.index(row["metric"]),
                  -row["session_count"], -len(row["counterexamples"]), -len(row["supporting"]), row["fact_id"]))
