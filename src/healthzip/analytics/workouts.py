"""Current Workout inventory, with local calendar grouping and recorded units.

This view is descriptive: it does not combine Workout energy with health_sample
energy or estimate true expenditure. Only current active records participate.
"""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from healthzip.db.apple_intervals import visible_intervals
from healthzip.db.apple_measurements import reviews, statistic_decision
from healthzip.db.apple_workouts import eligible_energy_statistic, energy_review
from healthzip.normalize import normalize_value, parse_number
from healthzip.science.contracts import Window, canonical_hash, finite, instant

ENERGY_TYPE = "HKQuantityTypeIdentifierActiveEnergyBurned"
ACTIVITY_PROGRESS_VERSION = "workout-progress-1.2.0"
_PROGRESS_MODALITIES = ("running", "swimming", "elliptical")
ACTIVITY_NAMES = {
    "AmericanFootball": "美式橄榄球", "Archery": "射箭", "AustralianFootball": "澳式足球",
    "Badminton": "羽毛球", "Barre": "芭蕾塑形", "Baseball": "棒球", "Basketball": "篮球",
    "Bowling": "保龄球", "Boxing": "拳击", "Climbing": "攀岩", "CoreTraining": "核心训练",
    "Cricket": "板球", "CrossCountrySkiing": "越野滑雪", "CrossTraining": "交叉训练",
    "Curling": "冰壶", "Cycling": "骑行", "Dance": "舞蹈", "DanceInspiredTraining": "舞蹈训练",
    "DiscSports": "飞盘", "DownhillSkiing": "高山滑雪", "Elliptical": "椭圆机",
    "EquestrianSports": "马术", "Fencing": "击剑", "Fishing": "钓鱼", "FitnessGaming": "健身游戏",
    "Flexibility": "柔韧训练", "FunctionalStrengthTraining": "功能性力量训练", "Golf": "高尔夫",
    "Gymnastics": "体操", "HandCycling": "手摇自行车", "Handball": "手球",
    "HighIntensityIntervalTraining": "高强度间歇训练", "Hiking": "徒步", "Hockey": "曲棍球",
    "Hunting": "狩猎", "JumpRope": "跳绳", "Kickboxing": "自由搏击", "Lacrosse": "长曲棍球",
    "MartialArts": "武术", "MindAndBody": "身心训练", "MixedCardio": "混合有氧训练",
    "MixedMetabolicCardioTraining": "混合有氧训练", "Other": "其他运动", "PaddleSports": "桨类运动",
    "Pickleball": "匹克球", "Pilates": "普拉提", "Play": "休闲活动", "PreparationAndRecovery": "准备与恢复",
    "Racquetball": "美式壁球", "Rowing": "划船", "Rugby": "英式橄榄球", "Running": "跑步",
    "Sailing": "帆船", "SkatingSports": "滑冰", "Snowboarding": "单板滑雪", "SnowSports": "雪上运动",
    "Soccer": "足球", "SocialDance": "交谊舞", "Softball": "垒球", "Squash": "壁球",
    "StairClimbing": "爬楼梯", "Stairs": "楼梯训练", "StepTraining": "踏板训练", "SurfingSports": "冲浪",
    "Swimming": "游泳", "TableTennis": "乒乓球", "TaiChi": "太极", "Tennis": "网球",
    "TrackAndField": "田径", "TraditionalStrengthTraining": "传统力量训练", "Transition": "转换阶段",
    "UnderwaterDiving": "潜水", "Volleyball": "排球", "Walking": "步行", "WaterFitness": "水中健身",
    "WaterPolo": "水球", "WaterSports": "水上运动", "WheelchairRunPace": "轮椅跑步配速",
    "WheelchairWalkPace": "轮椅步行配速", "Wrestling": "摔跤", "Yoga": "瑜伽",
}
_ACTIVITY_NAMES_CASEFOLD = {key.casefold(): value for key, value in ACTIVITY_NAMES.items()}


