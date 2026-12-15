"""Fixtures built from scratch. No device exports or network dependencies."""

import hashlib
import json
import sqlite3
from contextlib import closing
from pathlib import Path
from xml.etree.ElementTree import Element, SubElement, tostring
from zipfile import ZIP_DEFLATED, ZipFile

from healthzip.analytics.body_metrics import analyze_body_metric
from healthzip.analytics.workouts import scoped_workout_inventory
from healthzip.db.apple_history import pending_weights, resolve_weight
from healthzip.db.repository import Repository as Repository
from healthzip.importers.apple_xml import import_apple_zip
from healthzip.ui.settings_page import import_feedback

START = "2026-12-11T00:00:00+08:00"
END = "2026-12-12T00:00:00+08:00"
KNOWN = "2099-01-01T00:00:00Z"
TIME = "2026-12-11 %02d:00:00 +0800"
PAIRS = [("route", "A"), ("route", "B"), ("route", "A"), ("pace", "easy")]
ID = "f61fc558-999a-4392-814c-61a5c4102029"


def write_json(path, data):
    Path(path).write_text(json.dumps(data, ensure_ascii=False, indent=2, default=str) + "\n")


def digest(data):
    return hashlib.sha256(data).hexdigest()


def meta(node, entries):
    for key, value in entries:
        SubElement(node, "MetadataEntry", key=key, value=value)


def make(
    path,
    serial,
    *,
    energy=None,
    unit="kcal",
    ident=ID,
    sync=None,
    version=None,
    source="跑步腕表",
    device="模拟表 A",
    minutes="60",
    km="7.2",
    weight=None,
    reverse=False,
    count=1,
    stat=None,
    add=None,
):
    root = Element("HealthData")
    SubElement(root, "ExportDate", value=f"synthetic-{serial}")
    pairs = PAIRS + ([("route", add)] if add else [])
    if reverse:
        pairs = pairs[::-1]
    if weight:
        for hr, kg in ((8, 78), (20, weight)):
            item = SubElement(
                root,
                "Record",
                type="HKQuantityTypeIdentifierBodyMass",
                sourceName="合成蓝秤",
                device="模拟秤",
                startDate=TIME % hr,
                endDate=TIME % hr,
                unit="kg",
                value=str(kg),
            )
            meta(
                item,
                pairs
                + [
                    ("HKMetadataKeySyncIdentifier", f"weight-{hr}"),
                    ("HKMetadataKeySyncVersion", "1" if kg != 80 else "2"),
                ],
            )
    values = dict(
        workoutActivityType="HKWorkoutActivityTypeRunning",
        sourceName=source,
        device=device,
        startDate=TIME % 14,
        endDate=TIME % 15,
        duration=minutes,
        durationUnit="min",
        totalDistance=km,
        totalDistanceUnit="km",
        uuid=ident,
    )
    if energy is not None:
        values.update(totalEnergyBurned=str(energy), totalEnergyBurnedUnit=unit)
    w = SubElement(root, "Workout", **{k: v for k, v in values.items() if v is not None})
    if sync:
        meta(
            w,
            [
                ("HKMetadataKeySyncIdentifier", sync),
                ("HKMetadataKeySyncVersion", str(version or 1)),
            ],
        )
    for n in range(count):
        e = SubElement(
            w, "WorkoutEvent", type="HKWorkoutEventTypePause", date="2026-12-11 14:13:22 +0800"
        )
        meta(e, pairs)
    if stat is not None:
        s = SubElement(
            w,
            "WorkoutStatistics",
            type="HKQuantityTypeIdentifierActiveEnergyBurned",
            startDate=TIME % 14,
            endDate=TIME % 15,
            sum=str(stat),
            unit="kcal",
        )
        meta(s, pairs)
    with ZipFile(path, "w", ZIP_DEFLATED) as z:
        z.writestr("apple_health_export/export.xml", tostring(root, encoding="utf-8"))
    return path


