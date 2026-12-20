"""The ordinary report reuses the body's real Workout/heart-rate projection."""
from contextlib import closing

from healthzip.analytics.body_metrics import analyze_body_metric
from healthzip.db.repository import Repository
from healthzip.importers.incremental import import_json_payload
from healthzip.workflows.multi_period import build_multi_period
from tests.synthetic_arrival import fixture_sql

CUTOFF = "2026-11-22T23:00:00+08:00"


def test_report_retains_workout_heart_samples_and_explicit_context_without_relabelling_all_hr(tmp_path):
    with closing(Repository(tmp_path / "workout-heart.sqlite3")) as repo:
        samples = [{"id": label, "type": "HKQuantityTypeIdentifierHeartRate", "value": value,
            "unit": "count/min", "start": f"2026-11-20T{at}:00+08:00", "end": f"2026-11-20T{at}:00+08:00",
            "sourceName": "Synthetic HR watch", "device": "synthetic-watch", "sourceVersion": "1",
            "protocol_id": "synthetic-hr-v1", **({"activity_context": "workout"} if label == "explicit" else {})}
            for label, at, value in (("outside", "10:00", 70), ("start", "18:00", 110),
                ("inside", "18:30", 130), ("end", "19:00", 90), ("explicit", "20:00", 120))]
        payload = {"samples": samples, "workouts": [{"id": "synthetic-walking-session", "activityType": "Walking",
            "sourceName": "Synthetic phone workout", "start": "2026-11-20T18:00:00+08:00",
            "end": "2026-11-20T19:00:00+08:00"}]}
        imported = import_json_payload(payload, repo, source_name="synthetic-workout-exporter", source_kind="canonical")
        assert imported.status == "completed" and imported.invalid == 0
        fixture_sql(repo.conn, "UPDATE source_revision SET available_at='2026-11-20T21:00:00+08:00'")
        repo.conn.commit()
        detail = analyze_body_metric(repo, "workout_heart_rate_bpm", window_start="2026-11-01T00:00:00+08:00",
            window_end=CUTOFF, cutoff_time=CUTOFF)
        report = build_multi_period(repo, {"cutoff_time": CUTOFF, "timezone": "Asia/Shanghai"}, period="month")
        workout_series = [s for s in report["body"] if s["metric"] == "workout_heart_rate_bpm"]
        all_series = [s for s in report["body"] if s["metric"] == "heart_rate_bpm"]
        observed = [o for s in workout_series for p in s["points"] for o in p["observations"]]
        detail_observed = [o for s in detail["value"]["streams"] for p in s["points"] for o in p["observations"]]
        assert observed == detail_observed
        assert {o["value"] for o in observed} == {110, 120, 130}
        assert len([o for s in all_series for p in s["points"] for o in p["observations"]]) == 5
        assert all(r["canonical_type"] == "heart_rate_bpm" for r in report["raw_body_records"])
        assert report["raw_workout_records"]
        assert all(o["workout_ids"] for o in observed if o["value"] != 120)
        assert not next(o for o in observed if o["value"] == 120)["workout_ids"]
        # A later-visible Workout is not available to the earlier report; an
        # explicit source activity context remains valid on its own.
        fixture_sql(repo.conn, "UPDATE source_revision SET available_at='2026-11-23T09:00:00+08:00' WHERE table_name='workout'")
        repo.conn.commit()
        earlier = build_multi_period(repo, {"cutoff_time": CUTOFF, "timezone": "Asia/Shanghai"}, period="month")
        early_workout = next(s for s in earlier["body"] if s["metric"] == "workout_heart_rate_bpm")
        assert {o["value"] for p in early_workout["points"] for o in p["observations"]} == {120}
