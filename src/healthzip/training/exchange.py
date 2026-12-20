"""Versioned private training exchange, preview, idempotence and source revisions.

JSON preserves the complete canonical snapshots and source audit trail. CSV has
human-editable actual-value columns and explicit JSON columns for condition and
plan snapshots. Legacy CSV follows the original importer, retaining unknown load
semantics rather than guessing from a display name.
"""

from __future__ import annotations

import csv
import hashlib
import json
from collections import Counter
from datetime import datetime
from pathlib import Path

from .exchange_history import source_bases
from .exchange_receipts import (
    _id,
    _import_record,
    _matches_local,
    _Revision,
    _Sources,
    record_legacy,
)
from .ontology import validate_scoped_goals
from .semantics import TrainingError, json_text, timestamp
from .service import TrainingService

ACTUAL_FIELDS = (
    "completion_state",
    "set_type",
    "load_value",
    "load_unit",
    "reps",
    "rir",
    "rir_qualifier",
    "rpe",
    "rpe_scale",
    "duration_s",
    "distance_m",
    "body_mass_kg",
    "added_load_kg",
    "assistance_value",
    "stop_reason",
    "started_at",
    "ended_at",
    "rest_recorded_s",
    "rest_recorded_method",
    "pain_flag",
    "quality_note",
    "quality_status",
    "notes",
    "relation_kind",
    "relation_group_id",
    "parent_set_uuid",
    "reference_set",
    "set_number",
)


def _payload(row):
    return {
        "actual": {key: row.get(key) for key in ACTUAL_FIELDS},
        "condition": row.get("condition") or json.loads(row.get("condition_json") or "{}"),
        "planned": row.get("planned") or json.loads(row.get("planned_json") or "{}"),
        "deleted_at": row.get("deleted_at"),
    }


def export_bundle(repo, session_ids=None, *, user_id="local") -> dict:
    svc = TrainingService(repo, user_id=user_id)
    # Session rows, event edges and definitions must be from one SQLite snapshot.
    with repo.transaction():
        return _export_snapshot(svc, session_ids)


def _export_snapshot(svc, session_ids):
    chosen = (
        [svc.get_session(identity) for identity in session_ids]
        if session_ids
        else [svc.get_session(x["id"]) for x in svc.list_sessions(include_deleted=True)]
    )
    events = svc.audit_events()
    definitions, equipment = {}, {}
    canonical, legacy = [], []
    for session in chosen:
        if not session.get("session_uuid"):
            legacy.append({"session": session, "sets": session["sets"]})
            continue
        event = next(
            (
                x
                for x in events
                if x["action"] == "start_session" and x["entity_id"] == session["session_uuid"]
            ),
            None,
        )
        original = (event or {}).get("after") or {}
        frozen = original.get("plan_snapshot") or {}
        session["plan_slots"] = frozen.get("client_plan_slots") or [
            {
                "set_uuid": row["set_uuid"],
                "session_exercise_id": row["session_exercise_id"],
                "exercise_id": row["catalog_id"],
                "targets": row.get("planned") or {},
            }
            for row in original.get("sets", [])
        ]
        for instance in session["exercises"]:
            definition = instance["exercise"]
            definitions[(definition["exercise_id"], definition["definition_version"])] = definition
            machine = instance["condition"].get("equipment_instance_id")
            if machine:
                equipment[machine] = svc.get_equipment(machine)
        canonical.append(session)
    identities = {str(x["session_uuid"]) for x in canonical}
    identities.update(row["set_uuid"] for s in canonical for row in s["sets"])
    identities.update(i["id"] for s in canonical for i in s["exercises"])
    return {
        "schema_version": "1.3.0",
        "format": "healthzip.training.bundle",
        "exported_at": timestamp(),
        "contains_private_training_data": True,
        "exercise_definitions": list(definitions.values()),
        "equipment": list(equipment.values()),
        "sessions": canonical,
        "legacy_sessions": legacy,
        "legacy_unassigned_sets": [
            dict(row)
            for row in svc.conn.execute(
                "SELECT * FROM strength_set WHERE session_id IS NULL AND user_id=?", (svc.user_id,)
            )
        ]
        if not session_ids
        else [],
        "source_events": [x for x in events if x["entity_id"] in identities],
    }


