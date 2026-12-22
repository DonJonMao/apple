"""S7. Also run python -m tests.core_rewrite.test_migration_trial ROOT16 ROOT17 ROOT18."""
import json
import os
import sqlite3
import sys
from collections import Counter
from contextlib import closing
from datetime import datetime, timezone
from http.client import RemoteDisconnected
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import pytest

from healthzip.db import workspace
from healthzip.db.repository import REPOSITORY_MIGRATION_REVISION, Repository
from healthzip.training import TrainingService


def _seed(path):
    # This part must run with the historical release alone on the product path.
    from healthzip.importers.incremental import import_json_payload
    from healthzip.workflows.period_report import create_report

    workspace.activate(path, create=True)
    with closing(Repository(path)) as db:
        svc = TrainingService(db)
        svc.start_session("合成", session_id="s", event_id="start")
        svc.add_exercise("s", "psa.ex.smith_incline_press", {}, session_exercise_id="x", event_id="exercise")
        svc.add_set("x", {"reps": 7}, set_id="missing", event_id="null-rir")
        svc.add_set("x", {"reps": 8, "rir": 0}, set_id="zero", event_id="zero-rir")
        sample = dict(id="abc:123", type="weight_body_mass", unit="kg", value="62.00",
                      date="2025-11-30T08:20:50+05:30", sourceName="合成", device="synthetic", sync_version=1)
        assert import_json_payload(dict(samples=[sample]), db, source_name="mobile:alpha").new == 1
        args = dict(period="month", report_month="2025-11", include_details=True,
                    analysis=dict(cutoff_time=datetime.now(timezone.utc).isoformat(), timezone="UTC"))
        report = create_report(db, request_id="original", **args)
        if REPOSITORY_MIGRATION_REVISION >= 17:
            assert create_report(db, request_id="retry", **args) == report
        path.with_suffix(".json").write_text(json.dumps(report, sort_keys=True))


def _upgrade(path, revision):
    from healthzip.db.publication import PublicationConnection
    from healthzip.workflows.period_report import load_report
    from healthzip.workflows.report_objects import audit_bundle, reconstruct_report
    from tests.core_rewrite.rollback_trial import _equal, _snapshot
    from tests.reliability.test_workspace_edges import child_exit

    state, original = workspace.active(), _snapshot(path)
    frozen = path.with_suffix(".json").read_text()
    report_id = json.loads(frozen)["report_id"]
    marker = b"repository_migration_revision"
    assert original["schema_meta"][marker, str(revision).encode()] == 1
    assert original["schema_meta"][b"schema_version", b"5"] == 1
    assert original["fact_publication"].total() == state["watermark"][0] == 6
    if revision >= 17:
        assert original["month_request"].total() == original["month_archive"].total() == 1
    with closing(Repository(path, read_only=True)) as ro:
        assert ro.conn.execute("PRAGMA query_only").fetchone()[0] == 1
        assert tuple(ro.one("SELECT upstream_id,sync_version FROM ingest_event")) == ("mobile:alpha:abc:123", 1)
        assert tuple(ro.one("SELECT source_record_id,raw_value,raw_unit,utc_offset_minutes FROM health_sample")) == (
            "mobile:alpha:abc:123", "62.00", "kg", 330)
    _equal(original, _snapshot(path))
    expected = original.copy()
    if revision < 18:
        execute = PublicationConnection.execute

        def stop(conn, sql, *args):
            result = execute(conn, sql, *args)
            if sql.startswith("INSERT OR REPLACE INTO schema_meta") and "repository_migration_revision" in sql:
                assert conn.in_transaction
                os._exit(76)
            return result

        with patch.object(PublicationConnection, "execute", stop):
            child_exit(lambda: Repository(path))
        assert workspace.active() == state
        _equal(original, _snapshot(path))
        expected["schema_meta"] = original["schema_meta"].copy()
        del expected["schema_meta"][marker, str(revision).encode()]
        expected["schema_meta"][marker, b"18"] = 1
        if revision == 16:
            assert "month_archive" not in original and "month_request" not in original
            expected.update(month_archive=Counter(), month_request=Counter())
    for attempt in range(3):
        with closing(Repository(path, expected_activation=state["activation_id"])) as db:
            assert db.workspace_uuid == state["workspace_uuid"] and db.activation_id == state["activation_id"]
            svc = TrainingService(db)
            assert svc.get_set("missing")["rir"] is None and svc.get_set("zero")["rir"] == 0
            report = load_report(db, report_id, include_details=True)
            assert json.dumps(report, sort_keys=True) == frozen
            assert reconstruct_report(audit_bundle(db, report_id))["markdown"] == report["markdown"]
            if attempt or revision == 18:
                assert db.conn.total_changes == 0
        assert workspace.active() == state
        _equal(expected, _snapshot(path))
    copies = list(workspace.selector().parent.glob("upgrade-*.sqlite3"))
    assert len(copies) == (2 if revision < 18 else 0)
    for copy in copies:
        _equal(original, _snapshot(copy))
    print(json.dumps(dict(revision=revision, tables=len(original), rows=sum(t.total() for t in original.values()),
                          backups=len(copies), generation=state["generation"], report_id=report_id)))


