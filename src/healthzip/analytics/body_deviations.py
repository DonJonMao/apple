"""Personal daily body references, independent of training outcomes."""

from collections import Counter, defaultdict
from dataclasses import asdict, dataclass
from datetime import date, datetime, time, timedelta
from statistics import median
from zoneinfo import ZoneInfo

from healthzip.normalize import quantity_value
from healthzip.science.contracts import Window, canonical_hash, instant, result
from healthzip.science.state import observed_sleep_episodes

from .body_metrics import _metadata, _rows
from .sleep_selection import saved_main_sleep_episodes
from .training_associations import _known, _physiology_identity, usable_source_observation

VERSION = "personal-body-daily-deviation-1.0.0"


@dataclass(frozen=True)
class DailyReferencePolicy:
    label: str
    unit: str
    lookback_days: int
    minimum_days: int
    spread_multiplier: float
    repeat_days: int
    daily_statistic: str


# Initial product alert policy. Its retrospective replay is simulation-only.
POLICIES = {
    "sleep_stage": DailyReferencePolicy("主睡眠", "min", 28, 14, 3.0, 2, "one_complete_main_sleep"),
    "resting_heart_rate_bpm": DailyReferencePolicy("静息心率", "count/min", 28, 14, 3.0, 2, "median"),
    "hrv_sdnn_ms": DailyReferencePolicy("HRV（SDNN）", "ms", 35, 16, 3.5, 2, "median"),
    "hrv_rmssd_ms": DailyReferencePolicy("HRV（RMSSD）", "ms", 35, 16, 3.5, 2, "median"),
}
CLOCK_BIN_MINUTES = 30
MAX_REPEAT_GAP_DAYS = 2
HRV_METRICS = {"hrv_sdnn_ms", "hrv_rmssd_ms"}
SLEEP_PROTOCOL_FIELDS = ("source", "device", "declared_protocol", "source_version")
PHYSIOLOGY_PROTOCOL_FIELDS = (*SLEEP_PROTOCOL_FIELDS, "method", "algorithm_version",
                              "measurement_duration_s", "os_version", "local_minute_bin")


def _ref(row):
    return {"record_ref": row["id"], "revision": row.get("source_revision_id"),
            "available_at": row.get("available_at"), "observed_at": row["event_end"],
            "recorded_value": row.get("raw_value"), "recorded_unit": row.get("raw_unit")}


def _point(metric, protocol, day, value, observed, refs, *, episode_id=None):
    payload = {"metric": metric, "protocol": list(protocol), "date": day,
               "value": value, "unit": POLICIES[metric].unit, "observed_at": observed,
               "records": sorted(refs, key=lambda row: str(row["record_ref"])),
               "episode_id": episode_id}
    return {**payload, "fact_id": "body-day:" + canonical_hash(payload)}


