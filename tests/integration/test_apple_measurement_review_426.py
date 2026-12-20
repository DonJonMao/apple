"""Independent Apple ZIP inputs through source import, temporal views, reports and decisions."""

import json
import sqlite3
from contextlib import closing
from xml.etree.ElementTree import Element, SubElement, tostring
from zipfile import ZipFile

import pytest

from healthzip.analytics.body_metrics import analyze_body_metric
from healthzip.analytics.body_questions import question_views
from healthzip.analytics.workouts import _totals, scoped_workout_inventory, workout_inventory
from healthzip.analytics.workspaces import analyze_workspace
from healthzip.db.apple_history import pending_weights, resolve_weight
from healthzip.db.apple_workouts import resolve_energy
from healthzip.db.repository import Repository
from healthzip.db.temporal_schema import samples_as_of
from healthzip.importers.apple_xml import import_apple_zip
from healthzip.ui.body_pages import weight_summaries

WINDOW = dict(window_start="2026-10-11T00:00:00+08:00", window_end="2026-10-12T00:00:00+08:00")
NOW = "2099-01-01T00:00:00Z"
AT = "2026-10-11 %s:00 +0800"
RUN = dict(startDate=AT % "11:00", endDate=AT % "12:00")
UID = "fa9fe6ed-656e-41aa-a63b-afa874f1aa48"
OTHER = "65de8747-bc35-45c2-8956-b6e19578851f"


@pytest.fixture
def db(tmp_path):
    with closing(Repository(tmp_path / "measurements.sqlite")) as repo:
        yield repo


def _import(db, build):
    n = db.one("SELECT count(*) FROM import_batch")[0] + 1
    xml = Element("HealthData")
    SubElement(xml, "ExportDate", value=str(n))
    build(xml)
    path = db.path.with_suffix(".zip")
    with ZipFile(path, "w") as z:
        z.writestr("apple_health_export/export.xml", tostring(xml))
    return import_apple_zip(path, db)


def run(
    db,
    *,
    sync="run",
    version="1",
    uid=None,
    source="fixture",
    device="test-watch",
    kind="Running",
    distance="4.001",
    unit="km",
    duration="60",
    time_unit="min",
    header="350",
    stats=(),
):
    def build(xml):
        attrs = dict(
            sourceName=source,
            device=device,
            workoutActivityType="HKWorkoutActivityType" + kind,
            duration=duration,
            durationUnit=time_unit,
            uuid=uid,
            totalDistance=distance,
            totalDistanceUnit=unit,
            totalEnergyBurned=header,
            totalEnergyBurnedUnit="kcal" if header else None,
            **RUN,
        )
        w = SubElement(xml, "Workout", **{k: v for k, v in attrs.items() if v is not None})
        if sync:
            SubElement(w, "MetadataEntry", key="HKMetadataKeySyncIdentifier", value=sync)
            SubElement(w, "MetadataEntry", key="HKMetadataKeySyncVersion", value=version)
        for raw, units, end in stats:
            SubElement(
                w,
                "WorkoutStatistics",
                type="HKQuantityTypeIdentifierActiveEnergyBurned",
                sum=str(raw),
                unit=units,
                startDate=RUN["startDate"],
                endDate=AT % end,
            )

    result = _import(db, build)
    assert result.status == "completed", result.error_samples


def mass(db, kg, *, hour="18:00", uid=UID, device="test-scale", source="fixture", reverse=False):
    def build(xml):
        w = SubElement(
            xml,
            "Record",
            type="HKQuantityTypeIdentifierBodyMass",
            sourceName=source,
            device=device,
            unit="kg",
            value=str(kg),
            startDate=AT % hour,
            endDate=AT % hour,
        )
        if uid:
            w.set("uuid", uid)
        for k in "abb" if not reverse else "bba":
            SubElement(w, "MetadataEntry", key="tag", value=k)

    result = _import(db, build)
    assert result.status == "completed", result.error_samples


def rows(db, when=NOW, read_only=False):
    items = scoped_workout_inventory(db, **WINDOW, cutoff_time=when, read_only=read_only)["rows"]
    if when == NOW:
        assert _totals(items) == _totals(workout_inventory(db)["rows"])
    return items


