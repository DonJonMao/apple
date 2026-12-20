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
from uuid import NAMESPACE_URL, uuid5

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


def _id(*parts):
    return str(uuid5(NAMESPACE_URL, "healthzip-exchange:" + json_text(parts)))


def _payload(row):
    return {
        "actual": {key: row.get(key) for key in ACTUAL_FIELDS},
        "condition": row.get("condition") or json.loads(row.get("condition_json") or "{}"),
        "planned": row.get("planned") or json.loads(row.get("planned_json") or "{}"),
        "deleted_at": row.get("deleted_at"),
    }


def export_bundle(repo, session_ids=None, *, user_id="local") -> dict:
    svc = TrainingService(repo, user_id=user_id)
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
            instance = svc.get_session_exercise(current["session_exercise_id"])
            svc.update_condition(
                instance["id"],
                incoming_condition,
                base_revision=instance["revision"],
                event_id=_id(eid, "condition"),
            )
            current = svc.get_set(source_uuid)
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
        if not values.get("fingerprint"):
            raise TrainingError("旧格式记录缺少来源指纹")
        cursor = svc.conn.execute(
            "INSERT OR IGNORE INTO strength_set("
            + ",".join(values)
            + ") VALUES("
            + ",".join("?" for _ in values)
            + ")",
            tuple(values.values()),
        )
        inserted += cursor.rowcount
        source_uuid = "legacy:" + values["fingerprint"]
        raw = json_text(row)
        svc.conn.execute(
            "INSERT OR IGNORE INTO training_import_record(source_name,source_uuid,source_revision,payload_hash,local_uuid,local_revision,raw_json,imported_at) VALUES(?,?,NULL,?,?,0,?,?)",
            (
                source_name,
                source_uuid,
                hashlib.sha256(raw.encode()).hexdigest(),
                source_uuid,
                raw,
                timestamp(),
            ),
        )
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
        )
        svc.conn.execute(
            "UPDATE training_session_exercise SET replaced_by_instance_id=?,deleted_at=? WHERE id=?",
            (instance.get("replaced_by_instance_id"), instance.get("deleted_at"), identity),
        )
        return svc.get_session_exercise(identity)

    return svc._mutate("import_exercise", "session_exercise", identity,
                       {"source": source_name, "condition": condition, "planned": planned}, apply,
                       event_id=_id(source_name, "exercise", identity))


def _import_record(svc, name, key):
    return svc.conn.execute(
        "SELECT * FROM training_import_record WHERE source_name=? AND source_uuid=?",
        (name, key),
    ).fetchone()


def _matches_local(svc, row, base):
    """An auto-derived rest revision carries no exchange fields.

    Require a contiguous chain. An intervening user edit (even if reverted),
    missing event or another kind of child still requires independent review.
    """
    revision = row["revision"]
    if base == revision:
        return True
    if not row.get("set_uuid") or not base or base > revision:
        return False
    changes = svc.conn.execute(
        "SELECT base_revision FROM training_event WHERE user_id=? AND entity_type='set' "
        "AND entity_id=? AND status='applied' AND action='derive_rest' "
        "AND base_revision>=? AND base_revision<? "
        "AND json_extract(after_json,'$.revision')=base_revision+1 ORDER BY base_revision",
        (svc.user_id, row["set_uuid"], base, revision),
    )
    for entry in changes:
        if entry[0] != base:
            return False
        base += 1
    return base == revision


def _lineage(bases, revision, digest):
    """Fingerprint each prefix, so forks converging on one value stay distinct."""
    history = {}
    if revision and isinstance(bases, dict):
        for key, value in bases.items():
            if not isinstance(key, str) or len(key) > len(str(revision)) or not key.isdecimal():
                continue
            number = int(key)
            if (0 < number < revision and str(number) == key
                    and isinstance(value, str) and len(value) == 64):
                history[number] = value
    prefix = None
    for number in sorted(history):
        prefix = hashlib.sha256(json_text([prefix, number, history[number]]).encode()).hexdigest()
        history[number] = prefix
    return history, hashlib.sha256(json_text([prefix, revision, digest]).encode()).hexdigest()


