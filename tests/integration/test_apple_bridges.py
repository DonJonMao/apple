"""Independent Workout observations. Compare physical facts, never SQLite row order."""
import json
from contextlib import closing
from itertools import permutations
from xml.etree.ElementTree import Element, SubElement, tostring
from zipfile import ZipFile

import pytest

from healthzip.analytics.workouts import (
    build_activity_profiles,
    calendar_workouts,
    scoped_workout_inventory,
    workout_inventory,
)
from healthzip.db.apple_intervals import pending_intervals, resolve_interval
from healthzip.db.apple_workouts import resolve_energy, resolve_measurement
from healthzip.db.repository import Repository
from healthzip.db.temporal_schema import samples_as_of
from healthzip.importers.apple_xml import import_apple_zip
from healthzip.training import TrainingService

NOW = "2099-01-01T00:00:00Z"
WINDOW = dict(window_start="2026-11-01T00:00:00+08:00",
              window_end="2026-12-01T00:00:00+08:00", cutoff_time=NOW)


def send(db, *observations, kind="Running"):
    root = Element("HealthData")
    for obs in observations:
        end = obs.get("end", 50)
        dates = dict(startDate="2026-11-30 20:00:00 +0800", endDate=f"2026-11-30 20:{end}:00 +0800")
        row = SubElement(root, "Workout", sourceName="Runner",
                         workoutActivityType="HKWorkoutActivityType" + kind,
                         duration=str(obs.get("duration", end)), durationUnit="min", **dates)
        if device := obs.get("device", "watch"):
            row.set("device", device)
        if uid := obs.get("uuid", "runner"):
            row.set("uuid", uid)
        if (energy := obs.get("energy", end * 10)) is not None:
            row.set("totalEnergyBurned", str(energy))
            row.set("totalEnergyBurnedUnit", "kcal")
        for k, v in [("Identifier", obs.get("sync", "s")), ("Version", obs.get("v", 1))]:
            if v:
                SubElement(row, "MetadataEntry", key="HKMetadataKeySync" + k, value=str(v))
        if rate := obs.get("heart"):
            SubElement(row, "WorkoutStatistics", type="HKQuantityTypeIdentifierHeartRate",
                       unit="count/min", average=str(rate), **dates)
    path = db.with_suffix(".zip")
    with ZipFile(path, "w") as archive:
        archive.writestr("apple_health_export/export.xml", tostring(root))
    with closing(Repository(db)) as repo:
        receipt = import_apple_zip(path, repo, skip_duplicate_file=False)
        assert not receipt.errors_count, receipt.error_samples


def load_order(db, order, packed, **kwargs):
    for batch in ([order] if packed else [[o] for o in order]):
        send(db, *batch, **kwargs)


def facts(repo, count):
    current = workout_inventory(repo)
    inventory = scoped_workout_inventory(repo, **WINDOW)
    assert current["rows"] == inventory["rows"]
    assert current["pending"] == inventory["pending"]
    assert len(current["rows"]) == count
    calendar = calendar_workouts(repo, **WINDOW)
    assert {f"workout:{r['id']}" for r in current["rows"]} == {
        r["record_id"] for r in calendar if not r.get("count_exclusion_reason")}
    return current["rows"]


@pytest.mark.parametrize("packed", [True, False])
@pytest.mark.parametrize("kind", ["Running", "TraditionalStrengthTraining"])
def test_late_identity_keeps_one_physical_workout_and_all_children(tmp_path, packed, kind):
    for i, order in enumerate(permutations([dict(sync=None, heart=128), dict(uuid=None), {}])):
        db = tmp_path / f"{i}.db"
        load_order(db, order, packed, kind=kind)
        for replay in [False, True]:
            if replay:
                send(db, *reversed(order), kind=kind)
            with closing(Repository(db)) as repo:
                row, = facts(repo, 1)
                assert (row["source_record_id"], row["duration_seconds"], row["energy_kcal"]) == (
                    "runner", 3000, 500)
                assert not list(pending_intervals(repo))
                heart, = samples_as_of(repo, NOW, "workout_statistic")
                assert (heart["workout_id"], heart["average_value"]) == (row["id"], 128)
                assert build_activity_profiles(repo, **WINDOW)["coverage"]["eligible_workouts"] == int(
                    kind == "Running")