def test_process_exit_after_writing_uncommitted_revision(tmp_path):
    # Exercise the commit boundary in CI without requiring a historical checkout.
    path = tmp_path / "managed.db"
    _seed(path)
    with closing(sqlite3.connect(path)) as db:
        db.execute("UPDATE schema_meta SET value='17' WHERE key='repository_migration_revision'")
        db.commit()
    _upgrade(path, 17)


@pytest.mark.parametrize("field,value", [("schema_version", "6"), ("repository_migration_revision", "19")])
def test_future_managed_file_remains_intact(tmp_path, field, value):
    from healthzip.db.backup import restore_database
    from tests.core_rewrite.rollback_trial import _equal, _snapshot

    path, target = tmp_path / "future", tmp_path / "restored"
    state = workspace.activate(path, create=True)
    with closing(sqlite3.connect(path)) as db:
        db.execute("UPDATE schema_meta SET value=? WHERE key=?", (value, field))
        db.commit()
    original = _snapshot(path)
    for read_only in (True, False):
        with pytest.raises(ValueError, match="newer_than_application"):
            Repository(path, read_only=read_only)
    with pytest.raises(ValueError, match="unsupported_backup_version"):
        restore_database(path, target)
    assert not target.exists() and workspace.active() == state
    _equal(original, _snapshot(path))