class _Revision:
    """Track observed versions separately from the head authorized to replace local data.

    Backups share identifiers and revision numbers. Only exact fingerprints
    establish replay. Observed ancestors are useful for replay suppression,
    never as the base for a subsequent write.
    """

    def __init__(self, svc, name, key, row, payload, bases=None):
        self.svc, self.name, self.key = svc, name, key
        self.revision = row.get("revision")
        if self.revision is not None and (type(self.revision) is not int or self.revision < 1):
            raise TrainingError("来源修订须为正整数或留空")
        self.digest = hashlib.sha256(json_text(payload).encode()).hexdigest()
        self.event_id = _id(name, key, self.revision or 1, self.digest)
        self.ancestors, self.tip = _lineage(bases, self.revision, self.digest)
        self.previous = _import_record(svc, name, key)
        self.base = self.previous["local_revision"] if self.previous else 0
        self.seen = self.previous["source_revision"] if self.previous else None
        prior = json.loads(self.previous["raw_json"]) if self.previous else {}
        self.sync = prior.get("sync", {"applied_revision": self.seen})
        self.applied = self.sync["applied_revision"]
        self.covered = set(self.sync.get("covered", ()))
        if self.previous and "tip" not in self.sync:
            # Old JSON receipts may have retained the original events, CSV
            # receipts the revision hashes. Never infer an absent prefix.
            old_bases = prior.get("record", {}).get("source_bases")
            if not old_bases and prior.get("source_events"):
                old_bases = _source_bases(svc, prior["source_events"]).get(key)
            if self.seen == 1 or old_bases:
                digest = self.previous["payload_hash"]
                ancestors, tip = _lineage(old_bases, self.seen, digest)
                self.covered.update(ancestors.values())
                self.sync["tip"] = tip
                if self.applied == self.seen and self.sync.get("applied_hash", digest) == digest:
                    self.sync["applied_tip"] = tip
        self.raw = {"record": row}
        self.state = self._state()

    def _state(self):
        if not self.previous:
            return "new"
        conflict = self.svc.conn.execute(
            "SELECT resolved_by_event_id FROM training_conflict WHERE user_id=? AND event_id=?",
            (self.svc.user_id, self.event_id),
        ).fetchone()
        if conflict:
            return "retry" if conflict[0] else "pending"
        same = self.previous["payload_hash"] == self.digest
        if ((self.revision == self.seen and same)
                or (self.revision == self.applied and self.sync.get("applied_hash") == self.digest)):
            return "retry"
        if self.tip in self.covered:
            return "older"
        if self.revision is None or (self.seen is not None and self.revision <= self.seen):
            # A smaller number without evidence of ancestry can be a new
            # edit on a different copy. Preserve it for an explicit decision.
            return "collision"
        return "advanced" if same else "changed"

    def permits_replacement(self):
        if not self.previous:
            return True
        if self.state == "collision" or self.sync.get("decision") in {"pending", "keep_current"}:
            return False
        applied_tip = self.sync.get("applied_tip")
        if not applied_tip or self.ancestors.get(self.applied) != applied_tip:
            return False
        # The latest receipt is not the complete set of unresolved proposals.
        kind, uid = ("session", self.key[8:]) if self.key.startswith("session:") else ("set", self.key)
        return not self.svc.conn.execute(
            "SELECT 1 FROM training_conflict WHERE user_id=? AND entity_type=? "
            "AND entity_id=? AND resolved_by_event_id IS NULL",
            (self.svc.user_id, kind, uid),
        ).fetchone()

    def save(self, current):
        if self.sync.get("tip"):
            self.covered.add(self.sync["tip"])
        self.covered.update(self.ancestors.values())
        pending = current.get("status") == "conflicted"
        progress = {
            "event_id": self.event_id,
            "covered": sorted(self.covered),
            "tip": self.tip,
            "applied_tip": self.sync.get("applied_tip") if pending else self.tip,
            "applied_revision": self.applied if pending else self.revision,
            "applied_hash": (self.sync.get("applied_hash", self.previous["payload_hash"])
                             if pending and self.previous else None if pending else self.digest),
            "decision": "pending" if pending else "applied",
        }
        self.svc.conn.execute(
            "INSERT INTO training_import_record(source_name,source_uuid,source_revision,"
            "payload_hash,local_uuid,local_revision,raw_json,imported_at) VALUES(?,?,?,?,?,?,?,?) "
            "ON CONFLICT(source_name,source_uuid) DO UPDATE SET source_revision=excluded.source_revision,"
            "payload_hash=excluded.payload_hash,local_revision=excluded.local_revision,"
            "raw_json=excluded.raw_json,imported_at=excluded.imported_at",
            (self.name, self.key, self.revision, self.digest, self.key,
             self.base if pending else current["revision"],
             json_text({**self.raw, "sync": progress}), timestamp()),
        )


