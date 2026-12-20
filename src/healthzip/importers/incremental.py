"""Incremental JSON/JSONL ingestion for phone-side HealthKit exporters.

The initial ZIP import remains the historical backfill path.  This module
accepts a small, stable envelope so a phone exporter can send a rolling window
or append-only JSONL without making the desktop rescan ``export.xml``.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator, Optional, Union

from healthzip.db.repository import Repository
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
    invalid: int = 0
    errors: list[str] = field(default_factory=list)
    date_min: Optional[str] = None
    date_max: Optional[str] = None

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
            "invalid": self.invalid,
            "errors": self.errors,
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
    normalized, normalized_unit, unit_status = normalize_value(raw_type, value, units)
    category = item.get("categoryValue")
    if raw_type.startswith("HKCategory") and category is None:
        category = value
    if normalized is None and category is None:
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
    if not activity:
        return None, "missing_workout_type"
    source_name = item.get("source") or item.get("sourceName") or source_kind
    source_record_id = _upstream_id(item)
    logical_key = stable_fingerprint([activity, start_utc, end_utc, source_name])
    if source_record_id is not None:
        source_record_id = f"{source_namespace}:{source_record_id}"
    else:
        source_record_id = logical_key
    fingerprint = stable_fingerprint(item)
    duration = parse_number(item.get("duration"))
    distance = item.get("distance")
    if isinstance(distance, dict):
        distance_value = parse_number(distance.get("qty") if distance.get("qty") is not None else distance.get("value"))
        distance_unit = distance.get("units") or distance.get("unit")
    else:
        distance_value = parse_number(distance)
        distance_unit = item.get("distanceUnit")
    energy = item.get("activeEnergyBurned")
    if energy is None:
        energy = item.get("energy")
    if isinstance(energy, dict):
        energy_value = parse_number(energy.get("qty") if energy.get("qty") is not None else energy.get("value"))
        energy_unit = energy.get("units") or energy.get("unit")
    else:
        energy_value = parse_number(energy)
        energy_unit = item.get("energyUnit")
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
        "duration_seconds": duration,
        "distance_value": distance_value,
        "distance_unit": distance_unit,
        "energy_value": energy_value,
        "energy_unit": energy_unit,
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


def _iter_payload(payload: dict[str, Any]) -> Iterator[tuple[str, Any]]:
    data = payload.get("data", payload)
    for metric in data.get("metrics", []) or []:
        if not isinstance(metric, dict):
            yield "invalid", {}
            continue
        name = metric.get("name")
        units = metric.get("units")
        for item in metric.get("data", []) or []:
            if isinstance(item, dict):
                yield "metric", (str(name or ""), units, item)
            else:
                yield "invalid", {}
    for item in data.get("workouts", []) or []:
        if isinstance(item, dict):
            yield "workout", item
        else:
            yield "invalid", {}
    for item in data.get("samples", data.get("health_samples", [])) or []:
        if isinstance(item, dict):
            yield "sample", item
        else:
            yield "invalid", {}
    for item in data.get("deleted", data.get("deleted_samples", [])) or []:
        if isinstance(item, dict):
            yield "deleted", item
        else:
            yield "invalid", {}


def _upstream_id(item):
    return next((str(item[k]) for k in ("id", "uuid", "source_record_id")
                 if item.get(k) is not None and str(item[k]).strip()), None)


def _version_decision(repo, key, version, record_digest):
    """Order explicitly versioned changes. A device sourceVersion is not a revision."""
    if version is not None and (type(version) is not int or not 0 <= version < 2**63):
        return "invalid_sync_version"
    last = repo.one("SELECT sync_version,record_digest FROM ingest_event "
                    "WHERE entity_key=? AND status='processed' AND sync_version IS NOT NULL "
                    "ORDER BY sync_version DESC LIMIT 1", (key,))
    if last is None:
        return None
    if version is None:
        return "missing_sync_version"
    if version < last[0]:
        return "stale"
    if version == last[0]:
        return "duplicate" if last[1] == record_digest else "same_version_conflict"
    return None


def _decode(source_kind, namespace, kind, item):
    record = item[-1] if kind == "metric" else item
    deleting = kind == "deleted"
    table = "workout" if (record.get("kind") if deleting else kind) == "workout" else "health_sample"
    upstream = _upstream_id(record)
    if deleting:
        error = None if upstream else "missing_deletion_id"
        if record.get("kind", "sample") not in {"workout", "sample", "health_sample"}:
            error = "unsupported_deletion_kind"
        data = {"source_record_id": f"{namespace}:{upstream}"}
    elif kind == "invalid":
        data, error = None, "invalid_record"
    elif kind == "metric":
        data, error = _sample_from_metric(*item, source_kind, namespace)
    elif kind == "sample":
        data, error = _sample_from_metric(
            str(item.get("raw_type") or item.get("type") or ""),
            item.get("raw_unit") or item.get("unit"), item, source_kind, namespace,
        )
    else:
        data, error = _workout_from_item(item, source_kind, namespace)
    version = record.get("sync_version")
    record_id = (data or {}).get("source_record_id")
    key = stable_fingerprint([source_kind, namespace, table, record_id or (data or {}).get("logical_key")])
    content = stable_fingerprint(["deleted" if deleting else "active", (data or {}).get("fingerprint")])
    return (kind, data, error, table, upstream, version, key, content)


def _file_replays(repo, source_id, location, changes, legacy_path=None):
    """Match accepted, unversioned changes within the same file unit.

    A JSON file or one JSONL line can be retried after other files have
    changed or deleted an entity. Compare its own last accepted sequence,
    not today's active value. A newly appended line has a different location.
    The lookup and receipts are in the same writer transaction as the facts.
    """
    sequences = {}
    for _, _, error, _, _, version, key, content in changes:
        if not error and version is None:
            sequences.setdefault(key, []).append(content)
    if not sequences:
        return set()

    # Fetch receipts once per unit. Looking up the whole prior batch for
    # every measurement would make retrying a large export quadratic.
    previous = {}
    for batch, key, digest, origin, status in repo.conn.execute(
        """SELECT e.batch_id,e.entity_key,e.record_digest,b.source_ref,b.status
           FROM import_batch b JOIN ingest_event e ON e.batch_id=b.id
           WHERE b.source_ref IN (?,?) AND e.source_id=?
             AND e.status='processed' AND e.sync_version IS NULL
           ORDER BY e.id DESC""", (location, legacy_path, source_id)
    ):
        if key not in sequences:
            continue
        if origin == legacy_path and status != "partial_failed" and digest not in sequences[key]:
            continue
        prior_batch, contents = previous.setdefault(key, (batch, []))
        if prior_batch == batch:
            contents.append(digest)
    return {key for key, (_, contents) in previous.items() if sequences[key] == contents[::-1]}


def _ingest(repo, result, source_id, source_kind, change, digest, ambiguous, replayed):
    kind, data, error, table, upstream, version, key, content = change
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
    decision = error or _version_decision(repo, key, version, content)
    if not decision and version is None and key in replayed:
        decision = "duplicate"
    event = dict(source_id=source_id, batch_id=result.batch_id, upstream_id=record_id or upstream,
                 payload_hash=digest, entity_key=key, record_digest=content)
    if decision in {"duplicate", "stale"}:
        outcome = decision
    elif decision:
        result.invalid += 1
        if len(result.errors) < 20:
            result.errors.append(decision)
        repo.record_ingest_event(**event, event_kind=kind, status="invalid", error=decision)
        return
    elif kind == "deleted":
        existing = repo.active_incremental(table, source_kind, source_id, record_id)
        if existing:
            repo.conn.execute(f"UPDATE {table} SET record_status='deleted' WHERE id=?", (existing["id"],))
        outcome = "deleted" if existing else "duplicate"
    else:
        data["_sync_source_id"] = source_id
        insert = repo.insert_incremental_workout if kind == "workout" else repo.insert_incremental_sample
        outcome = insert(result.batch_id, data)
    setattr(result, outcome, getattr(result, outcome) + 1)
    if data.get("local_date"):
        result.date_min = min(result.date_min or data["local_date"], data["local_date"])
        result.date_max = max(result.date_max or data["local_date"], data["local_date"])
    repo.record_ingest_event(**event, event_kind=outcome, status="processed", sync_version=version)


def import_json_payload(
    payload: dict[str, Any],
    repo: Repository,
    *,
    source_name: str,
    source_kind: str = "health_auto_export",
    source_ref: Optional[str] = None,
    raw_bytes: Optional[bytes] = None,
    _file_location: Optional[str] = None,
    _legacy_path: Optional[str] = None,
) -> IncrementalResult:
    """Import one exporter payload with new/duplicate/update/delete counts."""
    if not isinstance(payload, dict):
        raise ValueError("incremental payload must be a JSON object")
    raw = raw_bytes or json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")
    digest = _payload_hash(raw)
    source = repo.get_or_create_sync_source(source_name, source_kind)
    batch_id = repo.create_batch(
        file_sha256=digest,
        file_name=source_ref or f"{source_name}.json",
        file_size=len(raw),
        xml_member_path="",
        source_kind=source_kind,
        source_ref=_file_location or source_ref or source_name,
    )
    result = IncrementalResult(batch_id, source_name)
    try:
        # Serialize lookup and mutation even when two HTTP clients start together.
        with repo.transaction(immediate=True):
            changes = [_decode(source_kind, source_name, kind, item) for kind, item in _iter_payload(payload)]
            anonymous, ambiguous = {}, set()
            for _, _, error, _, upstream, _, key, content in changes:
                if not error and not upstream and anonymous.setdefault(key, content) != content:
                    ambiguous.add(key)
            source_id = int(source["id"])
            replayed = (_file_replays(repo, source_id, _file_location, changes, _legacy_path)
                        if _file_location else set())
            for change in changes:
                result.records_seen += 1
                _ingest(repo, result, source_id, source_kind, change, digest, ambiguous, replayed)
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
                source_ref=_file_location or source_ref or source_name,
                records_new=result.new,
                records_duplicate=result.duplicate,
                records_updated=result.updated,
                records_deleted=result.deleted,
                records_invalid=result.invalid,
                error_samples_json=json.dumps(result.errors, ensure_ascii=False),
            )
            repo.update_sync_source_status(int(source["id"]), success=not result.invalid,
                                           error=", ".join(result.errors) or None)
    except Exception:
        with repo.transaction(immediate=True):
            repo.update_sync_source_status(int(source["id"]), success=False, error="incremental import failed")
            repo.finish_batch(batch_id, status="partial_failed", commit=False)
        raise
    return result


def import_json_file(
    path: Union[str, Path],
    repo: Repository,
    *,
    source_name: str,
    source_kind: str = "health_auto_export",
) -> IncrementalResult:
    file_path = Path(path).expanduser().resolve()
    raw = file_path.read_bytes()
    digest = _payload_hash(raw)
    source = repo.get_or_create_sync_source(source_name, source_kind)
    state = repo.get_sync_file(int(source["id"]), str(file_path))
    stat = file_path.stat()
    if state and state["status"] == "completed" and state["content_hash"] == stable_fingerprint([source_kind, digest]):
        return IncrementalResult(None, source_name, status="unchanged")
    state = {
        "inode": stat.st_ino,
        "size_bytes": stat.st_size,
        "mtime_ns": stat.st_mtime_ns,
        "content_hash": stable_fingerprint([source_kind, digest]),
        "format": "json",
    }
    try:
        result = import_json_payload(
            json.loads(raw.decode("utf-8")), repo, source_name=source_name, source_kind=source_kind,
            source_ref=str(file_path), raw_bytes=raw, _file_location=str(file_path),
        )
    except Exception as exc:
        repo.upsert_sync_file(int(source["id"]), str(file_path),
                              dict(state, last_offset=0, status="error", last_error=str(exc)[:300]))
        raise
    repo.upsert_sync_file(int(source["id"]), str(file_path),
                          dict(state, last_offset=stat.st_size if not result.invalid else 0,
                               status=result.status, last_error=", ".join(result.errors) or None))
    return result


def _checkpoint(handle, offset, source_kind):
    """Bounded check of the consumed prefix. The protocol remains append-only."""
    block = 16 * 1024
    handle.seek(0)
    first = handle.read(min(block, offset))
    handle.seek(max(len(first), offset - block))
    return stable_fingerprint([source_kind, _payload_hash(first + handle.read(offset - handle.tell()))])


def import_jsonl_file(
    path: Union[str, Path],
    repo: Repository,
    *,
    source_name: str,
    source_kind: str = "health_auto_export_jsonl",
    rescan: bool = False,
) -> list[IncrementalResult]:
    """Read complete JSONL lines after the persisted offset.

    A final unterminated line is left for the next scan, which prevents a
    partially copied phone file from being marked as consumed.
    """
    file_path = Path(path).expanduser().resolve()
    source = repo.get_or_create_sync_source(source_name, source_kind)
    stat = file_path.stat()
    state = repo.get_sync_file(int(source["id"]), str(file_path))
    offset = int(state["last_offset"] if state else 0)
    results: list[IncrementalResult] = []
    status, error = "completed", None
    with file_path.open("rb") as handle:
        if state and (rescan or state["size_bytes"] > stat.st_size
                      or state["inode"] != stat.st_ino
                      or (state["size_bytes"] == stat.st_size and state["mtime_ns"] != stat.st_mtime_ns
                          and offset == stat.st_size)
                      or (offset and state["content_hash"] != _checkpoint(handle, offset, source_kind))):
            offset = 0
        handle.seek(offset)
        while True:
            line_start = handle.tell()
            raw = handle.readline()
            if not raw:
                break
            if not raw.endswith(b"\n"):
                handle.seek(line_start)
                break
            try:
                payload = json.loads(raw.decode("utf-8"))
                if not isinstance(payload, dict):
                    raise ValueError("JSONL line must be an object")
                result = import_json_payload(
                    payload,
                    repo,
                    source_name=source_name,
                    source_kind=source_kind,
                    source_ref=str(file_path),
                    raw_bytes=raw,
                    _file_location=f"{file_path.as_uri()}#byte={line_start}",
                    # Older receipts only identify the file. Consult them for
                    # previously consumed lines or the pending partial line,
                    # never for data newly appended at the end of the file.
                    _legacy_path=str(file_path) if state and (
                        line_start < state["last_offset"] or
                        (line_start == state["last_offset"] and state["status"] == "partial_failed")
                    ) else None,
                )
                results.append(result)
                if result.invalid:
                    status, error = result.status, ", ".join(result.errors)
                    break
            except Exception as exc:
                error = str(exc)[:300]
                repo.upsert_sync_file(
                    int(source["id"]),
                    str(file_path),
                    {
                        "inode": getattr(stat, "st_ino", 0),
                        "size_bytes": stat.st_size,
                        "mtime_ns": stat.st_mtime_ns,
                        "format": "jsonl",
                        "last_offset": line_start,
                        "content_hash": _checkpoint(handle, line_start, source_kind),
                        "status": "error",
                        "last_error": error,
                    },
                )
                raise
            offset = handle.tell()
        checkpoint = _checkpoint(handle, offset, source_kind)
    repo.upsert_sync_file(
        int(source["id"]),
        str(file_path),
        {
            "inode": getattr(stat, "st_ino", 0),
            "size_bytes": stat.st_size,
            "mtime_ns": stat.st_mtime_ns,
            "content_hash": checkpoint,
            "format": "jsonl",
            "last_offset": offset,
            "status": status,
            "last_error": error,
        },
    )
    return results


def sync_folder(
    directory: Union[str, Path],
    repo: Repository,
    *,
    source_name: str = "phone_export",
    source_kind: str = "health_auto_export",
) -> dict[str, Any]:
    """Scan a local sync directory without deleting source files."""
    root = Path(directory).expanduser().resolve()
    if not root.is_dir():
        raise ValueError(f"sync directory does not exist: {root}")
    results: list[dict[str, Any]] = []
    errors: list[str] = []
    paths = sorted(p for p in root.rglob("*") if p.is_file() and p.suffix.lower() in {".json", ".jsonl"})
    for path in paths:
        try:
            if path.suffix.lower() == ".jsonl":
                results.extend(r.as_dict() for r in import_jsonl_file(path, repo, source_name=source_name, source_kind=source_kind))
            else:
                results.append(import_json_file(path, repo, source_name=source_name, source_kind=source_kind).as_dict())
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