def export_training(repo, path, *, session_ids=None, format=None) -> Path:
    path = Path(path)
    fmt = format or path.suffix.lstrip(".").lower()
    bundle = export_bundle(repo, session_ids)
    path.parent.mkdir(parents=True, exist_ok=True)
    if fmt == "json":
        path.write_text(json.dumps(bundle, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    elif fmt == "csv":
        # CSV has no audit trail. Carry only per-revision fingerprints of
        # superseded values, never the historical notes or deleted actuals.
        bases = _source_bases(TrainingService(repo), bundle["source_events"])
        fields = [
            "schema_version",
            "session_json",
            "instance_json",
            "exercise_definition_json",
            "equipment_json",
            "set_uuid",
            "source_revision",
            "available_at",
            "planned_json",
            "deleted_at",
            "reference_declared_at",
            "source_bases_json",
            *ACTUAL_FIELDS,
        ]
        defs = {
            (x["exercise_id"], x["definition_version"]): x for x in bundle["exercise_definitions"]
        }
        machines = {x["id"]: x for x in bundle["equipment"]}
        with path.open("w", encoding="utf-8-sig", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=fields)
            writer.writeheader()
            for session in bundle["sessions"]:
                meta = {
                    k: v for k, v in session.items() if k not in {"sets", "exercises", "rest_timer"}
                }
                meta["source_bases"] = bases.get("session:" + session["session_uuid"], {})
                if not session["exercises"]:
                    writer.writerow({"schema_version": "1.3.0", "session_json": json_text(meta)})
                for instance in session["exercises"]:
                    ins = {k: v for k, v in instance.items() if k not in {"sets", "exercise"}}
                    ins["source_bases"] = bases.get("exercise:" + instance["id"], {})
                    definition = defs[(instance["catalog_id"], instance["definition_version"])]
                    machine = machines.get(instance["condition"].get("equipment_instance_id"))
                    for row in instance["sets"] or [{}]:
                        writer.writerow(
                            {
                                "schema_version": "1.3.0",
                                "session_json": json_text(meta),
                                "instance_json": json_text(ins),
                                "exercise_definition_json": json_text(definition),
                                "equipment_json": json_text(machine),
                                "set_uuid": row.get("set_uuid"),
                                "source_revision": row.get("revision"),
                                "source_bases_json": json_text(bases.get(row.get("set_uuid"), {})),
                                "available_at": row.get("available_at"),
                                "planned_json": json_text(row.get("planned") or {}),
                                "deleted_at": row.get("deleted_at"),
                                "reference_declared_at": row.get("reference_declared_at"),
                                **{key: row.get(key) for key in ACTUAL_FIELDS},
                            }
                        )
        if bundle["legacy_sessions"] or bundle["legacy_unassigned_sets"]:
            # A sidecar retains legacy rows that have no v1.3 instance mapping.
            path.with_suffix(path.suffix + ".legacy.json").write_text(
                json.dumps(
                    {**bundle, "sessions": [], "source_events": []}, ensure_ascii=False, indent=2
                )
                + "\n"
            )
    else:
        raise TrainingError("支持 json 或 csv 导出")
    return path


def _read(path):
    try:
        data = _read_document(path)
        for key in (
            "sessions",
            "equipment",
            "exercise_definitions",
            "legacy_sessions",
            "legacy_unassigned_sets",
            "source_events",
        ):
            values = data.get(key, [])
            if not isinstance(values, list) or any(not isinstance(row, dict) for row in values):
                raise TrainingError(f"{key} 必须是对象列表")
        def check_legacy(rows):
            if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
                raise TrainingError("旧格式训练组必须是对象列表")
            if any(row.get(key) is not None for row in rows
                   for key in ("set_uuid", "session_exercise_id", "parent_set_uuid", "session_uuid")):
                raise TrainingError("旧格式记录不能包含有版本的场次、动作或组引用，请使用完整训练交换文件")

        check_legacy(data.get("legacy_unassigned_sets", []))
        for item in data.get("legacy_sessions", []):
            if not isinstance(item.get("session"), dict) or item["session"].get("session_uuid") is not None:
                raise TrainingError("旧格式场次不能作为有版本的训练导入")
            check_legacy(item.get("sets", []))
        for session in data.get("sessions", []):
            if (not isinstance(session.get("session_uuid"), str) or not session["session_uuid"]
                    or not isinstance(session.get("exercises", []), list)):
                raise TrainingError("训练会话缺少 UUID 或动作列表")
            for instance in session.get("exercises", []):
                if not isinstance(instance, dict) or not isinstance(instance.get("sets", []), list):
                    raise TrainingError("训练动作/组列表结构无效")
                if any(
                    not isinstance(row, dict) or not row.get("set_uuid")
                    for row in instance.get("sets", [])
                ):
                    raise TrainingError("训练组缺少稳定 UUID")
        return data
    except (
        KeyError,
        TypeError,
        AttributeError,
        IndexError,
        json.JSONDecodeError,
        csv.Error,
    ) as exc:
        raise TrainingError("训练文件字段或结构无效: " + str(exc)) from exc


def _read_document(path):
    path = Path(path)
    if path.suffix.lower() == ".json":
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        if data.get("schema_version") != "1.3.0":
            raise TrainingError("不支持此训练交换 schema_version")
        if data.get("format") == "healthzip.training.bundle":
            return data
        if "session" in data:  # compatibility with the original v1.3 single-session export
            session = data["session"]
            return {
                "schema_version": "1.3.0",
                "sessions": [session],
                "exercise_definitions": [i["exercise"] for i in session.get("exercises", [])],
                "equipment": data.get("equipment", []),
                "legacy_sessions": [],
                "source_events": data.get("events", []),
            }
        raise TrainingError("不是 HealthZIP 训练交换文件")
    if path.suffix.lower() != ".csv":
        raise TrainingError("请选择 JSON 或 CSV 文件")
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        if not reader.fieldnames or "schema_version" not in reader.fieldnames:
            return {"legacy_csv": True, "rows": list(reader), "columns": reader.fieldnames or []}
        sessions, definitions, machines = {}, {}, {}
        for index, record in enumerate(reader, 2):
            if record["schema_version"] != "1.3.0":
                raise TrainingError(f"第{index}行版本不受支持")
            meta = json.loads(record["session_json"])
            # Keep incompatible parent snapshots separate so the importer
            # can reject the ambiguous session without discarding other sessions.
            session = sessions.setdefault(json_text(meta), {**meta, "exercises": [], "sets": []})
            if not record["instance_json"]:
                continue
            instance = json.loads(record["instance_json"])
            definition = json.loads(record["exercise_definition_json"])
            machine = json.loads(record["equipment_json"] or "null")
            definitions[(definition["exercise_id"], definition["definition_version"])] = definition
            if machine:
                machines[machine["id"]] = machine
            current = next((x for x in session["exercises"] if x["id"] == instance["id"]), None)
            if current is None:
                current = {**instance, "exercise": definition, "sets": []}
                session["exercises"].append(current)
            elif any(current.get(k) != v for k, v in instance.items()) or current["exercise"] != definition:
                raise TrainingError("同一动作实例在文件内有多个版本，请核对后再导入")
            if not record["set_uuid"]:
                continue
            actual = {key: record.get(key) or None for key in ACTUAL_FIELDS}
            for key in ("reference_set", "pain_flag"):
                if actual[key] is not None:
                    text = str(actual[key]).lower()
                    if text not in {"true", "false", "1", "0"}:
                        raise TrainingError(f"第{index}行 {key} 必须明确布尔或空")
                    actual[key] = text in {"true", "1"}
            row = {
                **actual,
                "set_uuid": record["set_uuid"],
                "revision": int(record["source_revision"]) if record.get("source_revision") else None,
                "source_bases": json.loads(record.get("source_bases_json") or "{}"),
                "available_at": record.get("available_at") or None,
                "planned": json.loads(record["planned_json"] or "{}"),
                "condition": instance["condition"],
                "deleted_at": record.get("deleted_at") or None,
                "reference_declared_at": record.get("reference_declared_at") or None,
            }
            current["sets"].append(row)
            session["sets"].append(row)
        return {
            "schema_version": "1.3.0",
            "sessions": list(sessions.values()),
            "exercise_definitions": list(definitions.values()),
            "equipment": list(machines.values()),
            "legacy_sessions": [],
            "source_events": [],
        }


def preview_import(path) -> dict:
    data = _read(path)
    file_hash = hashlib.sha256(Path(path).read_bytes()).hexdigest()
    if data.get("legacy_csv"):
        return {
            "format": "legacy_csv",
            "sha256": file_hash,
            "rows": len(data["rows"]),
            "columns": data["columns"],
            "load_basis": "unknown",
            "catalog_mapping": "unmapped",
            "limitations": ["旧格式保留原始动作名和 weight_kg；不猜单边/总重/器械实例。"],
        }
    records = [
        row
        for s in data.get("sessions", [])
        for i in s.get("exercises", [])
        for row in i.get("sets", [])
    ]
    return {
        "format": "healthzip.training.bundle",
        "schema_version": "1.3.0",
        "sha256": file_hash,
        "sample_rows": [
            {
                "set_uuid": r.get("set_uuid"),
                "load_value": r.get("load_value"),
                "load_unit": r.get("load_unit"),
                "load_basis": _payload(r)["condition"].get("load_basis", "unknown"),
                "reps": r.get("reps"),
                "completion_state": r.get("completion_state"),
            }
            for r in records[:20]
        ],
        "sessions": len(data.get("sessions", [])),
        "sets": len(records),
        "legacy_sessions": len(data.get("legacy_sessions", [])),
        "legacy_unassigned_sets": len(data.get("legacy_unassigned_sets", [])),
        "load_bases": sorted(
            {(_payload(r)["condition"].get("load_basis") or "unknown") for r in records}
        ),
        "unknown_conditions": sum(
            not _payload(r)["condition"].get("condition_key") for r in records
        ),
        "identity_policy": "UUID + source revision, never name-only merge",
        "columns": list(ACTUAL_FIELDS),
        "limitations": [
            "导入时刻是本机 available_at；源端时间及审计原文单独保留，不回填未来可用性。",
            "外部参考组声明保留原文；缺本机可验证预声明事件时不冒充已验证参考组。",
        ],
    }


def _catalog(svc, data):
    for definition in data.get("exercise_definitions", []):
        eid, version = definition["exercise_id"], int(definition["definition_version"])
        try:
            current = svc.get_exercise(eid, version)
            if any(
                current.get(k) != definition.get(k)
                for k in ("recording_mode", "equipment_type", "default_load_basis")
            ):
                raise TrainingError("动作身份/版本冲突，不能覆盖测量含义: " + eid)
        except TrainingError as exc:
            if str(exc) != "找不到此动作":
                raise
            if eid.startswith("psa.ex."):
                raise TrainingError("未知公共种子版本，需先核查目录升级: " + eid) from exc
            public_source = definition.get("source", {}).get(
                "provider"
            ) == "wger" and eid.startswith("catalog.wger.")
            copied = {
                **definition,
                "owner_id": "public" if public_source else svc.user_id,
                "custom": not public_source,
                "import_origin": "external_public_definition_unverified"
                if public_source
                else "private_exchange",
                "scientific_review": {"status": "unreviewed", "source_ids": []},
                "muscle_participation_proposals": [],
                "reviewed_anatomy": None,
            }
            svc.conn.execute(
                "INSERT INTO exercise_catalog(exercise_id,definition_version,owner_id,name,definition_json,custom,active,created_at) VALUES(?,?,?,?,?,?,1,?)",
                (
                    eid,
                    version,
                    copied["owner_id"],
                    definition.get("name_zh") or definition.get("name") or eid,
                    json_text(copied),
                    int(copied["custom"]),
                    timestamp(),
                ),
            )
    for machine in data.get("equipment", []):
        current = svc.conn.execute(
            "SELECT * FROM equipment_instance WHERE id=?", (machine["id"],)
        ).fetchone()
        config = machine.get("configuration") or json.loads(
            machine.get("configuration_json") or "{}"
        )
        if current:
            if (
                current["user_id"] != svc.user_id
                or current["equipment_type"] != machine["equipment_type"]
                or json.loads(current["configuration_json"]) != config
            ):
                raise TrainingError("器械实例身份冲突，需人工选择正确实例")
        else:
            svc.create_equipment(
                machine["label"],
                machine["equipment_type"],
                config,
                equipment_id=machine["id"],
                event_id=_id("equipment", machine["id"]),
            )


def _apply_source_revision(svc, source_uuid, payload, *, base_revision, event_id=None):
    """One conflict decision covers values, targets and the source tombstone."""
    local = svc.get_set(source_uuid)
    event_id = event_id or _id("source-revision", source_uuid, timestamp())

    def apply(old, eid, now):
        current = old
        if current.get("deleted_at"):
            deletion = next(
                (
                    e
                    for e in reversed(svc.audit_events(source_uuid))
                    if e["action"] == "delete_set" and e["status"] == "applied"
                ),
                None,
            )
            if deletion is None:
                raise TrainingError("缺少可核查的删除事件，不能自动恢复此组")
            current = svc.undo_event(
                deletion["event_id"],
                base_revision=current["revision"],
                event_id=_id(eid, "restore"),
            )
        incoming_condition = payload["condition"]
        if current["condition"].get("reviewed_anatomy_snapshot") != incoming_condition.get(
            "reviewed_anatomy_snapshot"
        ):
            raise TrainingError("历史组的肌肉关系审核快照不可通过来源修订追溯替换")
        if current["condition"] != incoming_condition:
            raise TrainingError("单组修订不能更改整项动作的测量条件，请核对完整场次")
        if current.get("planned", {}) != payload.get("planned", {}):
            current = svc.update_set_target(
                source_uuid,
                payload.get("planned", {}),
                base_revision=current["revision"],
                event_id=_id(eid, "targets"),
            )
        current = svc.edit_set(
            source_uuid,
            payload["actual"],
            base_revision=current["revision"],
            event_id=_id(eid, "actual"),
        )
        if payload.get("deleted_at"):
            current = svc.delete_set(
                source_uuid,
                base_revision=current["revision"],
                event_id=_id(eid, "delete"),
            )
        return current

    return svc._mutate(
        "import_set_revision",
        "set",
        source_uuid,
        payload,
        apply,
        event_id=event_id,
        base_revision=base_revision,
        before=lambda: svc.get_set(local["set_uuid"]),
    )


def _import_legacy_rows(svc, rows, session_id, source_name):
    """Keep fingerprints and unknown semantics without inventing a session."""
    columns = {row[1] for row in svc.conn.execute("PRAGMA table_info(strength_set)")}
    inserted = 0
    for row in rows:
        values = {
            k: v for k, v in row.items() if k in columns - {"id", "session_id", "import_batch_id"}
        }
        values.update(session_id=session_id, import_batch_id=None, user_id=svc.user_id)
        if not isinstance(values.get("fingerprint"), str) or not values["fingerprint"]:
            raise TrainingError("旧格式记录缺少来源指纹")
        inserted += svc.repo.insert_legacy_exchange_set(session_id, values)
        record_legacy(svc, source_name, row)
    return inserted


def _import_instance(svc, session, instance, source_name):
    identity = instance["id"]
    condition = instance.get("condition") or json.loads(instance["condition_json"])
    planned = instance.get("planned") or json.loads(instance.get("planned_json") or "{}")
    definition = instance.get("definition_snapshot") or instance.get("exercise")
    anatomy = condition.get("reviewed_anatomy_snapshot")
    if anatomy is not None:
        from .anatomy import freeze_mapping

        for row in instance.get("sets", []):
            if not row.get("available_at"):
                raise TrainingError("历史肌肉关系缺少原组可见时间")
            freeze_mapping(anatomy, instance["catalog_id"], instance["definition_version"],
                           row["available_at"], preserve_time=True, condition=condition)

    def apply(current, event_id, now):
        # Preserve the plan and append a local availability event without
        # reopening an ended session or claiming its source-time visibility.
        svc._insert_exercise(
            session["id"], identity, instance["catalog_id"], condition, planned,
            instance.get("position", 0), instance["definition_version"],
            instance.get("replaced_from_exercise_id"), instance.get("replacement_reason"),
            exercise_snapshot=definition, bound_at=now, preserve_anatomy_time=True,
            replaced_by_instance_id=instance.get("replaced_by_instance_id"),
            deleted_at=instance.get("deleted_at"),
        )
        return svc.get_session_exercise(identity)

    return svc._mutate("import_exercise", "session_exercise", identity,
                       {"source": source_name, "condition": condition, "planned": planned}, apply,
                       event_id=_id(source_name, "exercise", identity))


def _include_native(bases, svc, session):
    # Two devices may start from the same backup, without a previous export.
    # Compare against the receiver's own events before assuming inheritance.
    entities = [session["session_uuid"], *(i["id"] for i in session["exercises"]),
                *(r["set_uuid"] for r in session["sets"])]
    local = _source_bases(svc, [event for uid in entities for event in svc.audit_events(uid)])
    bases.observe("session:" + session["session_uuid"], session, _session_values(session), local)
    for instance in session["exercises"]:
        bases.observe("exercise:" + instance["id"], instance, _exercise_values(instance), local)
        for row in instance["sets"]:
            bases.observe(row["set_uuid"], row, _row_payload(svc, row), local)


def _row_payload(svc, row):
    value = _payload(row)
    actual = svc._actual(value["actual"], value["condition"], value["planned"])
    actual.pop("weight_kg", None)
    # SQLite emits 0/1 for booleans, the CSV reader emits Python bool.
    for flag in ("pain_flag", "reference_set"):
        if actual.get(flag) is not None:
            actual[flag] = int(actual[flag])
    value["actual"] = actual
    return value


def _source_bases(svc, events):
    return source_bases(events, session_payload=_session_values, exercise_payload=_exercise_values,
                        set_payload=lambda row: _row_payload(svc, row))


def _compare_set(svc, current, incoming):
    """A deletion may hide a known row, never silently replace its contents too."""
    def contents(payload):
        actual = {k: v for k, v in payload["actual"].items() if k != "reference_set"}
        return actual, payload["condition"], payload["planned"]

    same = contents(_row_payload(svc, current)) == contents(incoming)
    before, after = bool(current["deleted_at"]), bool(incoming["deleted_at"])
    return same and before == after, after and not before and not same


def _import_set(svc, instance, row, name, events, result, bases, exercise_revision, *,
                reviewed, before_condition=None):
    uid = row["set_uuid"]
    payload = _row_payload(svc, row)
    if payload["condition"] != instance["condition"]:
        raise TrainingError("原组条件与动作实例不同，请核对来源快照")
    cursor = _Revision(svc, name, uid, row, payload, bases)
    local = svc.conn.execute(
        "SELECT * FROM strength_set WHERE set_uuid=? AND user_id=?", (uid, svc.user_id)
    ).fetchone()
    if local and local["session_exercise_id"] != instance["id"]:
        raise TrainingError("原组与目标动作实例不一致")
    if cursor.state in {"older", "retry", "pending"}:
        result["conflicted" if cursor.state == "pending" else "duplicate"] += 1
        return
    cursor.raw["source_events"] = events
    actual = dict(payload["actual"])
    actual.pop("reference_set", None)  # source declarations stay private to raw_json
    actual.update(source_method="import", source_record_id=uid)
    if not local:
        if cursor.previous:
            raise TrainingError("来源原组缺少本机基线，请核对备份")
        changed = svc.add_set(
            instance["id"], actual, payload["planned"], set_id=uid,
            event_id=cursor.event_id, allow_completed_session=True,
            expected_exercise_revision=exercise_revision,
        )
        result["new"] += 1
        if payload["deleted_at"]:
            changed = svc.delete_set(uid, base_revision=changed["revision"],
                                     event_id=_id(cursor.event_id, "delete"))
            result["deleted"] += 1
    else:
        local = svc.get_set(uid)
        equivalent, replacing = _compare_set(svc, local, payload)
        aligned = not cursor.previous or _matches_local(svc, before_condition or local, cursor.base)
        if aligned and cursor.state != "collision" and equivalent:
            result["duplicate"] += 1
            # Equality of current values cannot transfer authority to a fork.
            if not cursor.previous or not cursor.permits_replacement():
                return
            changed = local
        else:
            # Unknown ancestry, equal-version collisions and unresolved forks
            # must produce an explicit decision even if a local value matches.
            base = local["revision"] if aligned and cursor.previous else cursor.base
            if reviewed:
                # The whole session, including these exact child revisions,
                # was explicitly compared under the decision transaction.
                base = local["revision"]
            elif replacing or not cursor.permits_replacement():
                base = 0
            changed = _apply_source_revision(
                svc, uid, {**payload, "actual": actual, "deleted_at": row.get("deleted_at")},
                base_revision=base, event_id=cursor.event_id,
            )
            if changed.get("status") == "conflicted":
                result["conflicted"] += 1
            else:
                result["updated"] += 1
                result["deleted"] += int(bool(payload["deleted_at"] and not local["deleted_at"]))
                result["restored"] += int(bool(local["deleted_at"] and not payload["deleted_at"]))
    cursor.save(changed)


_SESSION_FIELDS = ("name", "notes", "session_status", "started_at", "ended_at", "session_rpe",
                   "session_rpe_scale", "session_rpe_collected_at", "duration_seconds",
                   "duration_protocol", "feedback", "deleted_at")


def _session_values(row):
    return {**{key: row.get(key) for key in _SESSION_FIELDS}, "feedback": row.get("feedback") or {}}


def _exercise_values(instance):
    fields = ("catalog_id", "definition_version", "condition", "planned", "position",
              "replaced_from_exercise_id", "replaced_by_instance_id", "replacement_reason", "deleted_at")
    return {key: instance.get(key) for key in fields}


def _divergent_children(svc, name, current, exported, bases):
    """A tombstone must cover the applied snapshot *before* this import.

    A higher source revision by itself cannot prove ancestry across restored
    backups. Compare both revisions and the canonical payload, never treating
    the local revision as the source version.
    """
    local = {r["set_uuid"]: r for r in current["sets"]}
    local.update({"exercise:" + i["id"]: i for i in current["exercises"]})
    divergent = set()

    def check(key, incoming, payload, owner=None):
        row = local.pop(key, None)
        if row is None or row.get("session_exercise_id") != owner or row.get("conflicted"):
            divergent.add(key)
            return
        cursor = _Revision(svc, name, key, incoming, payload, bases)
        if (not cursor.previous or cursor.revision is None
                or cursor.revision != cursor.seen or cursor.seen != cursor.applied
                or cursor.digest != cursor.previous["payload_hash"]
                or cursor.tip != cursor.sync.get("applied_tip")
                or cursor.sync.get("decision") in {"pending", "keep_current"}
                or not _matches_local(svc, row, cursor.base)):
            divergent.add(key)

    for instance in exported["exercises"]:
        check("exercise:" + instance["id"], instance, _exercise_values(instance))
        for row in instance["sets"]:
            check(row["set_uuid"], row, _row_payload(svc, row), instance["id"])
    return sorted(divergent.union(local))


def _apply_session_revision(svc, sid, payload, event_id):
    current = svc._session(sid)
    incoming = payload["fields"]
    if current.get("deleted_at") and not incoming["deleted_at"]:
        tombstone = svc.conn.execute(
            "SELECT event_id FROM training_event WHERE user_id=? AND entity_type='session' "
            "AND entity_id=? AND action='delete_session' AND status='applied' ORDER BY rowid DESC LIMIT 1",
            (svc.user_id, sid),
        ).fetchone()
        if not tombstone:
            raise TrainingError("缺少整场删除事件，请核对历史记录")
        current = svc.undo_event(tombstone["event_id"], base_revision=current["revision"],
                                 event_id=_id(event_id, "restore"))
    values = _session_values(current)
    changes = {key: value for key, value in incoming.items()
               if key != "deleted_at" and values[key] != value}
    if changes:
        current = svc.update_session(sid, changes, base_revision=current["revision"],
                                     event_id=_id(event_id, "feedback"))
    if incoming["deleted_at"] and not current.get("deleted_at"):
        current = svc.delete_session(
            sid, base_revision=current["revision"],
            expected_children=payload.get("child_digest", svc.child_digest(current["id"])),
            event_id=_id(event_id, "delete"),
        )
    if proposal := payload.get("source_structure"):
        _apply_structure(svc, current, proposal)
        key = "session:" + sid
        cursor = _Revision(svc, proposal["source"], key, proposal["session"], incoming,
                           _Sources(proposal["bases"]))
        cursor.save(current)
    return current


def _import_parent(svc, cursor, exported, existing, result, bases):
    if cursor.state in {"older", "retry", "pending"}:
        result["conflicted"] += int(cursor.state == "pending")
        return False
    sid = exported["session_uuid"]
    current = svc.get_session(sid)
    incoming = _session_values(exported)
    deleting = bool(incoming["deleted_at"] and not current.get("deleted_at"))
    restoring = bool(current.get("deleted_at") and not incoming["deleted_at"])
    if deleting and svc.conn.execute(
        "SELECT 1 FROM training_conflict WHERE user_id=? AND entity_type='session' "
        "AND entity_id=? AND resolved_by_event_id IS NULL", (svc.user_id, sid),
    ).fetchone():
        raise TrainingError("此训练有未解决的场次冲突，未删除。请先核对后重新导入")
    divergent = _divergent_children(svc, cursor.name, current, exported, bases) if deleting and existing else []
    payload = {"fields": incoming, "divergent_children": divergent}
    aligned = not existing or (
        (not cursor.previous and _session_values(current) == incoming)
        or cursor.base == current["revision"]
    )
    replacing = _session_values(current) != incoming
    authorized = cursor.permits_replacement()
    if aligned and not replacing and cursor.state != "collision" and (
        not authorized or (existing and not cursor.previous)
    ):
        return False
    if divergent or not aligned or not authorized:
        payload["child_digest"] = svc.child_digest(current["id"])
        changed = svc._mutate(
            "import_session_revision", "session", sid, payload,
            None, before=lambda: svc._session(sid), base_revision=0, event_id=cursor.event_id,
        )
        result["conflicted"] += 1
    else:
        changed = _apply_session_revision(svc, sid, payload, cursor.event_id)
        result["sessions_deleted"] += int(deleting)
        result["sessions_restored"] += int(restoring)
    cursor.save(changed)
    return changed.get("status") != "conflicted"


def _exercise_cursor(svc, name, instance, bases):
    key = "exercise:" + instance["id"]
    values = _exercise_values(instance)
    return _Revision(svc, name, key, {**values, "revision": instance.get("revision"),
                                      "source_bases": instance.get("source_bases")}, values, bases)


def _validate_structure(exported, bases):
    """Check the whole identity graph before importing any of its children."""
    instances = {i["id"]: i for i in exported["exercises"]}
    if len(instances) != len(exported["exercises"]):
        raise TrainingError("同一场次的动作实例重复，本场未导入")
    seen, targets = set(), set()
    left, right = (datetime.fromisoformat(exported[k]) if exported.get(k) else None
                   for k in ("started_at", "ended_at"))

    def check_owner(key, row, owner):
        history = bases.edges(key, row)
        if (isinstance(history, dict) and history.get("owner") not in (None, owner)
                or row.get("session_id", exported.get("id")) != exported.get("id")):
            raise TrainingError("来源记录与动作或场次归属不符，本场未导入")

    for uid, instance in instances.items():
        if not isinstance(uid, str) or not uid or type(instance.get("position")) is not int:
            raise TrainingError("动作实例缺少编号或顺序，本场未导入")
        check_owner("exercise:" + uid, instance, exported["session_uuid"])
        target = instance.get("replaced_by_instance_id")
        if target is not None:
            successor = instances.get(target)
            if (not successor or target in targets or target == uid
                    or successor.get("replaced_from_exercise_id") != instance["catalog_id"]):
                raise TrainingError("动作替换关系不完整，本场未导入")
            targets.add(target)
        for row in instance["sets"]:
            key = row["set_uuid"]
            if (not isinstance(key, str) or key.startswith(("session:", "exercise:", "legacy:"))
                    or key in seen or row.get("session_exercise_id", uid) != uid):
                raise TrainingError("原组身份重复或与动作归属不一致，本场未导入")
            check_owner(key, row, uid)
            if right and not row.get("deleted_at"):
                TrainingService._check_set_interval(row.get("started_at"), row.get("ended_at"), left, right)
            seen.add(key)
    # Each successor has at most one predecessor. Visit all paths from roots.
    visited = set()
    for uid in instances.keys() - targets:
        while uid is not None:
            visited.add(uid)
            uid = instances[uid].get("replaced_by_instance_id")
    if len(visited) != len(instances):
        raise TrainingError("动作替换关系成环，本场未导入")


def _inherits(cursor, current):
    if current is None:
        return not cursor.previous and cursor.verified
    if not cursor.previous or not _matches_local(cursor.svc, current, cursor.base):
        return False
    if cursor.state == "retry":
        return cursor.verified and cursor.tip == cursor.sync.get("applied_tip")
    return cursor.state in {"changed", "advanced"} and cursor.permits_replacement()


def _review_structure(svc, session, exported, parent, bases, catalog, result):
    """Plan an entire graph edit against the *pre-import* ledger under the writer lock.

    Standalone changes to an existing set keep their normal per-record review.
    Mixed changes to order/replacement and performance are one reviewable unit.
    """
    local = {i["id"]: i for i in session["exercises"]}
    rows = {r["set_uuid"]: r for r in session["sets"]}
    incoming = {i["id"]: i for i in exported["exercises"]}
    cursors = {uid: _exercise_cursor(svc, parent.name, i, bases) for uid, i in incoming.items()}
    changes = [uid for uid, c in cursors.items() if uid not in local or (
        c.state != "older" and _exercise_values(incoming[uid]) != _exercise_values(local[uid])
    )]
    additions = [r for i in incoming.values() for r in i["sets"] if r["set_uuid"] not in rows]
    if not changes and not additions:
        return False
    if session.get("deleted_at"):
        raise TrainingError("训练已删除，不能同时更改动作或新增组。本场未导入")
    needs_review = not _inherits(parent, session)
    identities = [parent.tip]
    evidence = {parent.key: bases.edges(parent.key, exported)}
    for uid, cursor in cursors.items():
        instance = incoming[uid]
        identities.append((uid, cursor.tip))
        evidence[cursor.key] = bases.edges(cursor.key, instance)
        needs_review |= not _inherits(cursor, local.get(uid))
        for row in instance["sets"]:
            key = row["set_uuid"]
            evidence[key] = bases.edges(key, row)
            payload = _row_payload(svc, row)
            item = _Revision(svc, parent.name, key, row, payload, bases)
            identities.append((key, item.tip))
            needs_review |= not _inherits(item, rows.get(key))
            if key in rows and payload["deleted_at"]:
                _, replacing = _compare_set(svc, rows[key], payload)
                needs_review |= replacing
    if changes and (local.keys() - incoming.keys() or rows.keys() - evidence.keys()):
        needs_review = True
    if not needs_review:
        svc._check_session_conflicts(session)
        return False
    # An unresolved bundle is frozen in the existing session conflict queue.
    # Retrying another transport or encoding must reach the same decision.
    sid = exported["session_uuid"]
    event_id = _id("structure", sid, parent.tip, sorted(identities[1:]))
    prior = svc.conn.execute(
        "SELECT resolved_by_event_id FROM training_conflict WHERE user_id=? AND event_id=?",
        (svc.user_id, event_id),
    ).fetchone()
    if prior and prior[0]:
        result["duplicate"] += len(identities) - len(incoming) - 1
        return True
    if not prior:
        proposal = {"fields": _session_values(exported), "child_digest": session["child_digest"],
                    "source_structure": {"session": exported, "bases": evidence,
                                         "catalog": catalog, "source": parent.name}}
        svc._mutate("import_session_revision", "session", sid, proposal, None,
                    before=lambda: {k: v for k, v in session.items() if k != "child_digest"},
                    base_revision=0, event_id=event_id)
    result["invalid"] += 1
    result["conflicted"] += 1
    result["errors"].append({"session_uuid": sid, "reason":
        "来源历史不完整、两端出现分叉或组内容与删除同时变化。本场未导入，请在场次冲突中核对整场记录。"})
    return True


def _apply_structure(svc, current, proposal):
    """Apply only the graph frozen at review, under the validated parent and child revisions."""
    svc._check_session_conflicts(current)
    exported = proposal["session"]
    bases = _Sources(proposal["bases"])
    _validate_structure(exported, bases)
    _catalog(svc, proposal["catalog"])
    session = svc.get_session(current["session_uuid"])
    result = Counter()
    _import_children(svc, session, exported, proposal["source"], bases, {}, result,
                     reviewed=True)
    if result["conflicted"]:
        raise TrainingError("原组还存在其他改动，未覆盖实绩。请保留本机记录，核对来源后再导入")


def _import_children(svc, session, exported, name, bases, events, result, *, reviewed=False):
    revisions = []
    for instance in exported["exercises"]:
        uid = instance["id"]
        cursor = _exercise_cursor(svc, name, instance, bases)
        local = svc.conn.execute(
            "SELECT session_id FROM training_session_exercise WHERE id=? AND user_id=?",
            (uid, svc.user_id),
        ).fetchone()
        if not local:
            if session.get("deleted_at") or cursor.previous:
                raise TrainingError("所属训练已删除或动作缺少本机基线，本场未导入")
            # A replacement closes the old action. Load its actual sets first
            # while the session transaction is still invisible to other readers.
            current = _import_instance(svc, session, {**instance, "replaced_by_instance_id": None},
                                       cursor.name)
        else:
            if local["session_id"] != session["id"]:
                raise TrainingError("导入动作身份与已有场次不一致")
            current = svc.get_session_exercise(uid)
        baseline = current
        before_condition = {}
        if (current["condition"] != instance["condition"]
                and cursor.state not in {"older", "retry"}):
            # Condition edits affect every active draft. Validate the entire
            # old graph first, then compare set receipts to that same baseline.
            before_condition = {r["set_uuid"]: r for r in current["sets"] if not r.get("deleted_at")}
            if (not local or not _inherits(cursor, current)
                    or before_condition.keys() - {r["set_uuid"] for r in instance["sets"]}):
                raise TrainingError("不能更换缺少完整前态的动作条件，本场未导入")
            current = svc.update_condition(uid, instance["condition"], base_revision=current["revision"],
                                           event_id=_id(cursor.event_id, "condition"))
            if current["condition"] != instance["condition"]:
                raise TrainingError("来源条件与本机核验结果不一致，本场未导入")
        for row in instance["sets"]:
            evidence = [*events.get(exported["session_uuid"], ()), *events.get(row["set_uuid"], ())]
            _import_set(svc, instance, row, name, evidence, result, bases, current["revision"],
                        reviewed=reviewed, before_condition=before_condition.get(row["set_uuid"]))
        revisions.append((instance, cursor, current, baseline, bool(local)))
    for instance, cursor, current, baseline, existing in revisions:
        if cursor.state in {"older", "retry"}:
            continue
        values = _exercise_values(instance)
        if _exercise_values(current) == values:
            if existing and not _inherits(cursor, baseline):
                continue
            changed = current
        else:
            if existing and not reviewed and not _inherits(cursor, baseline):
                raise TrainingError("动作前态已变化，本场未导入")
            mutable = ("position", "replaced_by_instance_id", "replacement_reason")
            if any(v != current.get(k) for k, v in values.items() if k not in mutable):
                raise TrainingError("不能追溯更换既有动作的条件、目录或计划。本场未导入")
            update = {k: values[k] for k in mutable}
            uid = instance["id"]
            changed = svc._mutate(
                "import_exercise_revision", "session_exercise", uid, update,
                lambda old, eid, now: svc._apply_exercise_revision(old, **update),
                before=lambda: svc.get_session_exercise(uid), base_revision=current["revision"],
                event_id=cursor.event_id,
            )
        cursor.save(changed)


def _widens_window(current, incoming):
    """Only an enclosing interval is safe to install before its corrected sets."""
    if not all(row.get(k) for row in (current, incoming) for k in ("started_at", "ended_at")):
        return False

    def bounds(row):
        return tuple(datetime.fromisoformat(timestamp(row[k])) for k in ("started_at", "ended_at"))

    start, end = bounds(current)
    left, right = bounds(incoming)
    return left <= start <= end <= right and (left < start or end < right)


def import_training(repo, path, *, source_name="training_file") -> dict:
    data = _read(path)
    if data.get("legacy_csv"):
        from healthzip.importers.csv_importers import import_strength_csv

        return {"format": "legacy_csv", **import_strength_csv(path, repo), "load_basis": "unknown"}
    svc = TrainingService(repo)
    result = {
        "new": 0,
        "duplicate": 0,
        "updated": 0,
        "deleted": 0,
        "restored": 0,
        "sessions_deleted": 0,
        "sessions_restored": 0,
        "conflicted": 0,
        "invalid": 0,
        "errors": [],
    }
    events_by_entity = {}
    for event in data.get("source_events", []):
        events_by_entity.setdefault(event.get("entity_id"), []).append(event)
    histories = _source_bases(svc, data.get("source_events", []))
    sessions = data.get("sessions", [])
    if not sessions:
        # A catalogue-only bundle has no session transaction to own these rows.
        with svc._transaction():
            _catalog(svc, data)
    occurrences = Counter(session["session_uuid"] for session in sessions)
    for exported in sessions:
        before_counts = {
            key: val for key, val in result.items() if isinstance(val, int)
        }
        try:
            with svc._transaction():
                identity = exported["session_uuid"]
                if occurrences[identity] != 1:
                    raise TrainingError("同一文件包含同一场次的多份快照，未导入该场，请核对来源")
                bases = _Sources(histories)
                _validate_structure(exported, bases)
                required = {(i["catalog_id"], i["definition_version"]) for i in exported["exercises"]}
                equipment = {i["condition"].get("equipment_instance_id") for i in exported["exercises"]}
                catalog = {
                    "exercise_definitions": [d for d in data.get("exercise_definitions", ())
                                             if (d["exercise_id"], d["definition_version"]) in required],
                    "equipment": [m for m in data.get("equipment", ()) if m["id"] in equipment],
                }
                existing = svc.conn.execute(
                    "SELECT id FROM strength_session WHERE session_uuid=? AND user_id=?",
                    (identity, svc.user_id),
                ).fetchone()
                if existing:
                    session = svc.get_session(identity)
                    if not _import_record(svc, "session:" + identity):
                        _include_native(bases, svc, session)
                else:
                    _catalog(svc, catalog)
                    plan = exported.get("plan_snapshot") or json.loads(
                        exported.get("plan_snapshot_json") or "null"
                    ) or {}
                    template_id, version = plan.get("id"), None
                    if template_id:
                        owner = svc.conn.execute("SELECT user_id FROM training_template WHERE id=?",
                                                 (template_id,)).fetchone()
                        if owner and owner["user_id"] != svc.user_id:
                            raise TrainingError("导入模板身份与当前用户不一致")
                        version = int(plan.get("version") or plan["current_version"])
                        template_content = svc._template_content(
                            plan["items"], validate_scoped_goals(plan.get("template_goals"))
                        )
                        original = svc.conn.execute(
                            "SELECT items_json FROM training_template_version WHERE template_id=? AND version=?",
                            (template_id, version),
                        ).fetchone()
                        if original and json.loads(original[0]) != template_content:
                            raise TrainingError("模板版本内容冲突，不能覆盖原模板")
                        svc.conn.execute(
                            "INSERT OR IGNORE INTO training_template(id,user_id,name,current_version,created_at) VALUES(?,?,?,?,?)",
                            (template_id, svc.user_id, plan["name"], version, timestamp()),
                        )
                        svc.conn.execute(
                            "INSERT OR IGNORE INTO training_template_version(template_id,version,name,items_json,created_at) VALUES(?,?,?,?,?)",
                            (
                                template_id,
                                version,
                                plan["name"],
                                json_text(template_content),
                                timestamp(),
                            ),
                        )
                    slots = exported.get("plan_slots") or plan.get("client_plan_slots")
                    session = svc.start_session(
                        exported.get("name") or "导入训练",
                        session_id=identity,
                        started_at=exported["started_at"],
                        template_id=template_id,
                        template_version=version,
                        populate_template=False,
                        client_plan_slots=slots,
                        session_goals=plan.get("session_goals"),
                        event_id=_id(source_name, "session", identity),
                    )
                fields = _session_values(exported)
                key = "session:" + identity
                parent = _Revision(svc, source_name, key,
                                   {**fields, "revision": exported.get("revision"),
                                    "source_bases": exported.get("source_bases")}, fields, bases)
                # For a known session, a deletion is one parent operation.
                # Its children are evidence, never writes that can advance the
                # cursor before validation, including during a retry.
                if existing and fields["deleted_at"]:
                    _import_parent(svc, parent, exported, existing, result, bases)
                    continue
                if existing:
                    if _review_structure(svc, session, exported, parent, bases, catalog, result):
                        continue
                    _catalog(svc, catalog)
                # Expand before accepting a backfill. Contract only after its
                # sets move inside. Both directions use the same transaction.
                parent_first = session.get("deleted_at") or (
                    existing and parent.state == "changed" and _widens_window(session, fields)
                )
                if parent_first:
                    if not _import_parent(svc, parent, exported, existing, result, bases):
                        if parent.state in {"older", "retry"}:
                            raise TrainingError("训练已删除，旧文件不能修改隐藏的组，请核对来源")
                        continue
                    session = svc.get_session(identity)
                _import_children(svc, session, exported, source_name, bases, events_by_entity, result)
                if not parent_first:
                    _import_parent(svc, parent, exported, existing, result, bases)
        except (TrainingError, ValueError, KeyError, TypeError, AttributeError) as exc:
            result.update(before_counts)
            result["invalid"] += 1
            result["errors"].append(
                {"session_uuid": exported.get("session_uuid"), "reason": str(exc)}
            )
    legacy = list(data.get("legacy_sessions", []))
    if data.get("legacy_unassigned_sets"):
        legacy.append({"sets": data["legacy_unassigned_sets"]})
    for entry in legacy:
        session = entry.get("session")
        rows = entry.get("sets", [])
        try:
            with svc._transaction():
                session_id = None
                if session is not None:
                    allowed = {k: session[k] for k in
                               ("session_date", "started_at", "name", "source", "notes", "fingerprint")
                               if session.get(k) is not None}
                    if not allowed.get("session_date"):
                        raise TrainingError("旧格式场次缺少日期")
                    session_id, _ = repo.create_strength_session(**allowed, commit=False)
                saved = _import_legacy_rows(svc, rows, session_id, source_name)
        except (TrainingError, ValueError, TypeError, AttributeError) as exc:
            result["invalid"] += 1
            result["errors"].append({"legacy_fingerprint": (session or {}).get("fingerprint"),
                                     "reason": f"旧格式记录与本机不一致，本场未导入。{exc}"})
            continue
        result["new"] += saved
        result["duplicate"] += len(rows) - saved
    return result
