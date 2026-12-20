"""Resolve competing time intervals before exposing an Apple workout to analytics."""

from __future__ import annotations

import json
from dataclasses import dataclass, field

from healthzip.db.apple_history import _entries, sync_number
from healthzip.db.apple_measurements import fields, link_ids, trusted_id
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
            yield row["source_name"], row["device"], row["activity_type"], kind, value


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


def _winner(rows):
    if any(not trusted_id(r) or not (r["device"] or "").strip() or r["start_utc"] >= r["end_utc"]
           for r in rows):
        return None
    # An omitted secondary identifier is compatible, a contradictory one
    # requires review. Every chosen revision must share an actual identifier.
    columns = list(zip(*(trusted_id(r) for r in rows)))
    if (any(len(set(c) - {None}) > 1 for c in columns)
            or not any(all(c) for c in columns)):
        return None
    versions = [_version(row) for row in rows]
    if None in versions or versions.count(max(versions)) != 1:
        return None
    return rows[versions.index(max(versions))]["id"]


def _conflict(rows):
    return len({(r["start_utc"], r["end_utc"]) for r in rows}) > 1


def _project(conn, rows, winner):
    for row in rows:
        status = ("pending_review" if winner is None else
                  "active" if row["id"] == winner else "superseded")
        set_apple_interval_status(conn, row, status)


class IntervalIndex:
    """One transaction-local ID index. Do not hold XML or candidate payloads."""

    def __init__(self, conn):
        self.by_source = {}
        for row in conn.execute("""SELECT * FROM workout WHERE source_kind='apple_zip'
                AND record_status IN ('active','pending_review')"""):
            _track(self.by_source, row, row["id"])

    def reconcile(self, repo, data, workout_id, inserted):
        if not workout_id:
            return None
        if not inserted:
            # A duplicate may have linked another ID, or may belong to an
            # already retired row. Only current candidates can join a group.
            data = repo.one("""SELECT * FROM workout WHERE id=?
                AND record_status IN ('active','pending_review')""", (workout_id,))
            if not data:
                return None
        ids = _track(self.by_source, data, workout_id)
        if not ids or len(ids) == 1:
            return None
        rows = repo.rows("""SELECT * FROM workout WHERE id IN (SELECT value FROM json_each(?))
            AND record_status IN ('active','pending_review')""", (json.dumps(list(ids)),))
        result = None
        if _conflict(rows):
            winner = _winner(rows)
            _project(repo.conn, rows, winner)
            if winner:
                chosen = next(r for r in rows if r["id"] == winner)
                if not all(trusted_id(chosen)):
                    for other in rows:
                        if all(trusted_id(other)):
                            link_ids(repo.conn, chosen, other, other["import_batch_id"])
                            break
                rows = [chosen]
            result = "interval_pending" if winner is None else "interval_corrected"
        ids.clear()
        ids.update(r["id"] for r in rows)
        return result


def interval_groups(rows):
    """Also identify pre-upgrade overlaps without rewriting their original receipts."""
    index, by_id = {}, {}
    for row in rows:
        if _track(index, row, row["id"]):
            by_id[row["id"]] = row
    groups = dict.fromkeys(index.values())
    cohorts = ([by_id[uid] for uid in sorted(g.ids)] for g in groups if len(g.ids) > 1)
    return [group for group in cohorts if _conflict(group)]


def confirmed_intervals(rows, outside=()):
    from itertools import chain

    pending = {r["id"] for group in interval_groups(chain(rows, outside)) for r in group}
    return [row for row in rows if row["id"] not in pending]


def pending_intervals(repo):
    rows = repo.conn.execute("""SELECT w.*, (SELECT max(revision_id) FROM source_revision
        WHERE table_name='workout' AND record_id=w.id) AS revision
        FROM workout w WHERE source_kind='apple_zip'
        AND record_status IN ('pending_review','active') ORDER BY w.id""")
    for group in interval_groups(rows):
        token = stable_fingerprint([repo.workspace_uuid, repo.activation_id,
                                    [(r["id"], r["revision"], r["fingerprint"]) for r in group]])
        yield {"token": token, "rows": [dict(r) for r in group]}


def resolve_interval(repo, token, choice):
    with repo.transaction(immediate=True) as conn:
        review = next((item for item in pending_intervals(repo) if item["token"] == token), None)
        if not review or choice not in {r["id"] for r in review["rows"]}:
            raise ValueError("stale_workout_interval")
        _project(conn, review["rows"], choice)
