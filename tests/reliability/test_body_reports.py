"""A real main-sleep pair must survive a later observation of unknown precision."""
from datetime import datetime, timedelta

import pytest

from .body_book import Book, at, key, night
from .body_trial import Clock, controlled, receive, reopen_reports, sign, train


def test_unclassified_sleep_is_preserved_in_frozen_month(tmp_path):
    book = Book()
    with controlled(tmp_path) as reopen:
        for day, minutes, reps, precision in ((2, 420, 8, "instant"), (5, 300, 12, "instant"), (8, 420, 8, "day")):
            receive(reopen, book, [night(at(11, day, 7), minutes, precision)], at(11, day, 8))
            train(reopen, book, at(11, day), reps)
        with reopen() as repo:
            Clock.advance(at(12, 1, 2))
            doc = sign(repo, "partial", at(12, 1, 1))
        summary = doc["multi_period"]["observation_summary"]
        by_id = {r["id"]: r for r in summary["records"]}
        for position in (1, 2, 3):
            unknown = by_id[key(at(11, 8), position)]
            assert unknown["unclassified_sleep"] is True and unknown["sleep"] is None
        assert summary["body_review"]["sample"] == dict(comparisons=1, nights=2, position_pairs=3, sessions=3)
        assert "11/08 缺少" not in summary["brief"]["body"]
        reopen_reports(reopen, [doc])


@pytest.mark.parametrize("second", [0, 1])
def test_elapsed_hours_on_autumn_dst_boundary(tmp_path, second):
    book = Book()
    # The intervening 01:00 repeats in New York. 19:00 to next-day 18:00
    # spans exactly 24 elapsed hours despite the different readings.
    end = datetime.fromisoformat("2026-10-31T19:00:00-04:00") + timedelta(seconds=second)
    start = datetime.fromisoformat("2026-11-01T18:00:00-05:00")
    zone = "America/New_York"
    with controlled(tmp_path) as reopen:
        receive(reopen, book, [night(end, 420)], end + timedelta(minutes=3))
        train(reopen, book, start, 8)
        Clock.advance(at(12, 2))
        with reopen() as repo:
            doc = sign(repo, "dst", at(12, 2, 0), zone=zone)
        strength = doc["multi_period"]["sleep_strength"]
        assert strength["total_n"] == 3 and strength["valid_n"] == second * 3
        paired = [r for g in strength["value"]["groups"] for r in g["rows"]]
        assert len(paired) == second * 3
        for row in paired:
            assert row["sleep_minutes"] == 420
            assert row["sleep_24h_observed_minutes"] == pytest.approx(1 / 60)
            assert row["training_started_at"].endswith("-05:00")
        original, = doc["multi_period"]["raw_body_records"]
        assert original["utc_offset_minutes"] == -240
        reopen_reports(reopen, [doc], {"dst": dict(zone=zone)})


@pytest.mark.parametrize("seconds_before", [1, 0])
def test_issue_exactly_at_training_start_is_not_prior(tmp_path, seconds_before):
    book = Book()
    with controlled(tmp_path) as reopen:
        for i, day in enumerate((2, 9, 16, 23)):
            train(reopen, book, at(10, day), 7 + i)
        begin = at(11, 2)
        Clock.advance(begin - timedelta(seconds=seconds_before))
        with reopen() as repo:
            stage = sign(repo, "at-start", at(11, 1, 1), "2026-10")
        for i, day in enumerate((2, 9, 16, 23)):
            train(reopen, book, at(11, day), 12 + i)
        Clock.advance(at(12, 2))
        with reopen() as repo:
            doc = sign(repo, "result", at(12, 1, 1))
        actions = doc["multi_period"]["observation_summary"]["actions"]
        assert len(actions) == 3
        observed = set()
        for action in actions:
            assert action["prior_observation"]["source_id"] == stage["report_id"]
            # A late historical addition can interrupt the original chain.
            # The subsequent actuals must still belong to subsequent sessions.
            points = action.get("followup", {}).get("points", action.get("new_actuals", []))
            observed.update(p["id"] for p in points)
            additions = [p["id"] for p in action.get("historical_additions", [])]
            assert additions == ([] if seconds_before else [key(begin, action["set_position"])])
        days = (2, 9, 16, 23) if seconds_before else (9, 16, 23)
        assert observed == {key(at(11, day), pos) for day in days for pos in (1, 2, 3)}
        reopen_reports(reopen, [stage, doc])