def activity_name(raw_type):
    if not raw_type:
        return "未记录运动类型"
    name = str(raw_type).removeprefix("HKWorkoutActivityType")
    if name.casefold() in _ACTIVITY_NAMES_CASEFOLD:
        return _ACTIVITY_NAMES_CASEFOLD[name.casefold()]
    # Some incremental sources already supply a Chinese name. Preserve that
    # source description; do not guess an equivalence for unfamiliar types.
    return str(raw_type) if any("\u4e00" <= ch <= "\u9fff" for ch in name) else "未识别运动类型"


def _instant(value):
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        return parsed if parsed.tzinfo is not None else None
    except (AttributeError, TypeError, ValueError):
        return None


def completed_in_window(row, start, end, visible_at):
    """Calendar ownership follows the start. Completion and knowledge follow the cutoff."""
    began, finished = _instant(row.get("start_utc")), _instant(row.get("end_utc"))
    known = _instant(row.get("available_at")) if row.get("available_at") else visible_at
    return (began is not None and finished is not None and known is not None
            and start <= began < end and began <= finished <= visible_at and known <= visible_at)


def _nonnegative(value):
    number = parse_number(value)
    return number if number is not None and number >= 0 else None


def _energy(value, unit):
    number, _, _ = normalize_value(ENERGY_TYPE, value, unit)
    return _nonnegative(number)


def _recorded_energy(workout, statistics):
    if pending := energy_review(workout):
        if pending.get("field") == "active":
            return None, "整场活动能量待核对", "整场附属统计冲突或单位不明，待核对后再汇总"
        return None, "运动能量待核对", "同一运动的总能量或单位有冲突，待核对后再汇总"
    header = _energy(workout["energy_value"], workout["energy_unit"])
    if header is not None:
        return header, "Workout 总能量字段", ""
    start, end = _instant(workout["start_utc"]), _instant(workout["end_utc"])
    whole = [stat for stat in statistics if start is not None and end is not None
             and _instant(stat["statistic_start"]) == start and _instant(stat["statistic_end"]) == end]
    if whole:
        values = [_energy(stat["sum_value"], stat["unit"]) for stat in whole]
        decision, chosen = statistic_decision(workout)
        if decision in ("confirmed", "recorded") and chosen is not None and any(
                v is not None and eligible_energy_statistic(workout, v, whole=True)
                and v == chosen for v in values):
            return chosen, "Workout 整场活动能量统计", ""
        # Repeated identical imports may repeat the same statistic. Accept one
        # unique value, but never add duplicates, subintervals or conflicting sums.
        if all(value is not None for value in values) and len(set(values)) == 1:
            return values[0], "Workout 整场活动能量统计", ""
        return None, "未记录可汇总能量", "整场活动能量统计冲突或数值、单位不明"
    return None, "未记录可汇总能量", "缺少有效总能量或唯一整场活动能量统计"


def workout_inventory(repo, timezone_name="Asia/Shanghai"):
    """Read current active Workouts and their own energy statistics in one query."""
    joined = repo.rows("""SELECT w.*, (SELECT max(revision_id) FROM source_revision
          WHERE table_name='workout' AND record_id=w.id) AS source_revision_id, s.statistic_start, s.statistic_end,
        s.sum_value, s.unit AS statistic_unit
        FROM workout w LEFT JOIN workout_statistic s
          ON s.workout_id=w.id AND s.raw_type=? AND s.record_status=w.record_status
        WHERE w.record_status!='deleted' ORDER BY w.id,s.id""", (ENERGY_TYPE,))
    workouts, stats = {}, defaultdict(list)
    for row in joined:
        item = dict(row)
        workouts[item["id"]] = item
        if item["statistic_start"] is not None or item["sum_value"] is not None:
            stats[item["id"]].append({"statistic_start": item["statistic_start"],
                          "statistic_end": item["statistic_end"],
                          "sum_value": item["sum_value"], "unit": item["statistic_unit"]})
    selected = visible_intervals(workouts.values(), repo.conn, include_pending=True)
    for parent in selected:
        for uid in parent.get("interval_members", {}):
            if uid != parent["id"]:
                stats[parent["id"]].extend(stats[uid])
    return _inventory(selected, stats, timezone_name, repo.path.resolve())


