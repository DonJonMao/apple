"""Local arrival, original legacy IDs and retransmission at real protocol boundaries."""
import json
from contextlib import closing
from http.client import HTTPConnection
from threading import Thread

import pytest

from healthzip.db.repository import Repository
from healthzip.importers.csv_importers import import_strength_csv
from healthzip.strength_log import append_quick_strength_set, save_strength_log
from healthzip.sync_server import HealthZipHTTPServer
from healthzip.training import TrainingService
from healthzip.training.exchange import export_training, import_training

DAY = "2026-01-01"
ROW = dict(exercise_name="卧推", weight_kg=60, reps=8)
FORM = dict(session_date=DAY, started_at="", name="推", notes="")


def _published(db, request):
    result = db.one("""SELECT result_json FROM training_event e
        JOIN training_publication USING(event_id)
        JOIN fact_publication USING(sequence)
        JOIN training_invalidation i USING(event_id)
        WHERE e.event_id=? AND e.status='applied' AND published_us IS NOT NULL""", (request,))
    assert result is not None
    receipt = json.loads(result[0])
    assert receipt["request_event_id"] == request
    actual = {tuple(r) for r in db.rows("""SELECT f.kind,f.identity,f.revision FROM training_effect f
        JOIN legacy_identity l ON l.identity=f.identity AND l.kind=f.kind WHERE f.event_id=?""", (request,))}
    assert actual == {(e["kind"], e["identity"], e["new_revision"]) for e in receipt["effects"]}
    return receipt