def active(db, when=NOW):
    stats = analyze_body_metric(db, "active_energy_kcal", **WINDOW, cutoff_time=when)
    return [s["current"]["recorded_total"] for s in stats["value"]["streams"]]


def readback(db):
    with closing(sqlite3.connect(db.path.as_uri() + "?mode=ro", uri=True)) as conn:
        conn.row_factory = sqlite3.Row
        (item,) = conn.execute("SELECT * FROM workout WHERE record_status='active'")
        return dict(item)


@pytest.mark.parametrize("reverse", [True, False])
@pytest.mark.parametrize(
    "a,b", [("4.001", "4001"), ("4", "4000"), ("0.029", "29"), ("3.14159", "3141.59")]
)
def test_only_one_header_after_equivalent_unit_reimport(db, a, b, reverse):
    for distance, unit in [(a, "km"), (b, "m")][::-1] if reverse else [(a, "km"), (b, "m")]:
        run(db, distance=distance, unit=unit)
    (item,) = rows(db)
    assert item["duration_seconds"] == 3600 and item["energy_kcal"] == 350
    record = readback(db)
    assert record["distance_value"] == float(b) and record["distance_unit"] == "m"
    (variant,) = json.loads(record["apple_fields_json"])["distance"]["variants"]
    assert {(v["raw"], v["unit"]) for v in [variant, *variant["observations"]]} == {
        (a, "km"),
        (b, "m"),
    }
    assert not item["measurement_reviews"]


@pytest.mark.parametrize("missing", ["distance", "duration"])
@pytest.mark.parametrize("first", [True, False])
def test_backfill_both_orders_does_not_clear_known_value(db, missing, first):
    cases = [{missing: None}, {}]
    for kwargs in cases if first else cases[::-1]:
        run(db, uid=UID, **kwargs)
    with closing(Repository(db.path)) as second:
        (item,) = rows(second)
        assert item["duration_seconds"] == 3600 and item["energy_kcal"] == 350
        assert readback(second)["distance_value"] == 4001


@pytest.mark.parametrize(
    "args",
    [
        {"sync": "another"},
        {"device": "other"},
        {"source": "other"},
        {"kind": "Cycling"},
        {"sync": None, "distance": "4.002"},
        {"uid": OTHER},
    ],
)
def test_independent_source_identity(db, args):
    run(
        db,
        sync=None if "sync" in args and args["sync"] is None else "run",
        uid=UID if "uid" in args else None,
    )
    run(db, **args)
    assert _totals(rows(db))["workout_count"] == 2


@pytest.mark.parametrize(
    "name,old,new,column,normalized",
    [
        ("duration", "59.9", "60", "duration_seconds", 3600),
        ("distance", "4.99", "5", "distance_value", 5000),
        ("distance", "4.001000000000000000001", "4.001", "distance_value", 4001),
    ],
)
def test_distinct_measurement_waits_for_current_explicit_decision(
    db, name, old, new, column, normalized
):
    run(db, uid=UID, **{name: old})
    prior = db.one("SELECT published_at FROM fact_publication WHERE input_change=1 ORDER BY sequence DESC LIMIT 1")[0]
    run(db, uid=UID, version="2", **{name: new})
    (item,) = rows(db)
    from healthzip.db.apple_workouts import resolve_measurement

    (review,) = item["measurement_reviews"]
    assert review["field"] == name and len(review["variants"]) == 2
    assert readback(db)[column] is None and item["energy_kcal"] == 350
    assert not rows(db, prior)[0]["measurement_reviews"]
    assert rows(db, read_only=True)[0]["measurement_reviews"][0]["token"] is None
    key = next(v["key"] for v in review["variants"] if v["raw"] == new)
    args = (item["id"], name, review["token"], key)
    with pytest.raises(ValueError, match="read_only"):
        resolve_measurement(db, *args, read_only=True)
    resolve_measurement(db, *args)
    assert readback(db)[column] == normalized
    run(db, uid=UID, **{name: old})
    assert readback(db)[column] == normalized
    with closing(Repository(db.path)) as second:
        run(second, uid=UID, version="3", **{name: old})
    assert readback(db)[column] is None
    with pytest.raises(ValueError, match="stale"):
        resolve_measurement(db, *args)


