"""Resolve mirrored HealthKit observations among already-visible physical revisions."""
from __future__ import annotations

import json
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
    try:
        identifier = UUID(value)
        return identifier.hex if identifier.int else None
    except (AttributeError, TypeError, ValueError):
        return None


def _identity(row, receipts):
    record = row.get("source_record_id")
    if row.get("source_kind") == "apple_zip":
        return _uuid(record), None, None
    matches = set()
    for name, key, version in receipts.get((row.get("import_batch_id"), record), ()):
        prefix = name + ":"
        if not record.startswith(prefix):
            continue
        if key and key != stable_fingerprint([row["source_kind"], name, "health_sample", record]):
            continue
        matches.add((_uuid(record[len(prefix):]), name, version))
    return matches.pop() if len(matches) == 1 else (None, None, None)


def _metadata(row):
    try:
        meta = json.loads(row.get("metadata_json") or "{}")
    except (ValueError, TypeError):
        return None
    if not isinstance(meta, dict):
        return None
    entries = meta.get("MetadataEntry", [])
    if not isinstance(entries, list) or any(not isinstance(entry, dict) for entry in entries):
        return None
    fields = {key: [item.get("value") for item in entries if item.get("key") == key]
              + ([meta[key]] if key in meta else []) for key in (_SYNC, _VERSION)}
    if any(any(not isinstance(v, str) or v != values[0] for v in values) for values in fields.values()):
        return None
    sync = next(iter(fields[_SYNC]), None)
    version = sync_number(next(iter(fields[_VERSION]), None))
    context = {k: v for k, v in meta.items() if k not in _TRANSPORT and k != "MetadataEntry"}
    if context.get("aggregation") == "record":
        context.pop("aggregation")
    other = [e for e in entries if e.get("key") not in fields]
    if other:
        context["MetadataEntry"] = other
    return sync, version, json.dumps(semantic_metadata(context), sort_keys=True)


def _measurement(row):
    value = row.get("raw_value")
    try:
        value = Decimal(value)
    except (InvalidOperation, TypeError, ValueError):
        pass
    return row["start_utc"], row["end_utc"], value, row.get("raw_unit"), row.get("category_value")


def _evidence(row, reason):
    return {key: row.get(key) for key in ("id", "source_revision_id", "import_batch_id")} | {"reason": reason}


def select_samples(conn, rows, *, excluded=None, include_pending=False):
    """Select once before calendar clipping. Never change the raw input or a stored decision."""
    active = {r["id"]: r for r in rows if r.get("record_status", "active") == "active"}
    groups = defaultdict(list)
    receipts = _receipts(conn, rows) if any(r.get("source_kind") == "apple_zip" for r in rows) else {}
    for row in rows:
        source = row.get("source_name") or row.get("source_bundle_id") or row.get("source")
        if not source or not row.get("start_utc") or not row.get("end_utc"):
            continue
        uid, owner, version = _identity(row, receipts)
        if not uid and _SYNC not in (row.get("metadata_json") or ""):
            continue
        details = _metadata(row)
        if details is None:
            continue
        sync, xml_version, context = details
        if uid or sync:
            scope = (source, row.get("device"), row.get("raw_type"), row.get("canonical_type"),
                     row.get("source_version"), context, ("uuid", uid) if uid else ("sync", sync))
            groups[scope].append(row)
    for group in groups.values():
        if len(group) < 2 or not any(r.get("source_kind") == "apple_zip" for r in group):
            continue
        if group[0].get("canonical_type") == "body_mass_kg":
            continue
        peers = [r for r in group if r["id"] in active]
        if len(peers) > 1 and len({_measurement(r) for r in peers}) == 1:
            kept, *mirrors = sorted(peers, key=lambda r: r["id"])
            evidence = [_evidence(kept, "selected")]
            for mirror in mirrors:
                del active[mirror["id"]]
                evidence.append(_evidence(mirror, "mirror"))
            active[kept["id"]] = dict(kept, sample_evidence=evidence)
    return [dict(r, resolved_measurement_id=r["id"]) for r in active.values()]
