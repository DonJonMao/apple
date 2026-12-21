"""A named date contributes only if the observed instant range reaches it."""
from datetime import timedelta
from zoneinfo import ZoneInfo

import pytest

from healthzip.science.contracts import Window, instant
from healthzip.science.energy import energy_metric
from healthzip.science.reports import report_metric
from healthzip.science.state import (
    elapsed_dates,
    local_date_domain,
    period_statistics,
    state_metric,
)
from healthzip.workflows.calendar_facts import build_calendar_facts, day_window
from healthzip.workflows.multi_period import calendar_windows

APIA = "Pacific/Apia"
CUTOFF = "2012-01-10T09:00:00Z"


@pytest.mark.parametrize("zone,first,following", [
    (APIA, "2011-12-29T00:00:00-10:00", "2011-12-31T00:00:00+14:00"),
    ("Pacific/Kwajalein", "1993-08-20T00:00:00-12:00", "1993-08-22T00:00:00+12:00"),
    ("Pacific/Kiritimati", "1994-12-30T00:00:00-10:00", "1995-01-01T00:00:00+14:00"),
    ("America/Sao_Paulo", "2018-11-03T00:00:00-03:00", "2018-11-04T01:00:00-02:00"),
    ("Australia/Lord_Howe", "2026-04-05T00:00:00+11:00", "2026-04-06T00:00:00+10:30"),
    ("America/New_York", "2026-03-08T00:00:00-05:00", "2026-03-09T00:00:00-04:00"),
])
def test_observable_dates_include_only_instants_before_end_and_cutoff(zone, first, following):
    start, end = instant(first), instant(following)
    tick = timedelta(microseconds=1)
    assert local_date_domain(start, start, zone) == set()
    assert local_date_domain(end, start, zone) == set()
    for shift in (-1, 0, 1):
        stop = end + shift * tick
        expected = {first[:10]} | ({following[:10]} if shift > 0 else set())
        assert local_date_domain(start, stop, zone) == expected
        assert local_date_domain(first, stop.astimezone(ZoneInfo(zone)), zone) == expected
        window = Window(first, (end + timedelta(days=1)).isoformat(), stop.isoformat(), zone)
        assert elapsed_dates(window) == len(expected)
        sleep = state_metric("STATE-SLEEP-COVERAGE", [], window, {})
        assert sleep["value"]["eligible_date_ids"] == sorted(expected)
        assert sleep["value"]["fraction"] is None
        energy = energy_metric("ENERGY-RECORD-COVERAGE", [], window, {})
        assert energy["total_n"] == sleep["total_n"] == len(expected)


def test_midnight_rollback_can_visit_another_date_between_equal_endpoint_dates():
    # 00:01 on November 2 rolled back to 23:01 on November 1.
    zone = "America/St_Johns"
    first = instant("2008-11-02T02:29:59Z")
    jump = instant("2008-11-02T02:31:00Z")
    assert local_date_domain(first, jump, zone) == {"2008-11-01", "2008-11-02"}
    assert local_date_domain(first, jump + timedelta(seconds=1), zone) == {"2008-11-01", "2008-11-02"}
    assert local_date_domain(first + timedelta(seconds=1), jump + timedelta(seconds=1), zone) == {
        "2008-11-01", "2008-11-02"}


def test_calendar_keeps_nominal_days_separate_from_possible_observations():
    prior, current = calendar_windows(CUTOFF, APIA, "month", 2, report_month="2011-12")
    assert current["calendar_days"] == 31
    assert current["observable_days"] == current["fair_observable_days"] == 30
    assert prior["calendar_days"] == prior["observable_days"] == prior["fair_observable_days"] == 30
    week = calendar_windows(CUTOFF, APIA, "week", 2, week_start="2011-12-26")[-1]
    assert week["calendar_days"] == 7 and week["observable_days"] == week["fair_observable_days"] == 6
    window = Window(current["start"], current["end"], CUTOFF, APIA)
    summary = period_statistics([], window.as_dict(), CUTOFF, "bpm")
    assert summary["window_days"] == summary["observed_window_days"] == 30
    assert "2011-12-30" not in summary["missing_dates"]
    context = {"daily_metric_facts": [{"metric_id": "STATE-RHR", "value": 60, "date": "2011-12-29"}]}
    coverage = report_metric("REPORT-PERIOD-COVERAGE", [], window, context)
    assert coverage["coverage"][0]["denominator"] == 30
    assert coverage["value"]["daily_stream_coverage"][0]["recorded_local_dates"] == ["2011-12-29"]
    assert report_metric("REPORT-ENERGY-SUMMARY", [], window, {})["value"]["elapsed_dates"] == 30


def test_frozen_calendar_never_indexes_the_missing_apia_day():
    windows = calendar_windows(CUTOFF, APIA, "month", 2, report_month="2011-12")
    facts = build_calendar_facts(None, None, windows=windows, cutoff_time=CUTOFF, timezone_name=APIA,
        period="month", history=[], events=[], sessions=[], body=[], workouts=[], subjective=[],
        exposure_rows=[], exposure_versions={})
    days = [item["date"] for item in facts["day_index"]]
    assert days == list(facts["days"]) and len(days) == 60
    assert days[-2:] == ["2011-12-29", "2011-12-31"]
    assert "2011-12-30" not in days
    for item in facts["days"].values():
        assert instant(item["window"]["start"]) < instant(item["window"]["observed_end"])


def test_skipped_day_is_not_a_valid_report_request_but_previous_day_remains_complete():
    with pytest.raises(ValueError, match="report_date_does_not_exist"):
        day_window("2011-12-30", CUTOFF, APIA)
    previous = day_window("2011-12-29", CUTOFF, APIA)
    following = day_window("2011-12-31", CUTOFF, APIA)
    assert instant(previous["end"]) == instant(following["start"])
    assert previous["end"] == following["start"]
    assert instant(previous["end"]) - instant(previous["start"]) == timedelta(days=1)


def test_missing_midnight_preserves_the_rest_of_that_day():
    report = day_window("2018-11-04", "2019-01-01T00:00:00Z", "America/Sao_Paulo")
    assert report["start"] == "2018-11-04T01:00:00-02:00"
    assert instant(report["end"]) - instant(report["start"]) == timedelta(hours=23)
