"""Resolve competing time intervals before exposing an Apple workout to analytics."""

from __future__ import annotations

import json
from collections import defaultdict

from healthzip.db.apple_history import _entries, index_aliases, refresh_statistics, sync_number
from healthzip.db.apple_measurements import compatible, fields, identity_groups, trusted_id
from healthzip.db.apple_workouts import project_aliases, workout_identity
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


def _group_identity(group):
    # A compatible group has at most one complete pair. Its current interval
    # can carry only half of that pair after an endpoint correction.
    return max(map(trusted_id, group), key=lambda pair: bool(pair and all(pair)))


def _identities(rows):
    devices = defaultdict(list)
    for row in rows:
        if not _evidence(row).get("interval_rejected"):
            devices[_device(row)].append(row)
    if len(devices) > 1 and "" in devices:
        # Bind partial IDs on known devices first. A sync-only correction
        # cannot absorb a different UUID, even if its own UUID is omitted.
        missing = devices.pop("")
        known = {_group_identity(group) for members in devices.values()
                 for group, conflict in identity_groups(members) if not conflict}
        single = next(iter(devices.values())) if len(devices) == 1 else None
        copies = defaultdict(list)
        for group, conflict in identity_groups(missing):
            if conflict:
                yield group, conflict
                continue
            # Use a unique full bridge only where the fragment has no direct
            # device match. Otherwise it needs its own set of possible choices.
            whole = _group_identity(group)
            for row in group:
                pair = trusted_id(row)
                copies[pair if any(compatible(pair, key) for key in known) else whole].append(row)
        # On a sole device, contrary sync IDs on one UUID still need the
        # interval conflict check below before the observations can separate.
        independent = {pair for pair in copies if pair and not any(
            compatible(pair, key) or (single is not None and key and key[0] and key[0] == pair[0])
            for key in known)}
        for pair, revisions in copies.items():
            if pair in independent:
                devices[""].extend(revisions)
            elif single is not None and not any(compatible(pair, key) for key in independent):
                single.extend(revisions)
            else:
                yield revisions, "ambiguous_workout_device"
    for members in devices.values():
        # Resolve partial identifiers against all candidates first. A shared
        # sync ID can link unrelated UUIDs in the lookup index, but cannot
        # remove a contradiction on another UUID.
        by_uuid = defaultdict(list)
        for group, conflict in identity_groups(members):
            pair = _group_identity(group)
            if pair and pair[0]:
                by_uuid[pair[0]].append((group, conflict))
            else:
                yield group, conflict
        for groups in by_uuid.values():
            rows = [r for group, _ in groups for r in group]
            if (len({r["logical_key"] for r in rows}) > 1
                    and len({sync for r in rows if (sync := trusted_id(r)[1])}) > 1):
                yield rows, "workout_interval_conflict"
            else:
                yield from groups


def _interval(row):
    return row["start_utc"], row["end_utc"]


def _effective_interval(rows):
    if len(rows) == 1:
        return rows[0]
    if any(not trusted_id(r) or r["start_utc"] >= r["end_utc"] for r in rows):
        return None
    versions = [_version(row) for row in rows]
    if len(set(map(_interval, rows))) > 1:
        if not any(map(_device, rows)) or None in versions:
            return None
        # Pre-interval archives did not retain evidence binding a changed
        # endpoint to its version. A manual decision is needed for old overlaps.
        if len(set(map(_device, rows))) == 1 and all(
            r["record_status"] == "active" and r["fingerprint"] != stable_fingerprint(
                ["apple_workout_v3", workout_identity(r), r["metadata_json"], r["source_version"]])
            for r in rows
        ):
            return None
        latest = max(versions)
        rows = [r for r, v in zip(rows, versions) if v == latest]
        if len(set(map(_interval, rows))) != 1:
            return None
    # Pick an address, never a measurement. All observations on this interval
    # participate in project_aliases regardless of version or arrival order.
    return max(rows, key=lambda r: (not _unverified(r), bool(_device(r)), all(trusted_id(r)),
                                    bool(trusted_id(r)[0]), _version(r) or 0, r["fingerprint"]))


def _decisions(rows):
    """One source decision for writes, live or frozen reads and review choices."""
    if not all("apple_identity_json" in r.keys() for r in rows):
        return  # Historical revisions predating the measurement contract.
    for group, conflict in _identities(rows):
        winner = None if conflict else _effective_interval(group)
        if winner and _unverified(winner):
            winner, conflict = None, "legacy_interval_unverified"
        yield group, winner["id"] if winner else None, conflict or "workout_interval_conflict"


def _unverified(row):
    return row["record_status"] == "superseded" and "interval_retired" not in _evidence(row)


