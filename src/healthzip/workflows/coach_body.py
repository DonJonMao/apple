"""Describe frozen body evidence for the original sets behind a report finding."""

from collections import defaultdict

from healthzip.analytics.body_deviations import POLICIES
from healthzip.science.body_catalog import METRIC_CATALOG
from healthzip.science.contracts import canonical_hash, instant

from .report_body import _compatible, _native_fatigue, _record_id, _sleep_group_fact
from .report_reading import number, outcome_unit_label

VERSION = "coach-body-3"
_FATIGUE = "subjective_fatigue"
_LABELS = {**{metric: policy.label for metric, policy in POLICIES.items()}, _FATIGUE: "练前疲劳自评"}
_FIT_PRIORITY = ("resting_heart_rate_bpm", "hrv_sdnn_ms", "hrv_rmssd_ms", _FATIGUE, "sleep_stage")
_OTHER_SUBJECTIVE = {"soreness": "自评酸痛", "pain": "自评疼痛", "subjective_log": "其他主观记录"}
_REASON_TEXT = {
    "timing": "部分记录在训练后才录入，或无法核实当时的记录时间。",
    "protocol": "部分记录的来源、测量口径或质量不能用于比较。",
    "reference": "同口径的个人参照记录不足。",
    "coverage": "能对上的独立场次或测量记录不足。",
    "unsupported": "现有身体记录与这些训练没有可用的配对口径。",
}
_PROTOCOL_EXCLUSIONS = frozenset({
    "physiology_protocol_or_value_unverified", "unknown_protocol",
    "invalid_value_unit_or_event_time", "quality_or_visibility_unverified",
    "sleep_episode_incomplete_conflicted_or_unverified",
})
_SHORT_REASONS = {"timing": "时间对应不足", "protocol": "测量口径不合", "reference": "同口径参照不足",
                  "coverage": "练前配对不足"}


def _originals(track):
    points = track.get("points")
    if points is not None:
        return {(_record_id(point["record_id"]), point["revision"]): point["value"] for point in points
                if point.get("record_id") and point.get("revision") is not None
                and point.get("value") is not None and point.get("comparison_eligible") is not False}
    return {(_record_id(identity), revision): value
            for (identity, revision), value in zip(track["originals"], track["values"], strict=True)
            if identity and revision is not None}


def _observed_change(track):
    if track.get("pattern") in {"one", "same", "unpaired"}:
        return None
    values = track.get("values") or [row["value"] for row in track.get("points", ()) if row.get("value") is not None]
    return values[-1] - values[0] if len(set(values)) > 1 else None


def _exposure_key(metric, pair):
    # A night shared by several workouts is one exposure even when it was
    # nominated by several actions or appeared in several pairing tracks.
    if metric == "sleep_stage" and pair.get("exposure_date"):
        return pair["exposure_date"]
    return pair.get("exposure_id")


def _qualified(metric, left, right):
    first, latest = (_exposure_key(metric, pair) for pair in (left, right))
    return first is not None and latest is not None and first != latest and _compatible(left, right)


def _match_tracks(tracks, facts):
    tracks_by_series = defaultdict(list)
    for track in tracks:
        if originals := _originals(track):
            tracks_by_series[track["series_id"]].append((track, originals))
    for fact in facts.values():
        for track, originals in tracks_by_series.get(fact["series_id"], ()):
            pairs = {}
            for pair in fact.get("pairs", ()):
                key = (_record_id(pair["record_ref"]), pair["revision"])
                if key in originals and originals[key] == pair["outcome"]:
                    pairs[pair["pair_id"]] = pair
            if pairs:
                yield track, originals, fact, pairs


def _coverage_window(multi):
    period = (multi.get("periods") or [{}])[-1]
    window = multi.get("window") or {}
    return {"start": period.get("start") or window.get("start"),
            "end": period.get("observed_end") or period.get("end") or window.get("end"),
            "cutoff_time": window.get("cutoff_time"), "timezone": window.get("timezone")}


