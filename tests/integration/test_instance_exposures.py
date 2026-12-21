"""One shared exposure does not confer independent sleep comparisons on repeated tasks."""
from contextlib import closing
from datetime import datetime

import pytest

from healthzip.db.repository import Repository
from healthzip.training.service import TrainingService
from tests.integration.test_attempt_relationships import _visits
from tests.integration.test_weekly_action_binding import _issue
from tests.muscle_judgment_fixture import BACK, BENCH, CHEST, PULLDOWN, training_clock
from tests.sleep_strength_fixture import import_sleep
from tools.recording_combinations import run_case


@pytest.mark.parametrize("mode", ["quick", "free", "planned"])
def test_pairing_guard_is_independent_of_recording_mode(mode):
    result = run_case(dict(record=mode, items="same_name", targets="single", order="same",
                           gap="none", equipment="same", maximum="once", boundary="midnight",
                           source="before"))
    assert result["counts"] == [4, 3, 1, 18] and result["represented"] == 18


@pytest.mark.parametrize("sleep", [True, False])
@pytest.mark.parametrize("variant", ["same", "device", "separate"])
def test_preserve_original_task_but_do_not_share_its_sleep_exposure(
    tmp_path, monkeypatch, variant, sleep
):
    monkeypatch.chdir(tmp_path)
    bench = (BENCH, CHEST, False, {})
    other = {"same": bench, "device": (BENCH, CHEST, False, {"equipment_instance_id": "extra"}),
             "separate": (PULLDOWN, BACK, False, {})}[variant]
    with closing(Repository(tmp_path / "sleep.db")) as repo:
        svc = TrainingService(repo)
        with training_clock("2026-10-01T12:00:00+08:00"):
            svc.create_equipment("extra", "barbell", equipment_id="extra")
        if sleep:
            for day, duration in (("04", 375), ("10", 451)):
                import_sleep(repo, datetime.fromisoformat(f"2026-11-{day}T16:00:00+08:00"), duration)
        a, b, c = [r[0] for r in _visits(repo, [[bench], [bench, other]])]
        with training_clock("2026-11-11T17:00:00+08:00"):
            svc.edit_set(b, {"reps": 14}, base_revision=1)
            svc.edit_set(c, {"reps": 5}, base_revision=1)
        _, summary = _issue(repo, "2026-12-02T12:00:00+08:00", period="month", report_month="2026-11")
    records = {p["id"]: p for p in summary["records"]}
    graph = summary["graph"]
    rows = [r for s in graph["scopes"] for r in s["rows"]]
    assert len(summary["records"]) == 3 and set(records) == set(graph["marks"]) == {a, b, c}
    assert [pair for row in rows for pair in row["qualified_edges"]] == (
        [] if variant == "same" else [[a, b]]
    )
    assert [pair for row in rows for pair in row["pairs"]] == (
        [[a, b]] if sleep and variant == "separate" else []
    )
    for uid, rev, value in ((a, 1, 9), (b, 2, 14), (c, 2, 5)):
        mark, record = graph["marks"][uid], records[uid]
        assert mark["revision"] == record["revision"] == rev
        assert mark["value"] == record["value"] == value
        assert mark["session_exercise_id"] == record["session_exercise_id"]
        for field in ("source_event_id", "session_id", "occurred_at", "set_position", "exercise_id"):
            assert mark[field] == record[field] is not None
        unique = uid == a or variant == "separate"
        assert [s["minutes"] for s in record["sleep"] or []] == (
            [375 if uid == a else 451] if sleep and unique else []
        )
        assert record["comparison_eligible"] is unique
        assert ("repeated_session_instance" in record["limitations"]) is (not unique)
        assert mark["comparison_eligible"] is (unique or variant == "device")
        if not unique and variant == "device":
            assert record["comparison_scope"] == "pre_training"
            assert mark["comparison_scope"] == "work_set"
            assert record["eligibility"] == mark["eligibility"] == {
                "work_set": True, "pre_training": False, "reason": "repeated_session_instance"
            }


