"""Check event support independently of the commit clock and display adapters."""
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
from zipfile import ZipFile

import pytest

from healthzip.analytics import core, p1
from healthzip.db.repository import Repository
from healthzip.db.temporal_schema import current_source_rows, latest_visible_source, samples_as_of
from healthzip.importers.apple_xml import import_apple_zip
from healthzip.importers.incremental import import_json_payload

HRV = "HKQuantityTypeIdentifierHeartRateVariabilitySDNN"
UID = "8f864b07-f25d-41ab-bd1a-cc628a96aeba"
LATE = "2099-01-01T00:00:00Z"


def push(repo, *items):
    return import_json_payload({"samples": list(items)}, repo, source_name="synthetic:clinic", source_ref="fixture")


def test_same_hrv_in_legacy_daily_and_active_and_historical_reads(tmp_path, db_path):
    day = date.today().isoformat()
    path = tmp_path / "hrv.zip"
    with ZipFile(path, "w") as archive:
        archive.writestr("export.xml", f'<HealthData><Record uuid="{UID}" type="{HRV}" device="w" '
                         f'sourceName="W" startDate="{day} 10:00:00 +0800" endDate="{day} 10:00:00 +0800" '
                         'unit="ms" value="30"/></HealthData>')
    first = dict(uuid=UID, type=HRV, device="w", sourceName="W", date=f"{day}T10:00:00+08:00", unit="ms", value=30)
    second = dict(first, uuid="7065b513-a18c-4df2-bc8e-4b6bfa684143", date=f"{day}T11:00:00+08:00", value=60)
    with closing(Repository(db_path)) as repo:
        assert import_apple_zip(path, repo).records_inserted == 1
        assert push(repo, first, second).new == 2
    with closing(Repository(db_path, read_only=True)) as repo:
        raw = samples_as_of(repo, LATE, include_deleted=True)
        assert [row["id"] for row in raw] == [1, 2, 3]
        for rows in (core._values(repo, "hrv_sdnn_ms"), current_source_rows(repo, "health_sample"),
                     samples_as_of(repo, LATE)):
            assert [(row["id"], row["normalized_value"]) for row in rows] == [(1, 30), (3, 60)]
            assert {row["source_revision_id"] for row in rows} == {1, 3}
        for at in (None, LATE):
            point, = p1.body_state(repo, day, day, cutoff_time=at)
            assert point["hrv_sdnn_ms"] == 45
            assert set(point["source_ids"]) == {"health_sample:1", "health_sample:3"}


def test_vo2_before_move_after_move_and_after_delete(db_path):
    def write(day, version):
        with closing(Repository(db_path)) as db:
            if day is None:
                assert import_json_payload({"deleted": [{"id": "v:1", "sync_version": version}]},
                                           db, source_name="synthetic:clinic").deleted == 1
            else:
                assert push(db, dict(id="v:1", type="vo2max", value=40 + version, unit="mL/(kg·min)",
                                     date=f"2024-03-{day:02}T11:00:00Z", sync_version=version)).status == "completed"
            return db.one("SELECT published_at FROM fact_publication ORDER BY sequence DESC LIMIT 1")[0]

    windows = [dict(window_start=f"2024-03-{i:02}T00:00:00Z", window_end=f"2024-03-{i+1:02}T00:00:00Z")
               for i in (5, 8)]
    def read(db, at=None):
        return [[(r["id"], r["normalized_value"]) for r in
                 (samples_as_of(db, at, **window) if at else current_source_rows(db, "health_sample", **window))]
                for window in windows]

    times = []
    expected = [[[(1, 41)], []], [[], [(2, 42)]], [[], []]]
    for n, day in enumerate((5, 8, None), 1):
        times.append(write(day, n))
        with closing(Repository(db_path, read_only=True)) as db:
            assert read(db) == expected[n-1]
            for i, t in enumerate(times):
                assert read(db, t) == expected[i]
    with closing(Repository(db_path, read_only=True)) as db:
        assert latest_visible_source(db, "health_sample", times[2]) is None
        assert latest_visible_source(db, "health_sample", times[0])["id"] == 1
        assert [r["record_status"] for r in samples_as_of(db, LATE, include_deleted=True)] == [
            "superseded", "deleted"]


@pytest.mark.parametrize("lower,upper,hours", [
    ("2024-03-10T00:00:00-05:00", "2024-03-11T00:00:00-04:00", 23),
    ("2024-11-03T00:00:00-04:00", "2024-11-04T00:00:00-05:00", 25),
])
def test_microseconds_and_dst_before_and_after_selection(db_path, lower, upper, hours):
    lo, hi = (datetime.fromisoformat(stamp).astimezone(timezone.utc) for stamp in (lower, upper))
    assert hi - lo == timedelta(hours=hours)
    delta = timedelta(microseconds=1)
    with closing(Repository(db_path)) as db:
        assert push(db, *(dict(id=str(i), type="step_count", unit="count", value=11+i, date=t.isoformat())
                          for i, t in enumerate((lo-delta, lo, hi-delta, hi)))).new == 4
    with closing(Repository(db_path, read_only=True)) as db:
        options = dict(window_start=lower, window_end=upper, canonical_types=["steps"])
        for rows in (current_source_rows(db, "health_sample", **options), samples_as_of(db, LATE, **options)):
            assert [(r["id"], r["normalized_value"]) for r in rows] == [(2, 12), (3, 13)]
        assert latest_visible_source(db, "health_sample", LATE, before=upper)["id"] == 3


