"""Current quality facts and received batch history have different denominators."""
from contextlib import closing
from zipfile import ZipFile

import pytest

from healthzip.db.repository import Repository
from healthzip.importers.apple_xml import import_apple_zip
from healthzip.importers.csv_importers import (
    import_measurements_csv,
    import_nutrition_csv,
    import_strength_csv,
)
from healthzip.importers.incremental import import_json_payload
from healthzip.quality import inventory, readiness, sample_coverage
from healthzip.strength_log import (
    delete_strength_session,
    restore_strength_session,
    save_strength_log,
)
from healthzip.training import TrainingService

DATES = ["2024-02-28", "2024-02-29", "2024-03-01", "2024-03-05"]


def measurement(index, value, **extra):
    return dict(id=str(index), type="weight_body_mass", date=DATES[index] + "T23:59:59-08:00",
                unit="kg", value=value, source="合成秤", **extra)


def submit(repo, *samples, **others):
    return import_json_payload({"samples": list(samples), **others}, repo, source_name="phone")


def legacy(repo, day):
    return save_strength_log(repo, session_date=day, started_at=day + "T11:00:00Z", name="训练",
                             notes="", sets=[dict(exercise_name="卧推", reps=8, weight_kg=60)])


def test_batches_follow_receipts_even_when_facts_do_not_change(db_path):
    with closing(Repository(db_path)) as repo:
        assert submit(repo, measurement(2, 71)).new == 1
        assert len(inventory(repo)["batches"]) == 1
    with closing(Repository(db_path)) as repo:
        assert submit(repo, measurement(2, 71)).duplicate == 1
        assert submit(repo, measurement(2, "bad")).invalid == 1
    with closing(Repository(db_path, read_only=True)) as repo:
        view = inventory(repo)
        assert view["batches"] == [dict(r) for r in repo.rows("SELECT * FROM import_batch ORDER BY id")]
        assert [(r["status"], r["records_new"], r["records_duplicate"], r["records_invalid"])
                for r in view["batches"]] == [
            ("completed", 1, 0, 0), ("completed", 0, 1, 0), ("partial_failed", 0, 0, 1)]
        assert view["sample_types"][0]["n"] == repo.one("SELECT count(*) FROM source_revision")[0] == 1


def test_inventory_pins_current_rows_and_receipts_together(db_path, monkeypatch):
    with closing(Repository(db_path)) as repo, closing(Repository(db_path)) as writer:
        assert submit(repo, measurement(0, 70)).new == 1
        original = repo.rows
        written = []

        def insert_between(statement, *args, **kwargs):
            if not written and "FROM import_batch" in statement:
                written.append(submit(writer, measurement(1, 71)).new)
            return original(statement, *args, **kwargs)

        monkeypatch.setattr(repo, "rows", insert_between)
        first = inventory(repo)
        assert written == [1]
        assert first["sample_types"][0]["n"] == len(first["batches"]) == 1
        refreshed = inventory(repo)
        assert refreshed["sample_types"][0]["n"] == len(refreshed["batches"]) == 2


def test_legacy_delete_and_restore_keep_evidence(db_path):
    with closing(Repository(db_path)) as repo:
        sid = legacy(repo, DATES[2])["session_id"]
        assert readiness(repo)["strength"]["valid_samples"] == 1
        assert delete_strength_session(repo, sid) == 1
    with closing(Repository(db_path, read_only=True)) as repo:
        assert inventory(repo)["external"]["strength_set"] == readiness(repo)["strength"]["valid_samples"] == 0
        assert repo.one("SELECT count(*) FROM strength_set WHERE deleted_at IS NOT NULL")[0] == 1
        deletion = repo.one("SELECT deleted_at FROM strength_session WHERE id=?", (sid,))[0]
    with closing(Repository(db_path)) as repo:
        restore_strength_session(repo, sid, deleted_at=deletion)
    with closing(Repository(db_path, read_only=True)) as repo:
        assert inventory(repo)["external"]["strength_set"] == readiness(repo)["strength"]["valid_samples"] == 1
        assert repo.one("SELECT count(*) FROM strength_set")[0] == 1