def _record_decision(svc, conflict, choice, current):
    """Called inside the decision transaction, before a subsequent file can arrive."""
    event = conflict["event_id"]
    key = ("session:" if conflict["entity_type"] == "session" else "") + conflict["entity_id"]
    row = svc.conn.execute(
        "SELECT * FROM training_import_record WHERE source_uuid=? "
        "AND json_extract(raw_json,'$.sync.event_id')=?", (key, event)
    ).fetchone()
    if not row:
        if choice != "keep_current" and svc.conn.execute(
            "SELECT 1 FROM training_event WHERE event_id=? AND action IN "
            "('import_set_revision','import_session_revision')", (event,)
        ).fetchone() and svc.conn.execute(
            "SELECT 1 FROM training_import_record WHERE source_uuid=? "
            "AND json_extract(raw_json,'$.sync.event_id') IS NOT NULL", (key,)
        ).fetchone():
            raise TrainingError("已收到其他来源版本，请核对最新文件。旧提案没有覆盖实绩。")
        return
    raw = json.loads(row["raw_json"])
    raw["sync"]["decision"] = choice
    baseline = row["local_revision"]
    if choice == "apply_proposed":
        baseline = current["revision"]
        raw["sync"]["applied_revision"] = row["source_revision"]
        raw["sync"]["applied_hash"] = row["payload_hash"]
        raw["sync"]["applied_tip"] = raw["sync"].get("tip")
    svc.conn.execute(
        "UPDATE training_import_record SET raw_json=?,local_revision=? WHERE source_name=? AND source_uuid=?",
        (json_text(raw), baseline, row["source_name"], key),
    )


def _row_payload(svc, row):
    value = _payload(row)
    actual = svc._actual(value["actual"], value["condition"], value["planned"])
    actual.pop("weight_kg", None)
    # SQLite emits 0/1 for booleans, the CSV reader emits Python bool.
    for field in ("pain_flag", "reference_set"):
        if actual.get(field) is not None:
            actual[field] = int(actual[field])
    value["actual"] = actual
    return value


def _source_bases(svc, events):
    """Index the value at each superseded revision on the exporting copy.

    An applied edit records its actual predecessor even for a template set
    created without an independent add_set event. No revision counter alone
    establishes that another copy of a backup ever contained our last value.
    """
    bases = {}
    for event in events:
        kind, before = event.get("entity_type"), event.get("before")
        if (event.get("status") != "applied" or kind not in ("set", "session")
                or not isinstance(before, dict) or type(before.get("revision")) is not int):
            continue
        uid = before.get(kind + "_uuid")
        if not isinstance(uid, str) or not uid or uid != event.get("entity_id"):
            continue
        key = "session:" + uid if kind == "session" else uid
        try:
            payload = _session_values(before) if kind == "session" else _row_payload(svc, before)
        except (KeyError, TypeError, ValueError, AttributeError):
            # Incomplete old audit entries cannot authorize an overwrite.
            continue
        digest = hashlib.sha256(json_text(payload).encode()).hexdigest()
        history = bases.setdefault(key, {})
        revision = str(before["revision"])
        if history.setdefault(revision, digest) != digest:
            history[revision] = None
    return bases


def _import_set(svc, instance, row, name, events, result, bases):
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
        )
        result["new"] += 1
        if payload["deleted_at"]:
            changed = svc.delete_set(uid, base_revision=changed["revision"],
                                     event_id=_id(cursor.event_id, "delete"))
            result["deleted"] += 1
    else:
        local = svc.get_set(uid)
        equivalent = _row_payload(svc, local)
        for candidate in (payload, equivalent):
            candidate["actual"].pop("reference_set", None)
            candidate["deleted_at"] = bool(candidate["deleted_at"])
        aligned = not cursor.previous or _matches_local(svc, local, cursor.base)
        if aligned and cursor.state != "collision" and equivalent == payload:
            result["duplicate"] += 1
            # Equality of current values cannot transfer authority to a fork.
            if not cursor.permits_replacement():
                return
            changed = local
        else:
            # Unknown ancestry, equal-version collisions and unresolved forks
            # must produce an explicit decision even if a local value matches.
            base = local["revision"] if aligned and cursor.previous else cursor.base
            # A deletion can hide its exact active row. Replacing the
            # actuals at the same time requires an explicit decision.
            replacing = payload["deleted_at"] and not equivalent["deleted_at"] and (
                {**payload, "deleted_at": False} != equivalent
            )
            if replacing or not cursor.permits_replacement():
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
              "replaced_by_instance_id", "replacement_reason", "deleted_at")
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
        cursor = _Revision(svc, name, key, incoming, payload, bases.get(key, incoming.get("source_bases")))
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
    if aligned and not replacing and cursor.state != "collision" and not authorized:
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


