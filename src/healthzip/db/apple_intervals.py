"""Resolve competing time intervals before exposing an Apple workout to analytics."""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from dataclasses import dataclass, field

from healthzip.db.apple_history import _child_identity, _entries, sync_number
from healthzip.db.apple_measurements import fields, physical_identity, trusted_id
from healthzip.db.source_writes import set_apple_interval_status
from healthzip.normalize import stable_fingerprint


def _aliases(row):
    if "source_kind" not in row.keys() or row["source_kind"] != "apple_zip":
        return
    uuid, sync = trusted_id(row) or (
        row["source_record_id"], _entries(row).get("HKMetadataKeySyncIdentifier")
    )
    for kind, value in (("uuid", uuid), ("sync", sync)):
        if value:
            yield row["source_name"], row["activity_type"], kind, value


@dataclass(eq=False)
class _Group:
    aliases: set = field(default_factory=set)
    ids: set = field(default_factory=set)


def _track(index, row, uid):
    """Share one membership set across every alias, including bridges between older exports."""
    group = None
    for key in _aliases(row):
        if group is None:
            group = index.get(key) or _Group()
        elif key in index and index[key] is not group:
            other = index[key]
            group.aliases.update(other.aliases)
            group.ids.update(other.ids)
            for alias in other.aliases:
                index[alias] = group
        group.aliases.add(key)
        index[key] = group
    if group:
        group.ids.add(uid)
        return group.ids
    return None


def _version(row):
    # A measurement review on an unchanged interval may already have seen
    # a version newer than the header's original observation.
    versions = [_entries(row).get("HKMetadataKeySyncVersion")]
    if "apple_identity_json" in row.keys():
        identity = json.loads(row["apple_identity_json"] or "{}")
        versions.extend(item["value"] for item in identity.get("versions", []))
    if "apple_fields_json" in row.keys():
        for group in [*fields(row).values(), json.loads(row["apple_energy_json"] or "{}")]:
            for variant in group.get("variants", []):
                versions.extend(v.get("version") for v in [variant, *variant.get("observations", [])])
    numbers = list(map(sync_number, versions))
    return None if None in numbers else max(numbers)


def _device(row):
    return (row["device"] or "").strip()


def _evidence(row):
    return json.loads(row["apple_identity_json"] or "{}") if "apple_identity_json" in row.keys() else {}


def _cohorts(rows):
    # A shared secondary alias cannot override independent identifiers on
    # the same device/interval. Its measurements belong to insert_apple_workout.
    if len({r["logical_key"] for r in rows}) == 1:
        return
    devices = defaultdict(list)
    for row in rows:
        devices[_device(row)].append(row)
    if len(devices) == 2 and "" in devices:
        yield rows, False
    else:
        for device, members in devices.items():
            yield members, not device and len(devices) > 2


def _same_revision(children_for, rows):
    # An identical source ID and time alone cannot settle a disagreement in
    # duration, distance, energy or a linked measurement. Keep both originals.
    def evidence(row):
        return (row["start_utc"], row["end_utc"], physical_identity(row),
                row["energy_value"], row["energy_unit"])

    if len({evidence(row) for row in rows}) != 1:
        return None
    children = {}
    for row in rows:
        retired = _evidence(row).get("interval_retired", {})
        children[row["id"]] = Counter(
            _child_identity(table, child, numbered=False)
            for table in ("workout_event", "workout_statistic")
            for child in children_for(table, row["id"])
            if child["record_status"] == row["record_status"] and child["id"] not in retired.get(table, ()))
    complete = [row for row in rows if all(other <= children[row["id"]] for other in children.values())]
    # Prefer the corroborated device if both copies carry all observations.
    known = [row for row in complete if _device(row)]
    options = known or complete
    return options[0]["id"] if len(options) == 1 else None


def _winner(children_for, rows):
    if len(rows) == 1:
        return rows[0]["id"]
    if not any(map(_device, rows)) or any(
        not trusted_id(r) or r["start_utc"] >= r["end_utc"] for r in rows
    ):
        return None
    # The connected component supplies proof of a bridge, never permission
    # to combine conflicting UUIDs or sync identifiers.
    if any(len(set(c) - {None}) > 1 for c in zip(*(trusted_id(r) for r in rows))):
        return None
    versions = [_version(row) for row in rows]
    if None in versions and len(set(versions)) != 1:
        return None
    newest = max(versions) if None not in versions else None
    latest = [r for r, v in zip(rows, versions) if v == newest]
    return latest[0]["id"] if len(latest) == 1 else _same_revision(children_for, latest)


def _decisions(rows, conn, *, children_for=None, importing=False):
    """A bridge proves membership, never the right to reverse an old exclusion."""
    if children_for is None:
        def children_for(table, uid):
            return conn.execute(f"SELECT * FROM {table} WHERE workout_id=?", (uid,))

    for group, ambiguous in _cohorts(rows):
        candidates = [r for r in group if not _evidence(r).get("interval_rejected")]
        if not candidates:
            continue
        reason = "ambiguous_workout_device" if ambiguous else "workout_interval_conflict"
        winner = None if ambiguous else _winner(children_for, candidates)
        # Pre-reconciliation, same-device overlaps were never reviewed. A
        # version alone cannot retroactively authorize an old source merge.
        if (not importing and len(candidates) > 1 and len(set(map(_device, candidates))) == 1
                and all(r["record_status"] == "active" for r in candidates)):
            winner = None
        if any(r["id"] == winner and _unverified(r) for r in candidates):
            reason, winner = "legacy_interval_unverified", None
        yield candidates, winner, reason