def _components(rows):
    index, by_id = {}, {}
    for row in rows:
        if row["record_status"] != "deleted" and index_aliases(index, _aliases(row), row["id"]):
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
            index_aliases(self.by_source, _aliases(row), row["id"])

    def reconcile(self, repo, data, workout_id, inserted):
        if not workout_id:
            return
        if not inserted:
            data = repo.one("SELECT * FROM workout WHERE id=?", (workout_id,))
        ids = index_aliases(self.by_source, _aliases(data), workout_id)
        if not ids or len(ids) == 1:
            return
        rows = repo.rows("SELECT * FROM workout WHERE id IN (SELECT value FROM json_each(?))",
                         (json.dumps(list(ids)),))
        result = None
        for group, winner, _ in _decisions(rows):
            for row in group:
                status = ("pending_review" if winner is None else
                          "active" if row["id"] == winner else "superseded")
                if status == row["record_status"]:
                    continue
                if _unverified(row):
                    continue
                set_apple_interval_status(repo.conn, row, status)
                if status == "active":
                    refresh_statistics(repo, row["id"])
                if winner is None:
                    result = "interval_pending"
                elif not result:
                    result = "interval_corrected"
        return result


def _project(rows, *, include_pending=False, reviews=None):
    """Classify visible source facts before display filters or calendar boundaries."""
    pending, replaced, confirmed = {}, set(), {}
    for component in _components(rows):
        decisions = list(_decisions(component))
        for group, winner, reason in decisions:
            if winner is None:
                pending.update((r["id"], reason) for r in group)
                if reviews is not None:
                    ambiguous = reason in ("ambiguous_workout_device", "ambiguous_workout_identifier")
                    if ambiguous:
                        candidates = {uid: _group_identity(g) for g, uid, _ in decisions if uid is not None}
                        pair = _group_identity(group)
                        devices = {device for p in group if (device := _device(p))}
                        choices = [r["id"] for r in component if compatible(candidates.get(r["id"]), pair)
                                   and (not devices or not _device(r) or devices == {_device(r)})]
                    else:
                        choices = [r["id"] for r in group if not _unverified(r)]
                    reviews.append((reason, component, group, choices, component if ambiguous else group))
            else:
                target = next(r for r in group if r["id"] == winner)
                peers = [r for r in group if _interval(r) == _interval(target) and not _unverified(r)]
                peers.sort(key=lambda r: (r["id"] != winner, r["fingerprint"]))
                result = project_aliases(target, peers) if len(peers) > 1 else dict(target)
                result["review_members"] = [(r["id"], r.get("source_revision_id")) for r in component]
                confirmed[winner] = result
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
            row = confirmed.get(uid, row)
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
        if len(ids) == 1 and None not in ids:
            continue
        scope = sorted(r["id"] for r in peers)
        choices = [*scope, "independent"]
        # A decision applies only to this exact collection of visible workouts.
        # It never retires a source, its children, or an older interval decision.
        proofs = [_evidence(r).get("overlap_decision") for r in peers]
        decision = proofs[0]
        if (decision and all(p == decision for p in proofs)
                and decision["scope"] == scope and decision["choice"] in choices):
            if decision["choice"] != "independent":
                replaced.update(uid for uid in scope if uid != decision["choice"])
        else:
            reason = "suspected_duplicate_workout"
            pending.update((r["id"], reason) for r in peers)
            if reviews is not None:
                members = {uid for r in peers for uid, _ in r.get("review_members", [(r["id"], None)])}
                component = [r for r in rows if r["id"] in members]
                reviews.append((reason, component, peers, choices, peers))
    return [dict(r, count_exclusion_reason=pending[r["id"]]) if r["id"] in pending else r
            for r in visible if r["id"] not in replaced and (include_pending or r["id"] not in pending)]


def visible_intervals(rows, conn, *, include_pending=False):
    return _project(rows, include_pending=include_pending)


def interval_reviews(conn):
    rows = [dict(r) for r in conn.execute("""SELECT w.*, (SELECT max(revision_id) FROM source_revision
        WHERE table_name='workout' AND record_id=w.id) AS revision
        FROM workout w WHERE record_status!='deleted' ORDER BY w.id""")]
    reviews = []
    _project(rows, reviews=reviews)
    for reason, component, group, choices, display in reviews:
        revisions = [(r["id"], r["revision"], r["fingerprint"]) for r in component]
        children = [tuple(r) for table in ("workout_event", "workout_statistic")
                    for row in component for r in conn.execute(f"""SELECT ?,c.id,
                      (SELECT max(revision_id) FROM source_revision WHERE table_name=? AND record_id=c.id)
                      FROM {table} c WHERE workout_id=? ORDER BY c.id""", (table, table, row["id"]))]
        yield {"reason": reason, "members": revisions, "children": children,
               "choices": choices, "pending": [r["id"] for r in group], "rows": display}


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
        if review["reason"] == "suspected_duplicate_workout":
            decision["scope"] = sorted(review["pending"])
            decision["kind"] = "cross_source"
            for row in review["rows"]:
                set_apple_interval_status(conn, row, row["record_status"], decision=decision)
            return
        for row in review["rows"]:
            if row["id"] in review["pending"]:
                status = "active" if row["id"] == choice else "superseded"
                set_apple_interval_status(conn, row, status, decision=decision)
                if status == "active":
                    refresh_statistics(repo, row["id"])