def send(repo, **kwargs):
    n = repo.one("SELECT count(*) FROM import_batch")[0] + 1
    result = import_apple_zip(make(repo.path.with_suffix(".zip"), n, **kwargs), repo)
    assert result.status == "completed", result.error_samples
    return import_feedback(result.as_dict())[1]


def choose80(repo):
    (review,) = pending_weights(repo)
    target = next(v["fingerprint"] for v in review["variants"] if v["kg"] == 80)
    resolve_weight(repo, review["token"], target)


def choose350(repo):
    from healthzip.db.apple_workouts import resolve_energy

    (row,) = scoped_workout_inventory(repo, window_start=START, window_end=END, cutoff_time=KNOWN)[
        "rows"
    ]
    review = row["energy_review"]
    choice = next(v["key"] for v in review["variants"] if v["value"] == 350 and v["unit"] == "kcal")
    resolve_energy(repo, row["id"], review["token"], choice)


def ledger(conn):
    return {
        str(row[0]): digest(json.dumps(tuple(row), ensure_ascii=False).encode())
        for row in conn.execute("SELECT * FROM source_revision ORDER BY revision_id")
    }


def readback(db):
    with closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True)) as c:
        c.row_factory = sqlite3.Row
        columns = {r[1] for r in c.execute("pragma table_info(workout)")}
        rows = []
        for w in c.execute("SELECT * FROM workout ORDER BY id"):
            st = (
                json.loads(w["apple_energy_json"] or "{}") if "apple_energy_json" in columns else {}
            )
            rows.append(
                dict(
                    id=w["id"],
                    uuid=w["source_record_id"],
                    status=w["record_status"],
                    duration=w["duration_seconds"],
                    energy=w["energy_value"],
                    unit=w["energy_unit"],
                    state=st.get("reason"),
                    suspected=bool(w["suspected_duplicate"]),
                    other=[
                        [a["raw"], a["unit"], a.get("version")]
                        for v in st.get("variants", [])
                        for a in v.get("observations", [])
                    ],
                    variants=[
                        [v["raw"], v["unit"], v["kcal"], v.get("version")]
                        for v in st.get("variants", [])
                    ],
                )
            )
        return dict(
            migration=c.execute(
                "SELECT value FROM schema_meta WHERE key='repository_migration_revision'"
            ).fetchone()[0],
            workout=rows,
            weight=[
                list(r)
                for r in c.execute(
                    "SELECT normalized_value,record_status FROM health_sample WHERE canonical_type='body_mass_kg' ORDER BY start_utc,id"
                )
            ],
            weight_decisions=[
                r[0] for r in c.execute("SELECT selection FROM apple_weight_decision")
            ],
            children={
                k: dict(
                    c.execute(
                        f"SELECT record_status,count(*) FROM workout_{k} GROUP BY record_status"
                    )
                )
                for k in ("event", "statistic")
            },
            revisions=len(ledger(c)),
            reports=[
                dict(id=r[0], markdown=digest(r[1]), payload=digest(r[2]))
                for r in c.execute(
                    "SELECT report_id,cast(markdown AS blob),cast(payload_json AS blob) FROM joint_period_report ORDER BY created_at"
                )
            ],
        )


def see(repo, cutoff=KNOWN):
    scope = dict(window_start=START, window_end=END, cutoff_time=cutoff)
    rows = scoped_workout_inventory(repo, **scope)["rows"]
    body = analyze_body_metric(repo, "active_energy_kcal", **scope)
    return dict(
        n=len(rows),
        minutes=sum((r["duration_seconds"] or 0) / 60 for r in rows),
        kcal=[r["energy_kcal"] for r in rows],
        pending=sum(bool(r.get("energy_review")) for r in rows),
        activity=[s["current"]["recorded_total"] for s in body["value"]["streams"]],
        **readback(repo.path),
    )
