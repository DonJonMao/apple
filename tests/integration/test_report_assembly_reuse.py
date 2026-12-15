"""Request-local reuse retains the original windows, sources and full results."""
from contextlib import closing
from datetime import timedelta

import pytest

from healthzip.analytics import body_questions, sleep_strength
from healthzip.db.repository import Repository
from healthzip.science.contracts import instant
from healthzip.science.state import sleep_intervals, stream_key
from healthzip.training.service import TrainingService
from healthzip.workflows.multi_period import build_multi_period
from tests.monthly_report_v3_fixture import ORDER, _actual_session, seed_monthly_v3
from tests.muscle_judgment_fixture import BENCH, FLY, INCLINE


@pytest.mark.parametrize("started", ["2026-03-08T08:00:00-04:00", "2026-03-08T10:00:00-04:00",
                                    "2026-03-07T08:00:00-05:00"])
def test_sleep_interval_index_matches_original_clipping_including_dst_and_fallback(started):
    raw = [{"id": "asleep", "canonical_type": "sleep_stage", "source_name": "watch", "device": "device",
            "protocol_id": "declared", "start_utc": "2026-03-07T22:00:00-05:00",
            "end_utc": "2026-03-08T09:00:00-04:00", "stage": "asleep"},
           {"id": "awake", "canonical_type": "sleep_stage", "source_name": "watch", "device": "device",
            "protocol_id": "declared", "start_utc": "2026-03-08T01:00:00-05:00",
            "end_utc": "2026-03-08T03:00:00-04:00", "stage": "awake"},
           {"id": "other", "canonical_type": "sleep_stage", "source_name": "other", "device": "device",
            "protocol_id": "declared", "start_utc": "2026-03-07T00:00:00-05:00",
            "end_utc": "2026-03-08T10:00:00-04:00", "stage": "asleep"}]
    lower, end, at = map(instant, ("2026-03-07T00:00:00-05:00", "2026-03-09T00:00:00-04:00", started))
    protocol = stream_key(raw[0])
    expected = sleep_intervals(raw, at - timedelta(hours=24), at,
                               {"primary_sleep_stream": protocol}, include_awake=True)[0]
    actual = sleep_strength._training_sleep_intervals(raw, lower, end, at, protocol, {})
    assert actual == expected


def test_full_sleep_metric_and_fact_id_remain_exact_with_one_interval_parse_per_source(tmp_path, monkeypatch):
    with closing(Repository(tmp_path / "sleep-reuse.db")) as repo:
        seeded = seed_monthly_v3(repo)
        multi = build_multi_period(repo, seeded["analysis"], period="month", report_month="2026-11")
        sessions = TrainingService(repo).sessions_as_of(cutoff_time=seeded["analysis"]["cutoff_time"])
        args = {"window_start": multi["window"]["start"], "window_end": multi["window"]["end"],
                "cutoff_time": seeded["analysis"]["cutoff_time"], "timezone_name": "Asia/Shanghai"}
        original = sleep_strength.sleep_intervals
        calls = []

        def counted(*args, **kwargs):
            calls.append((args[1], args[2], args[3]))
            return original(*args, **kwargs)

        monkeypatch.setattr(sleep_strength, "sleep_intervals", counted)
        indexed = sleep_strength.build_sleep_strength(repo, multi["strength"], sessions, **args)
        assert len(calls) == 1

        def unshared(raw, lower, end, started, protocol, index):
            return original(raw, started - timedelta(hours=24), started,
                            {"primary_sleep_stream": protocol}, include_awake=True)[0]

        monkeypatch.setattr(sleep_strength, "_training_sleep_intervals", unshared)
        unindexed = sleep_strength.build_sleep_strength(repo, multi["strength"], sessions, **args)
        assert indexed == unindexed


def test_questions_share_training_replay_but_keep_exact_original_endpoint_scopes(tmp_path, monkeypatch):
    with closing(Repository(tmp_path / "question-reuse.db")) as repo:
        seed_monthly_v3(repo)
        for day in ("2026-10-31", "2026-12-01"):
            _actual_session(repo, day, {BENCH: 8, INCLINE: 8, FLY: 12}, ORDER)
        start, end, cutoff = map(instant, ("2026-11-01T00:00:00+08:00", "2026-12-01T00:00:00+08:00",
                                         "2026-12-02T00:00:00+08:00"))
        expected_main = body_questions._training(repo, start, end, cutoff.isoformat())
        expected_events = body_questions._training(repo, start - timedelta(hours=24), cutoff, cutoff.isoformat())
        real_training, real_render = body_questions._training, body_questions._render_question
        training_calls, captured = [], {}

        def training(*args, **kwargs):
            training_calls.append(args[1:])
            return real_training(*args, **kwargs)

        def render(qid, series, sessions, sets, *args, **kwargs):
            captured[qid] = {"main": (sessions, sets), "events": (kwargs["event_sessions"], kwargs["event_sets"])}
            return real_render(qid, series, sessions, sets, *args, **kwargs)

        monkeypatch.setattr(body_questions, "_training", training)
        monkeypatch.setattr(body_questions, "_render_question", render)
        body_questions.question_views(repo, window_start=start.isoformat(), window_end=end.isoformat(),
            cutoff_time=cutoff.isoformat(), timezone_name="Asia/Shanghai", source_filter=(),
            question_ids=("W1", "E"), period="month", cycle_enabled=False)
        assert len(training_calls) == 1
        assert captured["W1"]["main"] == expected_main
        assert captured["E"]["events"] == expected_events
        main_sessions, _ = captured["W1"]["main"]
        event_sessions, _ = captured["E"]["events"]
        main_sessions[0]["notes"] = "independent ordinary header"
        assert next(s for s in event_sessions if s["id"] == main_sessions[0]["id"]).get("notes") != main_sessions[0]["notes"]