@pytest.mark.parametrize("packed", [True, False])
def test_partial_id_never_combines_incompatible_uuids(tmp_path, packed):
    for i, order in enumerate(permutations([{}, dict(uuid="runner2"), dict(uuid=None)])):
        db = tmp_path / f"{i}.db"
        load_order(db, order, packed)
        with closing(Repository(db)) as repo:
            rows = facts(repo, 2)
            assert {r["source_record_id"] for r in rows} == {"runner", "runner2"}
            review, = pending_intervals(repo)
            assert set(review["choices"]) == {r["id"] for r in rows}
            assert len(review["pending"]) == 1
            resolve_interval(repo, review["token"], rows[0]["id"])
        send(db, *reversed(order))
        with closing(Repository(db)) as repo:
            facts(repo, 2)
            assert not list(pending_intervals(repo))


@pytest.mark.parametrize("packed", [True, False])
@pytest.mark.parametrize("field,change,raw", [
    ("duration", dict(duration=48), "48"), ("energy", dict(energy=490), "490")
])
def test_interval_roundtrip_must_not_erase_field_conflicts(tmp_path, packed, field, change, raw):
    pair = [dict(v=1, heart=122), dict(v=3, heart=126, **change)]
    for i, order in enumerate([*permutations(pair), *permutations([*pair, dict(v=2, end=40)])]):
        db = tmp_path / f"{i}.db"
        load_order(db, order, packed)
        with closing(Repository(db)) as repo:
            row, = facts(repo, 1)
            assert (row["duration_seconds"], row["energy_kcal"]) == (
                (None, 500) if field == "duration" else (3000, None))
            review = row["measurement_reviews"][0] if field == "duration" else row["energy_review"]
            assert {v["raw"] for v in review["variants"]} == {raw, "50" if field == "duration" else "500"}
            assert [r["average_value"] for r in samples_as_of(repo, NOW, "workout_statistic")] == [126]
            choice = next(v["key"] for v in review["variants"] if v["raw"] == raw)
            resolve_measurement(repo, row["id"], field, review["token"], choice)
        send(db, *reversed(order))
        with closing(Repository(db)) as repo:
            row, = facts(repo, 1)
            assert (row["duration_seconds"], row["energy_kcal"]) == (
                (2880, 500) if field == "duration" else (3000, 490))
            assert [r["average_value"] for r in samples_as_of(repo, NOW, "workout_statistic")] == [126]


def test_alias_conflict_and_signed_day_keep_independent_manual_set(tmp_path):
    from healthzip.workflows.calendar_facts import read_report_day
    from healthzip.workflows.period_report import create_report, open_month

    db = tmp_path / "alias.db"
    with closing(Repository(db)) as repo:
        svc = TrainingService(repo)
        svc.start_session("Bench", session_id="s", started_at="2026-11-30T20:00:00+08:00")
        svc.add_exercise("s", "psa.ex.smith_incline_press", {
            "load_basis": "external_total_kg", "load_basis_confirmed": True}, session_exercise_id="x")
        svc.add_set("x", {"completion_state": "completed", "load_value": 60, "load_unit": "kg",
                         "reps": 8, "ended_at": "2026-11-30T20:05:00+08:00"}, set_id="r")
        manual = svc.get_set("r")
    kind = "TraditionalStrengthTraining"
    send(db, dict(sync=None), dict(uuid=None, energy=490), dict(energy=None), kind=kind)
    with closing(Repository(db)) as repo:
        row, = facts(repo, 1)
        assert row["energy_kcal"] is None and row["duration_seconds"] == 3000
        review = row["energy_review"]
        choice = next(v["key"] for v in review["variants"] if v["raw"] == "490")
        resolve_energy(repo, row["id"], review["token"], choice)
        assert facts(repo, 1)[0]["energy_kcal"] == 490
        report = create_report(repo, dict(timezone="Asia/Shanghai", cutoff_time=NOW),
                               period="month", report_month="2026-11", knowledge_root=tmp_path / "missing")
        day = read_report_day(repo, report, "2026-11-30")
        assert day["activity_counts"] == {"confirmed_count": 1, "pending_record_count": 0}
        assert TrainingService(repo).get_set("r") == manual
    send(db, dict(energy=None), dict(sync=None), dict(uuid=None, energy=490), kind=kind)
    with closing(Repository(db)) as repo:
        assert facts(repo, 1)[0]["energy_kcal"] == 490
        assert read_report_day(repo, open_month(repo, "2026-11"), "2026-11-30") == day
        assert TrainingService(repo).get_set("r") == manual


