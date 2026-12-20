"""Exercise cross-page versioning, replay and real schema upgrades independently of ZIP bytes."""

import json
from contextlib import closing
from xml.etree.ElementTree import Element, SubElement, tostring
from zipfile import ZipFile

import pytest

from healthzip.analytics.body_metrics import analyze_body_metric
from healthzip.analytics.workouts import scoped_workout_inventory, workout_inventory
from healthzip.db.apple_workouts import resolve_energy
from healthzip.db.repository import Repository
from healthzip.importers.apple_xml import import_apple_zip
from healthzip.ui.settings_page import import_feedback

WINDOW = dict(window_start="2026-10-11T00:00:00+08:00", window_end="2026-10-12T00:00:00+08:00")
NOW = "2099-01-01T00:00:00Z"


@pytest.fixture
def repo(tmp_path):
    with closing(Repository(tmp_path / "fresh.db")) as db:
        yield db


def upload(db, value, *, unit="kcal", version="1", sync="run-x", child="320", tag=""):
    root = Element("HealthData")
    SubElement(root, "ExportDate", value=str(db.one("SELECT count(*) FROM import_batch")[0] + 1))
    times = dict(startDate="2026-10-11 11:00:00 +0800", endDate="2026-10-11 12:00:00 +0800")
    w = SubElement(
        root,
        "Workout",
        workoutActivityType="HKWorkoutActivityTypeRunning",
        device="synthetic",
        sourceName="test-watch",
        duration="60",
        durationUnit="min",
        totalDistance="5.25",
        totalDistanceUnit="km",
        **times,
    )
    if value is not None:
        w.set("totalEnergyBurned", str(value))
        w.set("totalEnergyBurnedUnit", unit)
    if sync:
        SubElement(w, "MetadataEntry", key="HKMetadataKeySyncIdentifier", value=sync)
        SubElement(w, "MetadataEntry", key="HKMetadataKeySyncVersion", value=version)
    if child:
        SubElement(
            w,
            "WorkoutStatistics",
            type="HKQuantityTypeIdentifierActiveEnergyBurned",
            sum=child,
            unit="kcal",
            **times,
        )
    for c in tag:
        event = SubElement(w, "WorkoutEvent", type="pause", date="2026-10-11 11:11:11 +0800")
        for part in "abc" if c == "a" else "cba":
            SubElement(event, "MetadataEntry", key="tag", value=part)
    f = db.path.with_suffix(".zip")
    with ZipFile(f, "w") as z:
        z.writestr("apple_health_export/export.xml", tostring(root))
    receipt = import_apple_zip(f, db)
    assert receipt.status == "completed", receipt.error_samples
    return import_feedback(receipt.as_dict())[1]


def inventory(db, when=NOW):
    (row,) = scoped_workout_inventory(db, cutoff_time=when, **WINDOW)["rows"]
    return row


def body(db, when=NOW):
    data = analyze_body_metric(db, "active_energy_kcal", cutoff_time=when, **WINDOW)
    return [s["current"]["recorded_total"] for s in data["value"]["streams"]]


def test_pending_energy_cannot_escape_via_activity_page(repo):
    upload(repo, 320)
    old = repo.one("SELECT published_at FROM fact_publication WHERE input_change=1 ORDER BY sequence DESC LIMIT 1")[0]
    assert body(repo) == [320]
    upload(repo, 350, version="2")
    assert inventory(repo)["energy_kcal"] is None
    assert body(repo) == []
    assert body(repo, old) == [320]
    row = inventory(repo)
    review = row["energy_review"]
    resolve_energy(repo, row["id"], review["token"], review["variants"][1]["key"])
    assert inventory(repo)["energy_kcal"] == 350
    assert body(repo) == []


def test_choice_retains_matching_statistic_without_summing_two_reports(repo):
    upload(repo, 320)
    upload(repo, 350, version="2", child="350")
    row = inventory(repo)
    review = row["energy_review"]
    resolve_energy(repo, row["id"], review["token"], review["variants"][1]["key"])
    assert body(repo) == [350]
    assert repo.one("SELECT count(*) FROM workout_statistic")[0] == 2