def _body_inventory(multi, window, *, concise=False):
    recorded = defaultdict(set)
    if not (window["start"] and window["end"]):
        return recorded
    start, end = instant(window["start"]), instant(window["end"])
    for row in multi.get("raw_body_records", ()):
        metric = row.get("canonical_type") or "other"
        if not concise and metric not in POLICIES:
            metric = "other"
            if recorded.get(metric):
                continue
        at = row.get("event_end") or row.get("end_utc") or row.get("measured_at")
        if at and start <= instant(at) < end:
            recorded[metric].add(row["id"])
    for row in multi.get("raw_subjective_records", ()):
        at = row.get("observed_at") or row.get("end_utc") or row.get("recorded_at")
        if at and start <= instant(at) < end:
            if not concise:
                recorded["subjective_log"].add(row["id"])
                continue
            metrics = [_FATIGUE if field == "fatigue" else field for field in ("fatigue", "soreness", "pain")
                       if row.get(field) is not None]
            identity = "subjective_log:" + str(row["id"]).removeprefix("subjective_log:")
            for metric in metrics or ["subjective_log"]:
                recorded[metric].add(identity)
    return recorded


def _reading(multi, fact):
    row = {key: fact[key] for key in ("metric", "status", "statement", "fact_id", "series_id", "target_id")
           if key in fact}
    if fact["metric"] == "sleep_stage":
        sleep = (multi.get("sleep_strength_current") or {}).get("value") or {}
        row.update(metric="sleep", night_count=fact["observation_count"],
                   sleep_fact_id=_sleep_group_fact(sleep.get("groups", ()), fact))
    return row


def _duration(minutes):
    hours, remainder = divmod(round(minutes), 60)
    if not hours:
        return f"{remainder} 分钟"
    return f"{hours} 小时 {remainder} 分钟" if remainder else f"{hours} 小时"


def _ordinal_values(values):
    if len(set(values)) == 1:
        return f"{len(values)} 次均为 {number(values[0])}"
    if len(values) <= 6:
        return "本期为 " + "→".join(number(value) for value in values)
    return (f"{len(values)} 次记录在 {number(min(values))}–{number(max(values))} 之间，"
            f"首末为 {number(values[0])}→{number(values[-1])}")


def _body_value(metric, pair, ranges):
    if metric == "sleep_stage":
        return f"主睡眠 {number(pair['value'] / 60)} 小时"
    label = _LABELS[metric]
    unit = "次/分" if pair["unit"] == "count/min" else pair["unit"]
    reading = ranges.get(pair["pair_id"])
    if not reading:
        return f"{label} {number(pair['value'])} {unit}"
    lower, upper = reading["reference_interval"]
    return (f"练前{label}汇总值 {number(reading['daily_value'])} {unit}"
            f"（个人参照 {number(lower)}–{number(upper)} {unit}，前序 {reading['reference_valid_days']} 个有效日）")


def _paired_sentence(fact, left, right):
    metric = fact["metric"]
    ranges = fact.get("personal_ranges") or {}
    before, after = (_body_value(metric, pair, ranges) for pair in (left, right))
    return (f"{left['date']} {before}，{right['date']} {after}。"
            f"{right['exercise']}同组位实绩从 {number(left['outcome'])} 到 "
            f"{number(right['outcome'])} {outcome_unit_label(right['outcome_unit'])}。")


def _short_body_change(fact, left, right):
    metric = fact["metric"]
    ranges = fact.get("personal_ranges") or {}
    if metric == "sleep_stage":
        return f"练前主睡眠 {_duration(left['value'])}→{_duration(right['value'])}"
    if metric == _FATIGUE:
        return f"练前疲劳自评 {number(left['value'])}→{number(right['value'])} 级（0–4）"
    before, after = (ranges.get(pair["pair_id"]) for pair in (left, right))
    display_unit = "次/分" if right["unit"] == "count/min" else right["unit"]
    values = [reading["daily_value"] if reading else pair["value"] for reading, pair in zip((before, after), (left, right))]
    change = f"练前{_LABELS[metric]} {number(values[0])}→{number(values[1])} {display_unit}"
    if after and after["outside"]:
        direction = "高于" if values[1] > after["reference_interval"][1] else "低于"
        change += f"，末次{direction}平时范围"
    return change


def _short_comparison(fact, left, right):
    unit = outcome_unit_label(right["outcome_unit"])
    dates = " 到 ".join(f"{int(pair['date'][5:7])}/{int(pair['date'][8:10])}" for pair in (left, right))
    exercise = f"{right['exercise']}同组位 {number(left['outcome'])}→{number(right['outcome'])} {unit}"
    change = _short_body_change(fact, left, right)
    return f"{dates}，{exercise}，{change}。"