def test_uuid_choices_survive_wider_scope_and_reversed_export(db):
    mass(db, 78, hour="08:00", uid=OTHER)
    mass(db, 82)
    mass(db, 80)
    (group,) = pending_weights(db)
    assert group["identity"] == "uuid"
    assert [r["raw_value"] for r in samples_as_of(db, NOW)] == ["78"]
    choice = next(v["fingerprint"] for v in group["variants"] if v["kg"] == 80)
    resolve_weight(db, group["token"], choice)
    count = db.one("SELECT count(*) FROM source_revision")[0]
    for kg in (80, 82):
        mass(db, kg, reverse=True)
        assert (
            import_apple_zip(db.path.with_suffix(".zip"), db, include_cycle=True).status
            == "completed"
        )
    with closing(Repository(db.path)) as second:
        assert not pending_weights(second)
        assert second.one("SELECT count(*) FROM source_revision")[0] == count
        (summary,) = weight_summaries(analyze_workspace(second, "体重", **WINDOW, cutoff_time=NOW))
        assert summary["days"][-1]["kg"] == 79 and [item["kg"] for item in summary["latest"]] == [
            80
        ]


@pytest.mark.parametrize(
    "args", [{"uid": OTHER}, {"uid": None}, {"uid": "unreliable"}, {"device": "B"}, {"source": "B"}]
)
def test_weight_uuid_does_not_join_unrelated_measurements(db, args):
    first = args.get("uid", UID)
    mass(db, 82, uid=UID if first == OTHER else first)
    mass(db, 80, **args)
    assert not pending_weights(db) and len(samples_as_of(db, NOW)) == 2


A = (320, "kcal", "12:00")
B = (350, "kcal", "12:00")
PART = (90, "kcal", "11:30")


def question(db, when=NOW):
    (view,) = question_views(
        db,
        **WINDOW,
        cutoff_time=when,
        timezone_name="Asia/Shanghai",
        source_filter=(),
        question_ids=("W5",),
    )
    return [r["value"] for r in view["rows"] if r.get("metric") == "active_energy_kcal"]


@pytest.mark.parametrize("together", [True, False])
def test_whole_conflict_and_temporal_resolution(db, together):
    if together:
        run(db, header=None, stats=[A, B, PART])
    else:
        run(db, header=None, stats=[A, PART])
        old = db.one("SELECT published_at FROM fact_publication WHERE input_change=1 ORDER BY sequence DESC LIMIT 1")[0]
        run(db, header=None, stats=[B])
        assert active(db, old) == [320] and rows(db, old)[0]["energy_kcal"] == 320
    (item,) = rows(db)
    review = item["energy_review"]
    assert {v["kcal"] for v in review["variants"]} == {320, 350}
    assert item["energy_kcal"] is None and active(db) == []
    assert rows(db, read_only=True)[0]["energy_review"]["token"] is None
    pending = db.one("SELECT published_at FROM fact_publication WHERE input_change=1 ORDER BY sequence DESC LIMIT 1")[0]
    assert not question(db)
    selected = next(v["key"] for v in review["variants"] if v["kcal"] == 350)
    args = (item["id"], review["token"], selected)
    resolve_energy(db, *args)
    assert readback(db)["energy_value"] is None
    assert not question(db, pending) and not active(db, pending)
    assert rows(db, pending, read_only=True)[0]["energy_kcal"] is None
    assert question(db) == [350]
    if not together:
        assert question(db, old) == [320] and active(db, old) == [320]
    run(db, header=None, stats=[A, B])
    assert rows(db)[0]["energy_kcal"] == 350 and active(db) == [350]
    with closing(Repository(db.path)) as second:
        run(second, version="2", header=None, stats=[A])
    assert rows(db)[0]["energy_kcal"] is None and active(db) == []
    with pytest.raises(ValueError, match="stale"):
        resolve_energy(db, *args)


@pytest.mark.parametrize(
    "stats,kcal,values,pending",
    [
        ([], None, [], False),
        ([PART], None, [90], False),
        ([A, A], 320, [320], False),
        ([(0, "kcal", "12:00")], 0, [0], False),
        ([B, ("1464.4", "kJ", "12:00")], 350, [350], False),
        ([(350, "unknown", "12:00")], None, [], True),
        ([(350, "unknown", "12:00"), A], None, [], True),
    ],
)
def test_statistics_sources_and_units(db, stats, kcal, values, pending):
    run(db, header=None, stats=stats)
    (row,) = rows(db)
    assert row["energy_kcal"] == kcal and bool(row["energy_review"]) is pending
    assert active(db) == values
    if pending:
        review = row["energy_review"]
        with pytest.raises(ValueError, match="invalid_energy"):
            resolve_energy(db, row["id"], review["token"], review["variants"][0]["key"])


