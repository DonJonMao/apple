"""Reusable synthetic desktop database and unacknowledged phone packet.

Call build_baseline() with a new directory inside an isolated test HOME.
The packet, database, and backup never leave that directory.
"""
import json
import sqlite3
from contextlib import closing
from unittest.mock import patch

from healthzip.db.backup import backup_database, restore_database
from healthzip.db.repository import Repository
from healthzip.importers.incremental import import_json_payload
from healthzip.strength_log import save_strength_log
from healthzip.training import TrainingService
from healthzip.training.offline import apply_event_batch
from healthzip.training.offline_basis import observe_deferred
from healthzip.training.semantics import timestamp
from healthzip.workflows.period_report import create_report, load_report
from tests.synthetic_arrival import publication_at

BENCH = {"completion_state": "completed", "set_type": "work", "load_value": 60,
         "load_unit": "kg", "reps": 8}
CONDITION = {"load_basis": "external_total_kg", "load_basis_confirmed": True}


def _command(path, method, *args, **kwargs):
    with closing(Repository(path)) as repo:
        return getattr(TrainingService(repo), method)(*args, **kwargs)


def _phone(path, packet):
    with closing(Repository(path)) as repo:
        return apply_event_batch(repo, **json.loads(packet.read_text()))["results"][0]


def _training(path, packet):
    assert _command(path, "count_sessions") == 0
    _command(path, "start_session", "合成训练", session_id="A", event_id="start-A",
             started_at="2026-11-19T23:55:00+08:00")
    _command(path, "add_exercise", "A", "psa.ex.barbell_bench_press", CONDITION,
             session_exercise_id="press", event_id="bench-A")
    with closing(Repository(path)) as repo:
        args = {"session_exercise_id": "press", "set_id": "P1", "expected_exercise_revision": 1,
                "actual": dict(BENCH, rir=0, ended_at="2026-11-19T23:58:00+08:00")}
        args["expected_basis"] = observe_deferred(TrainingService(repo), "add_set", args)
        packet.write_text(json.dumps({
            "device_id": "phone", "protocol": 2, "workspace_uuid": repo.workspace_uuid,
            "activation_id": repo.activation_id,
            "events": [{"event_id": "E", "operation": "add_set", "arguments": args}]
        }))
    _phone(path, packet)  # committed, no response reaches the phone
    receipt = _phone(path, packet)
    assert receipt["status"] == "applied" and receipt["result"]["replayed"]
    assert receipt["result"]["event_id"] == "E"
    with closing(Repository(path)) as repo:
        assert repo.count("strength_set") == 1
    _command(path, "add_set", "press", dict(BENCH, ended_at="2026-11-20T00:02:00+08:00"),
             set_id="P2", event_id="second")
    _command(path, "add_exercise", "A", "psa.ex.cable_chest_fly", {},
             session_exercise_id="fly", event_id="fly-A")
    _command(path, "add_set", "fly", dict(BENCH, load_value=20, reps=12,
             ended_at="2026-11-20T00:06:00+08:00"), set_id="F1", event_id="third")
    _command(path, "end_session", "A", ended_at="2026-11-20T00:10:00+08:00", event_id="end-A")


def _other_records(path):
    # The first protocol predates the workspace envelope.
    with closing(Repository(path)) as repo:
        result = apply_event_batch(repo, [{"event_id": "start-B", "operation": "start_session",
            "arguments": {"session_id": "B", "started_at": "2026-12-10T11:00:00+08:00"}}],
            device_id="legacy-phone", protocol=1)
        assert result["results"][0]["status"] == "applied"
    _command(path, "add_exercise", "B", "psa.ex.barbell_bench_press", CONDITION,
             session_exercise_id="press-B", event_id="bench-B")
    for key in ("deleted", "disputed"):
        _command(path, "add_set", "press-B", BENCH, set_id=key, event_id="add-" + key)
    _command(path, "delete_set", "deleted", base_revision=1, event_id="remove")
    _command(path, "edit_set", "disputed", {"reps": 7}, base_revision=1, event_id="current")
    _command(path, "edit_set", "disputed", {"reps": 9}, base_revision=1, event_id="stale")
    assert len(_command(path, "list_conflicts")) == 1
    with closing(Repository(path)) as repo:
        save_strength_log(repo, session_date="2026-01-01", started_at="", name="旧记录", notes="",
                          sets=[dict(exercise_name="Bench", weight_kg=60, reps=8)])
    for version, (value, status) in enumerate([(71.125, "new"), (72.25, "updated"),
                                                (None, "deleted")], start=1):
        key = dict(id="scale", sync_version=version)
        payload = {"deleted": [dict(key, kind="sample")]} if value is None else {
            "samples": [dict(key, type="weight_body_mass", date="2026-11-20T00:01:00+08:00",
                             unit="kg", value=value)]}
        with closing(Repository(path)) as repo:
            batch = import_json_payload(payload, repo, source_name="synthetic")
            assert getattr(batch, status) == 1 and not batch.invalid


def _issued_rows(repo):
    return {table: [tuple(row) for row in repo.rows(f"SELECT * FROM {table} ORDER BY 1,2")]
            for table in ("month_archive", "month_request", "joint_period_report")}