def _comparison_reading(multi, evidence, status, counter=None, *, concise=False):
    fact, pair_map, left, right = evidence
    info = _reading(multi, fact)
    sessions = len({pair["session_id"] for pair in pair_map.values()})
    exposures = len({_exposure_key(fact["metric"], pair) for pair in pair_map.values()} - {None})
    unit = {"sleep_stage": "个夜晚", _FATIGUE: "次自评"}.get(fact["metric"], "次独立测量")
    if concise and sessions == exposures:
        text = f"核对了 {sessions} 场。"
    else:
        text = f"可核对 {sessions} 场配对，来自 {exposures} {unit}。"
    describe = _short_comparison if concise else _paired_sentence
    text += describe(fact, left, right)
    if fact["metric"] == "sleep_stage":
        info["night_count"] = exposures
    elif daily := (fact.get("personal_ranges") or {}).get(right["pair_id"]):
        info["daily_fact_id"] = daily["daily_fact_id"]
    if counter:
        opposing, _, before, after = counter
        text += ("另一次对照中，" if concise else "另有可核对的反例。") + describe(opposing, before, after)
        info["counterexample_ref"] = {"fact_id": opposing["fact_id"], "pair_ids": [before["pair_id"], after["pair_id"]]}
    if not concise:
        text += "现有配对不足以确认个人原因。"
    return {**info, "status": status, "statement": text, "pair_ids": [left["pair_id"], right["pair_id"]],
            "session_count": sessions, "observation_count": exposures}


def _equal_sleep_reading(multi, fact, pairs, originals, counter, *, concise=False):
    if fact["metric"] != "sleep_stage" or not counter:
        return None
    observed = sorted(pairs.values(), key=lambda pair: (pair["date"], pair["body_observed_at"], pair["record_ref"]))
    nights = {_exposure_key("sleep_stage", pair) for pair in observed}
    values = {pair["value"] for pair in observed}
    sessions = {pair["session_id"] for pair in observed}
    if (len(nights) < 2 or None in nights or len(values) != 1 or
            len(nights) != len(observed) or len(sessions) != len(observed) or len(observed) != len(originals)):
        return None
    first, last = observed[0], observed[-1]
    before, after = first["outcome"], last["outcome"]
    if before <= after:
        return None
    minutes = next(iter(values))
    text = (f"{len(sessions)} 场训练对应 {len(nights)} 个不同夜晚，练前主睡眠均为 {_duration(minutes)}。"
            "睡眠质量和恢复程度仍未知。") if concise else (
            f"{len(sessions)} 场可配训练对应 {len(nights)} 个不同夜晚，"
            f"练前主睡眠均为 {number(minutes / 60)} 小时。"
            f"{first['exercise']}同组位从 {number(before)} 次到 {number(after)} 次。"
            "「这几晚越睡越少」的解释没有得到这些记录支持。睡眠质量和恢复状态尚无法判断。")
    return {**_reading(multi, fact), "status": "counterexample", "statement": text,
            "pair_ids": [pair["pair_id"] for pair in observed], "session_count": len(sessions),
            "observation_count": len(nights), "night_count": len(nights)}


def _body_quality(multi, recorded):
    topics = defaultdict(set)
    checks = (multi.get("body_deviations") or {}).get("metrics") or {}
    for metric in POLICIES:
        if _PROTOCOL_EXCLUSIONS.intersection(checks.get(metric, {}).get("exclusions") or {}):
            topics[metric].add("protocol")
    associations = (multi.get("training_longitudinal_profile") or {}).get("body_training_associations") or ()
    for association in associations:
        for excluded in association.get("exclusions", ()):
            if excluded.get("reason") in _PROTOCOL_EXCLUSIONS:
                for metric in POLICIES:
                    if excluded.get("source_record_id") in recorded.get(metric, ()):
                        topics[metric].add("protocol")
    return topics


def _reference_days(item):
    assessments = {"within_range": "within", "outside_range": "outside"}
    by_day = defaultdict(set)
    for row in item.get("evaluations", ()):
        by_day[row["date"]].add(assessments.get(row["status"], "unassessed"))
    days = {"within": 0, "outside": 0, "unassessed": 0}
    for statuses in by_day.values():
        days[next(status for status in ("outside", "within", "unassessed") if status in statuses)] += 1
    return days


