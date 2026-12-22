"""Coverage, inventory and per-feature readiness calculations."""

from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta
from typing import Any, Iterable, Optional

from healthzip.config import Thresholds
from healthzip.db.publication import published_read
from healthzip.db.repository import Repository
from healthzip.db.temporal_schema import current_source_rows
from healthzip.training import TrainingService


def _date_span(values: Iterable[str]) -> tuple[Optional[str], Optional[str], int]:
    clean = sorted({v[:10] for v in values if v})
    if not clean:
        return None, None, 0
    try:
        span = (date.fromisoformat(clean[-1]) - date.fromisoformat(clean[0])).days
    except ValueError:
        span = 0
    return clean[0], clean[-1], span


def inventory(repo: Repository) -> dict[str, Any]:
    """Batch receipts can change without a fact change. Read both in one snapshot."""
    with published_read(repo):
        groups = defaultdict(list)
        for row in current_source_rows(repo, "health_sample"):
            groups[row["canonical_type"], row["raw_type"]].append(row)
        samples = []
        for kind, raw in sorted(groups, key=lambda key: (key[0] or "", key[1] or "")):
            rows = groups[kind, raw]
            days = {r["local_date"] for r in rows if r["local_date"]}
            sources = {r["source_name"] for r in rows if r["source_name"] is not None}
            samples.append(dict(canonical_type=kind, raw_type=raw, n=len(rows),
                                first_date=min(days, default=None), last_date=max(days, default=None),
                                observed_days=len(days), source_count=len(sources)))
        dates = defaultdict(list)
        for row in current_source_rows(repo, "workout"):
            dates[row["activity_type"]].append(row["local_date"])
        workouts = {}
        for activity, days in dates.items():
            valid = [day for day in days if day]
            workouts[activity] = dict(activity_type=activity, n=len(days),
                                      first_date=min(valid, default=None), last_date=max(valid, default=None))
        external = {
            "strength_set": len(TrainingService(repo, initialize=False)._current_sets(for_coverage=True)),
            "nutrition_day": repo.one("SELECT count(*) FROM nutrition_day WHERE record_status='active'")[0],
            "body_measurement": len(current_source_rows(repo, "body_measurement")),
            "subjective_log": len(current_source_rows(repo, "subjective_log")),
            "cycle_event": repo.one("SELECT count(*) FROM cycle_event WHERE record_status='active'")[0],
        }
        batches = [dict(r) for r in repo.rows("SELECT * FROM import_batch ORDER BY id")]
    return dict(sample_types=samples, workouts=workouts, external=external, batches=batches)


def _days(rows, field, as_of, window_days):
    """An explicit quality date includes that whole recorded local day."""
    if not as_of:
        return rows
    end = date.fromisoformat(as_of[:10])
    start = end - timedelta(days=window_days - 1) if window_days else date.min
    lower, upper = start.isoformat(), end.isoformat()
    return [r for r in rows if r[field] and lower <= r[field] <= upper]


def sample_coverage(
    repo: Repository,
    canonical_type: str,
    window_days: Optional[int] = None,
    as_of: Optional[str] = None,
) -> dict[str, Any]:
    with published_read(repo):
        rows = current_source_rows(repo, "health_sample", canonical_types=[canonical_type])
    selected = _days(rows, "local_date", as_of, window_days)
    selected.sort(key=lambda r: r["local_date"] or "")
    return _coverage(canonical_type, selected)


def _coverage(canonical_type, rows):
    dates = [r["local_date"] for r in rows if r["local_date"]]
    first, last, span = _date_span(dates)
    return {
        "canonical_type": canonical_type,
        "valid_samples": sum(
            1 for r in rows if r["normalized_value"] is not None or r["category_value"] is not None
        ),
        "sample_count": len(rows),
        "first_date": first,
        "last_date": last,
        "time_span_days": span,
        "observed_days": len(set(dates)),
        "source_count": len({r["source_name"] for r in rows if r["source_name"]}),
        "rows": rows,
    }