@pytest.mark.parametrize("standalone", [True, False])
def test_pending_legacy_edit_excludes_only_its_target(db_path, tmp_path, standalone):
    with closing(Repository(db_path)) as repo:
        service = TrainingService(repo)
        linked = legacy(repo, DATES[2])["set_ids"][0]
        csv = tmp_path / "strength.csv"
        csv.write_text("date,exercise_name,reps,weight_kg\n2024-03-01,深蹲,8,50\n")
        assert import_strength_csv(csv, repo)["inserted"] == 1
        unlinked = repo.one("SELECT id FROM strength_set WHERE session_id IS NULL")[0]
        target = unlinked if standalone else linked
        assert readiness(repo)["strength"]["valid_samples"] == 2
        assert service.edit_legacy_set(target, {"reps": 9}, base_revision=1)["status"] == "saved"
        stale = service.edit_legacy_set(target, {"reps": 10}, base_revision=1)
        assert stale["status"] == "conflicted"
    with closing(Repository(db_path)) as repo:
        assert inventory(repo)["external"]["strength_set"] == readiness(repo)["strength"]["valid_samples"] == 1
        service = TrainingService(repo)
        assert service.get_set(target)["reps"] == 9
        service.resolve_conflict(stale["conflict_id"], choice="keep_current")
    with closing(Repository(db_path, read_only=True)) as repo:
        assert inventory(repo)["external"]["strength_set"] == readiness(repo)["strength"]["valid_samples"] == 2


def test_parent_tombstone_and_unconfirmed_execution(db_path):
    with closing(Repository(db_path)) as repo:
        svc = TrainingService(repo)
        start = "2024-03-01T10:00:00Z"
        svc.start_session(session_id="s", started_at=start)
        svc.add_exercise("s", "psa.ex.smith_incline_press", {}, session_exercise_id="x")
        svc.add_set("x", dict(completion_state="completed", reps=8, started_at=start,
                              ended_at="2024-03-01T10:01:00Z"), set_id="done")
        svc.add_set("x", set_id="draft")
        assert inventory(repo)["external"]["strength_set"] == readiness(repo)["strength"]["valid_samples"] == 1
        svc.delete_session("s", base_revision=1, expected_children=svc.child_digest("s"))
    with closing(Repository(db_path, read_only=True)) as repo:
        assert repo.one("SELECT count(*) FROM strength_set WHERE deleted_at IS NULL")[0] == 2
        assert inventory(repo)["external"]["strength_set"] == readiness(repo)["strength"]["valid_samples"] == 0


@pytest.mark.parametrize("as_of,days,indices", [
    ("2024-03-01", 2, [1, 2]), ("2024-03-01", 1, [2]), ("2024-02-27", 1, []),
    ("2024-03-05", 1, [3]), ("2024-03-01", None, [0, 1, 2]),
])
def test_explicit_local_day_across_sources(db_path, tmp_path, as_of, days, indices):
    food, csv = tmp_path / "food.csv", tmp_path / "scale.csv"
    food.write_text("date,log_status\n" + "".join(day + ",complete\n" for day in DATES))
    csv.write_text("date,measurement,value,unit\n" + "".join(day + ",weight,60,kg\n" for day in DATES))
    with closing(Repository(db_path)) as repo:
        assert import_nutrition_csv(food, repo)["inserted"] == 4
        assert import_measurements_csv(csv, repo)["inserted"] == 4
        for i, day in enumerate(DATES):
            legacy(repo, day)
            item = dict(id=str(i), start=day + "T00:00:00+08:00",
                        end=day + "T00:30:00+08:00", name="Walk")
            assert submit(repo, measurement(i, 70 + i), workouts=[item]).new == 2
    with closing(Repository(db_path, read_only=True)) as repo:
        selected = sample_coverage(repo, "body_mass_kg", days, as_of)
        assert [(r["source_record_id"], r["normalized_value"]) for r in selected["rows"]] == [
            ("phone:" + str(i), 70 + i) for i in indices]
        if days is None:
            return
        quality = readiness(repo, window_days=days, as_of=as_of)
        weight = quality["body_mass"]
        assert (weight["valid_samples"], weight["observed_days"]) == (2 * len(indices), len(indices))
        assert weight["first_date"] == (DATES[indices[0]] if indices else None)
        assert weight["last_date"] == (DATES[indices[-1]] if indices else None)
        assert quality["strength"]["valid_samples"] == quality["workouts"]["n"] == len(indices)
        assert quality["nutrition"]["days"] == quality["nutrition"]["complete_days"] == len(indices)
        assert inventory(repo)["sample_types"][0]["n"] == 4