def _unverified(row):
    return row["record_status"] == "superseded" and "interval_retired" not in _evidence(row)


def _components(rows):
    index, by_id = {}, {}
    for row in rows:
        if row["record_status"] != "deleted" and _track(index, row, row["id"]):
            by_id[row["id"]] = row
    for group in dict.fromkeys(index.values()):
        if len(group.ids) > 1:
            yield [by_id[uid] for uid in sorted(group.ids)]


class IntervalIndex:
    """One alias index per import. Recompute only the incoming connected component."""

    def __init__(self, conn):
        self.by_source = {}
        for row in conn.execute("""SELECT * FROM workout WHERE source_kind='apple_zip'
                AND record_status!='deleted'"""):
            _track(self.by_source, row, row["id"])

    def reconcile(self, repo, data, workout_id, inserted):
        if not workout_id:
            return
        if not inserted:
            data = repo.one("SELECT * FROM workout WHERE id=?", (workout_id,))
        ids = _track(self.by_source, data, workout_id)
        if not ids or len(ids) == 1:
            return
        rows = repo.rows("SELECT * FROM workout WHERE id IN (SELECT value FROM json_each(?))",
                         (json.dumps(list(ids)),))
        result = None
        for group, winner, _ in _decisions(rows, repo.conn, importing=True):
            for row in group:
                status = ("pending_review" if winner is None else
                          "active" if row["id"] == winner else "superseded")
                if status == row["record_status"]:
                    continue
                if _unverified(row):
                    continue
                set_apple_interval_status(repo.conn, row, status)
                if winner is None:
                    result = "interval_pending"
                elif not result:
                    result = "interval_corrected"
        return result


def visible_intervals(rows, conn, *, children_for=None, include_pending=False):
    """Classify visible source facts before display filters or calendar boundaries."""
    pending, replaced, confirmed = {}, set(), set()
    for component in _components(rows):
        for group, winner, reason in _decisions(component, conn, children_for=children_for):
            if winner is None:
                pending.update((r["id"], reason) for r in group)
            else:
                confirmed.add(winner)
                replaced.update(r["id"] for r in group if r["id"] != winner)
    visible = []
    simultaneous = defaultdict(list)
    for row in rows:
        uid = row["id"]
        if uid in replaced:
            continue
        if uid in pending:
            visible.append(row)
        elif uid in confirmed or row.get("record_status", "active") == "active":
            visible.append(row)
            if row.get("start_utc") and row.get("end_utc"):
                simultaneous[row["activity_type"], row["start_utc"], row["end_utc"]].append(row)
    for peers in simultaneous.values():
        if len(peers) < 2 or len({r.get("source_name") for r in peers}) == 1:
            continue
        # An identifier is local to its originating source. Retain independent
        # source-scoped records with the same ID; differing providers may also
        # have exported one exercise with different IDs.
        ids = {trusted_id(r) if r.get("source_kind") == "apple_zip" else None for r in peers}
        if len(ids) != 1 or None in ids:
            pending.update((r["id"], "suspected_duplicate_workout") for r in peers)
    return [dict(r, count_exclusion_reason=pending[r["id"]]) if r["id"] in pending else r
            for r in visible if include_pending or r["id"] not in pending]


def interval_reviews(conn):
    rows = conn.execute("""SELECT w.*, (SELECT max(revision_id) FROM source_revision
        WHERE table_name='workout' AND record_id=w.id) AS revision
        FROM workout w WHERE source_kind='apple_zip' AND record_status!='deleted' ORDER BY w.id""")
    for component in _components(rows):
        decisions = list(_decisions(component, conn))
        confirmed = {winner for _, winner, _ in decisions if winner is not None}
        for group, winner, reason in decisions:
            if winner is not None:
                continue
            ambiguous = reason == "ambiguous_workout_device"
            choices = ([r for r in component if r["id"] in confirmed] if ambiguous else
                       [r for r in group if not _unverified(r)])
            revisions = [(r["id"], r["revision"], r["fingerprint"]) for r in component]
            children = [tuple(r) for table in ("workout_event", "workout_statistic")
                        for row in component for r in conn.execute(f"""SELECT ?,c.id,
                          (SELECT max(revision_id) FROM source_revision WHERE table_name=? AND record_id=c.id)
                          FROM {table} c WHERE workout_id=? ORDER BY c.id""", (table, table, row["id"]))]
            yield {"reason": reason, "members": revisions, "children": children,
                   "choices": [r["id"] for r in choices], "pending": [r["id"] for r in group],
                   "rows": [dict(r) for r in (component if ambiguous else group)]}


def pending_intervals(repo):
    for review in interval_reviews(repo.conn):
        review["token"] = stable_fingerprint([repo.workspace_uuid, repo.activation_id, review])
        yield review


def resolve_interval(repo, token, choice):
    with repo.transaction(immediate=True) as conn:
        review = next((item for item in pending_intervals(repo) if item["token"] == token), None)
        if not review or choice not in review["choices"]:
            raise ValueError("stale_workout_interval")
        decision = {"members": review["members"], "scope": review["pending"],
                    "choice": choice, "children": review["children"]}
        for row in review["rows"]:
            if row["id"] in review["pending"]:
                status = "active" if row["id"] == choice else "superseded"
                set_apple_interval_status(conn, row, status, decision=decision)
