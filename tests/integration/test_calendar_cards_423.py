"""Independent expected observations for calendar navigation and import receipts."""

import json
from contextlib import closing
from datetime import datetime, timedelta
from statistics import median
from xml.etree.ElementTree import Element, SubElement, tostring
from zipfile import ZipFile
from zoneinfo import ZoneInfo

import pytest

from healthzip.analytics.workouts import scoped_workout_inventory
from healthzip.analytics.workspace_summary import workspace_summary
from healthzip.analytics.workspaces import analyze_workspace
from healthzip.db.repository import Repository
from healthzip.importers.apple_xml import import_apple_zip
from healthzip.ui.calendar_cards import context, primary_fact
from healthzip.ui.settings_page import import_feedback
from tests.synthetic_arrival import fixture_sql

ZONE = "Asia/Shanghai"
CUTOFF = "2026-12-13T16:56:00+08:00"


@pytest.fixture
def repo(tmp_path):
    with closing(Repository(tmp_path / "calendar.sqlite3")) as db:
        db.create_batch(
            file_sha256="synthetic", file_name="synthetic", file_size=0, xml_member_path=""
        )
        yield db


def add_reading(repo, day, value, device="primary", protocol="v1", source="Z"):
    at = f"2026-12-{day:02d}T08:00:00+08:00"
    assert repo.insert_sample(
        1,
        {
            "fingerprint": f"{day}-{device}-{protocol}-{source}",
            "raw_type": "resting_heart_rate_bpm",
            "canonical_type": "resting_heart_rate_bpm",
            "raw_value": str(value),
            "raw_unit": "bpm",
            "normalized_value": value,
            "normalized_unit": "bpm",
            "source_name": source,
            "device": device,
            "start_utc": at,
            "end_utc": at,
            "local_date": at[:10],
            "created_at": at,
            "metadata_json": json.dumps({"protocol_id": protocol}),
        },
    )
    fixture_sql(repo.conn, "UPDATE source_revision SET available_at=?", (CUTOFF,))
    repo.conn.commit()


def weekly(repo, section="总览"):
    return workspace_summary(repo, section, cutoff_time=CUTOFF, period="week")["periods"][0]


def test_priority_scope_revision_and_cache(repo):
    add_reading(repo, 7, 91, source="A")
    add_reading(repo, 8, 91, source="A")
    for day, n in enumerate([68, 66, 64, 62, 60], 9):
        add_reading(repo, day, n)
    add_reading(repo, 11, 76, device="other")
    add_reading(repo, 12, 72, protocol="v2")
    item = weekly(repo)
    winner = primary_fact(reversed(item["facts"]))
    assert winner == primary_fact(weekly(repo, "心率")["facts"])
    assert winner["value"] == median([68, 66, 64, 62, 60])
    assert winner["dates"] == [f"2026-12-{i:02d}" for i in range(9, 14)]
    keys = winner["source_record_ids"]
    assert len(keys) == len(winner["source_revisions"]) == 5
    assert keys == sorted(k for p in winner["points"] for k in p["ids"])
    card = context(repo, "心率", item, ZONE, winner)
    assert card["window"]["end"] == "2026-12-13T08:56:00+00:00"
    assert context(repo, "心率", item, "UTC", winner)["token"] != card["token"]
    detail = analyze_workspace(
        repo,
        "心率",
        period="week",
        cutoff_time=card["window"]["end"],
        source_filter=["Z"],
        card_stream=winner["source_identity"],
    )
    streams = detail["workspace_scope"]["metrics"]["STATE-RHR"]["comparison"]["streams"]
    assert len(streams) == 1 and streams[0]["protocol"] == winner["source_identity"]
    current = streams[0]["current"]
    assert current["value"] == median([68, 66, 64, 62])
    assert [p["value"] for p in current["partial_daily_points"]] == [60]
    all_z = analyze_workspace(
        repo, "心率", period="week", cutoff_time=card["window"]["end"], source_filter=["Z"]
    )
    assert len(all_z["workspace_scope"]["metrics"]["STATE-RHR"]["comparison"]["streams"]) == 3
    with pytest.raises(ValueError, match="card_stream_requires_matching_source"):
        analyze_workspace(repo, "心率", source_filter=["A"], card_stream=winner["source_identity"])
    winner["points"].clear()
    assert len(primary_fact(weekly(repo)["facts"])["points"]) == 5
    # Revision of a source record can leave the aggregate unchanged.
    repo.conn.execute(
        "UPDATE health_sample SET normalized_value=69,raw_value='69' WHERE normalized_value=68"
    )
    fixture_sql(repo.conn, "UPDATE source_revision SET available_at=?", (CUTOFF,))
    repo.conn.commit()
    changed = weekly(repo)
    new = primary_fact(changed["facts"])
    assert new["value"] == winner["value"] and new["source_revisions"] != winner["source_revisions"]
    assert context(repo, "心率", changed, ZONE, new)["token"] != card["token"]


