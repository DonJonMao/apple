"""The same as-of Workout group keeps its count status across source filters."""

from contextlib import closing
from xml.etree.ElementTree import Element, SubElement, tostring
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from healthzip.analytics.workouts import build_activity_profiles
from healthzip.db.repository import Repository
from healthzip.importers.apple_xml import import_apple_zip
from healthzip.workflows.calendar_facts import read_report_day
from healthzip.workflows.period_report import create_report, load_report
from tests.synthetic_arrival import fixture_sql

DAY = "2026-11-07"
ZONE = "Asia/Shanghai"
EARLY = f"{DAY}T10:00:00+08:00"
LATE = f"{DAY}T20:00:00+08:00"
SOURCES = {"watch": "合成跑步手表", "app": "合成训练 App"}
SOURCE_SCOPES = {"all": (), "watch": (SOURCES["watch"],), "app": (SOURCES["app"],)}
PENDING = "suspected_duplicate_workout"


def import_workouts(repo, archive, order):
    export = Element("HealthData", locale="en_US")
    SubElement(export, "ExportDate", value=f"{DAY} 12:00:00 +0800")
    for key in order:
        source = SOURCES[key]
        workout = SubElement(export, "Workout", uuid=f"review-{key}", workoutActivityType="HKWorkoutActivityTypeRunning",
            sourceName=source, sourceVersion="1", device=source, startDate=f"{DAY} 09:00:00 +0800",
            endDate=f"{DAY} 09:30:00 +0800", totalDistance="5", totalDistanceUnit="km", duration="30", durationUnit="min")
        SubElement(workout, "MetadataEntry", key="HKIndoorWorkout", value="0")
    member = ZipInfo("apple_health_export/export.xml", (2026, 11, 7, 12, 0, 0))
    member.compress_type = ZIP_DEFLATED
    with ZipFile(archive, "w") as result:
        result.writestr(member, tostring(export, encoding="utf-8", xml_declaration=True))
    imported = import_apple_zip(archive, repo)
    assert imported.status == "completed" and imported.records_inserted == len(order)
    for key in order:
        available = f"{DAY}T{'09:30' if key == 'watch' else '12:00'}:00+08:00"
        fixture_sql(repo.conn, """UPDATE source_revision SET available_at=? WHERE table_name='workout'
            AND record_id=(SELECT id FROM workout WHERE source_record_id=?)""", (available, f"review-{key}"))
    repo.conn.commit()


def selection(scope, cutoff):
    return {"timezone": ZONE, "cutoff_time": cutoff, "source_filter": SOURCE_SCOPES[scope]}


def daily_report(repo, folder, scope, cutoff):
    report = create_report(repo, selection(scope, cutoff), period="day", report_date=DAY,
                           knowledge_root=folder / "no-knowledge")
    return report, read_report_day(repo, report, DAY)


def markdown_conclusion(report):
    return [line for line in report["markdown"].splitlines()
            if line.startswith(("运动记录 ", "有疑似重复的", "当天没有可见训练记录"))]


