"""Apple exports evolve across batches. Only current views may reflect new information."""

from __future__ import annotations

import json
from contextlib import closing
from xml.etree.ElementTree import Element, SubElement, tostring
from zipfile import ZipFile

import pytest

from healthzip.analytics.workouts import _totals, scoped_workout_inventory, workout_inventory
from healthzip.db import apple_workouts
from healthzip.db.apple_history import pending_weights, resolve_weight
from healthzip.db.apple_workouts import resolve_energy
from healthzip.db.repository import Repository
from healthzip.db.temporal_schema import samples_as_of
from healthzip.importers import apple_xml
from healthzip.ui.settings_page import import_feedback
from tests.synthetic_arrival import fixture_sql

START = "2024-08-10T00:00:00+08:00"
END = "2024-08-11T00:00:00+08:00"
KNOWN = "2099-01-01T00:00:00Z"
PAST = "2024-09-01T00:00:00Z"
RUN = dict(
    workoutActivityType="HKWorkoutActivityTypeRunning",
    device="WatchA",
    sourceName="Watch",
    startDate="2024-08-10 09:00:00 +0800",
    endDate="2024-08-10 10:00:00 +0800",
    duration="60",
    durationUnit="min",
    totalDistance="5",
    totalDistanceUnit="km",
    uuid="12345678-90ab-4def-89ab-123456789012",
)
ENTRIES = [("tag", "a"), ("tag", "a"), ("tag", "b")]


@pytest.fixture
def repo(tmp_path):
    with closing(Repository(tmp_path / "apple.db")) as db:
        yield db


def _import(
    repo, energy=None, unit="kcal", *, variant=None, entries=ENTRIES, weight=None, stats=False
):
    xml = Element("HealthData")
    SubElement(xml, "ExportDate", value=str(repo.one("SELECT COUNT(*) FROM import_batch")[0] + 1))
    if weight:
        node = SubElement(
            xml,
            "Record",
            type="HKQuantityTypeIdentifierBodyMass",
            unit="kg",
            value=str(weight),
            sourceName="Scale",
            startDate=RUN["startDate"],
            endDate=RUN["startDate"],
        )
        SubElement(node, "MetadataEntry", key="HKMetadataKeySyncIdentifier", value="sample-1")
    else:
        header = {k: v for k, v in {**RUN, **(variant or {})}.items() if v is not None}
        if energy is not None:
            header.update(totalEnergyBurned=str(energy), totalEnergyBurnedUnit=unit)
        run = SubElement(xml, "Workout", **header)
        node = SubElement(run, "WorkoutEvent", type="pause", date="2024-08-10 09:30:00 +0800")
        if stats:
            stat = SubElement(
                run,
                "WorkoutStatistics",
                type="HKQuantityTypeIdentifierActiveEnergyBurned",
                startDate=RUN["startDate"],
                endDate=RUN["endDate"],
                sum="320",
                unit="kcal",
            )
            for key, value in entries:
                SubElement(stat, "MetadataEntry", key=key, value=value)
    for key, value in entries:
        SubElement(node, "MetadataEntry", key=key, value=value)
    path = repo.path.parent / "synthetic.zip"
    with ZipFile(path, "w") as z:
        z.writestr("apple_health_export/export.xml", tostring(xml))
    result = apple_xml.import_apple_zip(path, repo)
    assert result.status == "completed", result.error_samples
    return result


def _inventory(repo, cutoff=KNOWN):
    rows = scoped_workout_inventory(repo, window_start=START, window_end=END, cutoff_time=cutoff)[
        "rows"
    ]
    if cutoff == KNOWN:
        assert _totals(rows) == _totals(workout_inventory(repo)["rows"])
    return rows


def _only(repo):
    rows = _inventory(repo)
    assert len(rows) == 1 and rows[0]["duration_seconds"] == 3600
    return rows[0]


def _historical(repo):
    # Give synthetic revisions an explicit earlier visibility boundary.
    with repo.transaction() as conn:
        fixture_sql(conn, "UPDATE source_revision SET available_at=?", (PAST,))
    return [tuple(r) for r in repo.rows("SELECT * FROM source_revision ORDER BY revision_id")]


