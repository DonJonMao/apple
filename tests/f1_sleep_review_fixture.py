"""Synthetic original groups and complete source nights for the F1 audit."""
import json
from datetime import datetime, timedelta
from unittest.mock import patch
from uuid import NAMESPACE_URL, uuid5

from healthzip.training import TrainingService
from healthzip.training import service as training_service
from healthzip.training.semantics import timestamp
from healthzip.workflows.period_report import create_report
from tests.integration.test_v171_phase2_performance import BENCH, PROTOCOL
from tests.sleep_strength_fixture import import_sleep

ZONE = "Asia/Shanghai"
CUTOFF = "2026-11-22T23:00:00+08:00"
NIGHTS = ((17, 480, 10), (18, 350, 10), (19, 480, 8))


def seed_f1_sleep(repo, *, late_day=None, other_protocol_day=None, conflict_day=None):
    clock = [datetime.fromisoformat("2026-10-20T07:00:00+08:00")]
    training = TrainingService(repo)
    machine = training.create_equipment("合成杠铃", "barbell", equipment_id="synthetic-f1-barbell")
    condition = {"equipment_instance_id": machine["id"], "load_basis": "external_total_kg",
                 "load_basis_confirmed": True, "rom_protocol": "declared_full", "side": "both",
                 "repetition_semantics": "simultaneous", "settings_confirmed": True,
                 "reference_protocol": PROTOCOL}
    for offset in range(28):
        import_sleep(repo, clock[0] + timedelta(days=offset), 480)

    def stamp(value=None):
        return timestamp(value) if value is not None else clock[0].isoformat()

    def event(day, action, index=0):
        return str(uuid5(NAMESPACE_URL, f"healthzip/f1-synthetic/{day}/{action}/{index}"))

    original = []
    with patch.object(training_service, "timestamp", stamp):
        for day, minutes, reps in NIGHTS:
            clock[0] = datetime.fromisoformat(f"2026-11-{day}T18:00:00+08:00")
            if day != late_day:
                import_sleep(repo, clock[0], minutes)
            session = training.start_session("前置睡眠合成核验", event_id=event(day, "session"))
            actual_condition = {**condition, "reference_protocol": {**PROTOCOL, "tempo": "altered-tempo"}} \
                if day == other_protocol_day else condition
            actions = [training.add_exercise(session["id"], BENCH, actual_condition, event_id=event(day, "action"))]
            if day == conflict_day:
                actions.append(training.add_exercise(session["id"], BENCH, actual_condition,
                                                     event_id=event(day, "action", 1)))
            drafts = [training.add_set(action["id"], {"completion_state": "draft", "reference_set": index == 0},
                                       event_id=event(day, "draft", index))
                      for index, action in enumerate(actions)]
            clock[0] += timedelta(minutes=3)
            for index, draft in enumerate(drafts):
                saved = training.edit_set(draft["set_uuid"], {"completion_state": "completed", "load_value": 60,
                    "load_unit": "kg", "reps": reps - index, "rir": 2, "quality_status": "acceptable", "pain_flag": False,
                    "started_at": (clock[0] - timedelta(minutes=1)).isoformat(), "ended_at": stamp()},
                    base_revision=draft["revision"], event_id=event(day, "complete", index))
                original.append({"day": clock[0].date().isoformat(), "session_id": session["id"],
                    "set_uuid": saved["set_uuid"], "source_record_id": saved["id"], "revision": saved["revision"],
                    "reps": reps - index, "sleep_minutes": minutes})
                clock[0] += timedelta(minutes=2)
            training.end_session(session["id"], ended_at=stamp())
            if day == conflict_day:
                # The normal service rejects a second designation. Reproduce
                # inconsistent imported history in this synthetic ledger only.
                first, other = drafts
                designation = {**first["reference_selection"], "set_uuid": other["set_uuid"],
                               "session_exercise_id": other["session_exercise_id"]}
                repo.conn.execute("UPDATE training_event SET after_json=json_set(after_json,"
                    "'$.reference_set',json('true'),'$.reference_declared_at',?,'$.reference_selection',json(?)) "
                    "WHERE status='applied' AND entity_type='set' AND json_extract(after_json,'$.set_uuid')=?",
                    (first["reference_declared_at"], json.dumps(designation), other["set_uuid"]))
                repo.conn.commit()
    return original


def issue_f1_reports(repo, knowledge, cutoff=CUTOFF):
    return {period: create_report(repo, {"cutoff_time": cutoff, "timezone": ZONE},
                                  period=period, knowledge_root=knowledge) for period in ("week", "month")}
