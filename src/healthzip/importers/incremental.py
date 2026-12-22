"""Incremental JSON/JSONL ingestion for phone-side HealthKit exporters.

The initial ZIP import remains the historical backfill path.  This module
accepts a small, stable envelope so a phone exporter can send a rolling window
or append-only JSONL without making the desktop rescan ``export.xml``.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator, Optional, Union

from healthzip.db import sync_receipts, workspace
from healthzip.db.publication import PublicationPending
from healthzip.db.repository import Repository
from healthzip.importers.sync_order import (
    GUIDANCE,
    Change,
    Decision,
    Delivery,
    decide,
    validate_event,
)
from healthzip.normalize import (
    TYPE_MAP,
    normalize_value,
    parse_apple_datetime,
    parse_number,
    stable_fingerprint,
)

HAE_TYPE_MAP = {
    "active_energy": "HKQuantityTypeIdentifierActiveEnergyBurned",
    "basal_energy_burned": "HKQuantityTypeIdentifierBasalEnergyBurned",
    "apple_exercise_time": "HKQuantityTypeIdentifierAppleExerciseTime",
    "step_count": "HKQuantityTypeIdentifierStepCount",
    "vo2max": "HKQuantityTypeIdentifierVO2Max",
    "weight_body_mass": "HKQuantityTypeIdentifierBodyMass",
    "heart_rate": "HKQuantityTypeIdentifierHeartRate",
    "resting_heart_rate": "HKQuantityTypeIdentifierRestingHeartRate",
    "heart_rate_variability": "HKQuantityTypeIdentifierHeartRateVariabilitySDNN",
    "cardio_recovery": "HKQuantityTypeIdentifierHeartRateRecoveryOneMinute",
    "respiratory_rate": "HKQuantityTypeIdentifierRespiratoryRate",
    "blood_oxygen_saturation": "HKQuantityTypeIdentifierOxygenSaturation",
    "apple_sleeping_wrist_temperature": "HKQuantityTypeIdentifierAppleSleepingWristTemperature",
    "dietary_energy": "HKQuantityTypeIdentifierDietaryEnergyConsumed",
    "protein": "HKQuantityTypeIdentifierDietaryProtein",
    "carbohydrates": "HKQuantityTypeIdentifierDietaryCarbohydrates",
    "total_fat": "HKQuantityTypeIdentifierDietaryFatTotal",
    "dietary_water": "HKQuantityTypeIdentifierDietaryWater",
    "dietary_caffeine": "HKQuantityTypeIdentifierDietaryCaffeine",
}


@dataclass
class IncrementalResult:
    batch_id: Optional[int]
    source: str
    status: str = "completed"
    records_seen: int = 0
    new: int = 0
    duplicate: int = 0
    stale: int = 0
    updated: int = 0
    deleted: int = 0
    kept: int = 0
    invalid: int = 0
    errors: list[str] = field(default_factory=list)
    conflicts: list[dict] = field(default_factory=list)
    date_min: Optional[str] = None
    date_max: Optional[str] = None
    review: int = 0

    def as_dict(self) -> dict[str, Any]:
        return {
            "batch_id": self.batch_id,
            "source": self.source,
            "status": self.status,
            "records_seen": self.records_seen,
            "new": self.new,
            "duplicate": self.duplicate,
            "stale": self.stale,
            "updated": self.updated,
            "deleted": self.deleted,
            "kept": self.kept,
            "invalid": self.invalid,
            "review": self.review,
            "errors": self.errors,
            "conflicts": self.conflicts,
            "date_min": self.date_min,
            "date_max": self.date_max,
        }


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _payload_hash(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def _raw_type(name: Any) -> Optional[str]:
    value = str(name or "").strip()
    if value in TYPE_MAP:
        return value
    if value in HAE_TYPE_MAP:
        return HAE_TYPE_MAP[value]
    if value.startswith("HKQuantity") or value.startswith("HKCategory"):
        return value if value in TYPE_MAP else None
    return None


def _item_date(item: dict[str, Any]) -> Optional[str]:
    return item.get("date") or item.get("startDate") or item.get("start")


def _interval(start, end):
    """Only a dated, ordered observation can replace an existing fact."""
    if not isinstance(start, str) or not isinstance(end, str):
        return None
    try:
        first, local, offset, date = parse_apple_datetime(start)
        last = parse_apple_datetime(end)[0]
    except (OverflowError, ValueError):
        return None
    if first is None or last is None or datetime.fromisoformat(last) < datetime.fromisoformat(first):
        return None
    return first, last, local, offset, date


def _metric_value(metric_name: str, item: dict[str, Any]) -> tuple[Any, str]:
    """Return value and aggregation marker.

    Health Auto Export can emit summary heart-rate rows with Min/Avg/Max.  A
    summary is not a raw sample and must not silently become one.  The caller
    rejects those rows for heart rate and HRV while retaining the reason in
    the batch error list.
    """
    if "qty" in item:
        return item.get("qty"), "record"
    if "value" in item:
        return item.get("value"), "record"
    if "raw_value" in item:
        return item.get("raw_value"), "record"
    if "Avg" in item:
        return item.get("Avg"), "summary"
    if "avg" in item:
        return item.get("avg"), "summary"
    return None, "unknown"


def _sample_from_metric(
    metric_name: str,
    units: Optional[str],
    item: dict[str, Any],
    source_kind: str,
    source_namespace: str,
) -> tuple[Optional[dict[str, Any]], Optional[str]]:
    raw_type = _raw_type(metric_name)
    if raw_type is None:
        return None, f"unsupported_metric:{metric_name}"
    value, aggregation = _metric_value(metric_name, item)
    canonical = TYPE_MAP[raw_type][0]
    if aggregation == "summary" and canonical in {"heart_rate_bpm", "hrv_sdnn_ms", "hrv_rmssd_ms"}:
        return None, "aggregate_not_raw"
    start_text = _item_date(item)
    # Point measurements need no end. Sleep is an interval, not a point.
    end_text = item.get("endDate", item.get("end"))
    if end_text is None and raw_type != "HKCategoryTypeIdentifierSleepAnalysis":
        end_text = start_text
    interval = _interval(start_text, end_text)
    if interval is None:
        return None, "invalid_timestamp"
    start_utc, end_utc, local_dt, offset, local_date = interval
    if units is not None and not isinstance(units, str):
        return None, "invalid_unit"
    normalized, normalized_unit, unit_status = normalize_value(raw_type, value, units)
    category = item.get("categoryValue")
    if raw_type.startswith("HKCategory"):
        if category is None:
            category = value
        if type(category) not in (str, int, float) or not str(category).strip():
            return None, "invalid_value"
    elif normalized is None or not math.isfinite(normalized):
        return None, "invalid_value"
    source_name = item.get("source") or item.get("sourceName") or source_kind
    source_version = item.get("sourceVersion")
    device = item.get("device")
    source_record_id = _upstream_id(item)
    if source_record_id is not None:
        source_record_id = f"{source_namespace}:{source_record_id}"
    metadata = {
        str(k): v
        for k, v in item.items()
        if k
        not in {
            "qty",
            "value",
            "units",
            "unit",
            "date",
            "start",
            "end",
            "startDate",
            "endDate",
            "source",
            "sourceName",
            "sourceVersion",
            "device",
            "id",
            "uuid",
        }
    }
    metadata["source_format"] = "health_auto_export" if metric_name in HAE_TYPE_MAP else "canonical"
    metadata["aggregation"] = item.get("aggregation", aggregation)
    logical_key = stable_fingerprint(
        [raw_type, start_utc, end_utc, source_name, source_version, device]
    )
    fingerprint = stable_fingerprint(
        [raw_type, value, units, start_utc, end_utc, source_name, source_version, device, metadata]
    )
    metadata["original_timestamps"] = {
        "start": start_text, "end": item.get("endDate", item.get("end")),
        "preservation_version": "raw-source-times-1.0.0",
    }
    return {
        "fingerprint": fingerprint,
        "source_kind": source_kind,
        "source_record_id": str(source_record_id) if source_record_id is not None else None,
        "logical_key": logical_key,
        "record_status": "active",
        "raw_type": raw_type,
        "canonical_type": canonical,
        "raw_value": None if value is None else str(value),
        "raw_unit": units,
        "normalized_value": normalized,
        "normalized_unit": normalized_unit,
        "unit_status": unit_status,
        "category_value": str(category) if category is not None else None,
        "start_utc": start_utc,
        "end_utc": end_utc,
        "creation_utc": None,
        "local_datetime": local_dt,
        "local_date": local_date,
        "utc_offset_minutes": offset,
        "source_name": source_name,
        "source_version": source_version,
        "device": device,
        "metadata_json": json.dumps(metadata, ensure_ascii=False, sort_keys=True, default=str),
        "quality_flags_json": json.dumps(
            {"aggregation": aggregation, "source_kind": source_kind}, ensure_ascii=False
        ),
        "created_at": _now(),
    }, None


def _workout_from_item(
    item: dict[str, Any], source_kind: str, source_namespace: str
) -> tuple[Optional[dict[str, Any]], Optional[str]]:
    start_text = item.get("start") or item.get("startDate")
    end_text = item.get("end") or item.get("endDate")
    interval = _interval(start_text, end_text)
    if interval is None:
        return None, "invalid_timestamp"
    start_utc, end_utc, _, _, local_date = interval
    activity = item.get("name") or item.get("activityType") or item.get("workoutActivityType")
    if not isinstance(activity, str) or not activity.strip():
        return None, "missing_workout_type"
    source_name = item.get("source") or item.get("sourceName") or source_kind
    source_record_id = _upstream_id(item)
    logical_key = stable_fingerprint([activity, start_utc, end_utc, source_name])
    if source_record_id is not None:
        source_record_id = f"{source_namespace}:{source_record_id}"
    else:
        source_record_id = logical_key
    fingerprint = stable_fingerprint(item)
    numbers = {}
    for name in ("duration", "distance", "energy"):
        raw = item.get("activeEnergyBurned", item.get("energy")) if name == "energy" else item.get(name)
        unit = item.get(name + "Unit")
        value = raw
        if isinstance(raw, dict) and name != "duration":
            value = raw.get("qty", raw.get("value"))
            unit = raw.get("units", raw.get("unit"))
        number = parse_number(value)
        if raw is not None and number is None:
            return None, f"invalid_{name}"
        if name == "duration":
            numbers["duration_seconds"] = number
        else:
            if unit is not None and not isinstance(unit, str):
                return None, "invalid_unit"
            numbers[name + "_value"] = number
            numbers[name + "_unit"] = unit
    return {
        "fingerprint": fingerprint,
        "source_kind": source_kind,
        "source_record_id": str(source_record_id),
        "logical_key": logical_key,
        "record_status": "active",
        "activity_type": str(activity),
        "start_utc": start_utc,
        "end_utc": end_utc,
        "local_date": local_date,
        **numbers,
        "source_name": source_name,
        "source_version": item.get("sourceVersion"),
        "device": item.get("device"),
        "metadata_json": json.dumps(
            {"source_format": "health_auto_export", "raw": item},
            ensure_ascii=False,
            sort_keys=True,
            default=str,
        ),
        "suspected_duplicate": 0,
        "statistics": [],
        "events": [],
    }, None


_FIELDS = {
    "metrics": "metric", "workouts": "workout", "samples": "sample",
    "health_samples": "sample", "deleted": "deleted", "deleted_samples": "deleted",
}


class _InvalidEnvelope(ValueError):
    """The entire input object failed validation before any business write."""


def _unique_fields(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise _InvalidEnvelope("duplicate_json_field")
    return result


def _json_bytes(value):
    # Python equality would treat a boolean as the number 0 or 1.
    return json.dumps(value, ensure_ascii=False, sort_keys=True).encode("utf-8")


def _check_aliases(row, *groups):
    for names in groups:
        values = [row[n] for n in names if n in row]
        if len(values) > 1 and len({_json_bytes(v) for v in values}) > 1:
            raise _InvalidEnvelope("conflicting_incremental_aliases")


def _iter_payload(payload: dict[str, Any]) -> Iterator[tuple[str, Any]]:
    """Validate the complete envelope before any member is applied."""
    data = payload.get("data", payload)
    if not isinstance(data, dict) or "data" in data or (data is not payload and _FIELDS.keys() & payload.keys()):
        raise _InvalidEnvelope("ambiguous_incremental_envelope")
    if data and not _FIELDS.keys() & data.keys():
        raise _InvalidEnvelope("unknown_incremental_envelope")
    kinds = set()
    for name, kind in _FIELDS.items():
        if name not in data:
            continue
        if kind in kinds or not isinstance(data[name], list):
            raise _InvalidEnvelope("ambiguous_incremental_collection")
        kinds.add(kind)
        for row in data[name]:
            if not isinstance(row, dict):
                yield "invalid", {}
                continue
            if _FIELDS.keys() & row.keys():
                raise _InvalidEnvelope("nested_incremental_collection")
            if kind == "metric" and not isinstance(row.get("data"), list):
                raise _InvalidEnvelope("invalid_metric_series")
            items = row["data"] if kind == "metric" else (row,)
            for item in items:
                if not isinstance(item, dict):
                    yield "invalid", {}
                    continue
                if _FIELDS.keys() & item.keys():
                    raise _InvalidEnvelope("nested_incremental_collection")
                _check_aliases(item, ("id", "uuid", "source_record_id"), ("source", "sourceName"),
                               ("start", "startDate"), ("end", "endDate"))
                if kind in ("sample", "metric"):
                    _check_aliases(item, ("qty", "value", "raw_value"), ("raw_unit", "unit", "units"),
                                   ("raw_type", "type"), ("date", "start", "startDate"))
                if kind == "workout":
                    _check_aliases(item, ("activeEnergyBurned", "energy"))
                    for measure in ("energy", "activeEnergyBurned", "distance"):
                        if isinstance(item.get(measure), dict):
                            _check_aliases(item[measure], ("qty", "value"), ("unit", "units"))
                if kind == "metric":
                    yield kind, (str(row.get("name") or ""), row.get("units"), item)
                else:
                    yield kind, item


def _upstream_id(item):
    return next((str(item[k]) for k in ("id", "uuid", "source_record_id")
                 if type(item.get(k)) in (str, int, float) and str(item[k]).strip()), None)


def _record_error(record):
    # JSON exponents can overflow a float even in nested exporter metadata.
    # Reject that item before producing invalid JSON for SQLite.
    try:
        json.dumps(record, allow_nan=False)
    except ValueError:
        return "invalid_record_fields"
    if any(record.get(k) is not None and type(record[k]) not in (str, int, float)
           for k in ("id", "uuid", "source_record_id", "sourceVersion")):
        return "invalid_record_identity"
    if any(record.get(k) is not None and not isinstance(record[k], str)
           for k in ("source", "sourceName", "device", "unit", "units", "raw_unit")):
        return "invalid_record_fields"


def _decode(source_kind, namespace, kind, item):
    # Keep transport identity out of the measured content, especially the
    # workout's raw metadata. Never mutate a caller's input.
    record = dict(item[-1] if kind == "metric" else item)
    error = _record_error(record)
    event_error = validate_event(record)
    identity = record.pop("sync_event_id", None)
    previous = record.pop("sync_previous_event_id", None)
    item = (*item[:-1], record) if kind == "metric" else record
    deleting = kind == "deleted"
    table = "workout" if (record.get("kind") if deleting else kind) == "workout" else "health_sample"
    upstream = _upstream_id(record)
    if (identity or "sync_version" in record) and not upstream and not event_error:
        event_error = "missing_sync_entity_id"
    if error:
        data = None
    elif deleting:
        error = None if upstream else "missing_deletion_id"
        if record.get("kind", "sample") not in ("workout", "sample", "health_sample"):
            error = "unsupported_deletion_kind"
        data = {"source_record_id": f"{namespace}:{upstream}"}
    elif kind == "invalid":
        data, error = None, "invalid_record"
    elif kind == "metric":
        data, error = _sample_from_metric(*item, source_kind, namespace)
    elif kind == "sample":
        data, error = _sample_from_metric(
            str(item.get("raw_type") or item.get("type") or ""),
            item.get("raw_unit") or item.get("unit") or item.get("units"), item, source_kind, namespace,
        )
    else:
        data, error = _workout_from_item(item, source_kind, namespace)
    if data and data.get("source_version") is not None:
        # sourceVersion is text metadata, independent of numeric sync_version.
        data["source_version"] = str(data["source_version"])
    version = record.get("sync_version")
    record_id = (data or {}).get("source_record_id")
    key = stable_fingerprint([source_kind, namespace, table, record_id or (data or {}).get("logical_key")])
    content = stable_fingerprint(["deleted" if deleting else "active", (data or {}).get("fingerprint")])
    return Change(kind, data, error or event_error, table, upstream, version, key, content,
                  identity, previous)


def _summary(entry):
    if not entry:
        return "无当前记录"
    values = dict(entry)
    if values.get("activity_type"):
        kind = values["activity_type"]
        value, unit = values.get("energy_value"), values.get("energy_unit")
    else:
        kind = values.get("canonical_type") or values.get("raw_type")
        value = values.get("raw_value") or values.get("category_value")
        unit = values.get("raw_unit")
    amount = "未提供" if value is None else f"{value} {unit or ''}".strip()
    return f"{values.get('start_utc') or '时间未知'} · {kind} · {amount}"


def _ingest(repo, result, source_id, source_kind, change, digest, ambiguous, delivery):
    kind, data, error, table = change.kind, change.data, change.error, change.table
    key, content = change.key, change.content
    record_id = (data or {}).get("source_record_id")
    if not error and key in ambiguous:
        # Keep all conflicting candidates out of current facts. Repeated scans
        # of the same failed file must not duplicate their physical rows.
        candidate = {**data, "record_status": "ambiguous_sync_identity",
                     "fingerprint": stable_fingerprint(["pending-sync", key, content])}
        if table == "workout":
            repo.insert_workout(result.batch_id, candidate)
        else:
            repo.insert_sample(result.batch_id, candidate)
        error = "ambiguous_sync_identity"
    decision = Decision(error) if error else decide(repo, source_id, source_kind, change, delivery)
    reason = decision.reason
    review = None
    if decision.confirmation or (reason and reason in GUIDANCE and reason != "duplicate"):
        review = json.dumps(dict(incoming=data, version=change.version, event_id=change.event_id,
                                 previous=change.previous, current=decision.current,
                                 confirmation=decision.confirmation), ensure_ascii=False)
    event = dict(source_id=source_id, batch_id=result.batch_id, upstream_id=record_id or change.upstream,
                 payload_hash=digest, entity_key=key, record_digest=content,
                 stream_key=delivery.stream, review_json=review)
    if reason in GUIDANCE and reason != "duplicate" and len(result.conflicts) == 20:
        # Optional restoration of an old value cannot crowd out a blocking review.
        for index, preview in enumerate(result.conflicts):
            if preview["reason"] == "duplicate":
                result.conflicts.pop(index)
                break
    if reason in GUIDANCE and (reason != "duplicate" or decision.confirmation) and len(result.conflicts) < 20:
        conflict = {
            "guidance": GUIDANCE[reason],
            "reason": reason, "record": result.records_seen, "kind": kind,
            "upstream_id": change.upstream, "event_id": change.event_id,
            "current_event_id": decision.current, "previous_event_id": change.previous,
            "confirm_change": decision.confirmation,
        }
        if decision.confirmation:
            conflict["keep_current"] = "keep:" + decision.confirmation
            if delivery.filename:
                current = repo.active_incremental(table, source_kind, source_id, record_id,
                                                  data.get("logical_key"))
                conflict.update(current=_summary(current),
                                incoming="删除" if kind == "deleted" else _summary(data))
        result.conflicts.append(conflict)
    if reason in {"duplicate", "stale", "kept"}:
        outcome = reason
    elif reason:
        result.invalid += 1
        # The protocol's invalid count includes blocked changes. Count the
        # subset independently of the 20-item preview, excluding malformed input.
        if reason in {"unknown_sync_order", "same_version_conflict", "ambiguous_sync_identity",
                      "sync_event_conflict", "sync_predecessor_conflict", "missing_sync_predecessor",
                      "missing_sync_event", "missing_sync_version"}:
            result.review += 1
        if len(result.errors) < 20:
            result.errors.append(reason)
        repo.record_ingest_event(**event, event_kind=kind, status="invalid", error=reason)
        return
    elif kind == "deleted":
        outcome = sync_receipts.delete_current(repo, source_id, source_kind, table, record_id)
    else:
        data["_sync_source_id"] = source_id
        insert = repo.insert_incremental_workout if kind == "workout" else repo.insert_incremental_sample
        outcome = insert(result.batch_id, data)
    setattr(result, outcome, getattr(result, outcome) + 1)
    if data.get("local_date"):
        result.date_min = min(result.date_min or data["local_date"], data["local_date"])
        result.date_max = max(result.date_max or data["local_date"], data["local_date"])
    receipt = repo.record_ingest_event(**event, event_kind=outcome, status="processed",
                                       sync_version=change.version)
    first_tombstone = kind == "deleted" and not decision.current
    if decision.accept and (change.event_id or outcome != "duplicate" or first_tombstone):
        sync_receipts.remember(repo, source_id, receipt, decision.accept, decision.current)


def import_json_payload(
    payload: Optional[dict[str, Any]],
    repo: Repository,
    *,
    source_name: str,
    source_kind: str = "health_auto_export",
    source_ref: Optional[str] = None,
    raw_bytes: Optional[bytes] = None,
    _delivery: Optional[Delivery] = None,
    confirm_change: Optional[str] = None,
    _line_start: Optional[int] = None,
    _unchanged: bool = False,
) -> IncrementalResult:
    """Parse the bytes that own the batch digest. A supplied object must agree."""
    if not source_name.strip() or not source_kind.strip() or source_kind == "apple_zip":
        raise ValueError("invalid_sync_source")
    delivery = _delivery or Delivery(source_ref, source_ref is None, confirm_change,
                                     "local-api" if source_ref is None else None)
    raw = _json_bytes(payload) if raw_bytes is None else raw_bytes
    digest = _payload_hash(raw)
    source_id = int(repo.get_or_create_sync_source(source_name, source_kind)["id"])
    batch = dict(
        file_sha256=digest,
        file_name=source_ref or f"{source_name}.json",
        file_size=len(raw),
        xml_member_path="",
        source_kind=source_kind,
        source_ref=delivery.location or source_name,
    )
    changes = None
    try:
        if _line_start is not None and not raw.strip():
            raise _InvalidEnvelope("empty_jsonl_line")
        parsed = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_fields)
        if not isinstance(parsed, dict):
            raise _InvalidEnvelope("incremental payload must be a JSON object")
        if raw_bytes is not None and payload is not None and _json_bytes(parsed) != _json_bytes(payload):
            raise _InvalidEnvelope("incremental_payload_mismatch")
        changes = [_decode(source_kind, source_name, kind, item) for kind, item in _iter_payload(parsed)]
        # Older completed cursors can cover an unrecognised nonempty object.
        if _unchanged and not any(c.error for c in changes):
            return IncrementalResult(None, source_name, status="unchanged")
        # Serialize lookup and mutation even when two HTTP clients start together.
        with repo.transaction(immediate=True):
            batch_id = repo.create_batch(**batch)
            result = IncrementalResult(batch_id, source_name)
            anonymous, ambiguous = {}, set()
            events, collisions = {}, set()
            for c in changes:
                if c.error:
                    continue
                if not c.upstream and anonymous.setdefault(c.key, c.content) != c.content:
                    ambiguous.add(c.key)
                if c.event_id:
                    signature = (c.key, c.content, c.previous)
                    if events.setdefault(c.event_id, signature) != signature:
                        collisions.add(c.event_id)
            for change in changes:
                result.records_seen += 1
                if not change.error and change.event_id in collisions:
                    change = replace(change, error="sync_event_conflict")
                _ingest(repo, result, source_id, source_kind, change, digest, ambiguous, delivery)
            result.status = "partial_failed" if result.invalid else "completed"
            repo.finish_batch(
                batch_id,
                status=result.status,
                commit=False,
                records_seen=result.records_seen,
                records_inserted=result.new + result.updated,
                records_deduplicated=result.duplicate,
                records_skipped=result.invalid,
                errors_count=result.invalid,
                date_min=result.date_min,
                date_max=result.date_max,
                source_kind=source_kind,
                source_ref=delivery.location or source_name,
                records_new=result.new,
                records_duplicate=result.duplicate,
                records_updated=result.updated,
                records_deleted=result.deleted,
                records_invalid=result.invalid,
                error_samples_json=json.dumps(result.errors, ensure_ascii=False),
            )
            repo.update_sync_source_status(source_id, success=not result.invalid,
                                           error=", ".join(result.errors) or None)
    except PublicationPending:
        # The event and its batch receipt already committed.
        raise
    except Exception as exc:
        # A storage exception (even a JSONDecodeError reading database state)
        # is fatal. Only malformed input permits continuing with the next line.
        malformed = changes is None and isinstance(exc, ValueError)
        reason = str(exc)[:200] if malformed else f"incremental_import_failed:{type(exc).__name__}"
        if malformed and _line_start is not None:
            reason = f"invalid_jsonl_line_at_byte_{_line_start}: {reason}"
        with repo.transaction(immediate=True):
            failed = repo.create_batch(**batch)
            repo.update_sync_source_status(source_id, success=False, error=reason)
            repo.finish_batch(failed, status="partial_failed", records_invalid=int(malformed),
                              errors_count=1, error_samples_json=json.dumps([reason]))
        if malformed and _line_start is not None:
            return IncrementalResult(failed, source_name, status="partial_failed", invalid=1, errors=[reason])
        raise
    return result


def import_json_file(
    path: Union[str, Path],
    repo: Repository,
    *,
    source_name: str,
    source_kind: str = "health_auto_export",
    ordered: bool = False,
    confirm_change: Optional[str] = None,
    _delivery: Optional[Delivery] = None,
) -> IncrementalResult:
    file_path = Path(path).expanduser().resolve()
    with file_path.open("rb") as handle:
        stat = os.fstat(handle.fileno())
        raw = handle.read()
        end = os.fstat(handle.fileno())
        if len(raw) != stat.st_size or end.st_size != stat.st_size or end.st_mtime_ns != stat.st_mtime_ns:
            raise ValueError("sync_file_changed")
    content_hash = stable_fingerprint([source_kind, _payload_hash(raw)])
    source = repo.get_or_create_sync_source(source_name, source_kind)
    previous = repo.get_sync_file(int(source["id"]), str(file_path))
    unchanged = bool(not confirm_change and previous and previous["status"] == "completed"
                     and previous["content_hash"] == content_hash)
    state = {
        "inode": stat.st_ino,
        "size_bytes": stat.st_size,
        "mtime_ns": stat.st_mtime_ns,
        "content_hash": content_hash,
        "format": "json",
    }
    try:
        result = import_json_payload(
            None, repo, source_name=source_name, source_kind=source_kind,
            source_ref=str(file_path), raw_bytes=raw, _unchanged=unchanged,
            _delivery=_delivery or Delivery(str(file_path), ordered, confirm_change,
                                           str(file_path), str(file_path)),
        )
    except PublicationPending:
        raise
    except Exception as exc:
        repo.upsert_sync_file(int(source["id"]), str(file_path),
                              dict(state, last_offset=0, status="error", last_error=str(exc)[:300]))
        raise
    if result.status == "unchanged":
        return result
    for conflict in result.conflicts:
        conflict["file"] = file_path.name
    repo.upsert_sync_file(int(source["id"]), str(file_path),
                          dict(state, last_offset=stat.st_size if not result.invalid else 0,
                               status=result.status, last_error=", ".join(result.errors) or None))
    return result


def _consumed_prefix(handle, offset):
    """Prove that every consumed byte survived before admitting an append."""
    digest = hashlib.sha256()
    handle.seek(0)
    while offset:
        chunk = handle.read(min(offset, 1024 * 1024))
        if not chunk:
            raise ValueError("sync_prefix_changed")
        digest.update(chunk)
        offset -= len(chunk)
    return digest


def _checkpoint(digest, source_kind):
    # v2 could acknowledge a nonempty object with no recognised records.
    return stable_fingerprint(["jsonl-prefix-v3", source_kind, digest.hexdigest()])


def _jsonl_batches(file_path: Path, repo: Repository, source_name: str, source_kind: str,
                   delivery: Delivery, rescan: bool = False) -> Iterator[IncrementalResult]:
    """Yield each committed line so a later failure cannot hide earlier batches."""
    source_id = int(repo.get_or_create_sync_source(source_name, source_kind)["id"])
    state = repo.get_sync_file(source_id, str(file_path))
    error = None

    def checkpoint(status, message):
        with repo.transaction(immediate=True):
            if message:
                repo.update_sync_source_status(source_id, success=False, error=message)
            repo.upsert_sync_file(source_id, str(file_path), dict(
                inode=stat.st_ino, size_bytes=stat.st_size, mtime_ns=stat.st_mtime_ns, format="jsonl",
                last_offset=offset, content_hash=_checkpoint(prefix, source_kind),
                status=status, last_error=message,
            ))

    with file_path.open("rb") as handle:
        stat = os.fstat(handle.fileno())
        offset = int(state["last_offset"]) if state else 0
        if not 0 < offset <= stat.st_size:
            offset = 0
        prefix = _consumed_prefix(handle, offset)
        # A replay, including migration from receipts without byte positions,
        # is not a new ordered delivery. Only appended lines can follow it.
        replay_end = offset
        if state and (rescan or delivery.confirmation or state["size_bytes"] > stat.st_size
                      or state["inode"] != stat.st_ino
                      or (offset == stat.st_size and state["mtime_ns"] != stat.st_mtime_ns)
                      or state["content_hash"] != _checkpoint(prefix, source_kind)):
            offset, prefix = 0, hashlib.sha256()
            handle.seek(0)
        try:
            while (start := handle.tell()) < stat.st_size:
                raw = handle.readline(stat.st_size - start)
                if not raw.endswith(b"\n"):
                    break  # Leave even a syntactically complete tail for the next scan.
                result = import_json_payload(
                    None, repo, source_name=source_name, source_kind=source_kind,
                    source_ref=str(file_path), raw_bytes=raw, _line_start=start,
                    _delivery=replace(delivery, location=f"{file_path.as_uri()}#byte={start}",
                                      ordered=delivery.ordered and not error and start >= replay_end),
                )
                for conflict in result.conflicts:
                    conflict.update(file=file_path.name, byte_offset=start)
                if result.invalid:
                    error = error or ", ".join(result.errors)
                if not error:
                    prefix.update(raw)
                    offset = handle.tell()
                yield result

            # A pure append can wait until the next scan. A replacement, shrink
            # or changed prefix invalidates the cursor for the current path.
            end = file_path.stat()
            changed = not os.path.samestat(stat, end) or end.st_size < stat.st_size
            if not changed and (end.st_ctime_ns != stat.st_ctime_ns or end.st_size != stat.st_size):
                handle.seek(0, os.SEEK_END)  # discard buffered bytes before rechecking
                changed = _consumed_prefix(handle, offset).digest() != prefix.digest()
            if changed:
                offset, prefix = 0, hashlib.sha256()
                raise ValueError("sync_file_changed")
        except PublicationPending:
            raise
        except Exception as exc:
            checkpoint("error", str(exc)[:300])
            raise
        checkpoint("partial_failed" if error else "completed", error)


def import_jsonl_file(
    path: Union[str, Path],
    repo: Repository,
    *,
    source_name: str,
    source_kind: str = "health_auto_export_jsonl",
    rescan: bool = False,
    ordered: bool = False,
    confirm_change: Optional[str] = None,
) -> list[IncrementalResult]:
    """Read complete JSONL lines after the persisted offset."""
    file_path = Path(path).expanduser().resolve()
    delivery = Delivery(str(file_path), ordered, confirm_change, str(file_path), str(file_path))
    return list(_jsonl_batches(file_path, repo, source_name, source_kind, delivery, rescan))


def sync_folder(
    directory: Union[str, Path],
    repo: Repository,
    *,
    source_name: str = "phone_export",
    source_kind: str = "health_auto_export",
    ordered: bool = False,
    confirm_change: Optional[str] = None,
) -> dict[str, Any]:
    """Scan without treating path order as source order.

    Pass ordered=True only when the producer contract explicitly defines
    lexical scan order and changed files as a single ordered feed.
    """
    root = Path(directory).expanduser().resolve()
    if not root.is_dir():
        raise ValueError(f"sync directory does not exist: {root}")
    results: list[dict[str, Any]] = []
    errors: list[str] = []
    selector = workspace.selector().resolve()
    paths = sorted(p for p in root.rglob("*") if p.suffix.lower() in {".json", ".jsonl"}
                   and p.is_file() and p.resolve() != selector)
    seen_paths = set()
    for path in paths:
        filename = str(path.resolve())
        delivery = Delivery(filename, ordered, confirm_change, str(root) if ordered else filename, filename,
                            frozenset(seen_paths) if ordered else frozenset())
        try:
            if path.suffix.lower() == ".jsonl":
                batches = _jsonl_batches(Path(filename), repo, source_name, source_kind, delivery)
                results.extend(r.as_dict() for r in batches)
            else:
                results.append(import_json_file(path, repo, source_name=source_name, source_kind=source_kind,
                                                confirm_change=confirm_change, _delivery=delivery).as_dict())
            seen_paths.add(filename)
        except PublicationPending:
            raise
        except Exception as exc:
            errors.append(f"{path}: {str(exc)[:300]}")
    failed = errors or any(batch["status"] == "partial_failed" for batch in results)
    return {"directory": str(root), "files_seen": len(paths), "batches": results, "errors": errors,
            "status": "partial_failed" if failed else "completed"}


__all__ = [
    "IncrementalResult",
    "import_json_payload",
    "import_json_file",
    "import_jsonl_file",
    "sync_folder",
]