def _import_exercise(svc, session, instance, source_name):
    key = "exercise:" + instance["id"]
    values = _exercise_values(instance)
    cursor = _Revision(svc, source_name, key,
                       {**values, "revision": instance.get("revision")}, values)
    local = svc.conn.execute(
        "SELECT session_id FROM training_session_exercise WHERE id=? AND user_id=?",
        (instance["id"], svc.user_id),
    ).fetchone()
    if not local:
        if session.get("deleted_at"):
            raise TrainingError("所属训练已删除，不能导入隐藏动作")
        changed = _import_instance(svc, session, instance, source_name)
    else:
        if local["session_id"] != session["id"]:
            raise TrainingError("导入动作身份与已有场次不一致")
        if cursor.state in {"older", "retry"}:
            return
        current = svc.get_session_exercise(instance["id"])
        if (cursor.state == "collision" or (cursor.previous and cursor.base != current["revision"])
                or _exercise_values(current) != values):
            raise TrainingError(
                "动作顺序、替换关系、条件或版本有差异，文件缺少可核验的动作前态。"
                "本场未导入，请对照来源与本机的动作记录后再处理。"
            )
        changed = current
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
    with svc._transaction():
        _catalog(svc, data)
    events_by_entity = {}
    for event in data.get("source_events", []):
        events_by_entity.setdefault(event.get("entity_id"), []).append(event)
    bases = _source_bases(svc, data.get("source_events", []))
    sessions = data.get("sessions", [])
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
                existing = svc.conn.execute(
                    "SELECT id FROM strength_session WHERE session_uuid=? AND user_id=?",
                    (identity, svc.user_id),
                ).fetchone()
                if existing:
                    session = svc.get_session(identity)
                else:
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
                                   {**fields, "revision": exported.get("revision")}, fields,
                                   bases.get(key, exported.get("source_bases")))
                # For a known session, a deletion is one parent operation.
                # Its children are evidence, never writes that can advance the
                # cursor before validation, including during a retry.
                if existing and fields["deleted_at"]:
                    _import_parent(svc, parent, exported, existing, result, bases)
                    continue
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
                for instance in exported.get("exercises", []):
                    _import_exercise(svc, session, instance, source_name)
                    for row in instance.get("sets", []):
                        events = [*events_by_entity.get(identity, ()),
                                  *events_by_entity.get(row["set_uuid"], ())]
                        row_bases = bases.get(row["set_uuid"], row.get("source_bases"))
                        _import_set(svc, instance, row, source_name, events, result, row_bases)
                if not parent_first:
                    _import_parent(svc, parent, exported, existing, result, bases)
        except (TrainingError, ValueError, KeyError) as exc:
            result.update(before_counts)
            result["invalid"] += 1
            result["errors"].append(
                {"session_uuid": exported.get("session_uuid"), "reason": str(exc)}
            )
    for entry in data.get("legacy_sessions", []):
        session = entry["session"]
        allowed = {
            k: session.get(k)
            for k in ("session_date", "started_at", "name", "source", "notes", "fingerprint")
        }
        with svc._transaction():
            session_id, _ = repo.create_strength_session(**allowed, commit=False)
            saved = _import_legacy_rows(svc, entry.get("sets", []), session_id, source_name)
            result["new"] += saved
            result["duplicate"] += len(entry.get("sets", [])) - saved
    unassigned = data.get("legacy_unassigned_sets", [])
    with svc._transaction():
        saved = _import_legacy_rows(svc, unassigned, None, source_name)
        result["new"] += saved
        result["duplicate"] += len(unassigned) - saved
    return result