def test_field_decision_requires_review_of_new_child(tmp_path):
    db = tmp_path / "child.db"
    send(db, dict(energy=490), dict(energy=500))
    with closing(Repository(db)) as repo:
        row, = facts(repo, 1)
        review = row["energy_review"]
        choice = next(v["key"] for v in review["variants"] if v["raw"] == "490")
    send(db, dict(energy=500, heart=119))
    with closing(Repository(db)) as repo:
        with pytest.raises(ValueError, match="stale_energy_review"):
            resolve_energy(repo, row["id"], review["token"], choice)
        current, = facts(repo, 1)
        resolve_energy(repo, row["id"], current["energy_review"]["token"], choice)
        assert facts(repo, 1)[0]["energy_kcal"] == 490


def test_interval_decision_controls_current_history_review_and_profiles(tmp_path, monkeypatch):
    from healthzip.db import apple_intervals

    db = tmp_path / "authority.db"
    send(db, dict(sync=None), dict(uuid=None), {})
    with closing(Repository(db)) as repo:
        facts(repo, 1)
    with monkeypatch.context() as patch, closing(Repository(db)) as repo:
        patch.setattr(apple_intervals, "_decisions", lambda rows: [(rows, None, "sentinel")])
        assert not workout_inventory(repo)["rows"]
        assert not samples_as_of(repo, NOW, "workout")
        assert {r["count_exclusion_reason"] for r in calendar_workouts(repo, **WINDOW)} == {"sentinel"}
        assert build_activity_profiles(repo, **WINDOW)["coverage"]["eligible_workouts"] == 0
        assert [r["reason"] for r in pending_intervals(repo)] == ["sentinel"]
    with closing(Repository(db)) as repo:
        facts(repo, 1)


