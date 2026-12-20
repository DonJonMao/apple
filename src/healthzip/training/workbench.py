"""Atomic workbench edits use the training event ledger and its write lock."""
import json
from uuid import NAMESPACE_URL, uuid5

from .semantics import TrainingError


def command_event(command_id, purpose):
    return str(uuid5(NAMESPACE_URL, f"healthzip:workbench:{command_id}:{purpose}"))


def require_active(svc, session_id):
    session = svc._session(session_id)
    if session.get("deleted_at") or session["session_status"] not in {"draft", "in_progress", "paused"}:
        raise TrainingError("这场训练已结束或删除，请通过历史更正修改已有记录")
    return session


def add_exercises(svc, session_id, items, base_revision, event_id):
    session = svc._session(session_id)
    if not isinstance(items, list) or not 1 <= len(items) <= 50:
        raise TrainingError("请选择 1–50 个动作")
    identity = session["session_uuid"]

    def apply(current, eid, now):
        require_active(svc, identity)
        existing = {item["catalog_id"] for item in svc.get_session(identity)["exercises"]}
        added = []
        position = svc.conn.execute(
            "SELECT COALESCE(MAX(position),-1)+1 FROM training_session_exercise WHERE session_id=?",
            (current["id"],),
        ).fetchone()[0]
        for index, item in enumerate(items):
            exercise_id = item["exercise_id"] if isinstance(item, dict) else item
            repeat = isinstance(item, dict) and item.get("allow_repeat") is True
            if exercise_id in existing and not repeat:
                raise TrainingError("所选动作已在本场训练中，请明确选择“再次添加此动作”")
            exercise = svc.get_exercise(exercise_id)
            condition = {}
            # v1 commands predate the per-session choice. Preserve their
            # reviewed mapping contract. The current free picker defers reuse
            # until the chosen previous set has been explicitly confirmed.
            if not (isinstance(item, dict) and item.get("defer_conditions") is True):
                previous = svc.conn.execute(
                    "SELECT condition_json FROM training_session_exercise WHERE user_id=? "
                    "AND catalog_id=? AND definition_version=? ORDER BY rowid DESC LIMIT 1",
                    (svc.user_id, exercise_id, exercise["definition_version"]),
                ).fetchone()
                if previous:
                    candidate = json.loads(previous[0])
                    if candidate.get("load_basis_confirmed") is True:
                        condition = candidate
                        condition.pop("reviewed_anatomy_snapshot", None)
            instance_id = command_event(eid, f"exercise:{index}")
            # As in TrainingService.start_session, all rows of this single
            # atomic operation share its visibility timestamp. Nested public
            # mutations would have later timestamps than the parent snapshot.
            target = item.get("target_id") if isinstance(item, dict) else None
            plan = {"muscle_target_ids": [target]} if target is not None else {}
            svc._insert_exercise(current["id"], instance_id, exercise_id, condition,
                plan, position + index, exercise["definition_version"], bound_at=now,
                anatomy_from_plan=True, reuse_approved_anatomy=True)
            svc._insert_set(instance_id, command_event(eid, f"blank:{index}"), {}, {}, now)
            existing.add(exercise_id)
            added.append(instance_id)
        svc.conn.execute("UPDATE strength_session SET revision=revision+1,available_at=? WHERE id=?", (now, current["id"]))
        return {**svc.get_session(identity), "added_instance_ids": added}

    return svc._mutate("add_exercises", "session", identity, {"exercises": items}, apply,
        event_id=event_id, base_revision=base_revision, before=lambda: svc._session(identity))