def archive(repo, name, root):
    path = repo.path.parent / name
    with ZipFile(path, "w") as z:
        z.writestr("export.xml", tostring(root))
    return import_apple_zip(path, repo).as_dict()


def test_missing_workout_duration_and_unfinished_event(repo):
    doc = Element("HealthData")
    now = datetime.fromisoformat(CUTOFF).astimezone(ZoneInfo(ZONE))
    for mins, elapsed in [(0, 60), (35, 120), (None, 150), (45, -10)]:
        end = now - timedelta(minutes=elapsed)
        SubElement(
            doc,
            "Workout",
            sourceName=f"Device {elapsed}",
            workoutActivityType="HKWorkoutActivityTypeRunning",
            startDate=(end - timedelta(minutes=45)).strftime("%Y-%m-%d %H:%M:%S %z"),
            endDate=end.strftime("%Y-%m-%d %H:%M:%S %z"),
            **({"duration": str(mins), "durationUnit": "min"} if mins is not None else {}),
        )
    assert archive(repo, "sports.zip", doc)["records_inserted"] == 4
    fixture_sql(repo.conn, "UPDATE source_revision SET available_at=?", (CUTOFF,))
    repo.conn.commit()
    sports = weekly(repo)["workouts"]
    assert sports["workout_count"] == 3
    assert sports["duration_seconds"] == 35 * 60 and sports["missing_duration_count"] == 1
    rows = scoped_workout_inventory(repo, period="week", cutoff_time=CUTOFF)["rows"]
    assert sorted("workout:" + str(r["id"]) for r in rows) == sports["source_record_ids"]


def test_receipts_use_actual_batch_status_and_skip_causes(repo):
    doc = Element("HealthData")
    assert "未读到" in import_feedback(archive(repo, "empty.zip", doc))[1]
    SubElement(doc, "Record", type="HKQuantityTypeIdentifierSynthetic", value="301")
    result = archive(repo, "unknown.zip", doc)
    assert result["skipped_by_reason"] == {"unknown_type": 1}
    assert "读取 1 条，暂不支持 1 条，未新增" in import_feedback(result)[1]
    assert "未重复写入" in import_feedback(archive(repo, "unknown.zip", doc))[1]
    SubElement(doc, "Record", type="HKCategoryTypeIdentifierMenstrualFlow")
    SubElement(
        doc,
        "Record",
        type="HKQuantityTypeIdentifierStepCount",
        value="17",
        unit="count",
        startDate="2026-12-10 00:01:00 +0800",
        endDate="2026-12-10 00:02:00 +0800",
    )
    result = archive(repo, "mixed.zip", doc)
    assert result["skipped_by_reason"] == {"unknown_type": 1, "cycle_disabled": 1}
    assert "新增 1 条" in import_feedback(result)[1] and "周期" in import_feedback(result)[1]
    SubElement(doc, "Record", type="HKQuantityTypeIdentifierStepCount", startDate="bad")
    result = archive(repo, "partial.zip", doc)
    assert import_feedback(result)[0] == "warning" and "时间无效" in import_feedback(result)[1]
    assert "重复 1 条" in import_feedback(result)[1]
    assert repo.one("SELECT COUNT(*) FROM health_sample")[0] == 1


def test_sync_error_and_unchanged_are_distinct():
    assert (
        "文件未变化"
        in import_feedback({"files_seen": 1, "batches": [{"status": "unchanged"}]}, sync=True)[1]
    )
    assert "未找到" in import_feedback({"files_seen": 0}, sync=True)[1]
    for sync in (True, False):
        style, text = import_feedback(
            {"errors": ["/private/user/abc.zip"], "status": "failed"}, sync=sync
        )
        assert style == "warning" and "未完成" in text and "/private" not in text
