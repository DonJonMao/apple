"""Resolve mirrored HealthKit observations among already-visible physical revisions."""
from __future__ import annotations

import json
import re
from collections import defaultdict
from decimal import Decimal, InvalidOperation
from uuid import UUID

from healthzip.normalize import stable_fingerprint

from .apple_history import semantic_metadata, sync_number

_SYNC = "HKMetadataKeySyncIdentifier"
_VERSION = "HKMetadataKeySyncVersion"
_TRANSPORT = {
    "uuid", "id", "source_record_id", "type", "raw_type", "raw_unit", "raw_value", "source_format",
    "unit_normalization", "original_timestamps", "sync_version", _SYNC, _VERSION,
}


def _receipts(conn, rows):
    """Read ownership only for the original batches of the supplied revisions."""
    batches = {r["import_batch_id"] for r in rows if r.get("source_kind") != "apple_zip"
               and r.get("source_record_id") and r.get("import_batch_id")}
    receipts = defaultdict(set)
    if batches:
        for batch, name, upstream, key, version in conn.execute("""
            SELECT e.batch_id, s.name, e.upstream_id, e.entity_key, e.sync_version
            FROM ingest_event e JOIN sync_source s ON s.id=e.source_id
            WHERE e.batch_id IN (SELECT value FROM json_each(?))
            AND e.status='processed' AND e.event_kind IN ('new','updated')
            AND e.upstream_id IS NOT NULL""", (json.dumps(sorted(batches)),)):
            # Historical receipts could store the upstream spelling directly.
            for spelling in (upstream, name + ":" + upstream):
                receipts[batch, spelling].add((name, key, version))
    return receipts


def _uuid(value):
    if not isinstance(value, str) or len(value) not in (32, 36):
        return None
    try:
        identifier = UUID(value)
        return identifier.hex if identifier.int else None
    except (AttributeError, TypeError, ValueError):
        return None


def _identity(row, receipts, version):
    record = row.get("source_record_id")
    matches = set()
    for name, key, accepted in receipts.get((row.get("import_batch_id"), record), ()):
        prefix = name + ":"
        if not record.startswith(prefix) or accepted is not None and accepted != version:
            continue
        if key and key != stable_fingerprint([row["source_kind"], name, "health_sample", record]):
            continue
        matches.add((_uuid(record[len(prefix):]), (row["source_kind"], name, record), accepted))
    if len(matches) == 1:
        return matches.pop()
    # Only flag a possible collision for review. A spelling without an owner
    # can never merge a row, override a revision or propagate a deletion.
    suffix = re.search(r"(?:^|:)([\da-fA-F-]{32,36})$", record or "")
    return _uuid(suffix[1]) if suffix else None, None, None


def _metadata(row):
    try:
        meta = json.loads(row.get("metadata_json") or "{}")
    except (ValueError, TypeError):
        return None
    if not isinstance(meta, dict):
        return None
    entries = meta.get("MetadataEntry", [])
    if not isinstance(entries, list) or any(not isinstance(e, dict) or not isinstance(e.get("key"), str)
                                            for e in entries):
        return None
    fields = {key: [item.get("value") for item in entries if item.get("key") == key]
              + ([meta[key]] if key in meta else []) for key in (_SYNC, _VERSION)}
    if any(any(not isinstance(v, str) or not v.strip() or v != values[0] for v in values)
           for values in fields.values()):
        return None
    sync = next(iter(fields[_SYNC]), None)
    version = sync_number(next(iter(fields[_VERSION]), None))
    context = {k: v for k, v in meta.items() if k not in _TRANSPORT and k != "MetadataEntry"}
    if context.get("aggregation") == "record":
        context.pop("aggregation")
    other = [e for e in entries if e.get("key") not in fields]
    if other:
        context["MetadataEntry"] = other
    return sync, version, meta.get("sync_version"), json.dumps(semantic_metadata(context), sort_keys=True)


def _measurement(row):
    value = row.get("raw_value")
    try:
        value = Decimal(value)
    except (InvalidOperation, TypeError, ValueError):
        pass
    return row["start_utc"], row["end_utc"], value, row.get("raw_unit"), row.get("category_value")


def _evidence(row, reason):
    return {key: row.get(key) for key in ("id", "source_revision_id", "import_batch_id")} | {"reason": reason}


def _origin(row):
    return (row.get("source_name") or row.get("source_bundle_id") or row.get("source"),
            row.get("device") or row.get("device_id"), row.get("raw_type"),
            row.get("canonical_type"), row.get("source_version"))


