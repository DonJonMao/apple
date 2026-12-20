from datetime import date, datetime
from zipfile import ZIP_DEFLATED, ZipFile
from zoneinfo import ZoneInfo

from healthzip.analytics import all_analysis, core, persist_analysis, v13, workspaces
from healthzip.db.repository import Repository
from healthzip.importers.apple_xml import import_apple_zip
from healthzip.quality import inventory, readiness
from tests.synthetic_arrival import fixture_sql

IMPORT_TIME = "2026-12-08T02:00:00+00:00"
NOW = "2026-12-08T04:00:00+00:00"
HISTORY_START = "2026-10-28T00:00:00+08:00"
HISTORY_END = "2026-11-04T00:00:00+08:00"


class FrozenClock(datetime):
    @classmethod
    def now(cls, tz=None):
        current = datetime.fromisoformat(NOW)
        return current.astimezone(tz) if tz else current.replace(tzinfo=None)


class FrozenDate(date):
    @classmethod
    def today(cls):
        return cls(2026, 12, 8)


def pin_import(repo):
    # The revision ledger records the local import time through SQLite's clock.
    # Pin that fixture clock separately from the dates in the original export.
    fixture_sql(repo.conn, "UPDATE source_revision SET available_at=?", (IMPORT_TIME,))
    repo.conn.commit()


def test_stream_import_persists_supported_data_and_is_idempotent(fixture_zip, db_path, monkeypatch):
    for module in (core, v13, workspaces):
        monkeypatch.setattr(module, "datetime", FrozenClock)
    monkeypatch.setattr(core, "date", FrozenDate)
    repo = Repository(db_path)
    first = import_apple_zip(fixture_zip, repo, include_cycle=True)
    assert first.status == "completed"
    assert first.records_inserted > 700
    assert repo.count("health_sample") > 700
    assert repo.count("workout") > 0
    pin_import(repo)
    assert tuple(repo.one("SELECT count(*),max(end_utc) FROM health_sample WHERE canonical_type='sleep_stage'")) == (
        135, "2026-11-02T19:40:00Z")
    count = repo.count("health_sample")
    second = import_apple_zip(fixture_zip, repo, include_cycle=True)
    assert second.status == "already_imported"
    assert repo.count("health_sample") == count
    assert inventory(repo)["sample_types"]
    q = readiness(repo)
    assert q["resting_heart_rate"]["status"] == "usable"
    current = all_analysis(repo)
    assert current["heart"]["cards"] and current["sleep"]["nights"] == []
    current_sleep = current["v13"]["metrics"]["STATE-SLEEP-24H"]
    assert current_sleep["data_status"] == "insufficient" and current_sleep["value"] is None
    assert "no_observed_asleep_intervals" in current_sleep["reason_codes"]
    assert current["sleep"]["card"]["facts"][0]["value"] == current_sleep["value"]
    assert workspaces.analyze_workspace(repo, "睡眠", period="30d")["sleep"]["nights"] == []

    # Looking at past observation dates from now must include a later import.
    history = workspaces.analyze_workspace(repo, "睡眠", window_start=HISTORY_START, sleep_window_end=HISTORY_END)
    nights = history["sleep"]["nights"]
    assert nights and history["workspace_scope"]["cutoff_time"] == NOW
    latest = max(nights, key=lambda night: night["observed_end"])
    assert latest["date"] == "2026-11-03" and latest["sleep_hours"] > 0
    assert latest["source"] and latest["source_ids"] and latest["episodes"]
    assert latest["date"] == datetime.fromisoformat(latest["observed_end"]).astimezone(
        ZoneInfo("Asia/Shanghai")).date().isoformat()
    assert history["workspace_scope"]["metrics"]["STATE-SLEEP-24H"]["value"] is None
    assert workspaces.analyze_workspace(repo, "睡眠", window_start=HISTORY_START,
                                       cutoff_time=HISTORY_END)["sleep"]["nights"] == []

    result = all_analysis(repo, window_days=60)
    assert result["sleep"]["nights"] and result["sleep"]["card"]["facts"][0]["value"] is None
    assert result["weight"]["card"]["status"] == "valid"
    assert result["weight"]["card"]["facts"][0]["value"] == result["v13"]["metrics"]["BODY-MASS-TREND"]["value"]
    persist_analysis(repo, result)
    assert repo.one("SELECT COUNT(*) AS n FROM insight")["n"] >= 5
    assert repo.one("SELECT COUNT(*) AS n FROM daily_feature")["n"] > 0
    repo.close()


def test_malformed_xml_is_reported_as_partial(tmp_path, db_path):
    p = tmp_path / "broken.zip"
    with ZipFile(p, "w", ZIP_DEFLATED) as z:
        z.writestr(
            "nested/export.xml",
            '<HealthData><Record type="HKQuantityTypeIdentifierRestingHeartRate" value="55" unit="count/min" startDate="2026-11-01 08:00:00 +0800" endDate="2026-11-01 08:00:00 +0800"/><Record',
        )
    repo = Repository(db_path)
    result = import_apple_zip(p, repo)
    assert result.status == "partial_failed"
    assert result.errors_count >= 1
    repo.close()


def test_invalid_record_timestamp_is_skipped_and_reported(tmp_path, db_path):
    p = tmp_path / "invalid-date.zip"
    with ZipFile(p, "w", ZIP_DEFLATED) as z:
        z.writestr(
            "export.xml",
            '<HealthData><Record type="HKQuantityTypeIdentifierRestingHeartRate" value="55" unit="count/min" startDate="not-a-date" endDate="not-a-date"/></HealthData>',
        )
    repo = Repository(db_path)
    result = import_apple_zip(p, repo)
    assert result.status == "partial_failed"
    assert result.records_skipped == 1
    assert repo.count("health_sample") == 0
    repo.close()
