"""The state an offline writer actually saw, independent of transport.

A revision number orders writes *on one copy*. It cannot identify a branch.
Bind each dependency separately so adding an unrelated set doesn't invalidate
a draft. A local predecessor is bound by its accepted receipt; never substitute
the receiver's latest value for the original observation.
"""
from __future__ import annotations

import hashlib
import json

from .rest import rest_changes
from .semantics import TrainingError, json_text

QUEUED_ACTIONS = frozenset({
    "start_session", "add_exercise", "add_set", "edit_set", "update_set_target", "delete_set",
    "update_session", "end_session", "delete_session", "create_template", "update_template", "undo_event",
})
OPERATIONS = QUEUED_ACTIONS | {
    "create_exercise", "create_equipment", "resolve_conflict", "recommendation_feedback",
    "reorder_exercises",
}


def _digest(value):
    return hashlib.sha256(json_text(value).encode()).hexdigest()


# Joined children and presentation fields aren't part of a single entity's
# revision. Destructive aggregate operations bind children separately.
_TRANSIENT = {
    "status", "event_id", "replayed", "conflicted", "sets", "completed_sets",
    "child_digest", "discarded_draft_count", "exercises", "rest_timer", "catalog_active", "exercise",
    "current_version", "offline_basis", "offline_origin", "offline_children", "pending_conflicts",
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
        # Legacy row numbers and modern UUIDs can share the same entity_id text.
        latest = svc.conn.execute(
            "SELECT event_id FROM training_event WHERE user_id=? AND entity_type=? "
            "AND entity_id=? AND status='applied' "
            "AND (entity_type NOT IN ('set','session') OR json_extract(after_json,'$.id')=?) "
            "ORDER BY rowid DESC LIMIT 1",
            (svc.user_id, kind, str(identity), row["id"]),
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
    result["pending_conflicts"] = bool(svc._session_disputes(session))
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


def _proposed_fields(svc, current, proposed, row, dependencies, now, rest):
    """Use the operation's own normalization and checks. No candidate comes from the client."""
    action = row["action"]
    disputes = dependencies.get("disputes")
    if action in {"import_set_revision", "import_session_revision"} and not proposed.get("source_structure"):
        from .exchange_receipts import _decision_receipt

        receipt = _decision_receipt(svc, row, "apply_proposed")
        if receipt:
            dependencies["source"] = (receipt["source_revision"], receipt["payload_hash"])
    if action == "update_session":
        fields, related = svc._session_fields(current, proposed, preview=disputes)
        rest.extend(related)
        return fields
    if action == "undo_event":
        event = svc._undo_source(proposed["original_event_id"], (row["entity_type"], row["entity_id"]))
        dependencies["original_event"] = event
        svc._undo_row(event, current)
        return svc._undo_fields(event, current, now, proposed.get("repair_time"), preview=disputes)
    if action == "delete_session":
        if current.get("deleted_at"):
            raise TrainingError("此训练已经删除，请核对历史")
        svc._check_delete_scope(current, proposed.get("expected_children"), preview=disputes)
        return {"deleted": True}
    if action == "import_session_revision":
        if (current["revision"] != row["current_revision"]
                or svc.child_digest(current["id"]) != proposed["child_digest"]):
            raise TrainingError("场次或子项已变化，请保留本地并重新核对")
        from .exchange import _session_changes

        if current.get("deleted_at") and proposed["fields"].get("deleted_at", True) is None:
            dependencies["restore"], restore = svc._restore_source("session", current, now, reviewing=row["id"])
            current = {**current, **restore}
        if proposed.get("source_structure") or proposed["fields"].get("deleted_at"):
            svc._check_session_conflicts(current, preview=disputes)
        fields, _ = svc._session_fields(current, _session_changes(current, proposed), preview=disputes)
        return {**fields, "deleted_at": proposed["fields"].get("deleted_at", current["deleted_at"])}
    if action == "import_set_revision":
        from .exchange import _source_fields

        dependencies["restore"], fields = _source_fields(svc, current, proposed, now, reviewing=row["id"])
        return fields
    if action == "edit_set":
        return svc._edit_fields(current, proposed, now)
    if action == "update_set_target":
        if current.get("session_exercise_id"):
            svc._set_parent(current)
        return svc._target_fields(current, proposed["planned"])
    if action in {"delete_set", "edit_legacy_set", "review_concurrent_set"}:
        if current.get("deleted_at"):
            raise TrainingError("该组已删除，请先撤销删除")
        if action == "edit_legacy_set":
            return svc._legacy_fields(proposed)
        if current.get("session_exercise_id"):
            svc._set_parent(current)
        return {"deleted": True}
    raise TrainingError("此提议需按当前版本重新提交，原始输入已保留")


def _preview_changes(svc, row, current, proposed, dependencies):
    action = row["action"]
    now = svc._timestamp()
    rest = []
    if row["entity_type"] == "set":
        svc._check_legacy_parent(current)
    fields = _proposed_fields(svc, current, proposed, row, dependencies, now, rest)
    candidate = dict(current)
    # Do not pretend a server-generated deletion time or receipt is already known.
    before = {**current, "deleted": bool(current.get("deleted_at"))}
    if "deleted_at" in fields:
        fields = {**fields, "deleted": bool(fields["deleted_at"])}
        if not fields.pop("deleted_at"):
            candidate["deleted_at"] = None
    candidate.update(fields)
    for key, value in fields.items():
        if key.endswith("_json"):
            candidate[key[:-5]] = json.loads(value) if value is not None else None
    affected = {uid: {"set_uuid": uid, "revision": rev, "deleted": [False, True]}
                for uid, rev in proposed.get("discard_drafts", {}).items()}
    if current.get("set_uuid") and (
        any(current.get(k) != candidate.get(k) for k in ("completion_state", "started_at", "ended_at"))
        or before["deleted"] != candidate.get("deleted", False)
    ):
        rows = svc._rest_rows(current["session_id"])
        dependencies["rest"] = [(r["set_uuid"], r["revision"]) for r in rows]
        for item in rows:
            if item["id"] == current["id"]:
                item.update(candidate)
                if candidate.get("deleted"):
                    item["deleted_at"] = True
        rest.extend(rest_changes(rows))
    for item, seconds, reason in rest:
        uid, revision = item["set_uuid"], item["revision"]
        if uid == current.get("set_uuid"):
            candidate.update(rest_actual_s=seconds, rest_derivation=reason)
        else:
            affected.setdefault(uid, {"set_uuid": uid, "revision": [revision, revision + 1]}).update(
                rest_actual_s=[item.get("rest_actual_s"), seconds],
                rest_derivation=[item.get("rest_derivation"), reason],
            )
    related = list(affected.values())
    if row["entity_type"] == "session" and current["session_uuid"] is None:
        values = dict(fields)
        if "deleted" in values:
            values["deleted_at"] = now if values.pop("deleted") else None
        for child, changes in svc._legacy_children(
            svc._session_for_write(current["id"]), values,
            inverse=dependencies.get("original_event"), preview=dependencies["disputes"],
        ):
            revision = child["revision"]
            delta = {k: [child[k], v] for k, v in changes.items() if k != "deleted_at"}
            if "deleted_at" in changes:
                delta["deleted"] = [bool(child["deleted_at"]), bool(changes["deleted_at"])]
            related.append({"set_uuid": str(child["id"]), "revision": [revision, revision + 1], **delta})
    # Generated times are not part of the observed basis or an actual clock reading.
    if action in {"edit_set", "import_set_revision"}:
        for key in ("ended_at", "reference_declared_at"):
            if fields.get(key) == now and current.get(key) != now and not proposed.get("actual", proposed).get(key):
                candidate[key] = "提交时确定"
        if "reference_selection_json" in fields:
            candidate["reference_selection"] = {
                k: "提交时确定" if v == now else v for k, v in candidate["reference_selection"].items()
            }
            candidate.pop("reference_selection_json")
    structure = proposed.get("source_structure") or {}
    for move in structure.get("session", {}).get("exercises", ()):
        related.append({"session_exercise_id": move["id"], "catalog_id": move["catalog_id"],
                        "position": move["position"], "sets": [s["set_uuid"] for s in move["sets"]]})
    if structure.get("branch_review"):
        related.append(structure["branch_review"])
    differences = {k: [before.get(k), v] for k, v in candidate.items()
                   if not k.endswith("_json") and k != "deleted_at" and
                   (before.get(k) != v or (k == "feedback" and _digest(before.get(k)) != _digest(v)))}
    if action == "review_concurrent_set":
        choices = ["keep_current", "exclude_set"]
        rows = map(svc.get_set, proposed["set_uuids"])
        if proposed.get("offline_append") and not current["deleted_at"]:
            groups = svc.get_session_exercise(current["session_exercise_id"])["sets"]
            rows = [r for r in groups if r["set_number"] == current["set_number"] and not r["deleted_at"]]
            if len(rows) > 1:
                dependencies["append_number"] = max(r["set_number"] for r in groups) + 1
                choices.insert(1, "place_last")
                peers = {r["set_uuid"] for r in rows}
                pending = peers & svc._pending_slots()
                dependencies["pending_slots"] = sorted(pending)
                if peers != pending:
                    choices.remove("keep_current")
        peers = [{k: group.get(k) for k in ("set_uuid", "revision", "set_number", "reps", "load_value", "load_unit",
                                             "started_at", "ended_at", "deleted_at", "conflicted")}
                   for group in rows]
        dependencies["same_position"] = peers
        return candidate, differences, choices, peers + related
    choices = ["keep_current", "apply_proposed"]
    if action == "import_session_revision" and structure.get("branch_review"):
        choices.append("keep_both")
    return candidate, differences, choices, related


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
        dependencies["disputes"] = [key for key in svc._session_disputes(current) if key != conflict_id]
        children = [item["set_uuid"] or str(item["id"]) for item in session["sets"]]
    elif kind == "set":
        dependencies = observe_deferred(svc, "edit_set", {"set_id": entity})
        if current.get("session_id"):
            parent = svc._session(current["session_id"])
            dependencies["parent"] = _stamp(svc, "session", parent)
    pending = [r[0] for r in svc.conn.execute(
        "SELECT id FROM training_conflict WHERE user_id=? AND entity_type=? AND entity_id=? "
        "AND resolved_by_event_id IS NULL ORDER BY id", (svc.user_id, kind, entity),
    )]
    if current is not None:
        current["conflicted"] = bool(pending)
    warning = None
    try:
        candidate, differences, choices, related = _preview_changes(svc, row, current, proposed, dependencies)
        if action == "import_session_revision" and proposed.get("snapshot") and not proposed.get("source_structure"):
            warning = ("已按共同版本逐项合并。采纳时，有争议的项目整项采用来源值。"
                       if "disputed_paths" in proposed else
                       "无法按共同版本合并，采纳将使用来源的整份场次字段。请核对备注和反馈。")
        if action != "import_session_revision" and not differences.keys() & {"deleted", "session_status"}:
            children = []
    except (TrainingError, KeyError, TypeError, ValueError) as exc:
        warning = str(exc) if isinstance(exc, TrainingError) else "无法核对提议影响，请保留并检查原始输入"
        candidate, differences, choices, related = None, None, ["keep_current"], []
    undo_target = None
    if row["resolved_by_event_id"]:
        receipt = svc.conn.execute(
            "SELECT result_json FROM training_event WHERE user_id=? AND event_id=? AND status='applied'",
            (svc.user_id, row["resolved_by_event_id"]),
        ).fetchone()
        result = json.loads(receipt[0]) if receipt else {}
        if result.get("revision") == (current or {}).get("revision"):
            undo_target = result.get("undo_target")
    return {
        "resolved_undo_target": undo_target,
        "conflict_id": conflict_id, "action": action, "entity_type": kind, "entity_id": entity,
        "authoritative": current, "resolved": row["resolved_by_event_id"] is not None,
        "proposed": proposed, "candidate": candidate, "allowed_decisions": choices,
        "append_number": dependencies.get("append_number"),
        "affected_children": children, "pending_conflicts": pending,
        "differences": differences, "preview_warning": warning, "related_changes": related,
        "proposal_basis": _digest([row[k] for k in (
            "event_id", "action", "entity_type", "entity_id", "proposed_json",
        )]),
        "decision_basis": _digest([dict(row), current, dependencies, pending]),
    }


def _session_key(svc, args, by_exercise, by_set):
    # Use resolved identities, never an unverified scope supplied by the browser.
    key = args.get("session_id")
    exercise = args.get("session_exercise_id")
    set_id = args.get("set_id")
    if args.get("conflict_id"):
        subject = svc.conn.execute(
            "SELECT entity_type,entity_id FROM training_conflict WHERE user_id=? AND id=?",
            (svc.user_id, args["conflict_id"]),
        ).fetchone()
    elif args.get("original_event_id"):
        subject = svc.conn.execute(
            "SELECT entity_type,entity_id FROM training_event WHERE user_id=? AND event_id=?",
            (svc.user_id, args["original_event_id"]),
        ).fetchone()
    else:
        subject = None
    if subject and subject[0] == "set":
        set_id = subject[1]
    if subject and subject[0] == "session":
        key = subject[1]
    try:
        if key is None and exercise:
            key = by_exercise.get(exercise) or svc.get_session_exercise(exercise)["session_id"]
        if key is None and set_id:
            key = by_set.get(set_id) or svc.get_set(set_id)["session_id"]
        if key is not None:
            key = svc._session(key)["session_uuid"] or str(key)
    except TrainingError:
        pass  # A start event can introduce a new session UUID.
    if exercise:
        by_exercise[exercise] = key
    if set_id:
        by_set[set_id] = key
    return key


class DeliveryOrder:
    """Remember unresolved scopes for one pass over either transport."""

    def __init__(self, svc):
        self.svc = svc
        self.exercises = {}
        self.sets = {}
        self.blocked = {}

    def session(self, args):
        return _session_key(self.svc, args, self.exercises, self.sets)

    def waiting(self, key, operation, args):
        if None in self.blocked or key is None:
            return bool(self.blocked)
        if key not in self.blocked:
            return False
        disputed = self.blocked[key]
        group = args.get("set_id")
        if (None in disputed or not isinstance(group, str) or not group
                or not isinstance(args.get("expected_basis"), dict)):
            return True
        if operation == "add_set":
            return group in disputed
        if operation in {"edit_set", "delete_set", "update_set_target"}:
            # Only an existing, independently observed row may pass the dispute.
            row = self.svc._entity_row("set", group)
            return row is None or row["set_uuid"] in disputed
        return True

    def block(self, key, group):
        self.blocked.setdefault(key, set()).add(group)


def _target(svc, operation, args):
    if operation == "undo_event":
        event = svc._undo_source(args["original_event_id"])
        return event["entity_type"], event["entity_id"]
    if operation in {"edit_set", "update_set_target", "delete_set"}:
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


def append_anchor(move):
    """Preserve the last observed slot, including deleted rows that may be restored."""
    last = move["sets"][-1] if move["sets"] else {}
    return [last.get("set_uuid"), last.get("set_number", 0)]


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
        if operation == "add_set":
            basis["append"] = append_anchor(move)
    return basis


def _after_event(row):
    return {"after": row["event_id"], "request": _digest(row)}


def _inventory(svc, key):
    session = session_with_basis(svc, svc.get_session(key))
    return {
        **{"x:" + x["id"]: x["offline_basis"] for x in session["exercises"]},
        **{"r:" + r["set_uuid"]: r["offline_basis"] for r in session["sets"]},
    }


def _queued_inventory(svc, key, pending):
    # Bind each proposed child to its own receipt. Never infer the contents
    # of a future receipt from the receiver's then-current inventory.
    existing = svc._entity_row("session", key)
    items = _inventory(svc, key) if existing else {}
    order = DeliveryOrder(svc)
    target = order.session({"session_id": key})
    subjects = {}
    for op, old in reversed(pending):
        if op == "undo_event":
            subject = subjects.get(old["original_event_id"])
            if not subject:
                event = svc._undo_source(old["original_event_id"])
                if event["entity_type"] != "set":
                    continue
                subject = {"set_id": event["entity_id"]}
        else:
            subject = old
        if op == "add_set" and not subject.get("set_id"):
            from .ledger import _uuid

            subject = {**subject, "set_id": _uuid(old["event_id"], "set")}
        subjects[old["event_id"]] = subject
        if order.session(subject) != target:
            continue
        if op == "add_exercise":
            items["x:" + subject["session_exercise_id"]] = _after_event(old)
        elif subject.get("set_id"):
            identity = subject["set_id"]
            if isinstance(identity, int):
                identity = svc.get_set(identity)["set_uuid"]
            prior = items.get("r:" + identity)
            if isinstance(prior, dict):
                # Its own row has a later writer, but it may also have changed a neighbour.
                items["via:" + prior["after"]] = prior
            items["r:" + identity] = _after_event(old)
    return items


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
            if op == "add_set" and old["session_exercise_id"] == args["session_exercise_id"]:
                from .ledger import _uuid

                basis = old.get("expected_basis") or {}
                if "append" not in basis:
                    raise TrainingError("待发记录缺少原组位，请先同步并核对新增组")
                number = (old.get("actual") or {}).get("set_number") or basis["append"][1] + 1
                return {**basis, "append": [old.get("set_id") or _uuid(old["event_id"], "set"), number]}
            if op == "add_exercise" and old.get("session_exercise_id") == args["session_exercise_id"]:
                parent = old.get("expected_basis", {}).get("session")
                if not parent:
                    raise TrainingError("离线动作缺少原场次依据，请保留输入并核对")
                origin = parent if isinstance(parent, dict) else _origin(svc._session(old["session_id"]))
                return {"exercise": _after_event(old), "origin": origin, "append": [None, 0]}
    if operation in {"edit_set", "update_set_target", "delete_set", "undo_event"}:
        for op, old in pending:
            if op not in {"add_set", "edit_set", "update_set_target", "delete_set", "undo_event"}:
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
                return {**{k: v for k, v in old["expected_basis"].items() if k != "append"},
                        "record": _after_event(old)}
            break
    if operation in {"update_session", "end_session"}:
        extra = {}
        if operation == "end_session" or svc._closing(args.get("changes")):
            extra["inventory"] = _queued_inventory(svc, args["session_id"], pending)
        for op, old in pending:
            if op in {"start_session", "update_session", "end_session"} and old.get("session_id") == args["session_id"]:
                revision = 1 if op == "start_session" else old["base_revision"] + 1
                if args["base_revision"] == revision:
                    return {"session": _after_event(old), **extra}
        return {**observe_deferred(svc, operation, args), **extra}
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


def _bind_predecessors(svc, expected, batch, *, effects=None):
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
        if effects is not None:
            effects.update(e["event_id"] for e in result.get("effects", ())
                           if e["kind"] == "set" and e["event_id"] != result["event_id"])
        bound[key] = result["offline_origin" if key == "origin" else "offline_basis"]
    return bound


def _rest_transitions(svc, effects):
    """Bind both sides of each derived-only neighbour update to its exact row image."""
    for uid, event, prior, before, after in svc.conn.execute(
        "SELECT e.entity_id,e.event_id,(SELECT p.event_id FROM training_event p "
        "WHERE p.user_id=e.user_id AND p.entity_type='set' AND p.entity_id=e.entity_id "
        "AND json_extract(p.after_json,'$.id')=json_extract(e.before_json,'$.id') "
        "AND p.status='applied' AND p.rowid<e.rowid ORDER BY p.rowid DESC LIMIT 1),"
        "e.before_json,e.after_json FROM training_event e WHERE e.user_id=? AND e.status='applied' "
        "AND e.entity_type='set' AND e.action='derive_rest' "
        "AND e.event_id IN (SELECT value FROM json_each(?)) ORDER BY e.rowid",
        (svc.user_id, json_text(sorted(effects))),
    ):
        left, right = json.loads(before), json.loads(after)
        yield uid, left["revision"], _fingerprint("set", prior, left), _fingerprint("set", event, right)


def _matches_inventory(svc, inventory, batch, known):
    """Only receipt-owned rest transitions can advance a sibling's exact observed image."""
    effects = set()
    observed = _bind_predecessors(svc, inventory, batch, effects=effects)
    observed = {k: v for k, v in observed.items() if not k.startswith("via:")}
    if observed == known or not effects or observed.keys() != known.keys():
        return observed == known
    for uid, _, left, right in _rest_transitions(svc, effects):
        key = "r:" + uid
        if observed.get(key) == left:
            observed[key] = right
    return observed == known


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
        "WHERE user_id=? AND entity_type=? AND entity_id=? AND status='applied' "
        "AND json_extract(after_json,'$.id')=? ORDER BY rowid",
        (svc.user_id, kind, str(identity), row["id"]),
    ):
        for receipt, raw in [(previous, before), (event, after)]:
            snapshot = json.loads(raw) if raw else {}
            if (isinstance(snapshot, dict) and snapshot.get("revision") == revision
                    and _fingerprint(kind, receipt, snapshot) == expected):
                return True
        previous = event
    return False


def _advance_rest(svc, operation, args, expected, created, saved):
    """Advance only a contiguous chain of this recorder's acknowledged automatic rest changes."""
    revision = args.get("base_revision")
    if type(revision) is not int or not isinstance(expected, dict) or "record" not in expected:
        return expected
    end = saved["base_revision"] if saved else None
    if saved and revision == end:
        return expected
    row = svc.get_set(_target(svc, operation, args)[1])
    if not saved:
        end = row["revision"]
    if not end or not 0 < revision < end:
        return expected
    # A previous command may itself have advanced over a derived revision.
    bound = _bind_predecessors(svc, {"record": expected["record"]}, created)
    current = bound["record"]
    if isinstance(expected["record"], dict) and expected["record"].get("after"):
        prior = svc.conn.execute(
            "SELECT json_extract(after_json,'$.revision') FROM training_event "
            "WHERE event_id=? AND user_id=? AND entity_type='set' AND entity_id=?",
            (expected["record"]["after"], svc.user_id, row["set_uuid"]),
        ).fetchone()
        if prior and type(prior[0]) is int and revision < prior[0] <= end:
            args["base_revision"] = revision = prior[0]
    effects = [r[0] for r in svc.conn.execute(
        "SELECT e.event_id FROM training_event e JOIN training_outbox o ON o.user_id=e.user_id "
        "AND o.event_id=json_extract(e.payload_json,'$.source_event_id') "
        "WHERE e.user_id=? AND e.device_id=? AND e.entity_type='set' AND e.entity_id=? "
        "AND e.action='derive_rest' AND e.base_revision>=? AND e.base_revision<? AND o.status=?",
        (svc.user_id, svc.device_id, row["set_uuid"], revision, end,
         "applied" if created is None else "mobile_received"),
    )]
    for _, base, before, after in _rest_transitions(svc, effects):
        if base != revision or before != current:
            return expected
        current, revision = after, revision + 1
    if revision == end:
        args["base_revision"] = revision
        return {**expected, "record": current}
    return expected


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
    if operation == "add_set":
        # The append observation is validated independently from the immutable exercise.
        current.pop("append", None)
        expected.pop("append", None)
    closing = operation == "update_session" and svc._closing(args.get("changes"))
    if closing or (operation == "end_session" and (created is None or "inventory" in expected
                                                   or created.get("require_inventory"))):
        # A phone can finish offline before knowing its own assigned revisions.
        # Bind each local reference to its actual receipt, never to the current row.
        inventory = expected.pop("inventory", None)
        if not isinstance(inventory, dict):
            raise TrainingError("缺少整场动作和组清单，请核对记录后再结束")
        known = _inventory(svc, args["session_id"])
        if not _matches_inventory(svc, inventory, created, known):
            raise TrainingError("场内动作或记录已变化，请重新核对再结束")
    expected = _bind_predecessors(svc, expected, created)
    if expected == current:
        return
    # A genuine stale edit on the same branch still belongs in the regular
    # conflict queue. It must never be applied on the numeric revision alone.
    if operation in {"edit_set", "update_set_target", "delete_set", "update_session", "end_session"}:
        kind, key = _target(svc, operation, args)
        part = "record" if kind == "set" else "session"
        row = svc.get_set(key) if kind == "set" else svc._session(key)
        if (type(args.get("base_revision")) is int and args["base_revision"] < row["revision"]
                and {**expected, part: current[part]} == current
                and _was_observed(svc, kind, row, args["base_revision"], expected.get(part))):
            return
    raise TrainingError("原记录、动作条件或来源已变化。已保留本机输入，请先核对副本和重量口径")


def apply_deferred(svc, operation, arguments, *, created=None, previous=None):
    """Both persistent queues have the same rules for delayed commands."""
    if operation not in OPERATIONS:
        raise TrainingError("此操作不能离线执行")
    if operation == "delete_session" and not arguments.get("expected_children"):
        raise TrainingError("删除请求缺少本场组版本，请刷新后重新确认")
    if operation == "add_set" and arguments.get("allow_completed_session"):
        raise TrainingError("离线页不能向已结束训练追加组，请复制到新训练")
    args = dict(arguments)
    expected = args.pop("expected_basis", None)
    with svc._transaction():
        # Check the observation and mutate under one writer lock. On a
        # retry the ledger verifies the original command, not current heads.
        saved = svc.conn.execute(
            "SELECT payload_json,base_revision FROM training_event WHERE user_id=? AND event_id=?",
            (svc.user_id, args.get("event_id")),
        ).fetchone()
        if operation in {"edit_set", "update_set_target", "delete_set", "undo_event"}:
            expected = _advance_rest(svc, operation, args, expected, created, saved)
        if not saved:
            if operation == "add_set" and type(args.get("expected_exercise_revision")) is not int:
                if ("expected_exercise_revision" in args
                        or not created or args.get("session_exercise_id") not in created["exercise"]):
                    raise TrainingError("缺少动作版本，请保留输入并重新核对重量口径")
            if operation in {"end_session", "undo_event"} and type(args.get("base_revision")) is not int:
                raise TrainingError("缺少已核对的修订，请刷新后重新确认")
            if isinstance(args.get("changes"), dict) and "discard_drafts" in args["changes"]:
                raise TrainingError("离线结束不能丢弃训练组，请到电脑端核对原组")
            validate_observation(svc, operation, args, expected, created)
        if operation == "add_set":
            if "append_observation" in args:
                raise TrainingError("新增组只接受原始所见依据")
            if isinstance(expected, dict) and (not saved or "append_observation" in json.loads(saved[0])):
                args["append_observation"] = {"previous": previous}
                if "append" in expected:
                    args["append_observation"]["anchor"] = expected["append"]
        if (operation == "resolve_conflict" and isinstance(expected, dict)
                and (not saved or "decision_basis" in json.loads(saved[0]))):
            args["decision_basis"] = expected.get("decision")
        result = getattr(svc, operation)(**args)
        return receipt_basis(svc, result)
