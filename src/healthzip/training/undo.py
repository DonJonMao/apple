"""Compute the inverse of one committed row change while holding its write lock."""

import json

from .semantics import SESSION_OBSERVATIONS, TrainingError

_SYSTEM = {"id", "user_id", "revision", "available_at", "rest_actual_s", "rest_derivation_json"}
_CHANGED = "此操作涉及的记录后来又有修改，已保留现值。请核对版本后单独修订"


def changed_fields(before, after, columns):
    return {k: before[k] for k in columns - _SYSTEM
            if k in before and k in after and before[k] != after[k]}


def inverse_fields(conn, event, current, columns, now):
    """Only reverse columns this event changed. Check intervening edits, including ABA."""
    before = json.loads(event["before_json"] or "null")
    after = event["after"]
    if not after.get("revision"):
        raise TrainingError("缺少原始操作版本，无法安全撤销")
    if before is None:
        if (
            event["action"] not in {"start_session", "add_set"}
            or current["revision"] != after["revision"]
        ):
            raise TrainingError(_CHANGED)
        return {"deleted_at": now}
    if before.get("id") != current["id"]:
        raise TrainingError(_CHANGED)
    changes = changed_fields(before, after, columns)
    if not changes:
        raise TrainingError("此版本没有可单独撤销的字段，请核对原操作")
    if any(current[k] != after[k] for k in changes):
        raise TrainingError(_CHANGED)
    revision = after["revision"]
    if revision == current["revision"]:
        return changes
    # The old delete remains reversible after a reviewed ownership split.
    # Its tombstone, raw values and measured condition must all still agree.
    if (event["action"] == "delete_set" and current["revision"] == revision + 1
            and set(changes) == {"deleted_at"} and current["deleted_at"]
            and changed_fields(after, current, columns) == {
                "session_exercise_id": after.get("session_exercise_id")
            } and conn.execute(
                "SELECT 1 FROM training_effect f JOIN training_event e USING(event_id) "
                "WHERE f.kind='set' AND f.identity=? AND f.revision=? AND f.user_id=? "
                "AND e.action='repair_condition_owner' AND e.status='applied'",
                (event["entity_id"], current["revision"], event["user_id"]),
            ).fetchone()):
        return changes

    # Only ordinary, independent corrections can be applied across revisions.
    # A later status, reference, or deletion transition changes the whole record.
    if event["action"] not in {"edit_set", "update_session"} or current.get("deleted_at"):
        raise TrainingError(_CHANGED)
    transitions = {"deleted_at", "completion_state", "session_status", "reference_set", "set_type"}
    if changes.keys() & transitions:
        raise TrainingError(_CHANGED)
    blocked = set(changes)
    for pair in (
        *SESSION_OBSERVATIONS,
        {"load_value", "load_unit"},
        {"rpe", "rpe_scale"},
        {"rir", "rir_qualifier"},
        {"rest_recorded_s", "rest_recorded_method"},
        {"relation_kind", "relation_group_id", "parent_set_uuid"},
    ):
        if changes.keys() & pair:
            blocked.update(pair)
    # A later edit can explicitly reaffirm the same value. Its intent is
    # visible in the submitted fields but invisible in a snapshot diff.
    protected = {key.removesuffix("_json") for key in blocked}
    blocked.update(transitions)
    uuid_key = event["entity_type"] + "_uuid"
    later = conn.execute(
        "SELECT e.action,e.before_json,e.after_json,e.payload_json,e.event_id,f.event_id "
        "FROM training_event e LEFT JOIN training_effect f "
        "ON f.kind=e.entity_type AND f.identity=e.entity_id AND f.user_id=e.user_id "
        "AND f.revision=json_extract(e.after_json,'$.revision') "
        "WHERE e.user_id=? AND e.entity_type=? "
        "AND e.entity_id=? AND e.status='applied' AND e.rowid>? ORDER BY e.rowid",
        (event["user_id"], event["entity_type"], event["entity_id"], event["rowid"]),
    )
    for action, old, new, payload, event_id, owner in later:
        left, right = json.loads(old or "null"), json.loads(new or "null")
        # An old integer key and a modern UUID may share the same event text.
        # Skip only a proven, distinct legacy row. Gaps still stop the inverse.
        if (isinstance(right, dict) and type(right.get("id")) is int and right["id"] != current["id"]
                and str(right["id"]) == current[uuid_key] and right.get(uuid_key) is None
                and right.get("user_id") == current["user_id"]
                and (left is None or isinstance(left, dict) and left.get("id") == right["id"]
                     and left.get(uuid_key) is None and left.get("user_id") == current["user_id"])):
            continue
        if (action not in {event["action"], "derive_rest"} or owner not in (None, event_id)
                or any(not isinstance(row, dict) or row.get("id") != current["id"]
                       or row.get(uuid_key) != current[uuid_key] or row.get("user_id") != current["user_id"]
                       for row in (left, right))):
            raise TrainingError(_CHANGED)
        if action == event["action"]:
            submitted = json.loads(payload or "null")
            if not isinstance(submitted, dict) or protected.intersection(submitted):
                raise TrainingError(_CHANGED)
        if (
            left.get("revision") != revision
            or right.get("revision") != revision + 1
            or any(left.get(k) != right.get(k) for k in blocked)
        ):
            raise TrainingError(_CHANGED)
        revision += 1
    if revision != current["revision"]:
        raise TrainingError(_CHANGED)
    return changes
