"""Actual Repository revisions for the measured-sleep condition counterexample."""
from __future__ import annotations

from datetime import datetime, timedelta

from tests.integration.test_multi_period_boundaries import revision

CUTOFF = "2026-11-29T23:00:00+08:00"
SOURCE = "合成夜间手表"
NIGHT_METRICS = {
    "respiratory_rate_bpm": (12, 20, "count/min"),
    "oxygen_saturation_fraction": (0.98, 0.90, "fraction"),
    "sleeping_wrist_temperature_c": (35, 37, "degC"),
}


def condition_records(repo, *, metrics=None, coverage=True, record_id_start=0):
    """No precomputed sleep flags: only raw sleep/sample source revisions."""
    identity = record_id_start
    refs = {}
    for offset, inside_n, outside_n in ((0, 1, 1), (7, 2, 1), (14, 1, 2)):
        day = datetime.fromisoformat("2026-11-09T00:00:00+08:00") + timedelta(days=offset)
        identity += 1
        revision(repo, identity, "sleep_stage", "asleepcore", day.replace(hour=7).isoformat(),
            start=(day - timedelta(hours=1)).isoformat(), unit="category", source=SOURCE)
        for metric in metrics or NIGHT_METRICS:
            inside, outside, unit = NIGHT_METRICS[metric]
            for matched, count, value, hour in ((True, inside_n, inside, 1), (False, outside_n, outside, 10)):
                for j in range(count):
                    identity += 1
                    revision(repo, identity, metric, value, day.replace(hour=hour + j).isoformat(), unit=unit, source=SOURCE)
                    refs[f"health_sample:{identity}"] = {"metric": metric, "inside": matched, "value": value}
    if coverage:
        for day, value in ((27, 60), (28, 61), (29, 99)):
            identity += 1
            revision(repo, identity, "resting_heart_rate_bpm", value,
                f"2026-11-{day}T08:00:00+08:00", source=SOURCE)
    repo.conn.commit()
    return refs
