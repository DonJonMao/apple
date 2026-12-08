"""Large frozen reports preserve original evidence and publish atomically."""
import json
import sqlite3
from contextlib import closing

import pytest

from healthzip.db.repository import Repository
from healthzip.workflows import report_multi_storage, report_objects
from healthzip.workflows.period_report import create_report, load_report
from healthzip.workflows.report_catalog import trajectory_detail, trajectory_page
from tests.health_change_fixture import CUTOFF, create_health_change_fixture


def publication_counts(repo):
    return {table: repo.one(f"SELECT count(*) FROM {table}")[0] for table in
            ("joint_period_report", "analysis_run", "workflow_run", "report_content_object")}


def publish(repo, knowledge, request_id):
    return create_report(repo, {"cutoff_time": CUTOFF, "timezone": "Asia/Shanghai"},
                         period="month", knowledge_root=knowledge, request_id=request_id)


def test_month_members_survive_sqlite_row_limit_and_preserve_auditable_originals(tmp_path, monkeypatch):
    path = tmp_path / "synthetic-month.sqlite3"
    create_health_change_fixture(path)
    whole_multi = {}
    original_writer = report_objects._save_multi_period
    row_limit = 16 * 1024

    def write_under_limit(repo, multi):
        whole_multi.update(json.loads(json.dumps(multi)))
        limit = sqlite3.SQLITE_LIMIT_LENGTH
        previous = repo.conn.setlimit(limit, row_limit)
        try:
            # The old monolithic row really fails at the individual-row limit.
            with pytest.raises(sqlite3.DataError, match="string or blob too big"):
                report_objects.save_object(repo, "report-multi-period", multi)
            return original_writer(repo, multi)
        finally:
            repo.conn.setlimit(limit, previous)

    monkeypatch.setattr(report_objects, "_save_multi_period", write_under_limit)
    with closing(Repository(path)) as repo:
        report = publish(repo, tmp_path / "knowledge", "bounded-month")
        report_id = report["report_id"]
        manifest = report_objects.read_object(repo, report["multi_period_details_ref"])
        assert manifest["version"] == report_multi_storage.FORMAT
        assert set(manifest["fields"]) == set(whole_multi)
        stored = repo.rows("SELECT object_id,length(CAST(payload_json AS BLOB)) AS size FROM report_content_object "
                           "WHERE kind=?", (report_multi_storage.PART_KIND,))
        assert len(stored) > len(whole_multi) and max(row["size"] for row in stored) < row_limit
        assert report_objects.read_multi_period(repo, report) == whole_multi
        assert load_report(repo, report_id, include_details=True)["multi_period"] == whole_multi

        before = publication_counts(repo)
        downloaded = repo.one("SELECT markdown FROM joint_period_report WHERE report_id=?", (report_id,))[0].encode()
        for kind in ("strength", "body"):
            entries = trajectory_page(repo, report_id, kind=kind)
            assert entries["total"] > 0
            detail = trajectory_detail(repo, report_id, entries["items"][0]["series_id"])
            assert any(item["row"] for item in detail["items"])
        restored = report_objects.reconstruct_report(json.loads(json.dumps(
            report_objects.audit_bundle(repo, report_id), ensure_ascii=False, sort_keys=True)))
        assert restored == load_report(repo, report_id, include_details=True)
        assert load_report(repo, report_id)["markdown"].encode() == downloaded
        assert publication_counts(repo) == before

        # A selected small member reads only its part. Other stored content is
        # neither consulted nor required for unrelated preview/download paths.
        raw_read = report_objects._read_object_json
        selected = []

        def counted(repo, reference, user_id):
            selected.append(reference)
            return raw_read(repo, reference, user_id)

        monkeypatch.setattr(report_objects, "_read_object_json", counted)
        window_reference = manifest["fields"]["window"]["reference"]
        assert report_objects.read_multi_period(repo, report, fields=("window",)) == {"window": whole_multi["window"]}
        assert selected == [report["multi_period_details_ref"], window_reference]
        window_id = window_reference["$frozen_object"]
        bundle = report_objects.audit_bundle(repo, report_id)
        bundle["content_objects"][window_id] = {"window": "changed"}
        with pytest.raises(ValueError, match="frozen_multi_period_member_digest_mismatch"):
            report_objects.reconstruct_report(bundle)
        repo.conn.execute("UPDATE report_content_object SET payload_json='{}' WHERE object_id=?", (window_id,))
        with pytest.raises(ValueError, match="frozen_multi_period_member_digest_mismatch"):
            report_objects.read_multi_period(repo, report, fields=("window",))
        repo.conn.rollback()
        assert load_report(repo, report_id)["markdown"].encode() == downloaded


def test_mid_member_insert_failure_rolls_back_report_and_retries_once(tmp_path, monkeypatch):
    path = tmp_path / "synthetic-atomic.sqlite3"
    create_health_change_fixture(path)
    monkeypatch.setattr(report_multi_storage, "MONOLITHIC_BYTES", 1024)
    with closing(Repository(path)) as repo:
        before = publication_counts(repo)
        assert all(count == 0 for count in before.values())
        repo.conn.execute("""CREATE TEMP TRIGGER stop_multi_insert BEFORE INSERT ON report_content_object
            WHEN NEW.kind='report-multi-period-part' AND
                (SELECT count(*) FROM report_content_object WHERE kind=NEW.kind)>=3
            BEGIN SELECT RAISE(ABORT, 'synthetic mid-member insert failure'); END""")
        with pytest.raises(sqlite3.IntegrityError, match="synthetic mid-member insert failure"):
            publish(repo, tmp_path / "knowledge", "retryable-month")
        assert publication_counts(repo) == before
        repo.conn.execute("DROP TRIGGER stop_multi_insert")
        issued = publish(repo, tmp_path / "knowledge", "retryable-month")
        after = publication_counts(repo)
        assert after["joint_period_report"] == after["analysis_run"] == 1
        assert after["report_content_object"] > 3
        assert publish(repo, tmp_path / "knowledge", "retryable-month") == issued
        assert publication_counts(repo) == after
