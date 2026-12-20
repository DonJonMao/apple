"""Deterministic, synthetic Apple Health export for the Phase 5 report checks."""
from xml.etree.ElementTree import Element, SubElement, tostring
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from healthzip.importers.apple_xml import import_apple_zip
from tests.synthetic_arrival import fixture_sql

ZONE = "Asia/Shanghai"
DUPLICATE_DAY = "2026-11-07"
MIXED_DAY = "2026-11-08"
SINGLE_DAY = "2026-11-09"
BODY_DAY = "2026-11-10"
MIDNIGHT_DAY = "2026-11-11"
MIDNIGHT_END = "2026-11-12"
EMPTY_DAY = "2026-11-06"
EARLY_CUTOFF = f"{DUPLICATE_DAY}T10:00:00+08:00"
CUTOFF = f"{MIDNIGHT_END}T20:00:00+08:00"
REVISED_CUTOFF = "2026-11-13T20:00:00+08:00"
WATCH = "合成跑步手表"
APP = "合成训练 App"
BODY_SOURCE = "合成分类设备"
DEEP = "HKCategoryValueSleepAnalysisAsleepDeep"
CORE = "HKCategoryValueSleepAnalysisAsleepCore"
STOOD = "HKCategoryValueAppleStandHourStood"
UNKNOWN = "HKCategoryValueAppleStandHourFuture"

WORKOUTS = (
    ("duplicate-watch", WATCH, DUPLICATE_DAY, "09:00:00", DUPLICATE_DAY, "09:30:00", 5, 30),
    ("duplicate-app", APP, DUPLICATE_DAY, "09:00:00", DUPLICATE_DAY, "09:30:00", 5, 30),
    ("mixed-watch", WATCH, MIXED_DAY, "09:00:00", MIXED_DAY, "09:30:00", 5, 30),
    ("mixed-app", APP, MIXED_DAY, "09:00:00", MIXED_DAY, "09:30:00", 5, 30),
    ("mixed-independent", WATCH, MIXED_DAY, "16:00:00", MIXED_DAY, "16:20:00", 3, 20),
    ("single-run", WATCH, SINGLE_DAY, "09:00:00", SINGLE_DAY, "09:30:00", 5, 30),
    ("midnight-run", WATCH, MIDNIGHT_DAY, "23:50:00", MIDNIGHT_END, "00:20:00", 5, 30),
)
SAMPLES = (
    ("deep", "HKCategoryTypeIdentifierSleepAnalysis", "02:00:00", "02:30:00", DEEP, None),
    ("stood", "HKCategoryTypeIdentifierAppleStandHour", "09:00:00", "10:00:00", STOOD, None),
    ("unknown", "HKCategoryTypeIdentifierAppleStandHour", "10:00:00", "11:00:00", UNKNOWN, None),
    ("missing", "HKCategoryTypeIdentifierAppleStandHour", "11:00:00", "12:00:00", None, None),
    ("zero", "HKQuantityTypeIdentifierActiveEnergyBurned", "12:00:00", "12:30:00", "0", "kcal"),
    ("rhr", "HKQuantityTypeIdentifierRestingHeartRate", "13:00:00", "13:00:00", "58", "count/min"),
)


def seed_zip(path):
    export = Element("HealthData", locale="en_US")
    SubElement(export, "ExportDate", value="2026-11-12 12:00:00 +0800")
    for identity, source, first, start, last, end, distance, duration in WORKOUTS:
        workout = SubElement(export, "Workout", uuid=identity, workoutActivityType="HKWorkoutActivityTypeRunning",
            sourceName=source, sourceVersion="1", device=source,
            startDate=f"{first} {start} +0800", endDate=f"{last} {end} +0800",
            totalDistance=str(distance), totalDistanceUnit="km", duration=str(duration), durationUnit="min")
        SubElement(workout, "MetadataEntry", key="HKIndoorWorkout", value="0")
    for identity, kind, start, end, value, unit in SAMPLES:
        record = SubElement(export, "Record", uuid=identity, type=kind, sourceName=BODY_SOURCE, sourceVersion="1",
            device="合成手表", startDate=f"{BODY_DAY} {start} +0800", endDate=f"{BODY_DAY} {end} +0800")
        if value is not None:
            record.set("value", value)
        if unit:
            record.set("unit", unit)
    member = ZipInfo("apple_health_export/export.xml", (2026, 11, 12, 12, 0, 0))
    member.compress_type = ZIP_DEFLATED
    with ZipFile(path, "w") as archive:
        archive.writestr(member, tostring(export, encoding="utf-8", xml_declaration=True))
    return path


def import_fixture(repo, path):
    """Use the real importer, then set only test availability to fixed instants."""
    imported = import_apple_zip(seed_zip(path), repo)
    assert imported.status == "completed"
    assert imported.records_inserted == len(WORKOUTS) + len(SAMPLES)
    assert (repo.count("workout"), repo.count("health_sample")) == (len(WORKOUTS), len(SAMPLES))
    for identity, _, _, _, day, end, _, _ in WORKOUTS:
        available = f"{day}T{end}+08:00"
        if identity == "duplicate-app":
            available = f"{day}T12:00:00+08:00"
        fixture_sql(repo.conn, """
            UPDATE source_revision SET available_at=? WHERE table_name='workout' AND record_id=(
                SELECT id FROM workout WHERE source_record_id=?)
            """, (available, identity))
    for identity, _, _, end, _, _ in SAMPLES:
        fixture_sql(repo.conn, """
            UPDATE source_revision SET available_at=? WHERE table_name='health_sample' AND record_id=(
                SELECT id FROM health_sample WHERE source_record_id=?)
            """, (f"{BODY_DAY}T{end}+08:00", identity))
    repo.conn.commit()
    return imported


def sample_correction(repo, identity, raw, category, normalized):
    """Insert a new actual source revision through the normal SQLite source trigger."""
    record_id = repo.one("SELECT id FROM health_sample WHERE source_record_id=?", (identity,))[0]
    repo.conn.execute("UPDATE health_sample SET raw_value=?, category_value=?, normalized_value=? WHERE id=?",
                      (raw, category, normalized, record_id))
    latest = repo.one("SELECT MAX(revision_id) FROM source_revision WHERE table_name='health_sample' AND record_id=?",
                      (record_id,))[0]
    fixture_sql(repo.conn, "UPDATE source_revision SET available_at=? WHERE revision_id=?",
                      ("2026-11-13T09:00:00+08:00", latest))
    repo.conn.commit()
    return latest