def _inventory(selected, stats, timezone_name, workspace, read_only=False):
    zone = ZoneInfo(timezone_name)
    rows, pending, undated = [], [], 0
    for workout in selected:
        if reason := workout.get("count_exclusion_reason"):
            pending.append({"id": workout["id"], "reason": reason,
                            "source_revision_id": workout["source_revision_id"]})
            continue
        when = _instant(workout["start_utc"])
        if when is None:
            undated += 1
            continue
        energy, energy_source, reason = _recorded_energy(workout, stats[workout["id"]])
        local = when.astimezone(zone)
        rows.append({
            "id": workout["id"], "local_start": local, "local_date": local.date(),
            "source_revision_id": workout["source_revision_id"], "end_utc": workout["end_utc"],
            "activity_name": activity_name(workout.get("activity_type")),
            "raw_activity_type": workout.get("activity_type"),
            "duration_seconds": _nonnegative(workout.get("duration_seconds")),
            "energy_kcal": energy, "energy_source": energy_source, "energy_reason": reason,
            "energy_review": energy_review(workout, workspace=workspace, read_only=read_only),
            "measurement_reviews": reviews(workout, workspace, read_only),
            "device": workout.get("device"), "source_record_id": workout.get("source_record_id"),
            "raw_energy_value": workout.get("energy_value"), "raw_energy_unit": workout.get("energy_unit"),
            "source_name": workout.get("source_name"),
            "suspected_duplicate": bool(workout.get("suspected_duplicate")),
        })
    rows.sort(key=lambda row: (instant(row["local_start"]), row["id"]), reverse=True)
    return {"rows": rows, "pending": pending, "undated_count": undated, "timezone": timezone_name}


def scoped_workout_inventory(repo, timezone_name="Asia/Shanghai", *, period="30d",
                             cutoff_time=None, window_start=None, window_days=30, window_end=None,
                             read_only=False):
    """One cached temporal snapshot for the activity page's cards and history.

    A whole-workout energy statistic is eligible only via its own visible
    ledger revision and the visible parent. Header energy keeps precedence.
    """
    from healthzip.analytics.cache import WORKSPACE_CACHE_SECONDS, cached, revision_identity
    from healthzip.analytics.workspaces import WorkspaceInputsChanged, workspace_window
    from healthzip.db.temporal_schema import samples_as_of

    zone = ZoneInfo(timezone_name)
    cutoff = instant(cutoff_time) if cutoff_time else datetime.now(timezone.utc)
    visible_at = cutoff
    if window_end is not None:
        cutoff = min(cutoff, instant(window_end))
    start, cutoff = workspace_window(cutoff, timezone_name, period=period, window_start=window_start,
                                     window_days=window_days)
    dependencies = [("workout", None), ("workout_statistic", None), ("workout_event", None)]
    workspace = repo.path.resolve()
    arguments = {"read_only": read_only, "timezone": timezone_name, "period": period, "window_start": window_start,
                 "window_days": window_days,
                 "cutoff": cutoff.isoformat() if cutoff_time else cutoff.astimezone(zone).date().isoformat(),
                 "window_end": window_end, "visible_at": visible_at.isoformat() if cutoff_time else None,
                 "cutoff_mode": "explicit" if cutoff_time else "auto"}
    for _ in range(2):
        baseline = revision_identity(repo, dependencies=dependencies)

        def compute():
            selected = (workout_revisions_as_of(repo, cutoff_time=visible_at.isoformat(),
                        window_start=start.isoformat(), window_end=cutoff.isoformat()) if start < cutoff else [])
            stats = defaultdict(list)
            if selected:
                for stat in samples_as_of(repo, visible_at.isoformat(), "workout_statistic",
                                          window_start=start.isoformat(), window_end=cutoff.isoformat()):
                    if stat.get("raw_type") == ENERGY_TYPE:
                        stats[stat["workout_id"]].append(stat)
            completed = (w for w in selected if completed_in_window(w, start, cutoff, visible_at))
            inventory = _inventory(completed, stats, timezone_name, workspace, read_only)
            if revision_identity(repo, dependencies=dependencies) != baseline:
                raise WorkspaceInputsChanged("workout_inputs_changed")
            return {**inventory,
                    "workspace_scope": {"window_start": start.isoformat(), "window_end": cutoff.isoformat(),
                        "cutoff_time": visible_at.isoformat(), "timezone": timezone_name, "period": period,
                        "scope_version": "workout-page-2.7.0", "source": "latest_visible_workout_revision",
                        "limitations": ["能量优先采用运动本身的记录。缺失时只采用当时已可见且无冲突的整场活动能量统计。"]}}

        try:
            value = cached(repo, "workout-page-2.7.0", arguments, compute, dependencies=dependencies,
                           max_age_seconds=None if cutoff_time else WORKSPACE_CACHE_SECONDS)
        except WorkspaceInputsChanged:
            continue
        if revision_identity(repo, dependencies=dependencies) == baseline:
            return value
    raise WorkspaceInputsChanged("workout_inputs_changed_retry_later")