def _groups(conn, rows, pending):
    candidates = [r for r in rows if r.get("source_record_id") or _SYNC in (r.get("metadata_json") or "")]
    origins = {_origin(r) for r in candidates if r.get("source_kind") == "apple_zip"}
    if not origins:
        return
    # Unrelated archives in an untyped query cannot change the result of a
    # typed query, even for older incremental rows with incomplete ownership.
    candidates = [r for r in candidates if _origin(r) in origins]
    receipts = _receipts(conn, candidates)
    groups, aliases, unverified = defaultdict(list), defaultdict(set), []
    for row in candidates:
        origin = _origin(row)
        if not (origin[0] or "").strip() or not row.get("start_utc") or not row.get("end_utc"):
            continue
        details = _metadata(row)
        if details is None:
            weight = row.get("source_kind") == "apple_zip" and row.get("canonical_type") == "body_mass_kg"
            if not weight and any(k in (row.get("metadata_json") or "") for k in (_SYNC, _VERSION)):
                pending[row["id"]] = "ambiguous_sample_identifier"
            continue
        sync, version, supplied, context = details
        if row.get("source_kind") == "apple_zip":
            uid, owner = _uuid(row.get("source_record_id")), None
        else:
            uid, owner, version = _identity(row, receipts, supplied)
        if not uid and not sync:
            continue
        scope = origin, context
        if row.get("canonical_type") == "body_mass_kg":
            # A published weight decision can retain independent values under
            # the same identifier. Only an exact copy can match one of them.
            scope += (_measurement(row),)
        pair = (uid, sync)
        if not owner and row.get("source_kind") != "apple_zip":
            unverified.append((row["id"], (scope, pair)))
            continue
        groups[scope, pair].append((row, owner, version))
        if uid and sync:
            aliases[scope, (uid, None)].add(pair)
            aliases[scope, (None, sync)].add(pair)
    for uid, key in unverified:
        if key in groups or key in aliases:
            pending[uid] = "ambiguous_sample_owner"
    # A lone UUID or sync key can complete one pair, never bridge two.
    for key, options in aliases.items():
        if partial := groups.pop(key, None):
            if len(options) == 1:
                groups[key[0], next(iter(options))].extend(partial)
            else:
                pending.update((r["id"], "ambiguous_sample_identifier") for r, _, _ in partial)
    for group in groups.values():
        if len(group) > 1 and any(r["source_kind"] == "apple_zip" for r, _, _ in group):
            yield group


def _resolve(group, active, pending):
    archives = [r for r, _, _ in group if r["source_kind"] == "apple_zip"]
    owners = {owner for _, owner, _ in group if owner}
    known = [(row, version) for row, _, version in group]
    if archives[0]["canonical_type"] == "body_mass_kg":
        if len(archives) > 1 or len(owners) > 1 or any(r["id"] in pending for r in archives):
            pending.update((r["id"], "ambiguous_sample_identifier")
                           for r, _ in known if r["source_kind"] != "apple_zip")
            return
        if archives[0]["record_status"] == "superseded":
            # A separate transport cannot revive a manually rejected value.
            for row, _ in known:
                active.pop(row["id"], None)
            return
    if len(owners) > 1:
        pending.update((r["id"], "ambiguous_sample_owner") for r in archives)
        return
    # An exact mirror of a retired payload is retired too. Include tombstones
    # even when the correction has since moved outside the requested window.
    retired = defaultdict(set)
    for row, version in known:
        if row["record_status"] in ("superseded", "deleted"):
            retired[_measurement(row)].add(version)
    live = []
    for row, version in known:
        if row["id"] not in active:
            continue
        if row["source_kind"] == "apple_zip" and (prior := retired.get(_measurement(row))):
            if version is None or None in prior or version in prior:
                del active[row["id"]]
                continue
        live.append((row, version))
    if not live:
        return
    latest = max((v for _, v in known if v is not None), default=None)
    peers = []
    for row, version in live:
        if version is None or version == latest:
            peers.append(row)
        else:
            del active[row["id"]]
    if not peers:
        return
    if len({_measurement(r) for r in peers}) != 1:
        pending.update((r["id"], "sample_identity_conflict") for r in peers)
        return
    kept, *mirrors = sorted(peers, key=lambda r: r["id"])
    mirror_ids = {row["id"] for row in mirrors}
    for uid in mirror_ids:
        del active[uid]
    evidence = [_evidence(kept, "selected")]
    for row, _ in sorted(known, key=lambda pair: pair[0]["id"]):
        if row is not kept:
            evidence.append(_evidence(row, "mirror" if row["id"] in mirror_ids else "superseded"))
    active[kept["id"]] = dict(kept, sample_evidence=evidence)


def select_samples(conn, rows, *, excluded=None, include_pending=False):
    """Select once before calendar clipping. Never change the raw input or a stored decision."""
    active = {r["id"]: r for r in rows if r.get("record_status", "active") == "active"}
    pending = {r["id"]: r["record_status"] for r in rows
               if r.get("record_status") in ("pending_review", "ambiguous_sync_identity")}
    for group in _groups(conn, rows, pending):
        _resolve(group, active, pending)
    result = []
    for row in rows:
        uid = row["id"]
        if uid in pending and row.get("record_status") not in ("deleted", "superseded"):
            if excluded is not None:
                excluded.append(dict(row, reason=pending[uid]))
            if include_pending:
                result.append(dict(row, resolved_measurement_id=uid, record_status="pending_review",
                                   count_exclusion_reason=pending[uid]))
        elif uid in active:
            result.append(dict(active[uid], resolved_measurement_id=uid))
    return result