def _daily(repo, raw, window, zone, sources):
    buckets, exclusions = defaultdict(list), defaultdict(Counter)
    sleep_rows, raw_by_id = [], {}
    for row in raw:
        metric = row["canonical_type"]
        if not usable_source_observation(row):
            exclusions[metric]["quality_or_visibility_unverified"] += 1
            if metric != "sleep_stage":
                continue
        if metric == "sleep_stage":
            sleep_rows.append(row)
            raw_by_id[row["id"]] = row
            continue
        numeric = quantity_value(row)
        expected_unit = POLICIES[metric].unit
        meta = _metadata(row)
        if (numeric["unit"] != expected_unit or numeric["value"] is None or numeric["value"] <= 0
                or meta.get("aggregation") == "summary" or meta.get("event_time_precision", "instant") != "instant"):
            exclusions[metric]["invalid_value_unit_or_event_time"] += 1
            continue
        protocol = _physiology_identity(row, zone, CLOCK_BIN_MINUTES)
        # An explicitly declared algorithm or a source version is needed to
        # keep an unknown algorithm revision out of a personal comparison.
        if protocol is None or not any(_known(protocol[index]) for index in (3, 5)):
            exclusions[metric]["unknown_protocol"] += 1
            continue
        day = instant(row["event_end"]).astimezone(zone).date().isoformat()
        buckets[(metric, protocol, day)].append((numeric["value"], row))
    episodes = observed_sleep_episodes(sleep_rows, window)
    if sleep_rows:
        episodes, _ = saved_main_sleep_episodes(repo, sleep_rows, window, episodes)
    for episode in episodes:
        metric = "sleep_stage"
        members = [raw_by_id.get(ref) for ref in episode["source_record_ids"]]
        if (episode["classification"] != "main" or episode["episode_complete"] is not True
                or episode.get("conflicts") or episode.get("event_time_precision") != "instant"
                or episode["value"] <= 0 or not members
                or not all(member and usable_source_observation(member) for member in members)):
            exclusions[metric]["sleep_episode_incomplete_conflicted_or_unverified"] += 1
            continue
        protocol = tuple(episode["protocol"])
        if not all(_known(value) for value in protocol):
            exclusions[metric]["unknown_protocol"] += 1
            continue
        if sources and protocol[0] not in sources:
            continue
        buckets[(metric, protocol, episode["date"])].append((episode, members))
    points = []
    for (metric, protocol, day), items in sorted(buckets.items(), key=lambda item: str(item[0])):
        if metric == "sleep_stage":
            if len(items) != 1:
                exclusions[metric]["ambiguous_main_sleep_on_local_day"] += 1
                continue
            episode, members = items[0]
            points.append(_point(metric, protocol, day, episode["value"], episode["event_end"],
                                 [_ref(row) for row in members], episode_id=episode["episode_id"]))
            continue
        members = [row for _, row in items]
        observed = max((row["event_end"] for row in members), key=instant)
        points.append(_point(metric, protocol, day, median(value for value, _ in items), observed,
                             [_ref(row) for row in members]))
    return points, exclusions


def _evaluate(point, prior, reference_start, reference_end):
    metric = point["metric"]
    policy = POLICIES[metric]
    usable = [row for row in prior if row["metric"] == metric and row["protocol"] == point["protocol"]
              and reference_start[:10] <= row["date"] < point["date"]]
    coverage = len(usable)
    values = [row["value"] for row in usable]
    center = median(values) if values else None
    mad = median(abs(value - center) for value in values) if values else None
    spread = policy.spread_multiplier * 1.4826 * mad if mad is not None else None
    bounds = [max(0, center - spread), center + spread] if coverage >= policy.minimum_days and spread else None
    direction = ("higher" if point["value"] > bounds[1] else "lower" if point["value"] < bounds[0]
                 else "within_range") if bounds else None
    status = ("insufficient_reference" if coverage < policy.minimum_days else "zero_robust_spread" if bounds is None
              else "within_range" if direction == "within_range" else "outside_range")
    evaluation = {
        "daily_fact_id": point["fact_id"], "date": point["date"], "value": point["value"],
        "unit": point["unit"], "point_observed_at": point["observed_at"], "protocol": point["protocol"],
        "point_available_at": max((row["available_at"] for row in point["records"]), key=instant),
        "direction": direction, "status": status, "reference_center": center,
        "reference_mad": mad, "reference_interval": bounds, "reference_valid_days": coverage,
        "difference_from_reference_center": point["value"] - center if center is not None else None,
        "robust_z": (point["value"] - center) / (1.4826 * mad) if bounds is not None else None,
        "reference_window": {"start": reference_start, "end": reference_end, "closure": "[start,end)"},
        "reference_fact_ids": [row["fact_id"] for row in usable],
        "lookback_days": policy.lookback_days, "minimum_valid_days": policy.minimum_days,
        "repeat_days_to_prompt": policy.repeat_days,
    }
    return {**evaluation, "fact_id": "body-deviation:" + canonical_hash(evaluation)}, usable


def _current(point):
    return {key: point[key] for key in ("value", "unit", "reference_interval", "reference_center",
                                       "difference_from_reference_center", "reference_valid_days", "lookback_days")}