def test_implicit_date_keeps_later_external_readings(db_path):
    with closing(Repository(db_path)) as repo:
        assert submit(repo, measurement(0, 70)).new == 1
        legacy(repo, DATES[-1])
        report = readiness(repo, window_days=1)
        assert report["body_mass"]["valid_samples"] == report["strength"]["valid_samples"] == 1


def test_recalculation_follows_correction_then_deletion(db_path):
    with closing(Repository(db_path)) as repo:
        assert submit(repo, measurement(2, 72, sync_version=1)).new == 1
        assert readiness(repo, as_of=DATES[2])["body_mass"]["valid_samples"] == 1
        moved = dict(measurement(3, 73, sync_version=2), id="2")
        assert submit(repo, moved).updated == 1
    with closing(Repository(db_path)) as repo:
        assert readiness(repo, as_of=DATES[2])["body_mass"]["valid_samples"] == 0
        assert readiness(repo, as_of=DATES[3])["body_mass"]["valid_samples"] == 1
        assert submit(repo, deleted=[dict(id="2", sync_version=3)]).deleted == 1
    with closing(Repository(db_path, read_only=True)) as repo:
        assert not sample_coverage(repo, "body_mass_kg")["rows"]
        assert not inventory(repo)["sample_types"] and repo.count("health_sample") == 2


def test_reordered_hrv_remains_two_observations(db_path, tmp_path):
    path = tmp_path / "hrv.zip"
    source = ('<Record type="HKQuantityTypeIdentifierHeartRateVariabilitySDNN" unit="ms" value="30" '
              'uuid="8f864b07-f25d-41ab-bd1a-cc628a96aeba" sourceName="Watch" device="W" sourceVersion="1" '
              'startDate="2024-03-01 08:00:00 +0800" endDate="2024-03-01 08:01:00 +0800">')
    a = '<MetadataEntry key="HKMetadataKeySyncIdentifier" value="x"/>'
    b = '<MetadataEntry key="HKMetadataKeySyncVersion" value="1"/>'
    other = source.replace("8f864b07", "1f864b07").replace('value="30"', 'value="60"').replace("08:", "09:")
    for first, second in ((a, b), (b, a)):
        with ZipFile(path, "w") as export:
            export.writestr("export.xml", "<HealthData>" + source + first + second + "</Record>"
                            + other + "</Record></HealthData>")
        with closing(Repository(db_path)) as repo:
            assert import_apple_zip(path, repo).status == "completed"
    with closing(Repository(db_path, read_only=True)) as repo:
        view = inventory(repo)
        assert len(view["batches"]) == 2
        assert view["sample_types"][0]["n"] == readiness(repo)["hrv_sdnn"]["valid_samples"] == 2
        readings = sample_coverage(repo, "hrv_sdnn_ms")["rows"]
        assert [(r["id"], r["normalized_value"]) for r in readings] == [(1, 30), (2, 60)]
        assert [(e["id"], e["import_batch_id"]) for e in readings[0]["sample_evidence"]] == [(1, 1), (3, 2)]
        assert repo.count("health_sample") == 3