def test_restore_reconcile_lost_receipts_and_unsent_packet(tmp_path):
    from healthzip.db.backup import backup_database, restore_database
    from healthzip.sync_server import _HealthZipHandler
    from tests.core_rewrite.rollback_trial import _equal, _snapshot
    from tests.core_rewrite.test_phone_protocol import edit, packet
    from tests.reliability.test_entry_authority import TOKEN, receiver
    from tests.unit.test_sync_server import _request

    path, queue, draft = tmp_path / "live", tmp_path / "queue.json", tmp_path / "draft.json"
    _seed(path)
    with closing(Repository(path)) as db:
        svc = TrainingService(db)
        stale = edit(svc, "stale", "missing", 1, 10)
        svc.edit_set("missing", {"reps": 11}, base_revision=1)
    lost = packet("lost", "start_session", session_id="saved")
    unsent = packet("unsent", "start_session", session_id="waiting")
    old = workspace.active()
    request = dict(protocol=2, device_id="phone", events=[stale, lost, unsent],
                   workspace_uuid=old["workspace_uuid"], activation_id=old["activation_id"])
    queue.write_text(json.dumps(request))
    draft.write_text('{"reps": 6, "rir": null}')
    events = "/v1/training/events"
    with receiver(path) as port, patch.object(_HealthZipHandler, "_respond") as dropped:
        with pytest.raises(RemoteDisconnected):
            _request(port, events, dict(request, events=[stale, lost]), TOKEN)
        assert dropped.call_args.args[0] == 200
    before = _snapshot(path)
    assert len(before["training_conflict"]) == 1 and len(before["training_outbox"]) == 2
    backup = backup_database(path, tmp_path / "backup")
    restored = restore_database(backup, tmp_path / "restored")
    _equal(before, _snapshot(backup))
    _equal(before, _snapshot(restored))
    now = workspace.activate(restored, expected=old["activation_id"])
    assert now["workspace_uuid"] == old["workspace_uuid"] and now["activation_id"] != old["activation_id"]
    assert now["generation"] == old["generation"] + 1
    assert now["watermark"] == workspace.inspect(path)["watermark"]
    with pytest.raises(workspace.WorkspaceError, match="没有可继续的切换"):
        workspace.activate(None, resume="back")
    activated = _snapshot(restored)
    _equal({**before, "schema_meta": activated["schema_meta"]}, activated)
    for left, right in ((activated, before), (before, activated)):
        assert {k for k, _ in left["schema_meta"] - right["schema_meta"]} == {b"activation_id", b"activation_source"}
    pending = json.loads(queue.read_bytes())
    with receiver(restored) as port:
        code, rejected = _request(port, events, pending, TOKEN)
        assert code == 400 and rejected["processed"] == 0
        code, target = _request(port, "/v1/training/bootstrap", token=TOKEN)
        assert code == 200 and target["activation_id"] == now["activation_id"]
        assert target["workspace_uuid"] == pending["workspace_uuid"]
        for item, status in zip(pending["events"], ("conflicted", "applied", "missing"), strict=True):
            proof = dict(event_id=item["event_id"], device_id=pending["device_id"], packet=item)
            code, receipt = _request(port, "/v1/training/inspect", proof, TOKEN)
            assert code == 200 and receipt["status"] == status
            if status != "missing":
                assert receipt["verified"]
        _equal(activated, _snapshot(restored))
        rebound = dict(pending, activation_id=target["activation_id"])
        code, reply = _request(port, events, rebound, TOKEN)
        assert code == 200 and [r["status"] for r in reply["results"]] == ["conflicted", "applied", "applied"]
        assert [bool(r["result"].get("replayed")) for r in reply["results"]] == [True, True, False]
    with closing(Repository(restored, read_only=True)) as read:
        assert [r[0] for r in read.rows("SELECT session_uuid FROM strength_session ORDER BY id")] == [
            "s", "saved", "waiting"]
        assert tuple(read.one("SELECT reps,revision FROM strength_set WHERE set_uuid='missing'")) == (11, 2)
        assert read.one("SELECT count(*) FROM training_event WHERE event_id IN ('lost','stale','unsent')")[0] == 3
    final = _snapshot(restored)
    for name in ("training_conflict", "joint_period_report", "month_archive", "month_request"):
        assert final[name] == before[name]
    for name in ("training_event", "training_effect", "training_outbox", "fact_publication"):
        assert before[name] < final[name] and len(final[name]) == len(before[name]) + 1
    assert json.loads(queue.read_bytes()) == request and json.loads(draft.read_bytes()) == {"reps": 6, "rir": None}
    _equal(before, _snapshot(path))


if __name__ == "__main__":
    from tests.core_rewrite.compare_programs import CANDIDATE, run_isolated

    if len(sys.argv) == 3 and sys.argv[1] in ("--seed", "--upgrade"):
        assert Path(workspace.__file__).resolve().is_relative_to(os.environ["HEALTHZIP_CHECKOUT"])
        assert workspace.selector().is_relative_to(Path.cwd())
        if sys.argv[1] == "--seed":
            assert REPOSITORY_MIGRATION_REVISION == int(sys.argv[2])
            _seed(Path.cwd() / "managed.db")
        else:
            _upgrade(Path.cwd() / "managed.db", int(sys.argv[2]))
    else:
        with TemporaryDirectory() as folder:
            for rev, source in zip((16, 17, 18), sys.argv[1:], strict=True):
                home = Path(folder) / str(rev)
                run_isolated(source, home, __file__, "--seed", rev)
                run_isolated(CANDIDATE, home, __file__, "--upgrade", rev)
