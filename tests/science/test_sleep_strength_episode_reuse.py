"""Independent original-loop comparisons for request-local episode matching."""

from contextlib import closing
from copy import deepcopy
from datetime import timedelta
from unittest.mock import patch

import pytest

from healthzip.analytics import sleep_strength
from healthzip.db.repository import Repository
from healthzip.science.contracts import instant
from healthzip.training.service import TrainingService
from healthzip.workflows.multi_period import build_multi_period
from tests.sleep_strength_fixture import CUTOFF, START, make_sleep_strength


def original_matches(episodes, started, cache=None):
    lower = started - timedelta(hours=24)
    return [episode for episode in episodes
            if lower < instant(episode["event_end"]) <= started and episode["value"] > 0]


def test_matches_preserve_elapsed_boundaries_offsets_order_and_unknown_precision():
    episodes = [
        {"episode_id": "upper", "event_end": "2026-11-01T18:00:00-05:00", "value": 1},
        {"episode_id": "after", "event_end": "2026-11-01T23:00:01Z", "value": 1},
        {"episode_id": "unknown", "event_end": "2026-11-01T12:00:00Z", "value": 300,
         "event_time_precision": "calendar_day"},
        {"episode_id": "lower", "event_end": "2026-10-31T19:00:00-04:00", "value": 300},
        {"episode_id": "inside", "event_end": "2026-10-31T23:00:01Z", "value": 300},
        {"episode_id": "zero", "event_end": "2026-11-01T12:00:00Z", "value": 0},
        {"episode_id": "negative", "event_end": "2026-11-01T12:00:00Z", "value": -1},
    ]
    frozen = deepcopy(episodes)
    started = instant("2026-11-01T23:00:00Z")
    cache = {}
    with patch.object(sleep_strength, "instant", wraps=instant) as parse:
        actual = sleep_strength._pretraining_episode_matches(episodes, started, cache)
        repeated = sleep_strength._pretraining_episode_matches(episodes, instant("2026-11-02T07:00:00+08:00"), cache)
        shifted = sleep_strength._pretraining_episode_matches(episodes, started + timedelta(seconds=1), cache)
    assert parse.call_count == len(episodes)
    assert [episode["episode_id"] for episode in actual] == ["upper", "unknown", "inside"]
    assert repeated is actual
    assert actual == original_matches(episodes, started)
    assert shifted == original_matches(episodes, started + timedelta(seconds=1))
    assert all(any(episode is source for source in episodes) for episode in actual)
    assert episodes == frozen


def test_malformed_episode_keeps_original_failure_order_without_parsing_later_episodes():
    episodes = [{"event_end": "2026-11-01T12:00:00Z", "value": None},
                {"event_end": "invalid-later-time", "value": 1}]
    started = instant("2026-11-01T23:00:00Z")
    with pytest.raises(TypeError):
        original_matches(episodes, started)
    with patch.object(sleep_strength, "instant", wraps=instant) as parse:
        with pytest.raises(TypeError):
            sleep_strength._pretraining_episode_matches(episodes, started, {})
    assert parse.call_count == 1


@pytest.mark.parametrize("strength", [[], [{"set_type": "warmup", "points": []}],
                                      [{"set_type": "work", "points": []}],
                                      [{"set_type": "work", "points": [{"occurred_at": START,
                                          "record_id": "unmatched", "session_id": "session",
                                          "comparison_eligible": False}], "condition_known": True,
                                        "series_id": "synthetic", "title": "合成动作", "exercise": "bench",
                                        "position": 1, "condition_key": "synthetic", "load": 30,
                                        "load_basis": "external_total_kg"}]])
def test_episode_times_are_not_parsed_without_an_eligible_training_point(strength):
    episode = {"event_end": "not-an-instant", "value": 10}
    with patch.object(sleep_strength, "_rows", return_value=[]), \
            patch.object(sleep_strength, "observed_sleep_episodes", return_value=[episode]), \
            patch("healthzip.analytics.sleep_selection.saved_main_sleep_episodes", return_value=([episode], [])), \
            patch.object(sleep_strength, "_pretraining_episode_matches", wraps=sleep_strength._pretraining_episode_matches) as match:
        value = sleep_strength.build_sleep_strength(None, strength, window_start=START,
            window_end=CUTOFF, cutoff_time=CUTOFF)
    assert match.call_count == 0
    assert all(group["rows"] == [] for group in value["value"]["groups"])


@pytest.mark.parametrize("extra_sets", [False, True])
def test_complete_sleep_strength_result_matches_original_per_point_loop(tmp_path, extra_sets):
    path = tmp_path / "synthetic.sqlite3"
    fields = make_sleep_strength(path, extra_sets=extra_sets)
    with closing(Repository(path)) as repo:
        multi = build_multi_period(repo, fields, period="week")
        sessions = TrainingService(repo).sessions_as_of(cutoff_time=CUTOFF)
        kwargs = dict(window_start=START, window_end=CUTOFF, cutoff_time=CUTOFF)
        actual = sleep_strength.build_sleep_strength(repo, multi["strength"], sessions, **kwargs)
        with patch.object(sleep_strength, "_pretraining_episode_matches", original_matches):
            expected = sleep_strength.build_sleep_strength(repo, multi["strength"], sessions, **kwargs)
    assert actual == expected
    groups = actual["value"]["groups"]
    if extra_sets:
        assert len(groups) == 3
        first, second = groups[0]["rows"][0], groups[1]["rows"][0]
        assert first["reference"] == second["reference"]
        assert first["reference"] is not second["reference"]
