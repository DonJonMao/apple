"""Recompute the supplied synthetic inputs without importing HealthZIP."""

import json
import sys
from datetime import datetime
from pathlib import Path
from statistics import mean, median
from xml.etree import ElementTree
from zipfile import ZipFile

root = Path(sys.argv[1])
monday = "2026-12-07"
today = "2026-12-13"


def body(folder, filename, tag):
    with ZipFile(root / folder / filename) as z:
        xml = z.read("apple_health_export/export.xml")
    return [e.attrib for e in ElementTree.fromstring(xml).findall(tag)]


def utc(s):
    return datetime.fromisoformat(s)


def source_days(rows, metric, source):
    return sorted(
        (r["endDate"][:10], float(r["value"]))
        for r in rows
        if r["type"] == "HKQuantityTypeIdentifier" + metric
        and r["sourceName"] == source
        and monday <= r["endDate"][:10] <= today
    )


def rhr(rows, name):
    values = source_days(rows, "RestingHeartRate", name)
    return dict(
        dates=[d for d, _ in values],
        raw=[v for _, v in values],
        complete=median(v for d, v in values if d < today),
        until_now=median(v for _, v in values),
    )


def read(path):
    return json.loads((root / path).read_text())


a, z = "A 旅行表", "Z 主手表"
stagger = body("stagger1", "body.zip", "Record")
weight = [v for _, v in source_days(stagger, "BodyMass", z)]
heart = {s: rhr(stagger, s) for s in (a, z)}
assert heart[z]["until_now"] == 64 and heart[z]["complete"] == 65 and heart[z]["raw"][-1] == 60
assert heart[a]["until_now"] == 91 and heart[a]["raw"] == [91, 91]
assert (round(mean(weight), 1), weight[-1]) == (80.6, 80.4)
receipt = read("C/receipt.json")
same = body("C", "body.zip", "Record")
assert len(same) == 85 and rhr(same, z)["until_now"] == 61
raw = sorted(
    (r["sourceName"], r["device"], r["value"], r["unit"], utc(r["startDate"]))
    for r in same
    if r["type"] == "HKQuantityTypeIdentifierRestingHeartRate"
)
stored = sorted(
    (r["source_name"], r["device"], r["raw_value"], r["raw_unit"], utc(r["start_utc"]))
    for r in receipt["rhr"]
)
assert raw == stored
sports = body("C", "sports.zip", "Workout")
raw_sports = sorted(
    (r["workoutActivityType"], float(r["duration"]) * 60, utc(r["startDate"]), utc(r["endDate"]))
    for r in sports
    if r["durationUnit"] == "min"
)
assert raw_sports == sorted(
    (r["activity_type"], r["duration_seconds"], utc(r["start_utc"]), utc(r["end_utc"]))
    for r in receipt["workouts"]
)
monthly = [float(r["duration"]) for r in sports]
weekly = [float(r["duration"]) for r in sports if monday <= r["endDate"][:10] <= today]
assert (len(monthly), sum(monthly), len(weekly), sum(weekly)) == (3, 121, 2, 75)
assert "杠铃平板卧推" in (root / "C/query.txt").read_text()
edits = []
for row, initial in zip(receipt["rows"], receipt["initial"], strict=True):
    revisions = [
        e["base_revision"]
        for e in receipt["events"]
        if e["entity_id"] == row["set_uuid"]
        and e["action"] == "edit_set"
        and e["status"] == "applied"
    ]
    assert initial[0] == row["set_uuid"] and initial[4] == row["ended_at"]
    assert row["revision"] == revisions[-1] + 1
    edits.append(revisions)
assert edits == [[1, 2], [1], [1]]
print(
    json.dumps(
        dict(
            stagger=heart,
            weight_mean=round(mean(weight), 1),
            weight_latest=weight[-1],
            same_dates={s: rhr(same, s) for s in (a, z)},
            raw_rhr_verified=len(raw),
            all_workouts_minutes=monthly,
            week_minutes=weekly,
            edit_base_revisions=edits,
        ),
        ensure_ascii=False,
        indent=2,
    )
)