def readiness(
    repo: Repository,
    thresholds: Optional[Thresholds] = None,
    window_days: int = 30,
    as_of: Optional[str] = None,
) -> dict[str, dict[str, Any]]:
    t = thresholds or Thresholds()
    out: dict[str, dict[str, Any]] = {}
    kinds = ("resting_heart_rate_bpm", "hrv_sdnn_ms", "sleep_stage", "vo2_max_ml_kg_min", "body_mass_kg")
    with published_read(repo):
        samples = current_source_rows(repo, "health_sample", canonical_types=kinds if as_of else None)
        external = current_source_rows(repo, "body_measurement", canonical_types=["body_mass_kg"])
        workouts = _days(current_source_rows(repo, "workout"), "local_date", as_of, window_days)
        training = TrainingService(repo, initialize=False)._current_sets(for_coverage=True)
        sets = _days(training, "set_date", as_of, window_days)
        nutrition = _days(repo.rows("SELECT day,log_status FROM nutrition_day WHERE record_status='active'"),
                          "day", as_of, window_days)
    external_weight = [r for r in _days(external, "local_date", as_of, window_days) if r["value"] is not None]
    # The implicit reference date historically applies only to health samples.
    if as_of is None:
        as_of = max((r["local_date"] for r in samples if r["local_date"]), default=None)
    grouped = defaultdict(list)
    for row in _days(samples, "local_date", as_of, window_days):
        grouped[row["canonical_type"]].append(row)
    rhr, hrv, sleep, vo2, weight = (_coverage(k, grouped[k]) for k in kinds)

    def state(count: int, provisional: int, usable: int, present: bool = True) -> str:
        if not present:
            return "not_imported"
        if count >= usable:
            return "usable"
        if count >= provisional:
            return "provisional"
        return "insufficient"

    for key, stats, minimum, usable, missing in (
        ("resting_heart_rate", rhr, t.rhr_provisional_days, t.rhr_usable_days, "需要至少 7 个有效日期"),
        ("hrv_sdnn", hrv, t.hrv_provisional_days, t.hrv_usable_days, "HRV 样本稀疏，暂不评价恢复趋势"),
    ):
        out[key] = {
            **{k: stats[k] for k in ("valid_samples", "observed_days", "first_date", "last_date", "source_count")},
            "status": state(stats["observed_days"], minimum, usable, stats["sample_count"] > 0),
            "missing": missing if stats["observed_days"] < minimum else None,
        }
    # Count distinct local dates containing a sleep interval as a conservative night count.
    out["sleep"] = {
        "valid_samples": sleep["valid_samples"],
        "observed_nights": sleep["observed_days"],
        "first_date": sleep["first_date"],
        "last_date": sleep["last_date"],
        "status": state(
            sleep["observed_days"],
            t.sleep_provisional_nights,
            t.sleep_usable_nights,
            sleep["sample_count"] > 0,
        ),
        "missing": "只显示已有夜晚；缺失夜晚不代表零睡眠"
        if sleep["observed_days"] < t.sleep_provisional_nights
        else None,
    }
    out["vo2_max"] = {
        "valid_samples": vo2["valid_samples"],
        "observed_days": vo2["observed_days"],
        "first_date": vo2["first_date"],
        "last_date": vo2["last_date"],
        "status": state(vo2["valid_samples"], 1, t.vo2_usable_points, vo2["sample_count"] > 0),
        "missing": "暂无足够估计点" if vo2["valid_samples"] < t.vo2_usable_points else None,
    }
    weight_days = {row["local_date"] for row in weight["rows"] if row["local_date"]} | {
        row["local_date"] for row in external_weight if row["local_date"]
    }
    weight_first, weight_last, weight_span = _date_span(weight_days)
    weight_valid = weight["valid_samples"] + len(external_weight)
    out["body_mass"] = {
        "valid_samples": weight_valid,
        "observed_days": len(weight_days),
        "time_span_days": weight_span,
        "first_date": weight_first,
        "last_date": weight_last,
        "status": "usable"
        if weight_valid >= t.weight_usable_points and weight_span >= t.weight_usable_span_days
        else (
            "provisional"
            if weight_valid >= t.weight_provisional_points
            else ("insufficient" if weight["sample_count"] or external_weight else "not_imported")
        ),
        "missing": "目前只能显示称重记录，不能判断趋势"
        if weight_valid < t.weight_provisional_points
        else None,
    }
    days = {r["local_date"] for r in workouts if r["local_date"]}
    w = dict(n=len(workouts), days=len(days), first_date=min(days, default=None), last_date=max(days, default=None))
    out["workouts"] = {
        **w,
        "status": "usable"
        if w["days"] and w["days"] >= 14
        else ("provisional" if w["n"] else "not_imported"),
        "missing": None if w["n"] else "尚未导入训练会话",
    }
    # Preserve the historical non-null exercise/equipment/variation denominator.
    keys = ((r["exercise_name"], r["equipment"], r["variation"]) for r in sets)
    exposures = {key for key in keys if None not in key}
    out["strength"] = {
        "valid_samples": len(sets),
        "exposures": len(exposures),
        "status": state(len(exposures), 0, t.strength_usable_exposures, bool(sets)),
        "missing": "需要导入更多同动作 / 器械记录" if len(exposures) < t.strength_usable_exposures else None,
    }
    complete = sum(r["log_status"] == "complete" for r in nutrition)
    out["nutrition"] = {
        "days": len(nutrition),
        "complete_days": complete,
        "status": state(complete, 0, t.nutrition_usable_complete_days, bool(nutrition)),
        "missing": "请标记完整记录日；部分记录不能断言全天摄入不足"
        if complete < t.nutrition_usable_complete_days
        else None,
    }
    if as_of:
        for value in out.values():
            last = value.get("last_date") or value.get("last_observed_at")
            if last:
                value["status"] = freshness_state(value["status"], last, as_of, window_days)
    return out


def freshness_state(
    status: str, last_observed: Optional[str], as_of: Optional[str], stale_after_days: int = 30
) -> str:
    """Mark an otherwise usable historical signal stale only when a reference date is explicit."""
    if not last_observed or not as_of:
        return status
    try:
        age = (date.fromisoformat(as_of[:10]) - date.fromisoformat(last_observed[:10])).days
    except ValueError:
        return status
    return "stale" if age > stale_after_days and status in {"usable", "provisional"} else status