def _recorded_text(value):
    if type(value) not in (str, int, float, bool):
        return None
    value = str(value).strip()
    return value if value.lower() not in {"", "unknown", "unspecified", "unresolved", "none", "n/a"} else None


def _recorded_conditions(row):
    try:
        raw = json.loads(row.get("metadata_json") or "{}")
    except (TypeError, ValueError):
        return {}
    if not isinstance(raw, dict):
        return {}
    values = defaultdict(set)
    incremental = raw.get("raw")
    for scope in (raw, incremental, incremental.get("metadata") if isinstance(incremental, dict) else None):
        if not isinstance(scope, dict):
            continue
        for key, value in scope.items():
            if (text := _recorded_text(value)) is not None:
                values[key].add(text)
        items = scope.get("MetadataEntry")
        if isinstance(items, list):
            for item in items:
                if isinstance(item, dict) and isinstance(item.get("key"), str):
                    if (text := _recorded_text(item.get("value"))) is not None:
                        values[item["key"]].add(text)
    return {key: next(iter(options)) for key, options in values.items() if len(options) == 1}


def _distance_m(value, unit):
    value = finite(value)
    if value is None or value <= 0 or not isinstance(unit, str):
        return None
    unit = unit.strip().lower()
    measure, _, _ = normalize_value("HKQuantityTypeIdentifierDistanceWalkingRunning", value, unit)
    if measure is None and unit in {"mi", "yd", "ft"}:
        measure = value * {"mi": 1609.344, "yd": 0.9144, "ft": 0.3048}[unit]
    return finite(measure)


def _workout_protocol(modality, meta):
    method = meta.get("measurement_protocol")
    if modality == "running":
        indoor = (meta.get("HKIndoorWorkout") or meta.get("HKMetadataKeyIndoorWorkout") or "").lower()
        environment = meta.get("running_environment") or {
            "1": "indoor", "true": "indoor", "0": "outdoor", "false": "outdoor",
        }.get(indoor)
        return {"environment": environment, "course_id": meta.get("course_id"),
                "measurement_protocol": method, "machine_id": meta.get("machine_id")}
    if modality == "swimming":
        raw_location = (meta.get("swimming_location") or meta.get("HKSwimmingLocationType")
                        or meta.get("HKMetadataKeySwimmingLocationType") or "").lower()
        location = {"1": "pool", "2": "open_water", "pool": "pool", "openwater": "open_water",
                    "open_water": "open_water"}.get(raw_location)
        lap_parts = (meta.get("HKLapLength") or meta.get("HKMetadataKeyLapLength") or "").split(maxsplit=1)
        lap_length = (_distance_m(*lap_parts) if len(lap_parts) == 2 else
                      _distance_m(meta.get("pool_length"), meta.get("pool_length_unit")))
        return {"swimming_location": location, "pool_length_m": lap_length if location == "pool" else None,
                "stroke": meta.get("swimming_stroke") or meta.get("HKSwimmingStrokeStyle"),
                "environment": meta.get("swimming_environment"), "measurement_protocol": method}
    return {"machine_id": meta.get("machine_id"), "measurement_protocol": method}