def test_statistic_conflict_without_stable_identity_is_explained_only(db):
    run(db, header=None, sync=None, stats=[A, B])
    (row,) = rows(db)
    review = row["energy_review"]
    assert not review["token"] and not active(db)
    with pytest.raises(ValueError, match="stale"):
        resolve_energy(db, row["id"], None, review["variants"][0]["key"])


def test_partial_write_cannot_publish_a_measurement_without_its_child(db, monkeypatch):
    run(db, header=None, stats=[A])
    with monkeypatch.context() as patch:

        def fail(*args):
            raise ValueError("simulated disk write failure")

        patch.setattr(db, "insert_workout_stat", fail)

        def build(xml):
            w = SubElement(
                xml,
                "Workout",
                workoutActivityType="HKWorkoutActivityTypeRunning",
                sourceName="fixture",
                device="test-watch",
                **RUN,
            )
            SubElement(w, "MetadataEntry", key="HKMetadataKeySyncIdentifier", value="run")
            SubElement(
                w,
                "WorkoutStatistics",
                sum="350",
                unit="kcal",
                type="HKQuantityTypeIdentifierActiveEnergyBurned",
                **RUN,
            )

        assert _import(db, build).status == "partial_failed"
    assert rows(db)[0]["energy_kcal"] == 320 and active(db) == [320]


@pytest.mark.parametrize(
    "first,second,count",
    [
        ({"uid": UID}, {"uid": UID, "sync": "other"}, 2),
        ({"uid": UID}, {"uid": OTHER}, 2),
        ({"uid": UID}, {"uid": UID, "sync": None}, 1),
        ({"uid": UID}, {}, 1),
        ({"source": None}, {"source": None, "distance": "4.2"}, 2),
        ({"uid": UID, "source": None}, {"uid": UID, "source": None, "distance": "4.2"}, 2),
    ],
)
@pytest.mark.parametrize("reverse", [True, False])
def test_identifiers_must_agree_within_the_same_source(db, first, second, count, reverse):
    for args in [second, first] if reverse else [first, second]:
        run(db, **args)
    assert len(rows(db)) == count
    if count == 1:
        run(db, uid=OTHER)
        assert len(rows(db)) == 2


def test_no_source_cannot_authorize_conflict_choice(db):
    run(db, source=None, header=None, stats=[A, B])
    (row,) = rows(db)
    assert row["energy_review"]["token"] is None
    assert not question(db) and not active(db)


def test_distance_disagreement_does_not_publish_a_child_or_change_old_totals(db):
    from healthzip.db.apple_workouts import resolve_measurement

    def send(metric):
        def build(xml):
            w = SubElement(
                xml,
                "Workout",
                workoutActivityType="HKWorkoutActivityTypeRunning",
                sourceName="fixture",
                device="test-watch",
                totalDistance=metric,
                totalDistanceUnit="km",
                uuid=UID,
                **RUN,
            )
            SubElement(
                w,
                "WorkoutStatistics",
                sum="4.8",
                unit="km",
                type="HKQuantityTypeIdentifierDistanceWalkingRunning",
                **RUN,
            )

        assert _import(db, build).status == "completed"

    def distance(when=NOW):
        field = analyze_body_metric(db, "distance_walking_running_m", **WINDOW, cutoff_time=when)
        return [s["current"]["recorded_total"] for s in field["value"]["streams"]]

    send("4.8")
    old = db.one("SELECT published_at FROM fact_publication WHERE input_change=1 ORDER BY sequence DESC LIMIT 1")[0]
    assert distance() == [4800]
    send("5")
    assert distance() == [] and distance(old) == [4800]
    (row,) = rows(db)
    review = row["measurement_reviews"][0]
    resolve_measurement(
        db,
        row["id"],
        "distance",
        review["token"],
        next(v["key"] for v in review["variants"] if v["raw"] == "5"),
    )
    assert distance() == [5000] and distance(old) == [4800]
