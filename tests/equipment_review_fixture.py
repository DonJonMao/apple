"""Synthetic workbench plans with comparable history on distinct conditions."""
from contextlib import closing
from copy import deepcopy
from datetime import datetime, timedelta
from unittest.mock import patch

from healthzip.db.repository import Repository
from healthzip.training import service as training_service
from healthzip.training import session_review
from healthzip.training.semantics import timestamp
from healthzip.training.service import TrainingService
from tests.f1f4_target_fixture import BENCH, CHEST, seed_target_history
from tests.sleep_strength_fixture import import_sleep

CUTOFF = datetime.fromisoformat("2026-11-22T22:00:00+08:00")
A_ID = "synthetic-f4-bar"
B_ID = "synthetic-equipment-review-bar-b"
HISTORY_DATES = {"A": (17, 20), "B": (18, 21)}
SLEEP_MINUTES = {"A": (450, 450), "B": (480, 500)}


def seed_equipment_review(database, *, orders=("AB", "BA"), a=(8, 10), b=(), protocol_only=False, sleep_cases=None,
                          corrected_a_reps=None, history_dates=HISTORY_DATES):
    """Persist original groups, sleep imports and unstarted templates for either ordering."""
    template_id, a_originals = seed_target_history(database, CUTOFF, [
        (day - 22, 18, BENCH, 60, (value,)) for day, value in zip(history_dates["A"], a)
    ], plan=(BENCH,))
    clock = CUTOFF.replace(day=16, hour=12)

    def stamp(value=None):
        return timestamp(value) if value is not None else clock.isoformat()

    originals = {"A": a_originals, "B": []}
    sleep = {"A": [], "B": []}
    equipment = {"A": A_ID, "B": A_ID if protocol_only else B_ID}
    with closing(Repository(database)) as repo, patch.object(training_service, "timestamp", stamp):
        service = TrainingService(repo)
        a_item, = service.get_template(template_id)["items"]
        b_item = deepcopy(a_item)
        if protocol_only:
            b_item["condition"]["reference_protocol"]["tempo"] = "synthetic-3-1-2"
        else:
            service.create_equipment("合成对照杠铃 B", "barbell", equipment_id=B_ID)
            b_item["condition"]["equipment_instance_id"] = B_ID
        items = {"A": a_item, "B": b_item}
        for day, value in zip(history_dates["B"], b):
            at = CUTOFF.replace(day=day, hour=18)
            clock = at - timedelta(minutes=10)
            session = service.start_session("合成 B 原训练", started_at=clock.isoformat())
            action = service.add_exercise(session["id"], BENCH, b_item["condition"])
            clock = at + timedelta(seconds=30)
            row = service.add_set(action["id"], {"set_type": "work", "completion_state": "completed",
                "load_value": 60, "load_unit": "kg", "reps": value, "rir": 2,
                "quality_status": "acceptable", "pain_flag": False,
                "started_at": at.isoformat(), "ended_at": clock.isoformat()})
            originals["B"].append({"exercise_id": BENCH, "session_id": session["id"],
                "record_ref": row["set_uuid"], "row_id": row["id"], "revision": row["revision"],
                "position": row["set_number"], "at": at.isoformat(), "load": 60, "value": value})
            clock += timedelta(minutes=1)
            service.end_session(session["id"], ended_at=clock.isoformat())
        for key, groups in originals.items():
            for index, (group, minutes) in enumerate(zip(groups, SLEEP_MINUTES[key])):
                day = datetime.fromisoformat(group["at"])
                case = (sleep_cases or {}).get((key, index), "known")
                arrival = day.replace(hour=18, minute=15) if case == "late" else day.replace(hour=7, minute=5)
                item = import_sleep(repo, day, minutes, available_at=arrival.isoformat(), complete=case != "incomplete")
                revision = repo.one("SELECT record_id,revision_id FROM source_revision WHERE table_name='health_sample' "
                                    "ORDER BY revision_id DESC LIMIT 1")
                if case == "unknown":
                    repo.conn.execute("UPDATE source_revision SET temporal_provenance=? WHERE revision_id=?",
                                      ("historical_visibility_unknown", revision["revision_id"]))
                    repo.conn.commit()
                sleep[key].append({"date": day.date().isoformat(), "minutes": minutes, "source_item_id": item["id"],
                    "source_record_ref": f"health_sample:{revision['record_id']}",
                    "source_revision_id": revision["revision_id"], "available_at": arrival.isoformat(), "case": case})
        clock = CUTOFF - timedelta(minutes=10)
        if corrected_a_reps is not None:
            original = originals["A"][0]
            row = service.edit_set(original["record_ref"], {"reps": corrected_a_reps},
                                   base_revision=original["revision"])
            original.update(value=row["reps"], revision=row["revision"])
        templates = {order: service.create_template(f"合成器械回顾 {order}", [items[key] for key in order],
            template_id=f"synthetic-equipment-review-{order.lower()}", template_goals={"muscle_target_ids": [CHEST]})["id"]
            for order in orders}
    return {"templates": templates, "originals": originals, "sleep": sleep, "equipment": equipment,
            "condition": {key: item["condition"] for key, item in items.items()}}



def issue_equipment_review(database, template_id):
    """Capture and issue a fresh persisted review for this started template."""
    def stamp(value=None):
        return timestamp(value) if value is not None else CUTOFF.isoformat()

    with (closing(Repository(database)) as repo, patch.object(training_service, "timestamp", stamp),
          patch.object(session_review, "timestamp", stamp)):
        session = TrainingService(repo).start_session(template_id=template_id)
        request = session_review.capture_request(repo, session["id"], request_id=f"synthetic-equipment-{session['id']}",
            knowledge_root=database.parent / "knowledge")
        result = session_review.issue_review(repo, request)
        assert result["status"] == "ready", result
        review = result["review"]
        assert session_review.load_review(repo, session["id"], review["review_id"]) == review
        return review