@pytest.mark.parametrize("energy", [0, 350])
@pytest.mark.parametrize("identifier", [None, RUN["uuid"]])
def test_single_workout_energy_backfill_replay_and_partial_import(repo, energy, identifier):
    variant = {"uuid": identifier}
    _import(repo, variant=variant)
    history = _historical(repo)
    for new in (energy, None, energy):
        result = _import(repo, new, variant=variant)
        if result.records_updated:
            assert "已补齐" in import_feedback(result.as_dict())[1]
        assert _only(repo)["energy_kcal"] == energy
    assert _inventory(repo, PAST)[0]["energy_kcal"] is None
    assert not _inventory(repo, END)
    assert [tuple(r) for r in repo.rows("SELECT * FROM source_revision ORDER BY revision_id")][
        : len(history)
    ] == history
    assert repo.one("SELECT COUNT(*) FROM workout_event")[0] == 1


@pytest.mark.parametrize(
    "a,b",
    [((320, "kcal"), (350, "kcal")), ((350, "kJ"), (350, "kcal")), ((350, "kcal"), (350, "kJ"))],
)
def test_header_conflict_cannot_fall_through_to_old_statistic_or_reopen_on_reimport(repo, a, b):
    _import(repo, *a, stats=True)
    changed = _import(repo, *b, stats=True)
    assert changed.records_updated == 1 and changed.records_deduplicated == 0
    assert "对应日期核对" in import_feedback(changed.as_dict())[1]
    row = _only(repo)
    assert row["energy_kcal"] is None
    review = row["energy_review"]
    assert {(v["value"], v["unit"]) for v in review["variants"]} == {a, b}
    assert "待核对" in row["energy_source"]
    key = next(v["key"] for v in review["variants"] if v["value"] == 350 and v["unit"] == "kcal")
    with pytest.raises(ValueError, match="invalid_energy"):
        resolve_energy(repo, row["id"], review["token"], "unseen")
    _historical(repo)
    resolve_energy(repo, row["id"], review["token"], key)
    with pytest.raises(ValueError, match="stale_energy"):
        resolve_energy(repo, row["id"], review["token"], key)
    for pair in (b, a):
        _import(repo, *pair, stats=True)
        assert _only(repo)["energy_kcal"] == 350
    assert _inventory(repo, PAST)[0]["energy_review"] == review
    assert len(samples_as_of(repo, KNOWN, "workout_statistic")) == 1


def test_later_observation_invalidates_review_and_unknown_unit_cannot_be_chosen(repo):
    _import(repo, 350)
    _import(repo, 350, "unknown")
    row = _only(repo)
    review = row["energy_review"]
    with pytest.raises(ValueError, match="invalid_energy"):
        resolve_energy(repo, row["id"], review["token"], review["variants"][1]["key"])
    _import(repo, 360)
    with pytest.raises(ValueError, match="stale_energy"):
        resolve_energy(repo, row["id"], review["token"], review["variants"][0]["key"])
    assert len(_only(repo)["energy_review"]["variants"]) == 3


def test_same_measured_energy_in_different_units(repo):
    _import(repo, 350)
    _import(repo, "1464.4", "kJ")
    assert _only(repo)["energy_kcal"] == 350
    assert _only(repo)["energy_review"] is None


@pytest.mark.parametrize(
    "variant",
    [
        {"uuid": "another"},
        {"sourceName": "Watch2"},
        {"device": "WatchB"},
        {
            "startDate": "2024-08-10 18:00:00 +0800",
            "endDate": "2024-08-10 19:00:00 +0800",
            "uuid": "night",
        },
        {"uuid": None, "totalDistanceUnit": "mi"},
    ],
)
def test_not_merging_distinct_exercises(repo, variant):
    _import(repo, 350, variant={"uuid": None} if "totalDistanceUnit" in variant else None)
    _import(repo, 350, variant=variant)
    totals = _totals(_inventory(repo))
    assert totals["workout_count"] == 2 and totals["duration_seconds"] == 7200
    assert repo.one("SELECT COUNT(*) FROM workout_event")[0] == 2