def _background_details(multi, recorded):
    details = defaultdict(list)
    metrics_by_ref = {str(ref): metric for metric, refs in recorded.items() if metric not in _LABELS for ref in refs}
    associations = (multi.get("training_longitudinal_profile") or {}).get("body_training_associations") or ()
    for fact in associations:
        basis = fact.get("relationship_basis")
        if basis not in {"same_window_parallel", "sleep_interval_timepoint", "time_ordered_pairs"}:
            continue
        observations = list(fact.get("observations", ()))
        observations.extend(point for stream in fact.get("series", ()) for point in stream.get("observations", ()))
        observations.extend(pair["exposure"] for stream in fact.get("series", ()) for pair in stream.get("pairs", ()))
        metrics = {metrics_by_ref[str(row["source_record_id"])] for row in observations
                   if str(row.get("source_record_id")) in metrics_by_ref
                   and row.get("protocol_eligible_for_comparison") is not False}
        for metric in sorted(metrics):
            reading = {"fact_id": fact["fact_id"], "relationship_id": fact["relationship_id"], "basis": basis}
            if basis == "sleep_interval_timepoint" and metric == "oxygen_saturation_fraction":
                points = [row for row in observations if row.get("source_record_id") in recorded[metric]
                          and row.get("source_revision_id") is not None]
                groups = defaultdict(list)
                for point in points:
                    groups[canonical_hash(point.get("source_identity"))].append(point)
                for selected in groups.values():
                    values = [row["value"] * 100 for row in selected]
                    low, high = min(values), max(values)
                    value_text = f"均为 {number(low)}%" if low == high else f"为 {number(low)}%–{number(high)}%"
                    details[metric].append({**reading,
                        "statement": f"睡眠时段内记录的 {len(selected)} 次血氧读数{value_text}。",
                        "values": values, "unit": "%", "observation_count": len(selected),
                        "scope": "recorded_measurement_timepoint",
                        "originals": [{"record_id": row["source_record_id"], "revision": row["source_revision_id"],
                                       "observed_at": row["observed_at"]} for row in selected]})
                continue
            if basis == "same_window_parallel":
                streams = [[row for row in stream.get("observations", ())
                            if row.get("source_record_id") in recorded[metric] and row.get("source_revision_id") is not None]
                           for stream in fact.get("series", ()) if stream.get("canonical_type") == metric]
                valid = [stream for stream in streams if len({row["observed_at"] for row in stream}) > 1]
                for selected in valid:
                    first, last = min(selected, key=lambda row: instant(row["observed_at"])), max(
                        selected, key=lambda row: instant(row["observed_at"]))
                    label = METRIC_CATALOG[metric]["title"]
                    count = len({row["observed_at"] for row in selected})
                    values = [row["value"] for row in selected]
                    bounds = (f"均为 {number(values[0])}" if len(set(values)) == 1 else
                              f"在 {number(min(values))}–{number(max(values))} 之间，首末为 "
                              f"{number(first['value'])}→{number(last['value'])}")
                    details[metric].append({**reading,
                        "statement": f"{label} {count} 次同口径记录{bounds} {last['unit']}。",
                        "values": values, "unit": last["unit"], "observation_count": count,
                        "originals": [{"record_id": row["source_record_id"], "revision": row["source_revision_id"],
                                       "observed_at": row["observed_at"]} for row in selected]})
                if valid:
                    continue
            details[metric].append(reading)
    # Native ordinal answers have explicit common anchors. This is a description
    # of recorded answers, not a new association with training or a normal range.
    for metric in ("soreness",):
        rows = [row for row in multi.get("raw_subjective_records", ())
                if "subjective_log:" + str(row["id"]).removeprefix("subjective_log:") in recorded.get(metric, ())
                and _native_fatigue({**row, "fatigue": row.get(metric)}) and row.get("observed_at")]
        if rows:
            rows.sort(key=lambda row: (instant(row["observed_at"]), str(row["id"])))
            values = [row[metric] for row in rows]
            details[metric].append({"statement": f"{_OTHER_SUBJECTIVE[metric]}{_ordinal_values(values)} 级（0–4）。",
                "basis": "recorded_native_ordinal_answers", "values": values, "observation_count": len(rows),
                "originals": [{"record_id": "subjective_log:" + str(row["id"]),
                               "observed_at": row["observed_at"]} for row in rows]})
    pain = [row for row in multi.get("raw_subjective_records", ())
            if "subjective_log:" + str(row["id"]).removeprefix("subjective_log:") in recorded.get("pain", ())
            and _native_fatigue({**row, "fatigue": 0}) and row.get("pain") in {"reported", "denied", "unknown"}]
    if pain:
        labels = {"reported": "报告疼痛", "denied": "否认疼痛", "unknown": "未明确疼痛情况"}
        counts = {value: sum(row["pain"] == value for row in pain) for value in labels}
        answers = [f"{count} 次{labels[value]}" for value, count in counts.items() if count]
        details["pain"].append({"statement": "疼痛自评" + "、".join(answers) + "。",
            "basis": "recorded_native_categorical_answers", "counts": counts, "observation_count": len(pain),
            "originals": [{"record_id": "subjective_log:" + str(row["id"]),
                           "observed_at": row.get("observed_at")} for row in pain]})
    return details


