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
    "status", "event_id", "replayed", "conflicted", "sets", "completed_sets",
    "child_digest", "exercises", "rest_timer", "catalog_active", "exercise",
    "current_version", "offline_basis", "offline_origin", "offline_children",
    "effects", "undo_target", "applied_event_ids", "request_event_id", "publication",
    "workspace_uuid", "activation_id", "decision", "reference_available", "reference_scope",
    "active_sets", "disputed_sets", "pending_time_sets", "current", "resolution", "conflict_id",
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
        event = row["undo_target"] if row.get("resolution") and row.get("undo_target") else row["event_id"]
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
    from .reference import locked_scopes, scope

    result = with_basis(svc, "session", session)
    result["sets"] = [with_basis(svc, "set", r) for r in session["sets"]]
    by_id = {r["id"]: r for r in result["sets"]}
    result["exercises"] = [
        {**with_basis(svc, "session_exercise", x), "sets": [by_id[r["id"]] for r in x["sets"]]}
        for x in session["exercises"]
    ]
    locked = locked_scopes(svc, session)
    for move in result["exercises"]:
        move["reference_scope"] = scope(move)
        move["reference_available"] = scope(move) not in locked
    result["offline_children"] = _digest([
        [x["offline_basis"] for x in result["exercises"]],
        [r["offline_basis"] for r in result["sets"]],
    ])
    return result


def receipt_basis(svc, result):
    if result.get("status") != "saved":
        return result
    event = svc.conn.execute(
        "SELECT entity_type FROM training_event WHERE user_id=? AND event_id=?",
        (svc.user_id, result.get("undo_target") if result.get("resolution") else result["event_id"]),
    ).fetchone()
    kind = event[0] if event else None
    if kind in _IDENTITIES:
        return with_basis(svc, kind, result, receipt=True)
    return result


def decision_state(svc, conflict_id):
    """Build one preview of the real action, including the evidence needed to accept it."""
    row = svc.conn.execute(
        "SELECT c.*,e.action FROM training_conflict c JOIN training_event e "
        "ON c.user_id=e.user_id AND c.event_id=e.event_id WHERE c.user_id=? AND c.id=?",
        (svc.user_id, conflict_id),
    ).fetchone()
    if not row:
        return {}
    kind, action, entity = row["entity_type"], row["action"], row["entity_id"]
    proposed = json.loads(row["proposed_json"])
    read = {"set": svc.get_set, "session": svc._session}.get(kind)
    current = with_basis(svc, kind, read(entity)) if read else json.loads(row["current_json"])
    children = []
    dependencies = {}
    if kind == "session":
        session = session_with_basis(svc, svc.get_session(entity))
        dependencies["children"] = session["offline_children"]
        dependencies["disputes"] = [r[0] for r in svc.conn.execute(
            "SELECT c.id FROM training_conflict c JOIN strength_set s ON c.entity_id=s.set_uuid "
            "AND c.user_id=s.user_id WHERE c.entity_type='set' AND s.session_id=? AND s.user_id=? "
            "AND c.resolved_by_event_id IS NULL ORDER BY c.id", (current["id"], svc.user_id),
        )]
        children = [item["set_uuid"] for item in session["sets"]]
    elif kind == "set":
        dependencies = observe_deferred(svc, "edit_set", {"set_id": entity})
        parent = svc._session(current["session_id"])
        dependencies["parent"] = _stamp(svc, "session", parent)
    pending = [r[0] for r in svc.conn.execute(
        "SELECT id FROM training_conflict WHERE user_id=? AND entity_type=? AND entity_id=? "
        "AND resolved_by_event_id IS NULL ORDER BY id", (svc.user_id, kind, entity),
    )]
    if current is not None:
        current["conflicted"] = bool(pending)
    candidate = dict(current or {})
    choices = ["keep_current"]
    if action in {"edit_set", "edit_legacy_set", "update_session", "delete_set",
                  "update_set_target", "import_session_revision", "import_set_revision", "undo_event"}:
        if not (kind == "set" and current.get("deleted_at") and action in {
            "edit_set", "edit_legacy_set", "update_set_target", "delete_set",
        }):
            choices.append("apply_proposed")
    if action == "delete_set":
        candidate["deleted"] = True
    elif action in {"edit_set", "edit_legacy_set", "update_session"}:
        candidate.update(proposed)
        if isinstance(proposed.get("feedback"), dict):
            from .service import _merge_feedback

            candidate["feedback"] = _merge_feedback(current.get("feedback"), proposed["feedback"])
    elif (proposed.get("source_structure") or {}).get("branch_review"):
        choices.append("keep_both")
    return {
        "conflict_id": conflict_id, "action": action, "entity_type": kind, "entity_id": entity,
        "authoritative": current, "resolved": row["resolved_by_event_id"] is not None,
        "proposed": proposed, "candidate": candidate, "allowed_decisions": choices,
        "affected_children": children, "pending_conflicts": pending,
        "differences": {k: [current.get(k), v] for k, v in candidate.items() if current.get(k) != v},
        "proposal_basis": _digest([row[k] for k in (
            "event_id", "action", "entity_type", "entity_id", "proposed_json",
        )]),
        "decision_basis": _digest([dict(row), current, dependencies, pending]),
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


class MissingPredecessor(TrainingError):
    """A delivery gap can be repaired without changing the original request."""


def mobile_receipt(svc, identity):
    row = svc.conn.execute(
        "SELECT result_json FROM training_event WHERE event_id=? AND user_id=? AND device_id=? "
        "AND status='applied'", (identity, svc.user_id, svc.device_id),
    ).fetchone()
    if row:
        return receipt_basis(svc, json.loads(row[0]))
    raise MissingPredecessor("前一条离线记录尚未确认，请核对原始队列")


def _bind_predecessors(svc, expected, batch):
    # A predecessor must be applied for this user and device, even after restart.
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
            result = mobile_receipt(svc, ref["after"])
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
    expected = dict(expected)
    if operation == "end_session" and "inventory" in expected:
        # A phone can finish offline before knowing its own assigned revisions.
        # Bind each local reference to its actual receipt, never to the current row.
        inventory = expected.pop("inventory")
        if not isinstance(inventory, dict):
            raise TrainingError("缺少本场组版本")
        session = session_with_basis(svc, svc.get_session(args["session_id"]))
        known = {"x:" + x["id"]: x["offline_basis"] for x in session["exercises"]}
        known.update({"r:" + r["set_uuid"]: r["offline_basis"] for r in session["sets"]})
        if _bind_predecessors(svc, inventory, created) != known:
            raise TrainingError("场内动作或记录已变化，请重新核对再结束")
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