@pytest.mark.parametrize("packed", [True, False])
@pytest.mark.parametrize("order", ["ACXY", "AXCY", "YXCA"])
def test_missing_device_review_is_limited_to_compatible_copies(tmp_path, packed, order):
    db = tmp_path / "devices.db"
    inputs = dict(A=dict(uuid="p", device="d1"), C=dict(uuid="q", device="d2"),
                  X=dict(uuid="p", device=None, heart=120), Y=dict(uuid="q", device=None, heart=130))
    load_order(db, [inputs[k] for k in order], packed)
    with closing(Repository(db)) as repo:
        ids = {(r["source_record_id"], r["device"]): r["id"] for r in repo.rows("SELECT * FROM workout")}
        a, c, x, y = [ids[inputs[k]["uuid"], inputs[k]["device"]] for k in "ACXY"]
        before = repo.one("SELECT max(published_at) FROM fact_publication")[0]
        assert {r["id"] for r in facts(repo, 2)} == {a, c}
        reviews = {tuple(r["pending"]): r for r in pending_intervals(repo)}
        assert {k: r["choices"] for k, r in reviews.items()} == {(x,): [a], (y,): [c]}
        with pytest.raises(ValueError, match="stale_workout_interval"):
            resolve_interval(repo, reviews[x,]["token"], c)
        unchanged = tuple(repo.one("SELECT * FROM workout WHERE id=?", (y,)))
        resolve_interval(repo, reviews[x,]["token"], a)
        assert tuple(repo.one("SELECT * FROM workout WHERE id=?", (y,))) == unchanged
        for token in (reviews[x,]["token"], reviews[y,]["token"]):
            with pytest.raises(ValueError, match="stale_workout_interval"):
                resolve_interval(repo, token, c)
        midway = repo.one("SELECT max(published_at) FROM fact_publication")[0]
    send(db, *(inputs[k] for k in reversed(order)))
    with closing(Repository(db)) as repo:
        remaining, = pending_intervals(repo)
        assert remaining["pending"] == [y] and remaining["choices"] == [c]
        resolve_interval(repo, remaining["token"], c)
    send(db, *(inputs[k] for k in order))
    with closing(Repository(db)) as repo:
        assert not list(pending_intervals(repo))
        assert {r["id"] for r in facts(repo, 2)} == {a, c}
        for target, copy in ((a, x), (c, y)):
            state = json.loads(repo.one("SELECT apple_identity_json FROM workout WHERE id=?", (copy,))[0])
            assert state["interval_rejected"] and state["interval_decision"]["scope"] == [copy]
            assert state["interval_decision"]["choice"] == target
        for cutoff, expected in [(before, {x, y}), (midway, {y}), (NOW, set())]:
            projection = scoped_workout_inventory(repo, **dict(WINDOW, cutoff_time=cutoff))
            assert {r["id"] for r in projection["rows"]} == {a, c}
            assert {r["id"] for r in projection["pending"]} == expected
            assert not samples_as_of(repo, cutoff, "workout_statistic")


def test_one_missing_identity_with_two_versions_keeps_both_valid_devices(tmp_path):
    db = tmp_path / "versions.db"
    send(db, dict(device="d1"), dict(device="d2"), dict(device=None), dict(device=None, end=40, v=2))
    with closing(Repository(db)) as repo:
        review, = pending_intervals(repo)
        known = {r["id"] for r in facts(repo, 2)}
        assert set(review["choices"]) == known and len(review["pending"]) == 2
        resolve_interval(repo, review["token"], review["choices"][1])
        assert not list(pending_intervals(repo))
        assert {r["id"] for r in facts(repo, 2)} == known


@pytest.mark.parametrize("known,copy,choices", [
    ({"uuid": None}, {"uuid": "q"}, {"d2"}),
    ({"sync": None, "uuid": "p"}, {"uuid": None}, {"d1", "d2"}),
])
def test_partial_latest_address_retains_confirmed_identity_for_review(tmp_path, known, copy, choices):
    db = tmp_path / "aliases.db"
    send(db, dict(uuid="p", device="d1"), dict(uuid="q", device="d2"),
         dict(known, device="d1", end=40, v=2), dict(copy, device=None))
    with closing(Repository(db)) as repo:
        rows = facts(repo, 2)
        review, = pending_intervals(repo)
        assert {r["device"] for r in rows if r["id"] in review["choices"]} == choices
        assert len(review["pending"]) == 1
        resolve_interval(repo, review["token"], review["choices"][0])
        assert not list(pending_intervals(repo))
        assert facts(repo, 2) == rows