@pytest.mark.parametrize("unit", ["mysterious", ""])
def test_unknown_unit_is_neither_a_backfill_nor_permission_to_use_a_statistic(repo, unit):
    upload(repo, None, child=None)
    receipt = upload(repo, 78, unit=unit)
    assert "已补齐" not in receipt and "核对" in receipt
    row = inventory(repo)
    assert row["energy_kcal"] is None and not body(repo)
    review = row["energy_review"]
    assert review["variants"][0]["unit"] == unit
    with pytest.raises(ValueError, match="invalid_energy"):
        resolve_energy(repo, row["id"], review["token"], review["variants"][0]["key"])


def test_new_version_of_rejected_value_reopens_without_duplicate_options(repo):
    upload(repo, 320)
    upload(repo, 350, version="2")
    row = inventory(repo)
    review = row["energy_review"]
    resolve_energy(repo, row["id"], review["token"], review["variants"][1]["key"])
    upload(repo, 320)
    assert inventory(repo)["energy_kcal"] == 350
    upload(repo, 320, version="3")
    assert inventory(repo)["energy_kcal"] is None
    next_review = inventory(repo)["energy_review"]
    assert len(next_review["variants"]) == 2
    assert next_review["token"] != review["token"]
    with pytest.raises(ValueError, match="stale_energy"):
        resolve_energy(repo, row["id"], review["token"], review["variants"][0]["key"])
    resolve_energy(repo, row["id"], next_review["token"], next_review["variants"][0]["key"])
    upload(repo, 320, version="3")
    upload(repo, 350, version="2")
    assert inventory(repo)["energy_kcal"] == 320


def test_replay_and_another_connection_block_stale_or_inapplicable_choice(repo):
    upload(repo, 320)
    upload(repo, 350, version="2")
    row = inventory(repo)
    review = row["energy_review"]
    args = (row["id"], review["token"], review["variants"][0]["key"])
    with pytest.raises(ValueError, match="read_only"):
        resolve_energy(repo, *args, read_only=True)
    with closing(Repository(repo.path)) as concurrent:
        upload(concurrent, 380, version="3")
        n = concurrent.one("SELECT count(*) FROM source_revision")[0]
    with pytest.raises(ValueError, match="stale_energy"):
        resolve_energy(repo, *args)
    assert repo.one("SELECT count(*) FROM source_revision")[0] == n
    assert len(inventory(repo)["energy_review"]["variants"]) == 3


def test_identical_event_permutations_retain_true_multiplicity(repo):
    for tags, n in [("a", 1), ("b", 1), ("ab", 2), ("ba", 2), ("abb", 3)]:
        upload(repo, 0, tag=tags)
        assert repo.one("SELECT count(*) FROM workout_event")[0] == n
        assert workout_inventory(repo)["rows"][0]["energy_kcal"] == 0
    entries = json.loads(repo.one("SELECT metadata_json FROM workout_event ORDER BY id")[0])[
        "MetadataEntry"
    ]
    assert [v["value"] for v in entries] == list("abc")


def test_historical_projection_does_not_issue_a_write_token(repo):
    upload(repo, 320)
    upload(repo, 350, version="2")
    (row,) = scoped_workout_inventory(repo, cutoff_time=NOW, read_only=True, **WINDOW)["rows"]
    review = row["energy_review"]
    assert review["token"] is None
    with pytest.raises(ValueError, match="stale_energy"):
        resolve_energy(repo, row["id"], None, review["variants"][1]["key"])
    assert inventory(repo)["energy_kcal"] is None


def test_original_bytes_can_recover_a_distinct_id_lost_by_a_legacy_import(repo, monkeypatch):
    from healthzip.importers import apple_xml

    upload(repo, 350, sync="session-A")
    # Model the legacy reader reporting completion without retaining the
    # second identifier. Never remove or edit a recorded source revision.
    with monkeypatch.context() as old:
        old.setattr(apple_xml, "insert_apple_workout", lambda *args: (1, False, None))
        upload(repo, 350, sync="session-B")
    archive = repo.path.with_suffix(".zip")
    with repo.transaction() as conn:
        conn.execute(
            "UPDATE import_batch SET apple_scope_json=json_remove(apple_scope_json,'$.workout_identity')"
        )
    assert repo.count("workout") == 1
    receipt = import_apple_zip(archive, repo)
    assert receipt.records_inserted == 1
    assert receipt.category_counts["general"] == {"added": 1, "existing": 0}
    assert repo.count("workout") == 2
    assert import_apple_zip(archive, repo).status == "already_imported"


