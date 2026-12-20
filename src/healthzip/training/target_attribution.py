"""Version declared target corrections without editing work groups or anatomical reviews."""

from __future__ import annotations

import json
from datetime import timedelta

from healthzip.db.publication import training_publication_time, training_visibility
from healthzip.science.contracts import instant

from .ontology import muscle_target_ids, resolve_review_goals
from .semantics import TrainingError, json_text, timestamp

EVENT_KIND = "muscle_target_attribution"
VERSION_KEY = "muscle_target_attribution_version"


def _snapshots(service, *, cutoff_time=None, set_ids=None):
    clauses = ["user_id=?", "entity_type=?", "status='applied'"]
    args = [service.user_id, EVENT_KIND]
    if set_ids is not None:
        if not set_ids:
            return {}
        clauses.append("entity_id IN (SELECT value FROM json_each(?))")
        args.append(json_text(sorted(set_ids)))
    cutoff = instant(cutoff_time) if cutoff_time is not None else None
    if cutoff is not None:
        clauses.append("julianday(recorded_at)<=julianday(?)+0.001/86400")
        args.append(cutoff_time)
        visible, visibility_args = training_visibility(service.conn, cutoff_time)
        clauses.append(visible)
        args.extend(visibility_args)
    published = training_publication_time(service.conn) if cutoff is not None else "recorded_at"
    rows = service.conn.execute(
        f"SELECT entity_id,event_id,recorded_at,{published} AS published_at,after_json FROM training_event WHERE "
        + " AND ".join(clauses) + " ORDER BY rowid", args)
    latest, arrivals = {}, {}
    for row in rows:
        if cutoff is None or instant(row["recorded_at"]) <= cutoff:
            latest[row["entity_id"]] = json.loads(row["after_json"])
            if cutoff is not None and row["published_at"] != row["recorded_at"]:
                arrivals[row["event_id"]] = row["published_at"]
    # A newer correction can carry receipts from several earlier revisions.
    # Preserve the original edit date and use each receipt's own publication.
    for snapshot in latest.values():
        for item in (snapshot, *snapshot.get("changes", {}).values()):
            if item.get("event_id") in arrivals:
                item["published_at"] = arrivals[item["event_id"]]
    return latest


def target_attribution_corrections(service, *, cutoff_time, set_ids):
    """Return visible corrections for the already prepared original groups."""
    return _snapshots(service, cutoff_time=cutoff_time, set_ids=set_ids)


def _eligible(row):
    return (row.get("set_uuid") and row.get("session_exercise_id") and row.get("ended_at")
            and row.get("completion_state") == "completed" and row.get("set_type") == "work"
            and not row.get("deleted_at"))


def _declared_at_observation(service, row):
    from healthzip.advice import profile

    observed_at = row.get("started_at") or row["ended_at"]
    try:
        session = service.session_as_of(row["session_id"], cutoff_time=observed_at)
    except TrainingError:
        return []
    instance = next((item for item in session["exercises"] if item["id"] == row["session_exercise_id"]
                     and not item.get("deleted_at")), None)
    if instance is None:
        return []
    personal = profile(service.repo, service.user_id, cutoff_time=observed_at)
    declared = resolve_review_goals(session, instance, personal, cutoff_time=observed_at)["muscle_target_ids"]
    known = muscle_target_ids(include_retired=True)
    return [target for target in declared if target in known]


def target_attribution_options(service, row, *, cutoff_time=None):
    """Read the target choices for the existing completed-group editor."""
    if not _eligible(row) or service._session(row["session_id"]).get("deleted_at"):
        return None
    cutoff_time = cutoff_time or timestamp()
    if instant(row.get("available_at") or row["ended_at"]) > instant(cutoff_time):
        return None
    current = _snapshots(service, cutoff_time=cutoff_time, set_ids={row["set_uuid"]}).get(row["set_uuid"])
    if current:
        return {"revision": current["revision"], "target_ids": list(current["assignments"].values()),
                "last_correction": current["event_id"], "recorded_at": current["recorded_at"]}
    return {"revision": 0, "target_ids": _declared_at_observation(service, row)}