def _workout_observation(row, modality):
    protocol = _workout_protocol(modality, _recorded_conditions(row)) if modality in _PROGRESS_MODALITIES else {}
    duration = finite(row.get("duration_seconds"))
    duration = duration if duration is not None and duration > 0 else None
    raw_distance, unit = row.get("distance_value"), row.get("distance_unit")
    distance = _distance_m(raw_distance, unit)
    if type(raw_distance) is float and finite(raw_distance) is None:
        raw_distance = repr(raw_distance)
    speed = finite(distance / duration) if distance and duration and modality == "running" else None
    pace_unit = {"running": "s/km", "swimming": "s/100m"}.get(modality)
    pace = finite(duration / distance * (100 if modality == "swimming" else 1000)) if distance and duration and pace_unit else None
    source, device = _recorded_text(row.get("source_name")), _recorded_text(row.get("device"))
    reasons = []
    if not source or not device:
        reasons.append("workout_measurement_source_or_device_unknown")
    if duration is None:
        reasons.append("workout_duration_missing_or_invalid")
    if distance is None:
        reasons.append("workout_distance_missing_or_unit_unverified")
    if modality == "running" and not protocol["environment"]:
        reasons.append("running_environment_unknown")
    if modality == "swimming":
        if not protocol["swimming_location"]:
            reasons.append("swimming_location_unknown")
        elif protocol["swimming_location"] == "pool" and not protocol["pool_length_m"]:
            reasons.append("pool_length_unknown")
        if not protocol["stroke"] or (protocol["swimming_location"] == "open_water" and not protocol["environment"]):
            reasons.append("swimming_stroke_or_environment_unknown")
    if modality == "elliptical" and not protocol["machine_id"]:
        reasons.append("elliptical_machine_unknown")
    return {"record_id": f"workout:{row['id']}", "source_revision_id": row["source_revision_id"],
            "source_record_id": row.get("source_record_id"), "source_name": source,
            "source_version": row.get("source_version"), "device": device,
            "start_utc": row["start_utc"], "end_utc": row["end_utc"], "available_at": row["available_at"],
            "temporal_provenance": row["temporal_provenance"], "activity_type": row["activity_type"],
            "duration_seconds": duration, "raw_distance_value": raw_distance,
            "pending_measurements": [r["field"] for r in reviews(row, None, read_only=True)],
            "raw_distance_unit": unit, "distance_m": distance,
            "pace": pace, "pace_unit": pace_unit, "speed_m_s": speed, "protocol": protocol,
            "quality": "partial" if reasons else "recorded", "reason_codes": reasons}


def _activity_series(modality, observations):
    groups = defaultdict(list)
    for obs in observations:
        protocol = obs["protocol"]
        if not obs["source_name"] or not obs["device"]:
            continue
        source = (obs["activity_type"], obs["source_name"], obs["source_version"], obs["device"],
                  canonical_hash(protocol))
        values = {"duration_seconds": (obs["duration_seconds"], "s")}
        has_conditions = (not ({"running_environment_unknown", "swimming_location_unknown",
                                "pool_length_unknown", "swimming_stroke_or_environment_unknown",
                                "elliptical_machine_unknown"} & set(obs["reason_codes"])))
        if has_conditions:
            values["distance_m"] = (obs["distance_m"], "m")
            values["pace"] = (obs["pace"], obs["pace_unit"])
            values["speed_m_s"] = (obs["speed_m_s"], "m/s")
        for endpoint, (value, unit) in values.items():
            if value is not None and (has_conditions or modality == "elliptical"):
                distance_unit = obs["raw_distance_unit"] if endpoint != "duration_seconds" else None
                groups[(source, endpoint, unit, distance_unit)].append({
                    "record_id": obs["record_id"], "started_at": obs["start_utc"],
                    "value": value, "source_revision_id": obs["source_revision_id"]})
    series = []
    for identity, points in groups.items():
        source, endpoint, unit, recorded_unit = identity
        intervals = [(instant(later["started_at"]) - instant(prior["started_at"])).total_seconds()
                     for prior, later in zip(points, points[1:])]
        series.append({"series_id": canonical_hash([ACTIVITY_PROGRESS_VERSION, modality, identity]),
                       "endpoint": endpoint, "unit": unit, "recorded_distance_unit": recorded_unit,
                       "source_name": source[1], "source_version": source[2], "device": source[3],
                       "observations": points, "session_intervals_seconds": intervals,
                       "first_to_last_difference": finite(points[-1]["value"] - points[0]["value"])
                       if len(points) > 1 else None, "interpretation": "descriptive_same_recorded_conditions"})
    return series