def _signal(metric, points, *, kind):
    point = points[-1]
    prompt = points[:POLICIES[metric].repeat_days] if kind == "repeated" else []
    first_prompt = max((row[key] for row in prompt for key in ("point_observed_at", "point_available_at")),
                       key=instant, default=None)
    signal = {"kind": kind, "metric": metric, "date": point["date"], "first_date": points[0]["date"],
              "direction": point["direction"], "outlying_days": len(points),
              "elapsed_local_days": (date.fromisoformat(point["date"]) - date.fromisoformat(points[0]["date"])).days + 1,
              "deviation_fact_ids": [row["fact_id"] for row in points],
              "daily_fact_ids": [row["daily_fact_id"] for row in points],
              "current": _current(point),
              "first_prompt_available_at": first_prompt,
              "next_step": "保持原设备、协议与测量时段，核对后续记录。" if kind == "repeated" else None}
    return {**signal, "fact_id": "body-signal:" + canonical_hash(signal)}


def _signals(metrics):
    signals = []
    for metric, evaluations in metrics.items():
        by_protocol = defaultdict(list)
        for row in evaluations:
            by_protocol[tuple(row["protocol"])].append(row)
        for points in by_protocol.values():
            run = []
            for point in [*points, None]:
                match = (point and point["status"] == "outside_range" and run
                         and point["direction"] == run[-1]["direction"]
                         and (date.fromisoformat(point["date"]) - date.fromisoformat(run[-1]["date"])).days
                         <= MAX_REPEAT_GAP_DAYS)
                if run and not match:
                    count = len(run)
                    kind = "repeated" if count >= POLICIES[metric].repeat_days else "single"
                    signals.append(_signal(metric, run, kind=kind))
                    run = []
                if point and point["status"] == "outside_range":
                    run.append(point)
    by_date = defaultdict(dict)
    for signal in signals:
        metric = signal["metric"]
        family = "HRV" if metric in HRV_METRICS else metric
        for evaluation in metrics[metric]:
            if evaluation["fact_id"] in signal["deviation_fact_ids"]:
                by_date[evaluation["date"]].setdefault(family, {
                    "signal_fact_id": signal["fact_id"], "metric": metric, "direction": evaluation["direction"],
                    "daily_fact_id": evaluation["daily_fact_id"], "current": _current(evaluation),
                    "available_at": max(evaluation["point_observed_at"], evaluation["point_available_at"], key=instant),
                })
    for day, families in by_date.items():
        if len(families) >= 2:
            members = list(families.values())
            payload = {"kind": "simultaneous", "date": day,
                       "signal_fact_ids": [member["signal_fact_id"] for member in members],
                       "metric_families": list(families), "members": members,
                       "first_prompt_available_at": max((member["available_at"] for member in members), key=instant),
                       "next_step": "分别核对各项指标的来源、测量时段和近期记录。"}
            signals.append({**payload, "fact_id": "body-signal:" + canonical_hash(payload)})
    return sorted(signals, key=lambda item: (item["date"], item["fact_id"]), reverse=True)