def _coverage_reading(metrics, readings, *, include_missing):
    messages, missing = [], []
    visible = {metric for row in readings for metric in row.get("covered_metrics", ())}
    visible.update("sleep_stage" if row.get("metric") == "sleep" else row.get("metric") for row in readings)
    within_groups, unavailable_groups = defaultdict(list), defaultdict(list)
    no_hrv = all(metrics[key]["status"] == "missing" for key in ("hrv_sdnn_ms", "hrv_rmssd_ms"))
    for metric, row in metrics.items():
        if metric not in _LABELS:
            continue
        label = row["label"]
        if row["status"] == "missing":
            if no_hrv and metric in {"hrv_sdnn_ms", "hrv_rmssd_ms"}:
                if metric == "hrv_sdnn_ms":
                    missing.append("HRV")
            else:
                missing.append(label if metric != _FATIGUE else "疲劳自评")
            continue
        if metric == _FATIGUE and (observations := row.get("paired_observations")):
            values = [item["value"] for item in observations]
            messages.append(f"{label}{_ordinal_values(values)} 级（0–4）")
            visible.add(metric)
        days = row["reference_days"]
        assessed = days["within"] + days["outside"]
        clauses = []
        if metric not in visible and assessed:
            if days["outside"]:
                clauses.append(f"{assessed} 个可评估日中 {days['outside']} 日超出个人范围")
            else:
                within_groups[assessed].append(label)
        if days["unassessed"]:
            clauses.append(f"{days['unassessed']} 日参照不足")
        if row["status"] == "unpairable":
            reasons = tuple(_SHORT_REASONS[key] for key in ("timing", "protocol", "reference") if key in row["reasons"])
            unavailable_groups[reasons or (_SHORT_REASONS["coverage"],)].append(label)
        elif not assessed and metric not in visible:
            unit = "晚" if metric == "sleep_stage" else "次独立记录"
            clauses.append(f"有 {row['observation_count']} {unit}可配")
        elif row["status"] != "unpairable":
            clauses.extend("部分记录" + _SHORT_REASONS[key] for key in ("timing", "protocol") if key in row["reasons"])
        if clauses:
            messages.append(label + " " + "，".join(clauses))
    for count, labels in within_groups.items():
        target = "、".join(labels)
        messages.append(f"{target} {count} 个可评估日均在个人范围" if len(labels) == 1 else
                        f"{target}各有 {count} 个可评估日，均在各自个人范围")
    for reasons, labels in unavailable_groups.items():
        messages.append("、".join(labels) + "有记录，" + "、".join(reasons))
    extra = [row for metric, row in metrics.items() if metric not in _LABELS]
    extra.sort(key=lambda row: (row["status"] == "background_only", row["label"]))
    unmeasured = []
    for row in extra:
        statements = [fact["statement"].rstrip("。") for fact in row["background_facts"] if fact.get("statement")]
        if statements:
            messages.extend(dict.fromkeys(statements))
        else:
            unmeasured.append(row["label"])
    if unmeasured:
        messages.append("、".join(unmeasured) + "已有记录，暂不能按相同测量口径比较")
    if missing and include_missing:
        messages.append("、".join(missing) + "缺记录")
    return {"status": "coverage", "statement": "。".join(messages) + "。"} if messages else None