def test_selected_weight_remains_selected_across_reordered_rejected_and_chosen_rows(repo):
    _import(repo, weight=82)
    _import(repo, weight=80)
    review = pending_weights(repo)[0]
    choice = next(v["fingerprint"] for v in review["variants"] if v["kg"] == 80)
    resolve_weight(repo, review["token"], choice)
    revisions = repo.one("SELECT COUNT(*) FROM source_revision")[0]
    for value in (80, 82):
        _import(repo, weight=value, entries=ENTRIES[::-1])
        assert not pending_weights(repo)
        assert repo.one("SELECT COUNT(*) FROM source_revision")[0] == revisions
    (row,) = samples_as_of(repo, KNOWN, "health_sample")
    assert row["raw_value"] == "80"
    assert [m["value"] for m in json.loads(row["metadata_json"])["MetadataEntry"][1:]] == [
        "a",
        "a",
        "b",
    ]
    _import(repo, weight=80, entries=ENTRIES[1:])
    assert len(pending_weights(repo)[0]["variants"]) == 2


def test_repeated_keys_preserve_multiplicity_for_events_and_statistics(repo):
    for entries, count in (
        (ENTRIES, 1),
        (ENTRIES[::-1], 1),
        (ENTRIES[1:], 2),
        (ENTRIES + [("tag", "c")], 3),
    ):
        _import(repo, 350, entries=entries, stats=True)
        assert (
            repo.one("SELECT COUNT(*) FROM workout_event")[0]
            == repo.one("SELECT COUNT(*) FROM workout_statistic")[0]
            == count
        )
        assert _only(repo)["energy_kcal"] == 350


def test_migration_preserves_original_ledger_and_unions_event_multiplicity(tmp_path, monkeypatch):
    path = tmp_path / "legacy.db"
    with monkeypatch.context() as patch:
        patch.setattr(apple_workouts, "migrate_apple_workouts", lambda conn: None)
        patch.setattr(
            apple_xml,
            "insert_apple_workout",
            lambda repo, batch, data: (*repo.insert_workout(batch, data), None),
        )
        with closing(Repository(path)) as db:
            _import(db, 320)
            _import(db, 350)
            _import(db, 360, entries=ENTRIES[1:])
            first = db.one("SELECT * FROM workout_event ORDER BY id")
            payload = json.loads(first["metadata_json"])
            payload["MetadataEntry"].reverse()
            db.conn.execute(
                "INSERT INTO workout_event(workout_id,event_type,event_date,metadata_json) VALUES(?,?,?,?)",
                (
                    first["workout_id"],
                    first["event_type"],
                    first["event_date"],
                    json.dumps(payload),
                ),
            )
            db.conn.execute(
                "UPDATE schema_meta SET value='10' WHERE key='repository_migration_revision'"
            )
            prior = _historical(db)
            # The fixture owns these legacy writes. The nested visibility edit
            # must not commit the outer transaction on its behalf.
            db.conn.commit()
    with closing(Repository(path)) as upgraded:
        assert len(_inventory(upgraded, PAST)) == 3
        assert len(_only(upgraded)["energy_review"]["variants"]) == 3
        assert len(samples_as_of(upgraded, KNOWN, "workout_event")) == 2
        assert len(samples_as_of(upgraded, PAST, "workout_event")) == 4
        assert (
            upgraded.one(
                "SELECT COUNT(*) FROM workout_event WHERE record_status='legacy_duplicate_unverified'"
            )[0]
            == 1
        )
        assert [
            tuple(r) for r in upgraded.rows("SELECT * FROM source_revision ORDER BY revision_id")
        ][: len(prior)] == prior


def test_review_form_requires_explicit_selection_and_replay_cannot_apply(repo):
    from streamlit.testing.v1 import AppTest

    _import(repo, 350, "kJ")
    _import(repo, 350)
    script = f"""
from contextlib import closing
from healthzip.db.repository import Repository
from healthzip.ui.workout_page import render_workouts
with closing(Repository({str(repo.path)!r})) as repo:
    render_workouts(repo, window_start={START!r}, window_end={END!r}, cutoff_time={KNOWN!r})
"""
    app = AppTest.from_string(script, default_timeout=30)
    app.session_state["body_replay"] = True
    app.run()
    assert not app.exception and app.warning and not app.radio
    app.session_state["body_replay"] = False
    app.run()
    assert not app.exception and len(app.radio) == 1 and app.button[0].disabled
    assert "83.65 kcal" in app.radio[0].options[0]
    target = _only(repo)["energy_review"]["variants"][1]["key"]
    app.radio[0].set_value(target).run()
    app.button[0].click().run()
    assert not app.exception and app.success and not app.radio
    assert _only(repo)["energy_kcal"] == 350
