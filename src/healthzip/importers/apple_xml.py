"""Incremental, local-only Apple Health XML importer."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterator, Optional, Union
from zipfile import ZipFile

from lxml import etree

from healthzip.config import ImportLimits
from healthzip.db.apple_history import append_children, insert_apple_weight
from healthzip.db.apple_measurements import dimensions
from healthzip.db.apple_workouts import insert_apple_workout, workout_identity
from healthzip.db.repository import Repository
from healthzip.importers.apple_zip import inspect_zip
from healthzip.normalize import (
    SLEEP_VALUES,
    TYPE_MAP,
    UNIT_CONVERSION_VERSION,
    normalize_value,
    parse_apple_datetime,
    parse_number,
    stable_fingerprint,
)

CYCLE_TYPES = frozenset({"menstrual_flow", "intermenstrual_bleeding", "cervical_mucus_quality",
                         "ovulation_test_result", "menstrual_cramps", "abdominal_cramps"})


def _clear_element(elem) -> None:
    """Keep incremental parsing memory bounded by deleting processed siblings."""
    elem.clear()
    parent = elem.getparent()
    if parent is not None:
        while elem.getprevious() is not None:
            del parent[0]


@dataclass
class ImportResult:
    batch_id: Optional[int]
    status: str
    records_seen: int = 0
    records_inserted: int = 0
    records_deduplicated: int = 0
    records_updated: int = 0
    records_skipped: int = 0
    errors_count: int = 0
    unknown_type_counts: dict[str, int] = field(default_factory=dict)
    error_samples: list[str] = field(default_factory=list)
    date_min: Optional[str] = None
    date_max: Optional[str] = None
    exported_at: Optional[str] = None
    skipped_by_reason: dict[str, int] = field(default_factory=dict)

    category_counts: dict = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {
            "batch_id": self.batch_id,
            "category_counts": self.category_counts,
            "status": self.status,
            "records_seen": self.records_seen,
            "records_inserted": self.records_inserted,
            "records_deduplicated": self.records_deduplicated,
            "records_updated": self.records_updated,
            "records_skipped": self.records_skipped,
            "skipped_by_reason": self.skipped_by_reason,
            "errors_count": self.errors_count,
            "unknown_type_counts": self.unknown_type_counts,
            "error_samples": self.error_samples,
            "date_min": self.date_min,
            "date_max": self.date_max,
            "exported_at": self.exported_at,
        }


def _metadata(attrs: dict[str, str]) -> dict[str, str]:
    known = {
        "type",
        "value",
        "unit",
        "startDate",
        "endDate",
        "creationDate",
        "sourceName",
        "sourceVersion",
        "device",
    }
    return {k: v for k, v in attrs.items() if k not in known}


def _record_data(
    attrs: dict[str, str], include_cycle: bool, metadata_entries=None
) -> tuple[Optional[dict[str, Any]], Optional[str]]:
    raw_type = attrs.get("type", "")
    canonical_tuple = TYPE_MAP.get(raw_type)
    is_cycle = canonical_tuple and canonical_tuple[0] in CYCLE_TYPES
    if is_cycle and not include_cycle:
        return None, "cycle_disabled"
    if not canonical_tuple:
        return None, "unknown_type"
    start_utc, local_dt, offset, local_date = parse_apple_datetime(attrs.get("startDate"))
    end_utc, _, _, _ = parse_apple_datetime(attrs.get("endDate"))
    creation_utc, _, _, _ = parse_apple_datetime(attrs.get("creationDate"))
    if (
        (attrs.get("startDate") and start_utc is None)
        or (attrs.get("endDate") and end_utc is None)
        or (attrs.get("creationDate") and creation_utc is None)
    ):
        return None, "invalid_timestamp"
    normalized, normalized_unit, unit_status = normalize_value(
        raw_type, attrs.get("value"), attrs.get("unit")
    )
    category = (
        attrs.get("value") if normalized is None or raw_type.startswith("HKCategory") else None
    )
    metadata = _metadata(attrs)
    if metadata_entries:
        # Preserve duplicate keys, source spellings and attributes in order.
        # HKWasUserEntered and sync identifiers are facts, not dedup policies.
        metadata["MetadataEntry"] = metadata_entries
    fp = stable_fingerprint(
        [
            raw_type,
            attrs.get("value"),
            attrs.get("unit"),
            start_utc,
            end_utc,
            creation_utc,
            attrs.get("sourceName"),
            attrs.get("sourceVersion"),
            attrs.get("device"),
            metadata,
        ]
    )
    return {
        "fingerprint": fp,
        "source_kind": "apple_zip",
        "source_record_id": attrs.get("uuid") or attrs.get("id"),
        "logical_key": stable_fingerprint(
            [raw_type, start_utc, end_utc, creation_utc, attrs.get("sourceName"), attrs.get("device")]
        ),
        "record_status": "active",
        "raw_type": raw_type,
        "canonical_type": canonical_tuple[0],
        "raw_value": attrs.get("value"),
        "raw_unit": attrs.get("unit"),
        "normalized_value": normalized,
        "normalized_unit": normalized_unit,
        "unit_status": unit_status,
        "category_value": category,
        "start_utc": start_utc,
        "end_utc": end_utc,
        "creation_utc": creation_utc,
        "local_datetime": local_dt,
        "local_date": local_date,
        "utc_offset_minutes": offset,
        "source_name": attrs.get("sourceName"),
        "source_version": attrs.get("sourceVersion"),
        "device": attrs.get("device"),
        "metadata_json": json.dumps({**metadata, "original_timestamps": {
            "start": attrs.get("startDate"), "end": attrs.get("endDate"),
            "creation": attrs.get("creationDate"), "preservation_version": "raw-source-times-1.0.0"}, "unit_normalization": {
            "version": UNIT_CONVERSION_VERSION, "status": unit_status,
            "conversion_id": f"{canonical_tuple[0]}:{attrs.get('unit')}->{normalized_unit}" if normalized is not None else None,
            "raw_unit": attrs.get("unit"), "normalized_unit": normalized_unit}}, ensure_ascii=False, sort_keys=True),
        "quality_flags_json": json.dumps(
            {"sleep_value": SLEEP_VALUES.get(category, category) if category else None},
            ensure_ascii=False,
        ),
        "created_at": __import__("datetime")
        .datetime.now(__import__("datetime").timezone.utc)
        .isoformat(),
    }, None


def _workout_data(attrs: dict[str, str]) -> dict[str, Any]:
    start_utc, _, _, local_date = parse_apple_datetime(attrs.get("startDate"))
    end_utc, _, _, _ = parse_apple_datetime(attrs.get("endDate"))
    distance, duration = dimensions(attrs)
    distance_unit = "m" if distance is not None else None
    return {
        "source_kind": "apple_zip",
        "source_record_id": attrs.get("uuid") or attrs.get("id"),
        "logical_key": stable_fingerprint(
            [
                attrs.get("workoutActivityType"),
                start_utc,
                end_utc,
                attrs.get("sourceName"),
                attrs.get("device"),
            ]
        ),
        "record_status": "active",
        "activity_type": attrs.get("workoutActivityType"),
        "start_utc": start_utc,
        "end_utc": end_utc,
        "local_date": local_date,
        "duration_seconds": parse_number(duration),
        "distance_value": parse_number(distance),
        "distance_unit": distance_unit,
        "energy_value": parse_number(attrs.get("totalEnergyBurned")),
        "energy_unit": attrs.get("totalEnergyBurnedUnit"),
        "source_name": attrs.get("sourceName"),
        "source_version": attrs.get("sourceVersion"),
        "device": attrs.get("device"),
        "metadata_json": json.dumps({**_metadata(attrs), "original_timestamps": {
            "start": attrs.get("startDate"), "end": attrs.get("endDate"),
            "preservation_version": "raw-source-times-1.0.0"}}, ensure_ascii=False, sort_keys=True),
        "suspected_duplicate": 0,
    }


def _iter_export(
    stream, result: ImportResult, include_cycle: bool, only_types=None, backfill_tags=()
) -> Iterator[tuple[str, dict[str, Any]]]:
    """Yield one normalized item at a time; no all-records list is kept."""
    try:
        context = etree.iterparse(
            stream,
            events=("end",),
            tag=(
                "ExportDate",
                "Record",
                "Workout",
                "ActivitySummary",
                "Correlation",
                "ClinicalRecord",
                "Electrocardiogram",
            ),
            resolve_entities=False,
            load_dtd=False,
            no_network=True,
            huge_tree=False,
        )
        for _, elem in context:
            tag = elem.tag.rsplit("}", 1)[-1] if isinstance(elem.tag, str) else ""
            if only_types is not None and tag != "ExportDate" and tag not in backfill_tags and (tag != "Record" or elem.get("type") not in only_types):
                _clear_element(elem)
                continue
            if tag == "Record" and not include_cycle and TYPE_MAP.get(elem.get("type"), (None,))[0] in CYCLE_TYPES:
                # Inspect the type alone. Do not copy the payload or metadata,
                # normalize dates, or retain a per-type inventory without consent.
                result.records_seen += 1
                result.records_skipped += 1
                result.skipped_by_reason["cycle_disabled"] = result.skipped_by_reason.get("cycle_disabled", 0) + 1
                _clear_element(elem)
                continue
            attrs = {str(k): str(v) for k, v in elem.attrib.items()}
            if tag == "ExportDate":
                result.exported_at = attrs.get("value")
            elif tag == "Record":
                result.records_seen += 1
                raw_type = attrs.get("type", "")
                if raw_type not in TYPE_MAP:
                    result.unknown_type_counts[raw_type] = (
                        result.unknown_type_counts.get(raw_type, 0) + 1
                    )
                entries = [dict(child.attrib) for child in elem
                           if isinstance(child.tag, str) and child.tag.rsplit("}", 1)[-1] == "MetadataEntry"]
                data, reason = _record_data(attrs, include_cycle, entries)
                if data is None:
                    if reason == "invalid_timestamp":
                        result.errors_count += 1
                        if len(result.error_samples) < 20:
                            result.error_samples.append(
                                f"invalid Record timestamp: {attrs.get('startDate', '')[:80]}"
                            )
                    result.records_skipped += 1
                    key = reason or "other"
                    result.skipped_by_reason[key] = result.skipped_by_reason.get(key, 0) + 1
                else:
                    date = data.get("local_date")
                    if date and (result.date_min is None or date < result.date_min):
                        result.date_min = date
                    if date and (result.date_max is None or date > result.date_max):
                        result.date_max = date
                    yield "sample", data
            elif tag == "Workout":
                result.records_seen += 1
                data = _workout_data(attrs)
                if data.get("local_date") and (
                    result.date_min is None or data["local_date"] < result.date_min
                ):
                    result.date_min = data["local_date"]
                if data.get("local_date") and (
                    result.date_max is None or data["local_date"] > result.date_max
                ):
                    result.date_max = data["local_date"]
                stats = []
                events = []
                metadata_entries = []
                for child in elem:
                    child_tag = child.tag.rsplit("}", 1)[-1] if isinstance(child.tag, str) else ""
                    c = {str(k): str(v) for k, v in child.attrib.items()}
                    entries = [dict(node.attrib) for node in child if isinstance(node.tag, str)
                               and node.tag.rsplit("}", 1)[-1] == "MetadataEntry"]
                    if entries:
                        c["MetadataEntry"] = entries
                    if child_tag == "WorkoutStatistics":
                        stats.append(
                            {
                                "raw_type": c.get("type"),
                                "start": c.get("startDate"),
                                "end": c.get("endDate"),
                                "average": parse_number(c.get("average")),
                                "minimum": parse_number(c.get("minimum")),
                                "maximum": parse_number(c.get("maximum")),
                                "sum": parse_number(c.get("sum")),
                                "raw_sum": c.get("sum"),
                                "unit": c.get("unit"),
                                "metadata": {k: v for k, v in c.items() if k not in {
                                    "type", "startDate", "endDate", "average", "minimum", "maximum", "sum", "unit"}},
                            }
                        )
                    elif child_tag == "WorkoutEvent":
                        events.append(
                            {
                                "type": c.get("type"),
                                "date": c.get("date"),
                                "duration": parse_number(c.get("duration")),
                                "metadata": c,
                            }
                        )
                    elif child_tag == "MetadataEntry":
                        metadata_entries.append(c)
                if metadata_entries:
                    metadata = json.loads(data["metadata_json"])
                    metadata["MetadataEntry"] = metadata_entries
                    data["metadata_json"] = json.dumps(metadata, ensure_ascii=False, sort_keys=True)
                data["fingerprint"] = stable_fingerprint(
                    ["apple_workout", workout_identity(data), attrs.get("totalEnergyBurned"), data["energy_unit"]]
                )
                data["statistics"] = stats
                data["events"] = events
                yield "workout", data
            elif tag == "ActivitySummary":
                result.records_seen += 1
                yield (
                    "activity_summary",
                    {
                        "date": attrs.get("dateComponents"),
                        "active_energy": parse_number(attrs.get("activeEnergyBurned")),
                        "active_energy_goal": parse_number(attrs.get("activeEnergyBurnedGoal")),
                        "exercise_minutes": parse_number(attrs.get("appleExerciseTime")),
                        "exercise_minutes_goal": parse_number(attrs.get("appleExerciseTimeGoal")),
                        "stand_hours": parse_number(attrs.get("appleStandHours")),
                        "stand_hours_goal": parse_number(attrs.get("appleStandHoursGoal")),
                        "metadata_json": json.dumps(attrs, ensure_ascii=False, sort_keys=True),
                    },
                )
            _clear_element(elem)
        del context
    except etree.XMLSyntaxError as exc:
        result.errors_count += 1
        result.error_samples.append(f"XML parse error: {str(exc)[:300]}")


def import_apple_zip(
    path: Union[str, Path],
    repo: Repository,
    *,
    include_cycle: bool = False,
    limits: Optional[ImportLimits] = None,
    skip_duplicate_file: bool = True,
) -> ImportResult:
    limits = limits or ImportLimits()
    inspection = inspect_zip(path, limits)
    history = repo.rows("""SELECT * FROM import_batch WHERE file_sha256=? AND status='completed'
                        AND source_kind='apple_zip' ORDER BY id DESC""", (inspection.sha256,)) if skip_duplicate_file else []
    existing = history[0] if history else None
    only_types = None
    backfill_tags = []
    covered = False
    workouts_covered = False
    previous = {}
    if existing:
        for batch in history:
            scope = json.loads(batch["apple_scope_json"] or "{}")
            covered |= bool(scope.get("cycle_scanned"))
            workouts_covered |= scope.get("workout_identity") == 2
            for category in ("general", "cycle"):
                if category in scope and category not in previous:
                    previous[category] = scope[category]
        previously_unknown = json.loads(existing["unknown_type_counts_json"] or "{}")
        cycle_types = {raw for raw, spec in TYPE_MAP.items() if spec[0] in CYCLE_TYPES}
        only_types = set(previously_unknown) & TYPE_MAP.keys()
        if not include_cycle:
            only_types -= cycle_types
        elif not covered:
            only_types |= cycle_types
        # A later partial-category pass may own no workout/summary rows.
        # Check every completed batch of this exact file for legacy gaps.
        if repo.one("""SELECT 1 FROM activity_summary a JOIN import_batch b ON a.import_batch_id=b.id
                    WHERE b.file_sha256=? AND b.status='completed' AND a.metadata_json='{}' LIMIT 1""", (inspection.sha256,)):
            backfill_tags.append("ActivitySummary")
        # A pre-4.25 fingerprint could collapse independently identified
        # workouts. Only a newly supplied original ZIP can recover lost rows.
        # Rescan just Workout once, never unselected health or cycle samples.
        if not workouts_covered or repo.one("""SELECT 1 FROM workout w JOIN import_batch b ON w.import_batch_id=b.id
                    WHERE b.file_sha256=? AND b.status='completed'
                    AND json_extract(w.metadata_json,'$.original_timestamps') IS NULL LIMIT 1""", (inspection.sha256,)):
            backfill_tags.append("Workout")
    cycle_total = previous.get("cycle", 0)
    counts = {"general": {"added": 0, "existing": previous.get("general", 0)},
              "cycle": {"added": 0, "existing": cycle_total if include_cycle and covered else 0,
                        "unselected": cycle_total if not include_cycle else 0},
              "unsupported": 0, "new_children": {"statistics": 0, "events": 0}}
    if existing and not only_types and not backfill_tags:
        counts["unsupported"] = sum(previously_unknown.values())
        return ImportResult(batch_id=existing["id"], status="already_imported",
                            records_seen=int(existing["records_seen"] or 0),
                            records_deduplicated=counts["general"]["existing"] + counts["cycle"]["existing"],
                            unknown_type_counts=previously_unknown, date_min=existing["date_min"],
                            date_max=existing["date_max"], exported_at=existing["exported_at"], category_counts=counts)
    batch_id = repo.create_batch(
        file_sha256=inspection.sha256,
        file_name=Path(path).name,
        file_size=inspection.file_size_bytes,
        xml_member_path=inspection.xml_member_path or "",
        source_ref=("typed_backfill_of_batch:" + str(existing["id"])) if existing and (only_types or backfill_tags) else None,
    )
    result = ImportResult(batch_id, "completed", category_counts=counts)
    if only_types is not None:
        # Keep the still-unknown type inventory so a future parser upgrade can
        # reprocess just those types from the same explicitly supplied ZIP.
        result.unknown_type_counts = {k: v for k, v in previously_unknown.items() if k not in only_types}
    try:
        with ZipFile(path) as zf, zf.open(inspection.xml_member_path) as stream:
            for kind, data in _iter_export(stream, result, include_cycle, only_types, backfill_tags):
                try:
                    category = "general"
                    energy_change = None
                    if kind == "sample":
                        if data["canonical_type"] == "body_mass_kg":
                            inserted = insert_apple_weight(repo, batch_id, data)
                        else:
                            inserted = repo.insert_sample(batch_id, data)
                        if data["canonical_type"] in CYCLE_TYPES:
                            category = "cycle"
                            repo.insert_cycle_event(batch_id, data)
                    elif kind == "workout":
                        if not repo.conn.in_transaction:
                            repo.conn.execute("BEGIN IMMEDIATE")
                        repo.conn.execute("SAVEPOINT apple_workout")
                        try:
                            workout_id, inserted, energy_change = insert_apple_workout(repo, batch_id, data)
                            added = append_children(repo, workout_id, data) if workout_id else {}
                        except BaseException:
                            repo.conn.execute("ROLLBACK TO apple_workout")
                            raise
                        finally:
                            repo.conn.execute("RELEASE apple_workout")
                        if energy_change:
                            energy = counts.setdefault("workout_energy", {"backfilled": 0, "pending": 0})
                            energy[energy_change] = energy.get(energy_change, 0) + 1
                        for child_kind, num in added.items():
                            counts["new_children"][child_kind] += num
                    elif existing and "ActivitySummary" in backfill_tags:
                        repo.conn.execute("""UPDATE activity_summary SET metadata_json=?
                                          WHERE summary_date=? AND metadata_json='{}' AND import_batch_id IN
                                          (SELECT id FROM import_batch WHERE file_sha256=? AND status='completed')""",
                                          (data["metadata_json"], data["date"], inspection.sha256))
                        inserted = False
                    else:
                        repo.insert_activity_summary(batch_id, data)
                        inserted = True
                    if not existing or category == "cycle" or kind == "sample":
                        counts[category]["added" if inserted else "existing"] += 1
                    elif kind == "workout" and inserted:
                        general = counts["general"]
                        general["added"] += 1
                        general["existing"] = max(0, general["existing"] - 1)
                    if inserted:
                        result.records_inserted += 1
                    elif energy_change:
                        result.records_updated += 1
                    else:
                        result.records_deduplicated += 1
                    if inserted and result.records_inserted % limits.batch_size == 0:
                        repo.insert_many_commit()
                except Exception as exc:
                    result.errors_count += 1
                    if len(result.error_samples) < 20:
                        result.error_samples.append(f"{kind}: {str(exc)[:300]}")
        result.status = "partial_failed" if result.errors_count else "completed"
    except Exception as exc:
        result.errors_count += 1
        result.status = "partial_failed"
        result.error_samples.append(str(exc)[:300])
    counts["unsupported"] = sum(result.unknown_type_counts.values())
    counts["cycle"]["unselected"] += result.skipped_by_reason.get("cycle_disabled", 0)
    scope = {"cycle_scanned": include_cycle, "workout_identity": 2,
             "general": sum(counts["general"].values()), "cycle": sum(counts["cycle"].values())}
    repo.finish_batch(
        batch_id,
        apple_scope_json=json.dumps(scope),
        exported_at=result.exported_at,
        status=result.status,
        records_seen=result.records_seen,
        records_inserted=result.records_inserted,
        records_deduplicated=result.records_deduplicated,
        records_updated=result.records_updated,
        records_skipped=result.records_skipped,
        errors_count=result.errors_count,
        date_min=result.date_min,
        date_max=result.date_max,
        unknown_type_counts_json=json.dumps(result.unknown_type_counts, ensure_ascii=False),
        error_samples_json=json.dumps(result.error_samples, ensure_ascii=False),
    )
    return result