def _departure_readings(deviations, linked_days, *, limit=None):
    signals = deviations.get("signals", ())
    by_id = {row["fact_id"]: row for row in signals}
    results, shown = [], set()
    ranked = sorted(signals, key=lambda row: (row["kind"] == "simultaneous", row["date"]), reverse=True)
    for signal in ranked:
        if signal["kind"] == "simultaneous":
            items = [(by_id[member["signal_fact_id"]], member["current"], [member["daily_fact_id"]])
                     for member in signal["members"]]
        elif signal["kind"] == "repeated":
            items = [(signal, signal["current"], signal["daily_fact_ids"])]
        else:
            continue
        lines, daily, metrics = [], [], []
        for item, data, daily_ids in items:
            metric = item["metric"]
            if metric in shown or not (set(daily_ids) - linked_days):
                continue
            shown.add(metric)
            metrics.append(metric)
            daily.extend(daily_ids)
            unit = "次/分" if data["unit"] == "count/min" else data["unit"]
            lower, upper = data["reference_interval"]
            value = _duration(data["value"]) if unit == "min" else f"{number(data['value'])} {unit}"
            direction = "高于" if data["value"] > upper else "低于"
            outlying = _reference_days(deviations["metrics"][metric])["outside"]
            cadence = f"本期有 {outlying} 天偏离，所列当日" if signal["kind"] == "repeated" else ""
            lines.append(f"{_LABELS[metric]}{cadence} {value}，{direction}个人平时范围。")
        if lines:
            results.append({"fact_id": signal["fact_id"], "daily_fact_ids": list(dict.fromkeys(daily)),
                            "statement": f"{signal['date']} " + "".join(lines), "covered_metrics": metrics})
            if limit and len(results) == limit:
                break
    return results


