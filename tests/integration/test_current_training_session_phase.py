"""A session can have begun while the selected exercise has no observed set."""
import json
from contextlib import closing
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from healthzip.db.repository import Repository
from healthzip.importers.incremental import import_json_payload
from healthzip.training.current import current_advice
from healthzip.training.semantics import timestamp
from healthzip.training.service import TrainingService
from healthzip.ui.training_bridge import build_snapshot
from tests.integration.test_current_training_flow import finish, fixture
from tests.product_refresh_fixture import CONDITION, EXERCISE
from tests.sleep_strength_fixture import import_sleep
from tests.synthetic_arrival import fixture_sql


def test_first_selection_of_b_after_a_keeps_session_and_exercise_phases_separate(tmp_path, monkeypatch):
    repo, svc, a, first, _ = fixture(tmp_path, monkeypatch)
    try:
        finish(svc, first, load=38, reps=5)
        b = svc.add_exercise(a["session_id"], "psa.ex.smith_squat", a["condition"])
        target = svc.add_set(b["id"], planned={"reps_min": 6, "reps_max": 10, "rir": 3})
        advice = current_advice(repo, b["id"])
        assert advice["issuance_phase"] == "in_training_update"
        assert advice["selected_exercise_phase"] == "before_first_recorded_set"
        assert advice["issuance_started_record_ids"] == []
        assert advice["issuance_session_started_record_ids"] == [first["set_uuid"]]
        assert "本场训练已开始" in advice["issuance_context_text"]
        assert "首组尚未开始" in advice["issuance_context_text"]
        assert advice["daily_history"]["records"] == []
        assert [g["set_uuid"] for g in advice["groups"]] == [target["set_uuid"]]
        assert all(o["load"] is None for g in advice["groups"] for o in g["options"])
        state = {"session_id": a["session_id"], "advice": {**advice, "instance_id": b["id"]}}
        reading = build_snapshot(repo, state)["advice"]
        assert reading["issuance_context_text"] == advice["issuance_context_text"]
        frozen = repo.one("SELECT payload_json FROM current_training_advice WHERE advice_id=?", (advice["advice_id"],))[0]
        finish(svc, target)
        assert json.loads(frozen) == json.loads(repo.one("SELECT payload_json FROM current_training_advice WHERE advice_id=?", (advice["advice_id"],))[0])
    finally:
        repo.close()


def test_1755_issued_advice_excludes_1758_arrival_and_later_versions_use_issue_clock(tmp_path, monkeypatch):
    import healthzip.training.current as module

    clock = [datetime.fromisoformat("2026-11-17T17:50:00+08:00")]

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return clock[0].astimezone(tz) if tz else clock[0].replace(tzinfo=None)

    monkeypatch.setattr(module, "datetime", Clock)
    monkeypatch.setattr("healthzip.training.service.timestamp",
        lambda value=None: timestamp(value) if value else clock[0].isoformat())
    with closing(Repository(tmp_path / "issued-clock.sqlite3")) as repo:
        svc = TrainingService(repo)
        svc.create_equipment("合成史密斯", "smith", equipment_id="synthetic-smith")
        session = svc.start_session("合成签发时钟", started_at=clock[0].isoformat())
        instance = svc.add_exercise(session["id"], EXERCISE, CONDITION)
        first = svc.add_set(instance["id"], planned={"reps_min": 8, "reps_max": 12, "rir": 2})
        second = svc.add_set(instance["id"], planned={"reps_min": 8, "reps_max": 12, "rir": 2})
        imported = import_json_payload({"samples": [{"id": "synthetic-pretraining-rhr", "type": "HKQuantityTypeIdentifierRestingHeartRate",
            "value": 61, "unit": "count/min", "start": "2026-11-17T17:54:00+08:00",
            "end": "2026-11-17T17:54:00+08:00", "sourceName": "合成手表", "device": "synthetic-watch"}]},
            repo, source_name="synthetic-clock-import", source_kind="canonical")
        assert imported.status == "completed" and imported.invalid == 0
        fixture_sql(repo.conn, "UPDATE source_revision SET available_at='2026-11-17T17:58:00+08:00' WHERE table_name='health_sample'")
        repo.conn.commit()
        clock[0] = datetime.fromisoformat("2026-11-17T17:55:00+08:00")
        before = current_advice(repo, instance["id"], knowledge_root=tmp_path / "missing")
        before_bytes = repo.one("SELECT payload_json FROM current_training_advice WHERE advice_id=?", (before["advice_id"],))[0]
        assert before["issued_at"] == "2026-11-17T09:55:00+00:00"
        cards = {c["metric_id"]: c for c in build_snapshot(repo, {"session_id": session["id"],
            "advice": {**before, "instance_id": instance["id"]}})["advice"]["body_reading"]}
        assert cards["STATE-RHR"]["observations"] == []
        clock[0] = datetime.fromisoformat("2026-11-17T18:00:00+08:00")
        svc.edit_set(first["id"], {"completion_state": "in_progress", "started_at": clock[0].isoformat()}, base_revision=first["revision"])
        clock[0] = datetime.fromisoformat("2026-11-17T18:01:00+08:00")
        after = current_advice(repo, instance["id"], knowledge_root=tmp_path / "missing")
        assert after["issued_at"] == "2026-11-17T10:01:00+00:00"
        assert after["issuance_phase"] == "in_training_update"
        assert [g["set_uuid"] for g in after["groups"]] == [second["set_uuid"]]
        cards = {c["metric_id"]: c for c in build_snapshot(repo, {"session_id": session["id"],
            "advice": {**after, "instance_id": instance["id"]}})["advice"]["body_reading"]}
        assert cards["STATE-RHR"]["observations"][0]["value"] == 61
        assert cards["STATE-RHR"]["cutoff_time"] == after["issued_at"]
        assert repo.one("SELECT payload_json FROM current_training_advice WHERE advice_id=?", (before["advice_id"],))[0] == before_bytes


def test_a_sleep_fragment_does_not_assign_a_new_load_or_recovery_score(tmp_path, monkeypatch):
    repo, svc, instance, _, _ = fixture(tmp_path, monkeypatch)
    try:
        before = current_advice(repo, instance["id"])
        day = datetime.now(timezone.utc).astimezone(ZoneInfo("Asia/Shanghai"))
        import_sleep(repo, day, 355, complete=False)
        after = current_advice(repo, instance["id"])

        def operations(advice):
            return [{"set_uuid": group["set_uuid"], "options": [{key: option.get(key)
                for key in ("strategy", "load", "load_unit", "reps", "rir")}
                for option in group["options"]]} for group in advice["groups"]]

        assert operations(before) == operations(after)
        heavier = next(o for g in after["groups"] for o in g["options"] if o["strategy"] == "heavier_lower_reps")
        assert (heavier["load"], heavier["reps"], heavier["rir"]) == (34, 8, 2)
        assert "recovery_score" not in after and "STATE-RECOVERY" not in after["body"]["metrics"]
        assert svc.get_session(instance["session_id"])["session_status"] == "in_progress"
    finally:
        repo.close()