def workout_revisions_as_of(repo, *, cutoff_time, window_start, window_end):
    """Read the latest visible Workout revisions overlapping the requested window."""
    from healthzip.db.temporal_schema import samples_as_of

    return samples_as_of(repo, cutoff_time, "workout", window_start=window_start,
                         window_end=window_end, include_revision_ids=True, include_pending=True)


def _completed_workouts(revisions, window, *, source_filter, modalities=None):
    start, end, visible_at = instant(window.start), instant(window.end), instant(window.cutoff_time)
    completed, exclusions = [], []
    for row in revisions:
        modality = str(row.get("activity_type") or "").removeprefix("HKWorkoutActivityType").lower()
        if source_filter and row.get("source_name") not in source_filter:
            continue
        if modalities is not None and modality not in modalities:
            continue
        if not completed_in_window(row, start, end, visible_at):
            exclusions.append({"record_id": f"workout:{row['id']}", "reason": "workout_not_complete_in_window"})
            continue
        observation = _workout_observation(row, modality)
        if reason := row.get("count_exclusion_reason"):
            observation.update(count_exclusion_reason=reason, quality="partial", pace=None,
                               pace_unit=None, speed_m_s=None)
            observation["reason_codes"].append(reason)
            exclusions.append({"record_id": observation["record_id"], "reason": reason})
        completed.append((modality, observation))
    completed.sort(key=lambda pair: (pair[0], instant(pair[1]["start_utc"]), instant(pair[1]["end_utc"])))
    return completed, exclusions


def calendar_workouts(repo, *, cutoff_time, window_start, window_end, source_filter=(), revisions=None):
    """Assign each completed source record to its start window with its count status."""
    window = Window(window_start, window_end, cutoff_time)
    if revisions is None:
        revisions = workout_revisions_as_of(repo, cutoff_time=cutoff_time, window_start=window_start, window_end=window_end)
    completed, _ = _completed_workouts(revisions, window, source_filter=source_filter)
    return [item for _, item in completed]


def build_activity_profiles(repo, *, cutoff_time, window_start, window_end, source_filter=(), revisions=None):
    """Project visible main Workout revisions into modality-specific facts."""
    window = Window(window_start, window_end, cutoff_time)
    if revisions is None:
        revisions = workout_revisions_as_of(repo, cutoff_time=cutoff_time, window_start=window_start, window_end=window_end)
    completed, exclusions = _completed_workouts(revisions, window, source_filter=source_filter,
                                               modalities=_PROGRESS_MODALITIES)
    groups = defaultdict(list)
    for modality, observation in completed:
        if not observation.get("count_exclusion_reason"):
            groups[modality].append(observation)
    limitations = ["main_workout_revision_only", "recorded_not_tested_capacity", "no_cross_modality_load"]
    profiles = []
    for modality in _PROGRESS_MODALITIES:
        observations = groups[modality]
        series = _activity_series(modality, observations)
        profile = {"modality": modality, "cutoff_time": cutoff_time, "window_start": window_start,
                   "window_end": window_end, "algorithm_version": ACTIVITY_PROGRESS_VERSION,
                   "observations": observations, "series": series, "sample_count": len(observations),
                   "quality": "descriptive" if any(len(s["observations"]) > 1 for s in series) else "insufficient_comparable_workouts",
                   "limitations": limitations}
        profiles.append({**profile, "fact_id": canonical_hash(profile)})
    return {"profiles": profiles, "coverage": {"eligible_workouts": sum(map(len, groups.values())),
                                                "excluded_workouts": len(exclusions)},
            "exclusions": exclusions}


