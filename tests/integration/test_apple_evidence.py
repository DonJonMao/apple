"""Independent Watch source ledger. Codes describe raw facts, never database IDs."""
from contextlib import closing
from datetime import datetime, timedelta, timezone
from itertools import permutations
from xml.etree.ElementTree import Element, SubElement, tostring
from zipfile import ZipFile

import pytest

from healthzip.analytics.workouts import (
    build_activity_profiles,
    calendar_workouts,
    scoped_workout_inventory,
)
from healthzip.db.apple_intervals import pending_intervals, resolve_interval
from healthzip.db.backup import backup_database, restore_database
from healthzip.db.repository import Repository
from healthzip.db.temporal_schema import samples_as_of
from healthzip.importers.apple_xml import import_apple_zip
from healthzip.workflows.calendar_facts import read_report_day
from healthzip.workflows.period_report import create_report, open_month

FACTS = {
    "A": ("alpha", 50, 1), "B": ("beta", 40, 1), "Z": ("beta", 50, 1),
    "U": (None, 50, 1), "V": ("alpha", 40, 2), "X": (None, 40, 2),
}
WINDOW = dict(window_start="2026-11-01T00:00:00+08:00", window_end="2026-12-01T00:00:00+08:00")
LATER = "2099-01-01T00:00:00Z"


def send(repo, batch, *, utc=False):
    root = Element("HealthData")
    first = datetime.fromisoformat("2026-11-30T20:00:00+08:00")
    if utc:
        first = first.astimezone(timezone.utc)
    for key in batch:
        device, minutes, version = FACTS[key]
        last = first + timedelta(minutes=minutes)
        dates = dict(startDate=first.strftime("%Y-%m-%d %H:%M:%S %z"),
                     endDate=last.strftime("%Y-%m-%d %H:%M:%S %z"))
        node = SubElement(root, "Workout", sourceName="Runner", uuid="synthetic",
                          workoutActivityType="HKWorkoutActivityTypeRunning",
                          totalEnergyBurned=str(10 * minutes), totalEnergyBurnedUnit="kcal",
                          duration=str(minutes), durationUnit="min", **dates)
        if device:
            node.set("device", device)
        SubElement(node, "MetadataEntry", key="HKMetadataKeySyncIdentifier", value="run")
        SubElement(node, "MetadataEntry", key="HKMetadataKeySyncVersion", value=str(version))
        SubElement(node, "WorkoutStatistics", type="HKQuantityTypeIdentifierHeartRate",
                   unit="count/min", average=str(110 + version), **dates)
    path = repo.path.with_suffix(".zip")
    with ZipFile(path, "w") as export:
        export.writestr("apple_health_export/export.xml", tostring(root))
    assert import_apple_zip(path, repo).status in ("completed", "skipped")


def check(repo, known, pending="", cutoff=LATER):
    expected = {(FACTS[k][0], FACTS[k][1] * 60) for k in known}
    scope = dict(WINDOW, cutoff_time=cutoff)
    rows = scoped_workout_inventory(repo, **scope)
    assert {(r["device"], r["duration_seconds"]) for r in rows["rows"]} == expected
    assert sum(r["energy_kcal"] for r in rows["rows"]) == sum(s / 6 for _, s in expected)
    active = {r["id"] for r in rows["rows"]}
    assert {r["workout_id"] for r in samples_as_of(repo, cutoff, "workout_statistic")} == active
    calendar = calendar_workouts(repo, **scope)
    assert {r["record_id"] for r in calendar if not r.get("count_exclusion_reason")} == {
        f"workout:{i}" for i in active}
    excluded = {r["record_id"]: r["count_exclusion_reason"] for r in calendar
                if r.get("count_exclusion_reason")}
    assert len(excluded) == len(pending)
    profile = build_activity_profiles(repo, **scope)
    assert {r["record_id"]: r["reason"] for r in profile["exclusions"]} == excluded
    assert profile["coverage"]["eligible_workouts"] == len(known)
    if pending:
        assert {f"workout:{r['id']}": r["reason"] for r in rows["pending"]} == excluded
        assert set(excluded.values()) == {"ambiguous_workout_device"}
    return active


@pytest.mark.parametrize("source,known,pending", [
    ("AU", "A", ""), ("AUX", "X", ""), ("AVU", "V", ""), ("AVX", "V", ""),
    ("ABU", "AB", "U"), ("AZU", "AZ", "U"),
])
@pytest.mark.parametrize("packed", [False, True])
def test_permutations_reopen_and_replay(tmp_path, source, known, pending, packed):
    for order in permutations(source):
        db = tmp_path / ("".join(order) + ".db")
        for batch in ([order] if packed else order):
            with closing(Repository(db)) as repo:
                send(repo, batch, utc=batch[0] in "UX")
        with closing(Repository(db)) as repo:
            before = check(repo, known, pending)
            states = {(r["device"], r["duration_seconds"]): r["record_status"]
                      for r in repo.rows("SELECT * FROM workout")}
            assert states == {(FACTS[k][0], FACTS[k][1] * 60):
                              "active" if k in known else "pending_review" if k in pending
                              else "superseded" for k in order}
            send(repo, order, utc=True)
            assert check(repo, known, pending) == before
            assert len(list(pending_intervals(repo))) == int(bool(pending))


def test_late_device_does_not_rewrite_signed_month_or_early_cutoff(tmp_path):
    with closing(Repository(tmp_path / "chain.db")) as repo:
        send(repo, "XU", utc=True)
        send(repo, "A")
        cutoff = repo.one("SELECT max(published_at) FROM fact_publication")[0]
        early = check(repo, "X", cutoff=cutoff)
        report = create_report(repo, dict(timezone="Asia/Shanghai", cutoff_time=cutoff),
                               period="month", report_month="2026-11", knowledge_root=tmp_path / "missing")
        day = read_report_day(repo, report, "2026-11-30")
        assert day["activity_counts"] == {"confirmed_count": 1, "pending_record_count": 0}
        assert day["activities"][0]["record_id"] == f"workout:{next(iter(early))}"
        send(repo, "B")
        assert check(repo, "X", cutoff=cutoff) == early
        check(repo, "AB", "UX")
        review, = pending_intervals(repo)
        assert len(review["rows"]) == 4
        resolve_interval(repo, review["token"], next(r["id"] for r in review["rows"] if r["device"] == "alpha"))
        check(repo, "AB")
        send(repo, "V")
        check(repo, "VB")
        assert check(repo, "X", cutoff=cutoff) == early
        assert open_month(repo, "2026-11")["markdown"] == report["markdown"]
        backup_database(repo.path, tmp_path / "copy.db")
    restore_database(tmp_path / "copy.db", tmp_path / "new.db")
    with closing(Repository(tmp_path / "new.db")) as repo:
        check(repo, "VB")
        assert read_report_day(repo, open_month(repo, "2026-11"), "2026-11-30") == day
