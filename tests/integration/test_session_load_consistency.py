"""Whole-session observations must have one meaning in all strength views."""

from contextlib import closing
from datetime import datetime, timedelta, timezone

import pytest

from healthzip.analytics.p1 import strength_quality
from healthzip.analytics.v13 import analysis_window, snapshot
from healthzip.db.repository import Repository
from healthzip.science.state import state_metric
from healthzip.training import TrainingService


@pytest.mark.parametrize("score,scale,protocol,seconds,minutes,au", [
    (9, "borg6_20", "user_elapsed_including_rest", 3600, 60, None),
    (9, "rir_rpe10", "elapsed_including_set_rest", 3600, 60, None),
    (0, "cr10", "user_elapsed_including_rest", 3600, 60, 0),
    (8, "Foster_modified_CR10", "user_elapsed_including_rest", 3300, 55, 440),
    (8, "cr10", "elapsed_including_set_rest", 3300, None, None),
    (8, "cr10", "event_elapsed_including_rest", None, 60, 480),
    (8, "cr10", "unknown", 3600, None, None),
])
def test_session_measurement_across_summary_series_and_metric(tmp_path, score, scale, protocol, seconds, minutes, au):
    with closing(Repository(tmp_path / "ratings.sqlite")) as repo:
        svc = TrainingService(repo)
        end = (datetime.now(timezone.utc) - timedelta(days=2)).replace(microsecond=0)
        start = end - timedelta(hours=1)
        svc.start_session("Push", session_id="s", started_at=start.isoformat())
        move = svc.add_exercise("s", "psa.ex.barbell_bench_press", {})
        svc.add_set(move["id"], {"completion_state": "completed", "reps": 8,
            "ended_at": (start + timedelta(minutes=15)).isoformat(), "load_value": 60, "load_unit": "kg"})
        svc.end_session("s", ended_at=end.isoformat(), session_rpe=score, rpe_scale=scale,
                        duration_seconds=seconds, duration_protocol=protocol,
                        rpe_collected_at=(end + timedelta(minutes=10)).isoformat())
        window = analysis_window(window_days=7)
        records, context = snapshot(repo, window.cutoff_time)
        item, = state_metric("LOAD-SRPE-AU", records, window, context)["value"]
        assert (item["session_rpe"], item["recorded_scale"], item["duration_minutes"], item["AU"]) == (
            score, scale, minutes, au)
        quality = strength_quality(repo)
        for row in (quality["sessions"][0], quality["series"][0]["points"][0]):
            assert (row["session_rpe"], row["session_rpe_scale"], row["duration_minutes"],
                    row["session_rpe_load"]) == (score, scale, minutes, au)
            assert row["load_reasons"] == item["reason_codes"]


def test_rating_after_cutoff_does_not_hide_the_independent_duration():
    end = datetime.now(timezone.utc) - timedelta(hours=2)
    window = analysis_window(window_days=3, cutoff_time=(end + timedelta(minutes=10)).isoformat())
    session = dict(session_id="s", started_at=(end - timedelta(hours=1)).isoformat(), ended_at=end.isoformat(),
                   available_at=end.isoformat(), duration_protocol="event_elapsed_including_rest",
                   session_rpe=8, srpe_protocol="cr10", session_rpe_scale="cr10",
                   srpe_collected_at=(end + timedelta(minutes=20)).isoformat())
    row, = state_metric("LOAD-SRPE-AU", [], window, {"sessions": [session]})["value"]
    assert row["duration_minutes"] == 60 and row["session_rpe"] is None and row["AU"] is None
    assert "session_rating_after_cutoff" in row["reason_codes"]


@pytest.mark.parametrize("fmt", ["csv", "json"])
def test_session_conflict_masks_load_only_while_visible(tmp_path, fmt):
    from healthzip.training.exchange import export_training, import_training, preview_import
    from healthzip.training.workbench import execute_command

    with closing(Repository(tmp_path / "source.db")) as source, closing(Repository(tmp_path / "pc.db")) as pc:
        a, b = TrainingService(source), TrainingService(pc)

        def receive(name):
            bundle = export_training(source, tmp_path / f"{name}.{fmt}")
            return import_training(pc, bundle, preview=preview_import(bundle, repo=pc))

        def check(window, disputed):
            rows, context = snapshot(pc, window.cutoff_time)
            parent, = b.sessions_as_of(cutoff_time=window.cutoff_time)
            assert bool(parent.get("conflicted")) is disputed
            for metric, key, expected in (("LOAD-SRPE", "session_rpe", 8),
                                          ("LOAD-DURATION", "duration_minutes", 60),
                                          ("LOAD-SRPE-AU", "AU", 480)):
                item, = state_metric(metric, rows, window, context)["value"]
                assert item[key] == (None if disputed else expected)
                assert ("unresolved_session_conflict" in item["reason_codes"]) is disputed

        end = (datetime.now(timezone.utc) - timedelta(days=1)).replace(microsecond=0)
        a.start_session("Push", session_id="s", started_at=(end - timedelta(hours=1)).isoformat())
        exercise = a.add_exercise("s", "psa.ex.barbell_bench_press", {})
        a.add_set(exercise["id"], {"completion_state": "completed", "reps": 8,
                  "ended_at": (end - timedelta(minutes=15)).isoformat(), "load_value": 60, "load_unit": "kg"})
        a.end_session("s", ended_at=end.isoformat(), session_rpe=8, rpe_scale="borg6_20",
                      duration_seconds=3600, duration_protocol="user_elapsed_including_rest",
                      rpe_collected_at=(end + timedelta(minutes=20)).isoformat())
        assert receive("first")["new"] == 1
        for svc, patch in [(b, {"rpe_scale": "cr10"}), (a, {"session_rpe": 9, "rpe_scale": "borg6_20"})]:
            execute_command(svc, "correct", "revise_session_feedback",
                            {"session_id": "s", "base_revision": svc.get_session("s")["revision"], **patch}, {})
        before = analysis_window(window_days=7)
        check(before, False)
        assert receive("second")["conflicted"] == 1
        pending = analysis_window(window_days=7)
        check(pending, True)
        assert not strength_quality(pc)["sessions"]
        conflict, = b.list_conflicts()
        b.resolve_conflict(conflict["id"], choice="keep_current", expected_revision=b.get_session("s")["revision"])
        check(analysis_window(window_days=7), False)
        assert strength_quality(pc)["sessions"][0]["session_rpe_load"] == 480
        check(before, False)
        check(pending, True)
