"""Independent plateau, strict-step and missing-period product counterexamples."""

from contextlib import closing
from datetime import datetime, timedelta

import pytest

from healthzip.db.repository import Repository
from healthzip.workflows.multi_period import build_multi_period, describe_trajectory
from tests.product_refresh_fixture import make_trajectory

# Names are pytest IDs only. Neither names nor expected results enter the function.
CASES = [
    ([13, 13, 13, 13, 13, 13], "level", (0, 0, 5), ["6", "均为", "13", "持平"], "same_level_throughout"),
    ([13, 13, 13, 13, 13, 12], "single_fall", (0, 1, 4), ["前 5", "首次", "13", "12"], "plateau_then_one_drop"),
    ([10, 10, 10, 11, 11, 11], "single_rise", (1, 0, 4), ["一次", "3", "10", "11"], "one_level_change_then_plateau"),
    ([15, 14, 13, 12, 11, 10], "falling", (0, 5, 0), ["5", "下降"], "every_adjacent_period_falls"),
    ([13, 13, 12, 12, 11, 10], "stepwise_falling", (0, 3, 2), ["3", "下降", "2", "持平"], "fall_in_steps_with_equal_transitions"),
    ([10, 11, 10, 11, 11, 10], "fluctuating", (2, 2, 1), ["波动", "10", "11"], "fluctuation"),
]


def periods(values):
    start = datetime.fromisoformat("2026-10-19T00:00:00+08:00")
    output = []
    for index, value in enumerate(values):
        at = start + timedelta(weeks=index)
        date = (at + timedelta(days=5)).date().isoformat()
        output.append({"start": at.isoformat(), "end": (at + timedelta(weeks=1)).isoformat(),
            "timezone": "Asia/Shanghai", "value": value, "n": 0 if value is None else 1,
            "records": [] if value is None else [{"date": date, "record_refs": [f"actual-{index}"]}]})
    return output


@pytest.mark.parametrize("values,code,counts,words,name", CASES, ids=[c[-1] for c in CASES])
@pytest.mark.parametrize("body", [False, True], ids=["strength", "rhr"])
def test_every_adjacent_observation_including_equal_values_has_auditable_wording(values, code, counts, words, name, body):
    result = describe_trajectory(periods(values), label="日静息心率" if body else "上斜史密斯卧推首组", unit="bpm" if body else "次")
    assert result["code"] == code
    expected = dict(zip(("rising", "falling", "level"), counts))
    assert result["transition_counts"] == expected
    assert len(result["calendar_observations"]) == 6
    assert len(result["adjacent_comparisons"]) == 5
    assert sum(c["direction"] == "level" for c in result["adjacent_comparisons"]) == counts[2]
    assert all(c["from_date"] and c["to_date"] and c["calendar_adjacent"] for c in result["adjacent_comparisons"])
    assert all(word in result["summary"] for word in words)
    if code in {"single_fall", "single_rise", "stepwise_falling"}:
        assert "逐次" not in result["summary"]
    if body:
        assert "bpm" in result["summary"] and "工作组" not in result["summary"]


def test_missing_calendar_weeks_are_not_silently_joined_into_continuous_change():
    result = describe_trajectory(periods([13, None, None, None, None, 12]), label="上斜史密斯卧推首组", unit="次")
    assert result["code"] == "gapped"
    assert len(result["calendar_observations"]) == 6
    assert result["missing_periods_between_observations"] == 4
    pair, = result["adjacent_comparisons"]
    assert pair["missing_periods"] == 4 and pair["elapsed_days"] == 35
    assert pair["direction"] == "falling" and not pair["calendar_adjacent"]
    assert pair["from_date"] == "2026-10-24" and pair["to_date"] == "2026-11-28"
    assert all(s in result["summary"] for s in ("2026-10-24", "2026-11-28", "35", "4", "−1"))
    assert "逐次" not in result["summary"] and "连续下降" not in result["summary"]


@pytest.mark.parametrize("period", ["week", "month"])
@pytest.mark.parametrize("values,code,counts,words,name", CASES, ids=[c[-1] for c in CASES])
def test_real_repository_training_and_daily_rhr_share_exact_transition_classification(tmp_path, period, values, code, counts, words, name):
    database = tmp_path / "counterexample.sqlite3"
    fields = make_trajectory(database, values, body_values=values, period=period)
    with closing(Repository(database)) as repo:
        facts = build_multi_period(repo, fields, period=period)
    strength = next(s for s in facts["strength"] if s["position"] == 1)
    body = next(s for s in facts["body"] if s["metric"] == "resting_heart_rate_bpm")
    for series in (strength, body):
        assert series["trajectory"]["code"] == code
        assert series["trajectory"]["transition_counts"] == dict(zip(("rising", "falling", "level"), counts))
        assert all(word in series["summary"] for word in words)
    assert "次" in strength["summary"] and "bpm" in body["summary"]


def test_one_observed_period_only_describes_the_recorded_period():
    result = describe_trajectory(periods([None, None, 12]), label="卧推", unit="次")
    assert result["code"] == "sparse"
    assert result["effective_periods"] == 1 and result["adjacent_comparisons"] == []
    assert "1 个有效周期" in result["summary"]


def test_a_plateau_inside_a_turn_cannot_be_called_strict_successive_rises():
    result = describe_trajectory(periods([10, 11, 11, 12, 11, 10]), label="卧推", unit="次")
    assert result["code"] == "turning"
    assert result["transition_counts"] == {"rising": 2, "falling": 2, "level": 1}
    assert "分步上移" in result["summary"] and "逐次抬升" not in result["summary"]


def test_a_missing_current_period_does_not_relabel_the_last_observation_as_this_period():
    result = describe_trajectory(periods([13, 13, 13, 13, 12, None]), label="卧推", unit="次")
    assert result["code"] == "single_fall"
    assert "2026-11-21" in result["summary"] and "本期首次" not in result["summary"]


def test_report_readonly_replay_is_not_mutated_and_does_not_escape_its_scope(tmp_path):
    import json

    from healthzip.training.service import TrainingService
    from healthzip.workflows.multi_period import calendar_windows
    from healthzip.workflows.report_inputs import shared_report_inputs

    path = tmp_path / "readonly-replay.sqlite3"
    fields = make_trajectory(path)
    with closing(Repository(path)) as repo:
        with shared_report_inputs(repo):
            service = TrainingService(repo)
            bounds = calendar_windows(fields["cutoff_time"], fields["timezone"], "week")
            events = service.events_as_of(cutoff_time=fields["cutoff_time"], window_start=bounds[0]["start"],
                window_end=fields["cutoff_time"], _replay_only=True, _share_report_readonly=True)
            frozen = json.dumps(events, sort_keys=True)
            facts = build_multi_period(repo, fields, period="week")
            assert json.dumps(events, sort_keys=True) == frozen
        expected = json.dumps(facts, sort_keys=True)
        facts["raw_training_records"][0]["condition"]["caller_only"] = [42]
        with shared_report_inputs(repo):
            assert json.dumps(build_multi_period(repo, fields, period="week"), sort_keys=True) == expected