@pytest.mark.parametrize("packed", [True, False])
@pytest.mark.parametrize("order,active", [
    ("AZ", "AZ"), ("ACT", "ACT"), ("ACZ", "ACZ"), ("ZCA", "ACZ"),
    ("AMZ", "MZ"), ("ACMZ", "MCZ"), ("ZCMA", "MCZ"), ("ACZY", "ACZY"),
])
def test_contrary_uuid_without_a_device_has_its_own_identity(tmp_path, packed, order, active):
    db = tmp_path / "distinct.db"
    inputs = dict(A=dict(uuid="p", device="d1"), C=dict(uuid="q", device="d2"),
                  T=dict(uuid="r", device="d3"), Z=dict(uuid="r", device=None, heart=132),
                  Y=dict(uuid="y", device=None, heart=125), M=dict(uuid=None, device="d1", end=40, v=2))
    expected = {(inputs[k]["uuid"], inputs[k]["device"], inputs[k].get("end", 50) * 60) for k in active}
    load_order(db, [inputs[k] for k in order], packed)
    for replay in (False, True):
        if replay:
            send(db, *(inputs[k] for k in reversed(order)))
        with closing(Repository(db)) as repo:
            rows = facts(repo, len(active))
            assert {(r["source_record_id"], r["device"], r["duration_seconds"]) for r in rows} == expected
            assert not list(pending_intervals(repo)) and not workout_inventory(repo)["pending"]
            assert sorted(r["average_value"] for r in samples_as_of(repo, NOW, "workout_statistic")) == sorted(
                inputs[k]["heart"] for k in active if "heart" in inputs[k])
            assert build_activity_profiles(repo, **WINDOW)["coverage"] == {
                "eligible_workouts": len(active), "excluded_workouts": 0}


def test_sync_only_copy_retains_all_options_after_a_new_independent_uuid(tmp_path):
    db = tmp_path / "options.db"
    send(db, dict(uuid="p", device="d1"), dict(uuid="q", device="d2"), dict(uuid=None, device=None))
    with closing(Repository(db)) as repo:
        cutoff = repo.one("SELECT max(published_at) FROM fact_publication")[0]
        old, = pending_intervals(repo)
        assert set(old["choices"]) == {r["id"] for r in facts(repo, 2)}
    send(db, dict(uuid="r", device=None))
    with closing(Repository(db)) as repo:
        with pytest.raises(ValueError, match="stale_workout_interval"):
            resolve_interval(repo, old["token"], old["choices"][0])
        review, = pending_intervals(repo)
        active = facts(repo, 3)
        assert set(review["choices"]) == {r["id"] for r in active}
        assert review["pending"] == old["pending"]
        resolve_interval(repo, review["token"], next(r["id"] for r in active if r["source_record_id"] == "r"))
        assert not list(pending_intervals(repo)) and facts(repo, 3) == active
        early = scoped_workout_inventory(repo, **dict(WINDOW, cutoff_time=cutoff))
        assert {r["id"] for r in early["rows"]} == set(old["choices"])
        assert [r["id"] for r in early["pending"]] == old["pending"]


@pytest.mark.parametrize("only", ["sync", "uuid"])
@pytest.mark.parametrize("packed", [True, False])
def test_partial_device_identity_can_use_a_unique_missing_device_bridge(tmp_path, packed, only):
    known = dict(device="watch", **{only: None})
    partial = dict(device=None, heart=111, **{"uuid" if only == "sync" else "sync": None})
    bridge = dict(device=None)
    for i, order in enumerate(permutations((known, partial, bridge))):
        db = tmp_path / f"bridge-{i}.db"
        load_order(db, order, packed)
        with closing(Repository(db)) as repo:
            row, = facts(repo, 1)
            assert row["device"] == "watch"
            assert not list(pending_intervals(repo))
            child, = samples_as_of(repo, NOW, "workout_statistic")
            assert child["workout_id"] == row["id"] and child["average_value"] == 111


def test_partial_id_on_a_known_device_can_review_two_unknown_device_candidates(tmp_path):
    db = tmp_path / "partial.db"
    send(db, dict(uuid=None), dict(uuid="p", device=None), dict(uuid="q", device=None))
    with closing(Repository(db)) as repo:
        review, = pending_intervals(repo)
        rows = facts(repo, 2)
        assert {r["source_record_id"] for r in rows} == {"p", "q"}
        assert set(review["choices"]) == {r["id"] for r in rows}
        resolve_interval(repo, review["token"], rows[0]["id"])
        assert not list(pending_intervals(repo))
        assert facts(repo, 2) == rows
