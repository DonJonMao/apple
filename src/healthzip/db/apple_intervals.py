"""Resolve competing time intervals before exposing an Apple workout to analytics."""

from __future__ import annotations

import json
from collections import defaultdict

from healthzip.db.apple_history import _entries
from healthzip.db.apple_measurements import fields, trusted_id
from healthzip.db.source_writes import set_apple_interval_status
from healthzip.normalize import stable_fingerprint


def _identity(row):
    if "source_kind" not in row.keys() or row["source_kind"] != "apple_zip":
        return None
    uuid, sync = trusted_id(row) or (
        row["source_record_id"], _entries(row).get("HKMetadataKeySyncIdentifier")
    )
    if uuid or sync:
        return (row["source_name"], row["device"], row["activity_type"],
                "sync" if sync else "uuid", sync or uuid)
    return None


def _version(row):
    # A measurement review on an unchanged interval may already have seen
    # a version newer than the header's original observation.
    versions = [_entries(row).get("HKMetadataKeySyncVersion")]
    if "apple_fields_json" in row.keys():
        for group in [*fields(row).values(), json.loads(row["apple_energy_json"] or "{}")]:
            for variant in group.get("variants", []):
                versions.extend(v.get("version") for v in [variant, *variant.get("observations", [])])
    if any(not isinstance(v, str) or not v.isascii() or not v.isdecimal() or len(v) > 19
           or int(v) >= 2**63 for v in versions):
        return None
    return max(map(int, versions))


def _winner(rows):
    if any(not trusted_id(r) or not (r["device"] or "").strip() or r["start_utc"] >= r["end_utc"]
           for r in rows):
        return None
    if len({trusted_id(r) for r in rows}) > 1:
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
        self.by_source = defaultdict(set)
        for row in conn.execute("""SELECT * FROM workout WHERE source_kind='apple_zip'
                AND record_status IN ('active','pending_review')"""):
            if key := _identity(row):
                self.by_source[key].add(row["id"])

    def candidates(self, data):
        key = _identity(data)
        return self.by_source[key] if key else None

    @staticmethod
    def reconcile(repo, ids, workout_id):
        if ids is None or not workout_id:
            return None
        if not ids or ids == {workout_id}:
            ids.add(workout_id)
            return None
        rows = repo.rows("""SELECT * FROM workout WHERE id IN (SELECT value FROM json_each(?))
            AND record_status IN ('active','pending_review')""", (json.dumps(list(ids | {workout_id})),))
        result = None
        if _conflict(rows):
            winner = _winner(rows)
            _project(repo.conn, rows, winner)
            if winner:
                rows = [r for r in rows if r["id"] == winner]
            result = "interval_pending" if winner is None else "interval_corrected"
        ids.clear()
        ids.update(r["id"] for r in rows)
        return result


def interval_groups(rows):
    """Also identify pre-upgrade overlaps without rewriting their original receipts."""
    groups = defaultdict(list)
    for row in rows:
        if key := _identity(row):
            groups[key].append(row)
    return [group for group in groups.values() if _conflict(group)]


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