def test_old_http_zero_unknown_and_retry_after_correction(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    path = tmp_path / "live.db"
    with HealthZipHTTPServer(("127.0.0.1", 0), path, "test-only", 2**20) as server:
        def send():
            worker = Thread(target=server.handle_request, daemon=True)
            worker.start()
            with closing(HTTPConnection(*server.server_address, timeout=10)) as client:
                body = {"session": FORM, "sets": [dict(ROW, rir=0, rpe=0), ROW, dict(ROW, weight_kg=0)]}
                client.request("POST", "/v1/ingest/strength", json.dumps(body).encode(),
                               {"X-HealthZip-Token": "test-only"})
                response = client.getresponse()
                receipt = json.loads(response.read())
                assert response.status == 200, receipt
            worker.join(10)
            return receipt

        first = send()
        assert first["sets_inserted"] == len(set(first["set_ids"])) == 3
        key = first["request_event_id"]
        with closing(Repository(path)) as db:
            assert len(_published(db, key)["effects"]) == 4
            TrainingService(db).edit_legacy_set(first["set_ids"][0], {"reps": 11}, base_revision=1)
        retry = send()
        assert retry["request_event_id"] == key and retry["replayed"] and retry["sets_inserted"] == 0
    with closing(Repository(path, read_only=True)) as db:
        assert [tuple(x) for x in db.rows("SELECT weight_kg,reps,rir,rpe,set_uuid FROM strength_set ORDER BY id")] == [
            (60, 11, 0, 0, None), (60, 8, None, None, None), (0, 8, None, None, None)]
        assert db.one("SELECT count(*) FROM training_event")[0] == 2


@pytest.mark.parametrize("extension", ["csv", "json"])
def test_import_records_only_observed_revision_and_survives_retry(tmp_path, extension):
    raw, source, target = tmp_path / "legacy.csv", tmp_path / "s.db", tmp_path / "t.db"
    raw.write_text("date,exercise_name,weight_kg,reps,rir\n2026-01-01,卧推,60,8,0\n")
    with closing(Repository(source)) as db:
        assert import_strength_csv(raw, db)["new"] == 1
        assert import_strength_csv(raw, db)["duplicate"] == 1
        event, = db.rows("SELECT event_id FROM training_event")
        assert len(_published(db, event[0])["effects"]) == 1
        TrainingService(db).edit_legacy_set(1, {"reps": 11}, base_revision=1)
        packet = export_training(db, tmp_path / ("bundle." + extension))
    with closing(Repository(target)) as db:
        assert import_training(db, packet)["new"] == 1
    with closing(Repository(target)) as db:
        assert import_training(db, packet)["duplicate"] == 1
        assert import_strength_csv(raw, db)["duplicate"] == 1
    with closing(Repository(target, read_only=True)) as db:
        event, = db.rows("SELECT event_id FROM training_event")
        receipt = _published(db, event[0])
        assert [e["new_revision"] for e in receipt["effects"]] == [2]
        assert tuple(db.one("SELECT reps,rir,set_uuid,revision FROM strength_set")) == (11, 0, None, 2)
        assert db.one("SELECT count(*) FROM training_effect")[0] == 1
        assert db.one("SELECT count(*) FROM training_import_record")[0] == 1


def test_legacy_parent_and_receipt_failures_roll_back(tmp_path):
    path = tmp_path / "live.db"
    with closing(Repository(path)) as db:
        sid, _ = db.create_strength_session(**FORM)
        with pytest.raises(ValueError):
            db.insert_strength_set(sid, dict(ROW, set_date="2026-02-01"))
        db.conn.execute("""CREATE TEMP TRIGGER fail BEFORE INSERT ON training_invalidation
            BEGIN SELECT RAISE(IGNORE); END""")
        with pytest.raises(ValueError):
            save_strength_log(db, **FORM, sets=[ROW])
    with closing(Repository(path, read_only=True)) as db:
        assert db.count("strength_session") == 1 and db.count("strength_set") == 0
        assert db.one("SELECT count(*) FROM training_event")[0] == 1
        assert db.one("SELECT count(*) FROM training_effect")[0] == 1


def test_quick_replay_keeps_original_digest_and_effects(tmp_path):
    path = tmp_path / "live.db"
    args = dict(ROW, session_date=DAY, started_at="", session_key="s", client_event_id="E", rir=0)
    with closing(Repository(path)) as db:
        receipt = append_quick_strength_set(db, **args)
        assert receipt == _published(db, "legacy_quick:E")
    with closing(Repository(path)) as db:
        assert append_quick_strength_set(db, **args)["replayed"]
        with pytest.raises(ValueError, match="different content"):
            append_quick_strength_set(db, **dict(args, rir=None))
        assert receipt == _published(db, "legacy_quick:E")
        assert tuple(db.one("SELECT rir,set_uuid FROM strength_set")) == (0, None)


def test_legacy_missing_parent_and_stale_retry_cannot_change_ownership(tmp_path):
    path = tmp_path / "live.db"
    args = dict(ROW, session_date=DAY, started_at="", session_key="s", client_event_id="E")
    with closing(Repository(path)) as db:
        with pytest.raises(ValueError):
            db._legacy_session(None)
        with pytest.raises(ValueError):
            db.insert_strength_set(None, dict(ROW, set_date=DAY), fingerprint="orphan")
        first = append_quick_strength_set(db, **args)
        svc = TrainingService(db)
        svc.start_session("modern", session_id=str(first["session_id"]))
        action = svc.add_exercise(str(first["session_id"]), "psa.ex.smith_incline_press", {})
        svc.add_set(action["id"], {"reps": 3}, set_id=str(first["set_id"]))
        retry = append_quick_strength_set(db, **args)
        assert retry["replayed"] and retry["effects"] == first["effects"]
        assert svc.get_set(first["set_id"])["reps"] == 8
        assert svc.get_set(str(first["set_id"]))["reps"] == 3
        # A changed physical owner cannot borrow an earlier event's receipt.
        db.conn.execute("UPDATE strength_set SET fingerprint='replacement' WHERE id=?", (first["set_id"],))
        db.conn.commit()
        with pytest.raises(ValueError, match="回执"):
            append_quick_strength_set(db, **args)


@pytest.mark.parametrize("fault", ["ignored", "missing"])
def test_legacy_first_write_starts_clock_but_cannot_reset_it(tmp_path, fault):
    path = tmp_path / "legacy.db"
    with closing(Repository(path)) as db:
        assert not db.one("SELECT 1 FROM schema_meta WHERE key='training_data_version'")
        save_strength_log(db, **FORM, sets=[ROW])
        assert db.one("SELECT value FROM schema_meta WHERE key='training_data_version'")[0] == "1"
        if fault == "ignored":
            db.conn.execute("""CREATE TEMP TRIGGER lost BEFORE UPDATE ON schema_meta
                WHEN OLD.key='training_data_version' BEGIN SELECT RAISE(IGNORE); END""")
        else:
            db.conn.execute("DELETE FROM schema_meta WHERE key='training_data_version'")
            db.conn.commit()
        with pytest.raises(ValueError):
            save_strength_log(db, **FORM, sets=[dict(ROW, reps=11)])
    with closing(Repository(path, read_only=True)) as db:
        assert db.count("strength_session") == db.count("strength_set") == 1
        assert db.one("SELECT count(*) FROM training_event")[0] == 1
        assert db.one("SELECT count(*) FROM training_invalidation")[0] == 1


def test_historical_quick_null_cannot_be_claimed_as_known_zero(tmp_path):
    path = tmp_path / "legacy.db"
    args = dict(ROW, session_date=DAY, started_at="", session_key="s", client_event_id="E")
    with closing(Repository(path)) as db:
        append_quick_strength_set(db, **args, rir=None)
        prior = tuple(db.one("SELECT * FROM training_event"))
    with closing(Repository(path)) as db:
        with pytest.raises(ValueError, match="different content"):
            append_quick_strength_set(db, **args, rir=0)
        assert append_quick_strength_set(db, **args, rir=None)["replayed"]
        assert db.one("SELECT rir FROM strength_set")[0] is None
        assert tuple(db.one("SELECT * FROM training_event")) == prior


def test_raw_arrival_cannot_claim_unobserved_import_revision(tmp_path):
    raw, path = tmp_path / "legacy.csv", tmp_path / "live.db"
    raw.write_text("date,exercise_name,weight_kg,reps\n2026-01-01,卧推,60,8\n")
    with closing(Repository(path)) as db:
        db.conn.execute("""CREATE TEMP TRIGGER moved AFTER INSERT ON strength_set
            BEGIN UPDATE strength_set SET revision=4 WHERE id=NEW.id; END""")
        with pytest.raises(ValueError):
            import_strength_csv(raw, db)
    with closing(Repository(path, read_only=True)) as db:
        for table in ("strength_set", "training_event", "training_effect", "training_import_record"):
            assert not db.one(f"SELECT 1 FROM {table}")
