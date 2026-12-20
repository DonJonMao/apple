"""The state an offline writer actually saw, independent of transport.

A revision number orders writes *on one copy*. It cannot identify a branch.
Bind each dependency separately so adding an unrelated set doesn't invalidate
a draft. A local predecessor is bound by its accepted receipt; never substitute
the receiver's latest value for the original observation.
"""
from __future__ import annotations

import hashlib
import json

from .semantics import TrainingError, json_text


def _digest(value):
    return hashlib.sha256(json_text(value).encode()).hexdigest()


# Joined children and presentation fields aren't part of a single entity's
# revision. Destructive aggregate operations bind children separately.
_TRANSIENT = {
    "effects", "applied_event_ids", "request_event_id", "undo_target", "workspace_uuid",
    "activation_id", "disputed_sets", "pending_time_sets",
    "status", "event_id", "replayed", "conflicted", "sets", "completed_sets",
    "child_digest", "exercises", "rest_timer", "catalog_active", "exercise",
    "current_version", "offline_basis", "offline_origin", "offline_children",
}
_IDENTITIES = {"session": "session_uuid", "session_exercise": "id", "set": "set_uuid",
               "template": "id", "equipment": "id"}


def _fingerprint(kind, event, row):
    content = {k: v for k, v in row.items() if k not in _TRANSIENT}
    return _digest([kind, event, content])


def _stamp(svc, kind, row, *, receipt=False):
    if kind == "template":
        # A new template version does not revoke a specifically pinned one.
        event = row["created_at"]
    elif receipt:
        event = row["event_id"]
    else:
        identity = row.get(_IDENTITIES[kind]) or row["id"]
        latest = svc.conn.execute(
            "SELECT event_id FROM training_event WHERE user_id=? AND entity_type=? "
            "AND entity_id=? AND status='applied' ORDER BY rowid DESC LIMIT 1",
            (svc.user_id, kind, str(identity)),
        ).fetchone()
        event = latest[0] if latest else None
    return _fingerprint(kind, event, row)


def _origin(session):
    # Completing a session is compatible with a recorded, in-range set.
    # Moving the session or attaching it to a different day is not.
    return _digest([session[k] for k in ("user_id", "session_uuid", "recorded_at", "started_at")])


def _definition(row):
    return {key: row.get(key) for key in (
        "exercise_id", "definition_version", "recording_mode", "equipment_type",
        "default_load_basis", "side",
    )}


def with_basis(svc, kind, row, *, receipt=False):
    tagged = {**row, "offline_basis": _stamp(svc, kind, row, receipt=receipt)}
    if kind == "session":
        tagged["offline_origin"] = _origin(row)
    return tagged


def session_with_basis(svc, session):
    result = with_basis(svc, "session", session)
    result["sets"] = [with_basis(svc, "set", r) for r in session["sets"]]
    by_id = {r["id"]: r for r in result["sets"]}
    result["exercises"] = [
        {**with_basis(svc, "session_exercise", x), "sets": [by_id[r["id"]] for r in x["sets"]]}
        for x in session["exercises"]
    ]
    result["offline_children"] = _digest([
        [x["offline_basis"] for x in result["exercises"]],
        [r["offline_basis"] for r in result["sets"]],
    ])
    return result


def receipt_basis(svc, result):
    if result["status"] != "saved":
        return result
    event = svc.conn.execute(
        "SELECT entity_type FROM training_event WHERE user_id=? AND event_id=?",
        (svc.user_id, result["event_id"]),
    ).fetchone()
    kind = event[0] if event else None
    if kind in _IDENTITIES:
        return with_basis(svc, kind, result, receipt=True)
    return result


def decision_state(svc, conflict_id):
    """Current fact and exact proposal, even outside the last 30 sessions."""
    row = svc.conn.execute(
        "SELECT c.*,e.action FROM training_conflict c JOIN training_event e "
        "ON c.user_id=e.user_id AND c.event_id=e.event_id WHERE c.user_id=? AND c.id=?",
        (svc.user_id, conflict_id),
    ).fetchone()
    if not row or row["entity_type"] not in {"set", "session"}:
        return {}
    kind = row["entity_type"]
    read = svc.get_set if kind == "set" else svc._session
    current = with_basis(svc, kind, read(row["entity_id"]))
    return {
        "authoritative": current, "resolved": row["resolved_by_event_id"] is not None,
        "proposed": json.loads(row["proposed_json"]),
        "proposal_basis": _digest([row[k] for k in (
            "event_id", "action", "entity_type", "entity_id", "proposed_json",
        )]),
        "decision_basis": _digest([dict(row), current["offline_basis"]]),
    }