def _duration_totals(rows):
    durations = [row["duration_seconds"] for row in rows if row["duration_seconds"] is not None]
    return {"workout_count": len(rows), "duration_seconds": sum(durations) if durations else None,
            "missing_duration_count": len(rows) - len(durations)}


def _totals(rows):
    energies = [row["energy_kcal"] for row in rows if row["energy_kcal"] is not None]
    return {**_duration_totals(rows),
            "energy_kcal": sum(energies) if energies else None,
            "missing_energy_count": len(rows) - len(energies),
            "suspected_duplicate_count": sum(row["suspected_duplicate"] for row in rows)}


def _period(day, period):
    if period == "week":
        start = day - timedelta(days=day.weekday())
        iso = day.isocalendar()
        return start, start + timedelta(days=6), f"{iso[0]}年第{iso[1]:02d}周"
    if period == "month":
        start = day.replace(day=1)
        following = date(day.year + (day.month == 12), day.month % 12 + 1, 1)
        return start, following - timedelta(days=1), f"{day.year}年{day.month:02d}月"
    if period == "year":
        return date(day.year, 1, 1), date(day.year, 12, 31), f"{day.year}年"
    raise ValueError("unsupported_workout_period")


def summarize_workouts(rows, period, start_date, end_date):
    """Group by inclusive local start date; empty or missing values stay unknown."""
    if period not in {"week", "month", "year"}:
        raise ValueError("unsupported_workout_period")
    if start_date > end_date:
        raise ValueError("workout_date_range_reversed")
    selected = [row for row in rows if start_date <= row["local_date"] <= end_date]
    groups = defaultdict(list)
    for row in selected:
        groups[_period(row["local_date"], period)].append(row)
    periods = []
    for (first, last, label), group in sorted(groups.items()):
        periods.append({"period_start": first, "period_end": last, "period_label": label,
                        "selected_start": max(first, start_date), "selected_end": min(last, end_date),
                        "partial_period": first < start_date or last > end_date, **_totals(group)})
    return {"rows": selected, "periods": periods, "totals": _totals(selected),
            "start_date": start_date, "end_date": end_date, "period": period}


def duration_summary(rows):
    totals = _duration_totals(rows)
    seconds = totals["duration_seconds"]
    missing = totals["missing_duration_count"]
    pending = sum("duration" in r["pending_measurements"] for r in rows)
    known = len(rows) - missing
    limits = [f"时长不完整，已知 {known} 场、未知 {missing} 场（其中 {pending} 场待核）。"] if missing else []
    return {"sessions": len(rows), "source_ids": [r["record_id"] for r in rows],
            "source_revision_ids": [r["source_revision_id"] for r in rows],
            "duration_source_ids": [r["record_id"] for r in rows if r["duration_seconds"] is not None],
            "duration_minutes": seconds / 60 if seconds is not None else None,
            "known_duration_count": known, "missing_duration_count": missing, "pending_duration_count": pending,
            "quality_state": "partial" if missing else "provisional", "limitations": limits}


def duration_periods(rows, timezone_name, *, weekly):
    """Keep all original references and the actual duration contributors distinct."""
    zone = ZoneInfo(timezone_name)
    groups = defaultdict(list)
    for row in rows:
        day = instant(row["start_utc"]).astimezone(zone).date()
        first, last = _period(day, "week")[:2] if weekly else (day, day)
        groups[first, last].append(row)
    result = []
    for (first, last), group in sorted(groups.items()):
        distances = [r["distance_m"] for r in group if r["distance_m"] is not None]
        result.append({"week" if weekly else "date": str(first),
                       "period_start": str(first), "period_end": str(last), "timezone": timezone_name,
                       **duration_summary(group), "distance_m": sum(distances) if distances else None,
                       "missing_distance_count": len(group) - len(distances),
                       "types": dict(Counter(r["activity_type"] for r in group))})
    return result