def body_background(multi, tracks, facts, *, primary_series=None, concise=False):
    """Select readings from saved pairs. The presentation never pairs raw records."""
    window = _coverage_window(multi)
    recorded = _body_inventory(multi, window, concise=concise)
    quality = _body_quality(multi, recorded)
    per_metric = defaultdict(lambda: {"sessions": set(), "exposures": set(), "record_refs": set(),
                                     "protocols": set(), "reasons": set(), "comparable": False,
                                     "complete_range": False, "outlier": False,
                                     "visible_pairs": set(), "range_pairs": set(), "observations": {}})
    details, supported, contrary, equal_sleep = {}, {}, {}, None
    evidence_sessions = {"supporting": {}, "counterexamples": {}}
    relevant = any(_observed_change(track) is not None for track in tracks)
    matches = sorted(_match_tracks(tracks, facts), key=lambda row: row[0]["series_id"] != primary_series)
    for track, originals, fact, found in matches:
        metric = fact["metric"]
        if metric not in _LABELS or (metric == _FATIGUE and not concise):
            continue
        stats = per_metric[metric]
        for pair in found.values():
            stats["record_refs"].update(pair["source_record_refs"])
        eligible = {key: row for key, row in found.items() if row["timing"] == "before_training"}
        for pair in eligible.values():
            identity = canonical_hash([pair["source_record_refs"], pair["source_revisions"]])
            stats["observations"].setdefault(identity, {key: pair[key] for key in (
                "date", "value", "source_record_refs", "source_revisions", "body_observed_at")})
        stats["sessions"].update(pair["session_id"] for pair in eligible.values())
        stats["exposures"].update(_exposure_key(metric, pair) for pair in eligible.values())
        if eligible and fact.get("source_protocol"):
            stats["protocols"].add(canonical_hash(fact["source_protocol"]))
        if len(found) > len(eligible):
            stats["reasons"].add("timing")
        else:
            stats["reasons"].add("coverage")
        pairs = list(eligible.values())
        distinct = any(_qualified(metric, left, right) for left, right in zip(pairs, pairs[1:]))
        ranges = fact.get("personal_ranges") or {}
        if metric in POLICIES and metric != "sleep_stage":
            range_pairs = [pair for pair in pairs if pair["pair_id"] in ranges]
            stats["visible_pairs"].update(eligible)
            stats["range_pairs"].update(pair["pair_id"] for pair in range_pairs)
            ranged = any(_qualified(metric, left, right) for left, right in zip(range_pairs, range_pairs[1:]))
            if distinct and not ranged:
                stats["reasons"].add("reference")
            distinct = distinct and ranged
            stats["complete_range"] |= distinct and len(range_pairs) == len(originals)
            stats["outlier"] |= any(ranges[pair["pair_id"]]["outside"] for pair in range_pairs)
        stats["comparable"] = stats["comparable"] or distinct
        details.setdefault(fact["fact_id"], _reading(multi, fact))

        observed_change = _observed_change(track)
        if observed_change is None:
            continue
        for field, output in (("supporting", supported), ("counterexamples", contrary)):
            candidates = []
            for comparison in fact.get(field, ()):
                left, right = (eligible.get(comparison[key]) for key in ("previous", "current"))
                if left and right and _qualified(metric, left, right):
                    if field == "supporting" and observed_change * (right["outcome"] - left["outcome"]) < 0:
                        continue
                    candidates.append((left, right))
                    if field == "counterexamples" and equal_sleep is None:
                        equal_sleep = _equal_sleep_reading(multi, fact, eligible, originals, comparison, concise=concise)
            if candidates:
                sessions = len({pair["session_id"] for item in candidates for pair in item})
                previous = output.get(metric)
                strength = (sessions, len(eligible))
                if previous is None or (concise and strength > (evidence_sessions[field][metric], len(previous[1]))):
                    evidence_sessions[field][metric] = sessions
                    output[metric] = (fact, eligible, *candidates[0])

    metrics = {}
    for metric in (_LABELS if concise else POLICIES):
        stats = per_metric[metric]
        exists = bool(recorded.get(metric) or stats["record_refs"])
        reasons = (stats["reasons"] | quality[metric]) if exists and not stats["comparable"] else set()
        if not stats["comparable"] and len(stats["protocols"]) > 1:
            reasons.add("protocol")
        if exists and not stats["comparable"] and not reasons:
            reasons.add("coverage")
        if concise and exists and stats["comparable"]:
            reasons = (stats["reasons"] | quality[metric]) & {"timing", "protocol"}
        complete_range = stats["complete_range"]
        if concise:
            complete_range &= stats["visible_pairs"] == stats["range_pairs"]
        metrics[metric] = {
            "status": ("supported_with_counterexample" if metric in supported and metric in contrary else
                       "supported" if metric in supported else "counterexample" if metric in contrary else
                       "comparable_no_match" if stats["comparable"] else "unpairable" if exists else "missing"),
            "record_count": len(set(recorded.get(metric, ())) | stats["record_refs"]),
            "session_count": len(stats["sessions"]), "observation_count": len(stats["exposures"] - {None}),
            "reference_status": ("observed_outlier" if stats["outlier"] else
                                 "all_linked_values_within_range" if complete_range else "incomplete"),
            "reasons": sorted(reasons),
        }
        if concise and metric == _FATIGUE:
            metrics[metric]["paired_observations"] = sorted(stats["observations"].values(),
                key=lambda row: (row["date"], row["body_observed_at"]))

    if concise:
        deviations = multi.get("body_deviations") or {}
        daily = deviations.get("metrics") or {}
        for metric, row in metrics.items():
            row.update(label=_LABELS[metric], reference_days=_reference_days(daily.get(metric, {})), background_facts=[])
        background = _background_details(multi, recorded)
        for metric in sorted(recorded.keys() - _LABELS.keys()):
            secondary = background[metric]
            label = _OTHER_SUBJECTIVE.get(metric) or (METRIC_CATALOG.get(metric) or {}).get("title") or metric
            metrics[metric] = {"label": label, "status": "background_only" if secondary else "recorded_unpaired",
                               "record_count": len(recorded[metric]), "session_count": 0, "observation_count": 0,
                               "reference_status": "incomplete", "reference_days": _reference_days({}),
                               "reasons": [] if secondary else ["unsupported"], "background_facts": secondary}

    readings = []
    if supported:
        ranked = sorted(supported, key=lambda metric: (-evidence_sessions["supporting"][metric], metric in contrary,
                        -len(supported[metric][1]), _FIT_PRIORITY.index(metric))) if concise else list(supported)
        selected = [(metric, supported[metric]) for metric in ranked]
        primary = None
        for metric, evidence in selected:
            additional = contrary.get(metric)
            status = "supported_with_counterexample" if additional else "supported"
            reading = _comparison_reading(multi, evidence, status, additional, concise=concise)
            if not concise or primary is None:
                readings.append(reading)
                primary = evidence
            else:
                details[reading["fact_id"]] = reading
                primary_pair = [(row["record_ref"], row["revision"]) for row in primary[2:]]
                this_pair = [(row["record_ref"], row["revision"]) for row in evidence[2:]]
                if this_pair == primary_pair and not additional:
                    readings[0]["statement"] += "这两场的" + _short_body_change(evidence[0], *evidence[2:]) + "。"
                    readings[0].setdefault("related_fact_id", reading["fact_id"])
                    readings[0].setdefault("related_fact_ids", []).append(reading["fact_id"])
                    readings[0].setdefault("covered_metrics", []).append(metric)
                    if daily_id := reading.get("daily_fact_id"):
                        readings[0].setdefault("related_daily_fact_ids", []).append(daily_id)
    elif equal_sleep:
        readings.append(equal_sleep)
    elif contrary:
        metric = next(metric for metric in _FIT_PRIORITY if metric in contrary) if concise else next(iter(contrary))
        readings.append(_comparison_reading(multi, contrary[metric], "counterexample", concise=concise))
    elif relevant and any(stats["comparable"] for stats in per_metric.values()):
        comparable = [(metric, stats) for metric, stats in per_metric.items() if stats["comparable"]]
        sessions = len(set().union(*(stats["sessions"] for _, stats in comparable)))
        labels = "、".join(_LABELS[metric] for metric, _ in comparable)
        text = (f"{sessions} 场训练有可对照的{labels}记录，尚未见清晰的共同变化。" if concise else
                f"{sessions} 场训练有可对照的{labels}记录。已配对记录未见清晰的共同变化，身体状态是否参与尚无法判断。")
        readings.append({"status": "comparable_no_match", "statement": text, "session_count": sessions})
    elif relevant and (recorded or any(stats["record_refs"] for stats in per_metric.values())):
        reasons = {reason for row in metrics.values() for reason in row["reasons"]}
        if not reasons:
            reasons.add("unsupported")
        text = "本期已有身体记录，与这次训练变化的配对依据仍不足。"
        if not concise:
            text += "".join(sentence for reason, sentence in _REASON_TEXT.items() if reason in reasons)
        readings.append({"status": "unpairable", "statement": text, "reasons": sorted(reasons)})
    elif relevant:
        readings.append({"status": "missing",
                         "statement": "本期缺少能与这些训练记录对应的身体记录，身体状态是否参与这次变化尚无法判断。"})

    status = ("supported_with_counterexample" if any(row["status"] == "supported_with_counterexample" for row in readings)
              else readings[0]["status"] if readings else "not_applicable")
    state = {"status": status, "window": window, "metrics": metrics}
    result = {"body": readings, "body_state": state}
    if concise:
        if supported and equal_sleep and "sleep_stage" not in supported:
            details[equal_sleep["fact_id"]] = equal_sleep
        if not supported and relevant and status == "counterexample":
            typical = {metric: row["label"] for metric, row in metrics.items()
                       if metric in POLICIES and (row["reference_status"] == "all_linked_values_within_range"
                           or (metric == "sleep_stage" and row["session_count"] >= 2
                               and row["reference_days"]["within"] > 0
                               and not row["reference_days"]["outside"] and not row["reference_days"]["unassessed"]))}
            if typical:
                details.update((row["fact_id"], row) for row in readings)
                readings[:] = [{"status": "comparable_no_match", "covered_metrics": list(typical), "statement":
                                "这些训练对应的" + "、".join(typical.values()) + "读数都在各自的个人平时范围内。"}]
        linked_days = {row["daily_fact_id"] for row in readings if row.get("daily_fact_id")}
        linked_days.update(ref for row in readings for ref in row.get("related_daily_fact_ids", ()))
        signals = _departure_readings(deviations, linked_days, limit=1 if readings else None)
        result["body_signals"] = signals
        if (readings or recorded) and (coverage := _coverage_reading(metrics, [*readings, *signals], include_missing=relevant)):
            readings.append(coverage)
        state["version"] = VERSION
    for reading in readings:
        if identity := reading.get("fact_id"):
            details.pop(identity, None)
    return {**result, "body_details": list(details.values())}