def test_visible_group_classification_is_independent_of_xml_order_and_source_filter(tmp_path):
    results = []
    for order in (("watch", "app"), ("app", "watch")):
        observed = {}
        with closing(Repository(tmp_path / f"{order[0]}.sqlite3")) as repo:
            import_workouts(repo, tmp_path / f"{order[0]}.zip", order)
            imported = {row["source_record_id"]: dict(row) for row in repo.rows(
                "SELECT id,source_record_id,source_name,suspected_duplicate FROM workout")}
            assert [imported[f"review-{key}"]["suspected_duplicate"] for key in order] == [0, 1]
            for scope in SOURCE_SCOPES:
                chosen = SOURCES if scope == "all" else {scope: SOURCES[scope]}
                report, day = daily_report(repo, tmp_path, scope, LATE)
                confirmed_and_pending = day["activity_counts"]
                assert confirmed_and_pending == {"confirmed_count": 0, "pending_record_count": len(chosen)}
                conclusion = markdown_conclusion(report)
                assert conclusion == [f"有疑似重复的跑步记录，次数待核对 · 原始条目 {len(chosen)} 条。"]
                raw_records = {row["source_record_id"]: row for row in day["activities"]}
                assert set(raw_records) == {f"review-{key}" for key in chosen}
                for key, source in chosen.items():
                    raw = raw_records[f"review-{key}"]
                    origin = imported[f"review-{key}"]
                    revision, = repo.rows("SELECT revision_id FROM source_revision WHERE table_name='workout' AND record_id=?",
                                          (origin["id"],))
                    assert (raw["source_name"], raw["record_id"], raw["source_revision_id"]) == (
                        source, f"workout:{origin['id']}", revision["revision_id"])
                    assert (raw["count_exclusion_reason"], raw["distance_m"], raw["duration_seconds"]) == (PENDING, 5000, 1800)
                    assert raw["pace"] is raw["speed_m_s"] is None
                for period in ("week", "month"):
                    periodic = create_report(repo, selection(scope, LATE), period=period, display_count=2,
                                             knowledge_root=tmp_path / "no-knowledge")
                    period_day = read_report_day(repo, periodic, DAY)
                    assert period_day["activities"] == day["activities"]
                    assert period_day["activity_counts"] == confirmed_and_pending
                profile = build_activity_profiles(repo, cutoff_time=LATE, window_start=f"{DAY}T00:00:00+08:00",
                    window_end=LATE, source_filter=SOURCE_SCOPES[scope])
                assert profile["coverage"] == {"eligible_workouts": 0, "excluded_workouts": len(chosen)}
                assert {(row["reason"], row["record_id"]) for row in profile["exclusions"]} == {
                    (PENDING, row["record_id"]) for row in raw_records.values()}
                assert not any(item["observations"] or item["series"] for item in profile["profiles"])
                observed[scope] = confirmed_and_pending, conclusion
            for scope in SOURCE_SCOPES:
                early, early_day = daily_report(repo, tmp_path, scope, EARLY)
                watch_visible = scope != "app"
                assert early_day["activity_counts"] == {"confirmed_count": int(watch_visible), "pending_record_count": 0}
                assert markdown_conclusion(early) == ["运动记录 1 次。" if watch_visible else "当天没有可见训练记录。"]
                assert [row["source_record_id"] for row in early_day["activities"]] == (["review-watch"] if watch_visible else [])
        results.append(observed)
    assert results[0] == results[1]


def test_actual_late_import_keeps_early_single_source_report_frozen(tmp_path):
    with closing(Repository(tmp_path / "separate-imports.sqlite3")) as repo:
        import_workouts(repo, tmp_path / "watch.zip", ("watch",))
        early, early_day = daily_report(repo, tmp_path, "watch", EARLY)
        assert early_day["activity_counts"] == {"confirmed_count": 1, "pending_record_count": 0}
        import_workouts(repo, tmp_path / "late-app.zip", ("app",))
        later, later_day = daily_report(repo, tmp_path, "watch", LATE)
        assert later_day["activity_counts"] == {"confirmed_count": 0, "pending_record_count": 1}
        assert later["report_id"] != early["report_id"] and later["analysis_run_id"] != early["analysis_run_id"]
        first, = early_day["activities"]
        latest, = later_day["activities"]
        assert first["source_record_id"] == latest["source_record_id"] == "review-watch"
        assert first["source_revision_id"] == latest["source_revision_id"]
        tables = ("joint_period_report", "analysis_run", "report_content_object")
        counts = [repo.one(f"SELECT count(*) FROM {table}")[0] for table in tables]
        reopened = load_report(repo, early["report_id"])
        assert (reopened["report_id"], reopened["analysis_run_id"]) == (early["report_id"], early["analysis_run_id"])
        assert reopened["markdown"].encode() == early["markdown"].encode()
        assert read_report_day(repo, reopened, DAY) == early_day
        assert [repo.one(f"SELECT count(*) FROM {table}")[0] for table in tables] == counts