def _target(svc, operation, args):
    if operation == "undo_event":
        event = svc.conn.execute(
            "SELECT entity_type,entity_id FROM training_event WHERE user_id=? "
            "AND event_id=? AND status='applied'", (svc.user_id, args["original_event_id"]),
        ).fetchone()
        if event is None or event[0] not in {"set", "session"}:
            raise TrainingError("此事件不可撤销")
        return tuple(event)
    if operation in {"edit_set", "delete_set"}:
        return "set", args["set_id"]
    return "session", args["session_id"]


def _exercise_inputs(svc, args):
    source = svc.get_exercise(args["exercise_id"], args.get("definition_version"))
    basis = {"definition": _definition(source)}
    condition = args.get("condition") or {}
    if not isinstance(condition, dict):
        raise TrainingError("动作条件格式无效")
    equipment = condition.get("equipment_instance_id")
    if equipment:
        basis["equipment"] = _stamp(svc, "equipment", svc.get_equipment(equipment))
    return basis


def observe_deferred(svc, operation, args):
    """Capture on the observing connection, before editing or enqueuing."""
    if operation in {"create_exercise", "create_equipment", "create_template"}:
        return {}
    if operation in {"start_session", "update_template"}:
        if not args.get("template_id"):
            return {}
        template = svc.get_template(args["template_id"], args.get("template_version"))
        return {"template": _stamp(svc, "template", template)}
    if operation == "resolve_conflict":
        state = decision_state(svc, args["conflict_id"])
        if not state:
            raise TrainingError("找不到此冲突，无法核对原始提案")
        return {"decision": state["decision_basis"]}
    if operation == "recommendation_feedback":
        candidate = svc.conn.execute(
            "SELECT * FROM training_recommendation WHERE user_id=? AND candidate_id=?",
            (svc.user_id, args["candidate_id"]),
        ).fetchone()
        records = [_stamp(svc, "set", svc.get_set(key)) for key in args.get("actual_record_ids") or []]
        return {"feedback": _digest([dict(candidate) if candidate else None, records])}
    basis = {}
    if operation == "add_set":
        exercise_id = args["session_exercise_id"]
    else:
        kind, key = _target(svc, operation, args)
        if kind == "session":
            basis["session"] = _stamp(svc, "session", svc._session(key))
            if operation in {"delete_session", "reorder_exercises", "undo_event"}:
                basis["children"] = session_with_basis(svc, svc.get_session(key))["offline_children"]
            if operation == "add_exercise":
                basis.update(_exercise_inputs(svc, args))
            return basis
        row = svc.get_set(key)
        basis["record"] = _stamp(svc, "set", row)
        exercise_id = row["session_exercise_id"]
    if exercise_id:
        move = svc.get_session_exercise(exercise_id)
        basis["exercise"] = _stamp(svc, "session_exercise", move)
        basis["origin"] = _origin(svc._session(move["session_id"]))
    return basis


def _after_event(row):
    return {"after": row["event_id"], "request": _digest(row)}


def _queued_basis(svc, operation, args):
    """Freeze an unsent predecessor only when the request actually names it."""
    pending = [
        (op, json.loads(raw)) for op, raw in svc.conn.execute(
            "SELECT operation,arguments_json FROM training_outbox WHERE user_id=? "
            "AND status='pending' ORDER BY rowid DESC", (svc.user_id,),
        )
    ]
    if operation == "add_exercise":
        for op, old in pending:
            if op in {"start_session", "update_session"} and old.get("session_id") == args["session_id"]:
                return {"session": _after_event(old), **_exercise_inputs(svc, args)}
    if operation == "add_set":
        for op, old in pending:
            if op == "add_exercise" and old.get("session_exercise_id") == args["session_exercise_id"]:
                parent = old.get("expected_basis", {}).get("session")
                if not parent:
                    raise TrainingError("离线动作缺少原场次依据，请保留输入并核对")
                origin = parent if isinstance(parent, dict) else _origin(svc._session(old["session_id"]))
                return {"exercise": _after_event(old), "origin": origin}
    if operation in {"edit_set", "delete_set", "undo_event"}:
        for op, old in pending:
            if op not in {"add_set", "edit_set", "delete_set", "undo_event"}:
                continue
            if operation == "undo_event":
                if old["event_id"] != args["original_event_id"]:
                    continue
            else:
                subject = old
                if op == "undo_event":
                    subject = next((previous for _, previous in pending
                                    if previous["event_id"] == old["original_event_id"]), {})
                if subject.get("set_id") != args["set_id"]:
                    continue
            revision = 1 if op == "add_set" else old["base_revision"] + 1
            if args["base_revision"] == revision:
                if not old.get("expected_basis"):
                    raise TrainingError("离线组缺少原记录依据，请保留输入并核对")
                return {**old["expected_basis"], "record": _after_event(old)}
            break
    if operation in {"update_session", "end_session"}:
        for op, old in pending:
            if op in {"start_session", "update_session", "end_session"} and old.get("session_id") == args["session_id"]:
                revision = 1 if op == "start_session" else old["base_revision"] + 1
                if args["base_revision"] == revision:
                    return {"session": _after_event(old)}
    return observe_deferred(svc, operation, args)