def correct_target_attribution(service, set_id, from_target_id, to_target_id, *, base_revision,
                               attribution_revision, event_id=None, first_assignment=False):
    if first_assignment and (from_target_id is not None or attribution_revision != 0):
        raise TrainingError("仅能首次确认未归属的原组")
    if ((not first_assignment and not isinstance(from_target_id, str)) or not isinstance(to_target_id, str)
            or from_target_id == to_target_id or to_target_id not in muscle_target_ids()):
        raise TrainingError("请选择不同的、当前可用的训练目标部位")
    if (type(base_revision) is not int or base_revision < 1
            or type(attribution_revision) is not int or attribution_revision < 0):
        raise TrainingError("归属更正需要已核对的工作组与归属修订")
    identity = service.get_set(set_id)["set_uuid"]
    payload = {"from_target_id": from_target_id, "to_target_id": to_target_id, "set_revision": base_revision,
               "attribution_revision": attribution_revision}

    def before():
        return _snapshots(service, set_ids={identity}).get(identity) or {"revision": 0}

    def apply(current, eid, recorded):
        if current["revision"] != attribution_revision:
            raise TrainingError("部位归属已变化，请重新打开本组核对")
        row = service.get_set(identity)
        if row["revision"] != base_revision:
            raise TrainingError("原工作组已变化，请重新核对归属")
        if not (_eligible(row) and not service._session(row["session_id"]).get("deleted_at")):
            raise TrainingError("仅能更正有效的已完成工作组归属")
        if (instant(row.get("available_at") or row["ended_at"]) > instant(recorded)
                or instant(row["ended_at"]) > instant(recorded)
                or current.get("recorded_at") and instant(current["recorded_at"]) > instant(recorded)):
            raise TrainingError("工作组或上次更正尚不可见")
        assignments = dict(current.get("assignments") or {target: target for target in _declared_at_observation(service, row)})
        if first_assignment:
            if assignments:
                raise TrainingError("原组已有部位，请重新打开核对")
            original = to_target_id
        else:
            original = next((old for old, value in assignments.items() if value == from_target_id), None)
            if original is None or to_target_id in assignments.values():
                raise TrainingError("原目标归属已变化或新目标已归属此组")
        assignments[original] = to_target_id
        change = {"set_uuid": identity, "event_id": eid, "recorded_at": recorded,
                  "occurred_at": row["ended_at"], "set_revision": base_revision,
                  "from_target_id": from_target_id, "to_target_id": to_target_id}
        changes = dict(current.get("changes", {}))
        if not first_assignment:
            changes[from_target_id] = {**change, "change_kind": "moved_out"}
        changes[to_target_id] = {**change, "change_kind": "moved_in"}
        service.conn.execute("INSERT INTO schema_meta(key,value) VALUES(?, '1') "
            "ON CONFLICT(key) DO UPDATE SET value=CAST(value AS INTEGER)+1", (VERSION_KEY,))
        return {**change, "session_id": row["session_id"], "catalog_id": row["catalog_id"],
                "revision": attribution_revision + 1, "assignments": assignments, "changes": changes}

    action = "confirm_set_target_attribution" if first_assignment else "correct_set_target_attribution"
    return service._mutate(action, EVENT_KIND, identity, payload, apply,
                           event_id=event_id, before=before, invalidates=False, verify_fields=True)


def target_attribution_dependency(service, at, goals, *, window_days=42):
    """Keep review dependencies limited to the planned exercises and target assignments."""
    if not goals:
        return []
    end = instant(at)
    start = end - timedelta(days=window_days)
    visible = _snapshots(service, cutoff_time=at)
    return sorted([identity, target, change["event_id"]] for identity, row in visible.items()
                  if row["catalog_id"] in goals and start <= instant(row["occurred_at"]) < end
                  for target, change in row["changes"].items()
                  if not goals[row["catalog_id"]] or target in goals[row["catalog_id"]])