@pytest.mark.parametrize("sync", ["run-from-legacy", None])
def test_upgrade_honors_source_identity_without_uuid_and_preserves_prior_ledger(
    tmp_path, monkeypatch, sync
):
    from healthzip.db import apple_workouts
    from healthzip.importers import apple_xml

    path = tmp_path / "old.db"
    with monkeypatch.context() as old:
        old.setattr(apple_workouts, "migrate_apple_workouts", lambda c: None)
        old.setattr(
            apple_xml,
            "insert_apple_workout",
            lambda db, b, data: (*db.insert_workout(b, data), None),
        )
        with closing(Repository(path)) as db:
            upload(db, 320, sync=sync, tag="a")
            upload(db, 350, sync=sync, tag="b")
            with db.transaction() as conn:
                conn.execute(
                    "UPDATE schema_meta SET value='10' WHERE key='repository_migration_revision'"
                )
            prior = [
                tuple(r) for r in db.rows("SELECT * FROM source_revision ORDER BY revision_id")
            ]
    with closing(Repository(path)) as db:
        item = inventory(db)
        assert item["energy_kcal"] is None and item["duration_seconds"] == 3600
        assert {v["kcal"] for v in item["energy_review"]["variants"]} == {320, 350}
        assert not body(db)
        after = [tuple(r) for r in db.rows("SELECT * FROM source_revision ORDER BY revision_id")]
        assert after[: len(prior)] == prior
        assert db.one("SELECT count(*) FROM workout_event WHERE record_status='active'")[0] == 1
    with closing(Repository(path)) as db:
        assert [
            tuple(r) for r in db.rows("SELECT * FROM source_revision ORDER BY revision_id")
        ] == after


def test_legacy_independent_weight_choices_survive_reordered_xml(tmp_path, monkeypatch):
    from healthzip.db import apple_history
    from healthzip.db.apple_history import pending_weights, resolve_weight

    path = tmp_path / "scale.db"

    def weigh(db, kg, letters):
        root = Element("HealthData")
        dt = "2026-10-11 17:10:00 +0800"
        r = SubElement(
            root,
            "Record",
            type="HKQuantityTypeIdentifierBodyMass",
            sourceName="Scale",
            device="Test",
            value=str(kg),
            unit="kg",
            startDate=dt,
            endDate=dt,
        )
        SubElement(r, "MetadataEntry", key="HKMetadataKeySyncIdentifier", value="weight-x")
        for letter in letters:
            SubElement(r, "MetadataEntry", key="k", value=letter)
        f = db.path.with_suffix(".zip")
        with ZipFile(f, "w") as z:
            z.writestr("apple_health_export/export.xml", tostring(root))
        assert import_apple_zip(f, db).status == "completed"

    with monkeypatch.context() as old, closing(Repository(path)) as db:
        old.setattr(apple_history, "_weight_identity", lambda row: row["fingerprint"])
        weigh(db, 81, "abb")
        weigh(db, 80, "abb")
        resolve_weight(db, pending_weights(db)[0]["token"], "independent")
        weigh(db, 80, "bba")
        assert len(pending_weights(db)[0]["variants"]) == 3
        with db.transaction() as conn:
            conn.execute(
                "UPDATE schema_meta SET value='11' WHERE key='repository_migration_revision'"
            )
    with closing(Repository(path)) as upgraded:
        assert not pending_weights(upgraded)
        assert sorted(
            row[0]
            for row in upgraded.rows(
                "SELECT normalized_value FROM health_sample WHERE record_status='active'"
            )
        ) == [80, 81]
        assert upgraded.one("SELECT selection FROM apple_weight_decision")[0] == "independent"