def test_latest_never_admits_future_event_even_if_received_early(db_path):
    with closing(Repository(db_path)) as repo:
        for year in (2020, 2090):
            assert push(repo, dict(id=str(year), type="step_count", unit="count", value=1,
                                    date=f"{year}-01-01T10:00:00Z")).new == 1
        assert latest_visible_source(repo, "health_sample", "2080-03-03T00:00:00Z", before=LATE)["id"] == 1


def test_current_requires_publication_membership_and_honors_attested_legacy_rows(db_path):
    with closing(Repository(db_path)) as db:
        assert push(db, dict(id="sample", type="step_count", date="2024-03-02T00:00:00Z",
                             unit="count", value=71)).new == 1
        with db.transaction():
            db.conn.execute("UPDATE source_publication SET sequence=NULL")
        assert [r["normalized_value"] for r in current_source_rows(db, "health_sample")] == [71]
        with db.transaction():
            db.conn.execute("DELETE FROM source_publication")
        assert samples_as_of(db, LATE) == []
        assert current_source_rows(db, "health_sample") == []


def test_weight_preview_is_local_to_writer_and_cannot_authorize_a_report(db_path):
    from healthzip.db.publication import PublicationPending, publication_snapshot
    from tests.unit.test_v13_legacy_regressions import sample

    with closing(Repository(db_path)) as writer:
        sample(writer, "body_mass_kg", 83, datetime.combine(date.today(), datetime.min.time(), timezone.utc))
        writer.conn.execute("UPDATE health_sample SET normalized_value=84")
        assert core.weight_analysis(writer)["daily"][0]["kg"] == 84
        with closing(Repository(db_path, read_only=True)) as reader:
            assert core.weight_analysis(reader)["daily"][0]["kg"] == 83
        assert samples_as_of(writer, LATE)[0]["normalized_value"] == 83
        with pytest.raises(PublicationPending):
            current_source_rows(writer, "health_sample")
        with pytest.raises(PublicationPending):
            publication_snapshot(writer, LATE)
        writer.conn.rollback()
        assert core.weight_analysis(writer)["daily"][0]["kg"] == 83


@pytest.mark.parametrize("sealed", [0, 1])
def test_weight_preview_cannot_claim_committed_pending_publication(db_path, sealed):
    import sqlite3

    from healthzip.db.publication import PublicationPending
    from tests.unit.test_v13_legacy_regressions import sample

    with closing(Repository(db_path)) as writer:
        sample(writer, "body_mass_kg", 83, datetime.combine(date.today(), datetime.min.time(), timezone.utc))
        writer.conn.execute("UPDATE health_sample SET normalized_value=84")
        writer.conn.execute("UPDATE fact_publication SET sealed=? WHERE sealed=0", (sealed,))
        sqlite3.Connection.commit(writer.conn)  # simulate a crash before confirmation
    with closing(Repository(db_path, read_only=True)) as reader:
        with pytest.raises(PublicationPending), reader.transaction():
            core.weight_analysis(reader)


def test_latest_reads_only_the_relevant_window_and_honors_the_clock(db_path, monkeypatch):
    from healthzip.analytics import workspaces

    class FixedClock(datetime):
        at = datetime(2040, 6, 1, 10, tzinfo=timezone.utc)

        @classmethod
        def now(cls, tz):
            return cls.at.astimezone(tz)

    monkeypatch.setattr(workspaces, "datetime", FixedClock)
    with closing(Repository(db_path)) as db:
        for stamp in ("2020-01-01", "2040-05-31", "2040-06-01"):
            assert push(db, dict(type="step_count", unit="count", value=10, date=stamp + "T11:00:00Z")).new == 1
        counts = []
        original = db.rows

        def count(sql, args=()):
            rows = original(sql, args)
            if "payload_json" in sql and "source_revision" in sql:
                counts.append(len(rows))
            return rows

        monkeypatch.setattr(db, "rows", count)
        assert workspaces.latest_observation_dates(db, "UTC")["health_sample"] == "2040-05-31"
        FixedClock.at += timedelta(hours=2)
        assert workspaces.latest_observation_dates(db, "UTC")["health_sample"] == "2040-06-01"
        assert sum(counts) == 2
        assert latest_visible_source(db, "health_sample", LATE, before="2022-01-01T00:00:00Z")["id"] == 1