def test_prior_question_can_restart_at_actual_task_after_another_device(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    bench = (BENCH, CHEST, False, {})
    other = (BENCH, CHEST, False, {"equipment_instance_id": "extra"})
    with closing(Repository(tmp_path / "restart.db")) as repo:
        svc = TrainingService(repo)
        with training_clock("2026-10-01T12:00:00+08:00"):
            svc.create_equipment("extra", "barbell", equipment_id="extra")
        a, b, c = [r[0] for r in _visits(repo, [[bench], [other, bench]])]
        prior, _ = _issue(repo, "2026-11-09T12:00:00+08:00", period="week", week_start="2026-11-02")
        _, summary = _issue(repo, "2026-11-16T12:00:00+08:00", period="week", week_start="2026-11-09")
    action, = [p for p in summary["actions"] if (p.get("prior_observation") or {}).get(
        "baseline", {}).get("id") == a]
    assert action["prior_observation"]["source_id"] == prior
    assert action["interrupted"] and not action.get("followup")
    assert [p["id"] for p in action["new_actuals"]] == [b, c]
    assert action["restart"]["id"] == c and action["restart"]["revision"] == 1
    records = {r["id"]: r for r in summary["records"]}
    assert all(records[uid]["sleep"] is None and not records[uid]["comparison_eligible"]
               for uid in (b, c))


@pytest.mark.parametrize("sleep", [False, True])
@pytest.mark.parametrize("variant", ["device", "same", "single"])
def test_decline_coverage_keeps_the_performance_denominator(tmp_path, monkeypatch, variant, sleep):
    monkeypatch.chdir(tmp_path)
    bench = (BENCH, CHEST, False, {})
    extra = {"device": [(BENCH, CHEST, False, {"equipment_instance_id": "another"})],
             "same": [bench], "single": []}[variant]
    with closing(Repository(tmp_path / "decline.db")) as repo:
        svc = TrainingService(repo)
        with training_clock("2026-10-01T12:00:00+08:00"):
            svc.create_equipment("another", "barbell", equipment_id="another")
        if sleep:
            for day, duration in (("04", 390), ("10", 355), ("16", 417)):
                import_sleep(repo, datetime.fromisoformat(f"2026-11-{day}T16:00:00+08:00"), duration)
        ledger = _visits(repo, [[bench], [bench, *extra], [bench]])
        keys = [r[0] for r in ledger]
        values = [14, 7, 19, 11] if extra else [14, 7, 11]
        for uid, reps in zip(keys, values, strict=True):
            day = {14: "05", 7: "11", 19: "11", 11: "17"}[reps]
            with training_clock(f"2026-11-{day}T12:00:00+08:00"):
                svc.edit_set(uid, {"reps": reps}, base_revision=1)
        for week, cutoff in (("09", "16"), ("16", "23")):
            _issue(repo, f"2026-11-{cutoff}T12:00:00+08:00", period="week", week_start=f"2026-11-{week}")
        _, summary = _issue(repo, "2026-12-02T12:00:00+08:00", period="month", report_month="2026-11")
    records = {r["id"]: r for r in summary["records"]}
    marks = summary["graph"]["marks"]
    assert set(keys) == set(records) == set(marks)
    for uid, reps in zip(keys, values, strict=True):
        assert records[uid]["value"] == marks[uid]["value"] == reps
        assert records[uid]["revision"] == marks[uid]["revision"] == 2
        assert records[uid]["source_event_id"] == marks[uid]["source_event_id"]
    track, = [s for s in summary["body_review"]["series"] if keys[0] in s["refs"]]
    assert track["refs"] == (keys[:2] + keys[-1:] if variant == "device" else keys)
    declines = int(variant != "same")
    paired = int(sleep and variant == "single")
    assert track["coverage"] == dict(falls=declines, paired_falls=paired, recent_missing=declines - paired)
    assert summary["body_review"]["sample"] == dict(
        sessions=3, nights=(3 if variant == "single" else 2) if sleep else 0,
        comparisons=2 * paired, position_pairs=2 * paired)
    row, = [r for scope in summary["graph"]["scopes"] for r in scope["rows"] if keys[0] in r["refs"]]
    expected = [] if variant == "same" else [keys[:2]] if extra else [keys[:2], keys[1:]]
    assert row["qualified_edges"] == expected
    assert row["pairs"] == (expected if paired else [])