def build_baseline(directory):
    path, packet = directory / "synthetic.db", directory / "phone.json"
    assert not path.exists() and not packet.exists()
    at = "2026-11-20T00:30:00+08:00"
    with patch("healthzip.training.service.timestamp",
               side_effect=lambda value=None: timestamp(value) if value else at), publication_at(at):
        _training(path, packet)
    with closing(Repository(path)) as repo:
        def issue(key):
            return create_report(repo, {"cutoff_time": "2026-12-01T00:00:00+08:00",
                "timezone": "Asia/Shanghai"}, period="month", report_month="2026-11",
                request_id=key, knowledge_root=directory / "missing", include_details=True)

        report = issue("original")
        assert issue("reopen") == report
        originals = _issued_rows(repo)
        assert all(len(rows) == 1 for rows in originals.values())
        assert report["archive_kind"] == "official"
        facts = report["calendar_facts"]["periods"][-1]["training"]
        assert set(facts["work_set_ids"]) == {"P1", "P2", "F1"}
    _command(path, "edit_set", "P1", {"reps": 11}, base_revision=1, event_id="count")
    changed = _command(path, "edit_set", "P1", {"notes": "后补"}, base_revision=2, event_id="note")
    assert (changed["reps"], changed["notes"]) == (11, "后补")
    _command(path, "undo_event", "count", base_revision=3, event_id="undo")
    _other_records(path)
    with closing(Repository(path, read_only=True)) as repo:
        assert _issued_rows(repo) == originals
    return path, packet, report


def check_baseline(path, report):
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        assert db.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
        assert db.execute("""SELECT x.session_exercise_id,x.set_uuid,x.reps,x.rir,x.load_value,
            x.load_unit,x.revision FROM strength_set x JOIN strength_session s ON s.id=x.session_id
            WHERE s.session_uuid='A' ORDER BY x.id""").fetchall() == [
                ("press", "P1", 8, 0, "60", "kg", 4), ("press", "P2", 8, None, "60", "kg", 1),
                ("fly", "F1", 12, None, "20", "kg", 1)]
        assert db.execute("SELECT notes FROM strength_set WHERE set_uuid='P1'").fetchone() == ("后补",)
        assert db.execute("""SELECT e.event_id,f.revision FROM training_event e
            JOIN training_effect f USING(event_id) JOIN training_publication p USING(event_id)
            JOIN fact_publication USING(sequence) WHERE e.entity_id='P1' AND published_us IS NOT NULL
            AND sealed=1 AND e.status='applied' AND f.kind='set' AND f.identity='P1' ORDER BY f.revision""").fetchall() == [
                ("E", 1), ("count", 2), ("note", 3), ("undo", 4)]
        assert db.execute("""SELECT occurred_at,recorded_at,published_at FROM training_event
            JOIN training_publication USING(event_id) JOIN fact_publication USING(sequence)
            WHERE event_id='E'""").fetchall() == [
                ("2026-11-19T23:58:00+08:00", "2026-11-20T00:30:00+08:00", "2026-11-20T00:30:00+08:00")]
        assert db.execute("SELECT reps,rir FROM strength_set WHERE set_uuid IS NULL").fetchall() == [(8, None)]
        assert db.execute("SELECT set_uuid FROM strength_set WHERE deleted_at IS NOT NULL").fetchall() == [("deleted",)]
        assert db.execute("SELECT reps FROM strength_set WHERE set_uuid='disputed'").fetchone() == (7,)
        assert db.execute("SELECT event_id FROM training_conflict WHERE resolved_by_event_id IS NULL").fetchall() == [("stale",)]
        assert db.execute("SELECT sync_version FROM ingest_event ORDER BY id").fetchall() == [(1,), (2,), (3,)]
        assert db.execute("""SELECT record_id, json_extract(payload_json,'$.record_status')
            FROM source_revision WHERE table_name='health_sample' ORDER BY revision_id""").fetchall() == [
                (1, "active"), (1, "superseded"), (2, "active"), (2, "deleted")]
        assert not db.execute("SELECT id FROM health_sample WHERE record_status='active'").fetchall()
        assert db.execute("SELECT normalized_value,raw_unit,utc_offset_minutes FROM health_sample ORDER BY id").fetchall() == [
            (71.125, "kg", 480), (72.25, "kg", 480)]
    with closing(Repository(path, read_only=True)) as repo:
        assert load_report(repo, report["report_id"], include_details=True) == report


def test_synthetic_workspace_survives_reopen_and_restore(tmp_path):
    path, packet, report = build_baseline(tmp_path)
    check_baseline(path, report)
    retry = _phone(path, packet)
    assert retry["result"]["revision"] == 1 and retry["current"]["revision"] == 4
    backup = backup_database(path, tmp_path / "copy.db")
    restored = tmp_path / "restored.db"
    restore_database(backup, restored)
    check_baseline(restored, report)
    with closing(Repository(path, read_only=True)) as source, closing(Repository(restored, read_only=True)) as copy:
        assert _issued_rows(source) == _issued_rows(copy)
