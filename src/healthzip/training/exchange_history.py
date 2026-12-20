"""Project applied events into verifiable, per-entity edges for JSON and CSV.

Only the creation event and contiguous before/after pairs establish lineage.
Do not use file names, revision magnitude, wall clocks or coincident values to
infer a missing predecessor. An event ID establishes identity, not authenticity.
"""

from __future__ import annotations

import hashlib

from .semantics import json_text


def digest(value):
    return hashlib.sha256(json_text(value).encode()).hexdigest()


def lineage(key, revision, value, bases):
    """A partial chain can identify a proposal, never authorize replacement."""
    unknown = ({}, digest([key, revision, value]), False)
    links = bases.get("links") if isinstance(bases, dict) else None
    if not revision or not isinstance(links, dict) or len(links) != revision:
        return unknown
    ancestors = {}
    seen = set()
    previous = prefix = None
    for number in range(1, revision + 1):
        link = links.get(str(number))
        if (not isinstance(link, list) or len(link) != 3
                or not isinstance(link[0], str) or not link[0] or link[0] in seen
                or link[1] != previous or not isinstance(link[2], str)
                or len(link[2]) != 64):
            return unknown
        seen.add(link[0])
        previous = link[2]
        prefix = digest([key, prefix, number, *link])
        if number < revision:
            ancestors[number] = prefix
    if previous != value:
        return unknown
    return ancestors, prefix, True


def source_bases(events, *, session_payload, exercise_payload, set_payload):
    """CSV carries edges without any audit notes or superseded values."""
    index = {}
    sessions = {
        e["after"].get("id"): e.get("entity_id") for e in events
        if e.get("status") == "applied" and e.get("entity_type") == "session"
        and e.get("action") in {"start_session", "copy_session"} and isinstance(e.get("after"), dict)
    }

    def record(key, event_id, before, after, project):
        if not isinstance(after, dict):
            return
        rev = after.get("revision")
        if (type(rev) is not int or rev < 1 or not event_id
                or (before is None and rev != 1)
                or (before is not None and before.get("revision") != rev - 1)):
            return
        prior = digest(project(before)) if before is not None else None
        link = [event_id, prior, digest(project(after))]
        if project is exercise_payload:
            owner = sessions.get(after.get("session_id"))
        elif project is set_payload:
            owner = after.get("session_exercise_id")
        else:
            owner = None
        history = index.setdefault(key, {"links": {}, "owner": owner})
        links = history["links"]
        if history["owner"] != owner:
            links[str(rev)] = None
            return
        if links.setdefault(str(rev), link) != link:
            links[str(rev)] = None

    def creation(instance, event_id):
        record("exercise:" + instance["id"], event_id, None, instance, exercise_payload)
        for row in instance.get("sets", ()):
            record(row["set_uuid"], event_id, None, row, set_payload)

    def visit(event):
        kind, uid = event.get("entity_type"), event.get("entity_id")
        eid, action = event.get("event_id"), event.get("action")
        before, after = event.get("before"), event.get("after")
        if event.get("status") != "applied" or not isinstance(after, dict):
            return
        if kind == "session" and after.get("session_uuid") == uid:
            if before is not None and before.get("session_uuid") != uid:
                return
            record("session:" + uid, eid, before, after, session_payload)
            if action in {"start_session", "copy_session", "add_exercises"}:
                added = after.get("added_instance_ids", ())
                for instance in after.get("exercises", ()):
                    if action != "add_exercises" or instance["id"] in added:
                        creation(instance, eid)
            if action == "reorder_exercises":
                old = {i["id"]: i for i in before["exercises"]}
                for instance in after["exercises"]:
                    ident = instance["id"]
                    record("exercise:" + ident, eid, old[ident], instance, exercise_payload)
        elif kind == "session_exercise":
            if action in {"add_exercise", "import_exercise"} and after.get("id") == uid:
                creation(after, eid)
            elif before and before.get("id") == uid:
                if action == "replace_exercise":
                    # A replacement event returns the new instance. Its predecessor
                    # remains visible with the original identity and completed sets.
                    updated = dict(before, revision=before["revision"] + 1,
                                   replaced_by_instance_id=after["id"],
                                   replacement_reason=after["replacement_reason"])
                    record("exercise:" + uid, eid, before, updated, exercise_payload)
                    creation(after, eid)
                elif after.get("id") == uid:
                    record("exercise:" + uid, eid, before, after, exercise_payload)
                    if action == "update_condition":
                        old = {r["set_uuid"]: r for r in before["sets"]}
                        for row in after["sets"]:
                            key = row["set_uuid"]
                            record(key, eid, old[key], row, set_payload)
        elif kind == "set" and after.get("set_uuid") == uid:
            # The outer import operation wraps the actual edit/delete events.
            if action != "import_set_revision" and (not before or before.get("set_uuid") == uid):
                if action == "repair_condition_owner" and uid in index:
                    index[uid]["owner"] = after["session_exercise_id"]
                record(uid, eid, before, after, set_payload)

    for event in events:
        try:
            visit(event)
        except (KeyError, ValueError, AttributeError, TypeError):
            # An incomplete historical event cannot supply its missing edge.
            continue
    return index