def build_body_deviations(repo, *, window_start, window_end, cutoff_time, timezone_name, source_filter=()):
    """Freeze distinct valid local days and their before-observation references.

    New revisions visible at the report cutoff can describe a past day. Its
    reference still resolves the pre-observation revision of every prior day.
    No result here asserts readiness, recovery, or training impact.
    """
    zone = ZoneInfo(timezone_name)
    start = instant(window_start).astimezone(zone)
    stop = min(instant(window_end), instant(cutoff_time))
    current = {metric: [] for metric in POLICIES}
    all_facts, exclusions = {}, {}
    if start < stop:
        current_window = Window(start.isoformat(), stop.isoformat(), cutoff_time, timezone_name)
        current_rows = _rows(repo, "health_sample", tuple(POLICIES), start - timedelta(days=2), stop,
                             cutoff_time, source_filter, include_revision_ids=True)
        # The margin completes sleep intervals crossing the first day only.
        current_rows = [row for row in current_rows if row["canonical_type"] == "sleep_stage"
                        or start <= instant(row["event_end"]) < stop]
        points, exclusions = _daily(repo, current_rows, current_window, zone, source_filter)
        by_day = defaultdict(list)
        for point in points:
            by_day[point["date"]].append(point)
        for day in sorted(by_day):
            boundary = datetime.combine(date.fromisoformat(day), time.min, zone)
            day_metrics = tuple(dict.fromkeys(point["metric"] for point in by_day[day]))
            first = boundary - timedelta(days=max(POLICIES[metric].lookback_days for metric in day_metrics))
            as_of = boundary - timedelta(microseconds=1)
            prior_window = Window(first.isoformat(), boundary.isoformat(), as_of.isoformat(), timezone_name)
            prior_rows = _rows(repo, "health_sample", day_metrics, first - timedelta(days=2), boundary,
                               as_of.isoformat(), source_filter, include_revision_ids=True)
            prior_rows = [row for row in prior_rows if (row["canonical_type"] == "sleep_stage"
                          or first <= instant(row["event_end"]) < boundary)]
            prior, _ = _daily(repo, prior_rows, prior_window, zone, source_filter)
            for point in by_day[day]:
                lookback = POLICIES[point["metric"]].lookback_days
                evaluation, references = _evaluate(point, prior, (boundary - timedelta(days=lookback)).isoformat(),
                                                   boundary.isoformat())
                current[point["metric"]].append(evaluation)
                all_facts.update({row["fact_id"]: row for row in [*references, point]})
    metrics = {}
    for metric, values in current.items():
        counts = Counter(value["status"] for value in values)
        eligible_days = len({val["date"] for val in values if val["reference_interval"] is not None})
        policy = POLICIES[metric]
        observed_days = len({val["date"] for val in values})
        checks = {"label": policy.label, "unit": policy.unit, "policy": asdict(policy),
                  "protocol_fields": list(SLEEP_PROTOCOL_FIELDS if metric == "sleep_stage" else PHYSIOLOGY_PROTOCOL_FIELDS),
                  "observed_valid_local_days": observed_days, "assessable_local_days": eligible_days,
                  "status": "assessable" if eligible_days else "not_assessable",
                  "evaluation_counts": dict(counts), "exclusions": dict(exclusions.get(metric, {})),
                  "evaluations": values}
        if start < stop:
            refs = {ref for evaluation in values for ref in (evaluation["daily_fact_id"], *evaluation["reference_fact_ids"])}
            sources = sorted({record["record_ref"] for ref in refs for record in all_facts[ref]["records"]})
            checks["metric_result"] = result("STATE-DEVIATION", current_window,
                value={"canonical_type": metric, "evaluation_refs": [row["fact_id"] for row in values]},
                data_status=("valid" if eligible_days == observed_days and eligible_days else
                             "partial" if eligible_days else "insufficient"),
                evidence_status="descriptive", valid_n=eligible_days, total_n=observed_days,
                count_domain="distinct_local_observation_days",
                coverage=[{"kind": "assessable_days", "numerator": eligible_days, "denominator": observed_days,
                           "definition": "local_days_with_at_least_one_same_protocol_assessable_day_value"}],
                reasons=sorted(set(counts) - {"outside_range", "within_range"}) if values else ["no_valid_daily_observations"],
                assumptions=["prior_same_protocol_local_days_known_before_observation_day"],
                parameter_set_id=VERSION, source_record_ids=sources,
                computed_at=instant(cutoff_time).isoformat(),
                computed_at_semantics="deterministic_as_of_projection_timestamp_report_created_at_records_execution")
        metrics[metric] = checks
    return {"version": VERSION, "parameter_evidence": "simulation_only_initial_product_policy",
            "window": {"start": window_start, "end": stop.isoformat(), "cutoff_time": cutoff_time,
                       "timezone": timezone_name, "closure": "[start,end)"},
            "method": "daily_median_previous_local_days_median_plus_minus_scaled_mad",
            "calibration": {"normal_consistency_mad_scale": 1.4826, "physiology_clock_bin_minutes": CLOCK_BIN_MINUTES,
                            "max_repeat_gap_local_days": MAX_REPEAT_GAP_DAYS, "zero_mad": "not_assessable",
                            "minimum_possible_reading": 0},
            "metrics": metrics, "signals": _signals(current), "daily_facts": all_facts}