def _bind_predecessors(svc, expected, batch):
    # Only successful earlier commands from this batch or this durable FIFO
    # may supply a missing receipt. Never read an arbitrary event by its ID.
    bound = dict(expected)
    for key, ref in expected.items():
        if not isinstance(ref, dict) or "after" not in ref:
            continue
        if batch is None:
            row = svc.conn.execute(
                "SELECT arguments_json,result_json FROM training_outbox WHERE user_id=? "
                "AND event_id=? AND status='applied'", (svc.user_id, ref["after"]),
            ).fetchone()
            result = json.loads(row[1]) if row and ref.get("request") == _digest(json.loads(row[0])) else None
        else:
            result = batch["receipts"].get(ref["after"])
        if not result:
            raise TrainingError("前一条离线记录尚未确认，请核对原始队列")
        bound[key] = result["offline_origin" if key == "origin" else "offline_basis"]
    return bound


def freeze_outbox_arguments(svc, operation, args, *, old):
    """Capture once. A duplicate enqueue must compare against the original bytes."""
    if "expected_basis" in args:
        return args
    if old:
        saved = json.loads(old["arguments_json"])
        return {**args, "expected_basis": saved["expected_basis"]} if "expected_basis" in saved else args
    return {**args, "expected_basis": _queued_basis(svc, operation, args)}


def _was_observed(svc, kind, row, revision, expected):
    # A smaller revision alone does not prove a shared ancestor either.
    # Some template-created children have no standalone creation event.
    identity = row.get(_IDENTITIES[kind]) or row["id"]
    previous = None
    for event, before, after in svc.conn.execute(
        "SELECT event_id,before_json,after_json FROM training_event "
        "WHERE user_id=? AND entity_type=? AND entity_id=? AND status='applied' ORDER BY rowid",
        (svc.user_id, kind, str(identity)),
    ):
        for receipt, raw in [(previous, before), (event, after)]:
            snapshot = json.loads(raw) if raw else {}
            if (isinstance(snapshot, dict) and snapshot.get("revision") == revision
                    and _fingerprint(kind, receipt, snapshot) == expected):
                return True
        previous = event
    return False


def validate_observation(svc, operation, args, expected, created):
    current = observe_deferred(svc, operation, args)
    if not current:
        return
    if created and expected is None and operation in {"add_exercise", "add_set"}:
        # Compatibility for a complete legacy batch creating a new session
        # and its exercises here. A pre-existing or replayed parent cannot
        # retroactively provide evidence for a legacy draft.
        if operation == "add_exercise" and args["session_id"] in created["session"]:
            return
        if operation == "add_set" and args["session_exercise_id"] in created["exercise"]:
            return
    if not isinstance(expected, dict):
        raise TrainingError("旧请求缺少原记录依据，请保留本机输入，重新连接并核对后重录")
    expected = _bind_predecessors(svc, expected, created)
    if expected == current:
        return
    # A genuine stale edit on the same branch still belongs in the regular
    # conflict queue. It must never be applied on the numeric revision alone.
    if operation in {"edit_set", "delete_set", "update_session", "end_session"}:
        kind, key = _target(svc, operation, args)
        part = "record" if kind == "set" else "session"
        row = svc.get_set(key) if kind == "set" else svc._session(key)
        if (type(args.get("base_revision")) is int and args["base_revision"] < row["revision"]
                and {**expected, part: current[part]} == current
                and _was_observed(svc, kind, row, args["base_revision"], expected.get(part))):
            return
    raise TrainingError("原记录、动作条件或来源已变化。已保留本机输入，请先核对副本和重量口径")
