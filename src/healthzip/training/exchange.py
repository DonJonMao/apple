"""Versioned private training exchange, preview, idempotence and source revisions.

Resolve a complete, versioned session in one writer transaction. The two
encodings share the same candidate graph, provenance and destination checks.
"""

from __future__ import annotations

import csv
import json
import warnings
from collections import Counter
from datetime import datetime
from pathlib import Path

from healthzip.importers.csv_importers import (
    import_strength_rows,
    preview_strength_rows,
    select_occurrences,
    transfer_occurrences,
)

from .exchange_codec import FORMAT, LEGACY, VERSION, publish, read_document, seal
from .exchange_history import digest, source_bases
from .exchange_receipts import (
    _id,
    _import_record,
    _matches_local,
    _Revision,
    _Sources,
    record_legacy,
)
from .ledger import _BeforeDeletion
from .ontology import validate_scoped_goals
from .semantics import ACTUAL_FIELDS, TrainingError, json_text, timestamp
from .service import TrainingService, _session_snapshot, _SessionSnapshot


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
    starts = {x["entity_id"]: x for x in events if x["action"] == "start_session"}
    definitions, equipment = {}, {}
    canonical, legacy, blocked = [], [], []
    for session in chosen:
        try:
            svc._check_session_conflicts(session)
            if session.get("session_uuid"):
                _validate_structure(session, _Sources({}))
        except TrainingError as exc:
            blocked.append({"session_uuid": session.get("session_uuid") or str(session["id"]),
                            "reason": str(exc),
                            "affected": [r["set_uuid"] for r in session["sets"] if r.get("conflicted")]})
            continue
        if not session.get("session_uuid"):
            legacy.append({"session": session, "sets": session["sets"]})
            continue
        event = starts.get(session["session_uuid"])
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
    identities = {kind: set() for kind in ("session", "set", "session_exercise")}
    for session in canonical:
        identities["session"].add(session["session_uuid"])
        identities["set"].update(r["set_uuid"] for r in session["sets"])
        identities["session_exercise"].update(i["id"] for i in session["exercises"])
    if blocked and not canonical and not legacy:
        raise TrainingError(f"以下训练因冲突或结构不完整无法导出，请核对或使用完整备份 {blocked}")
    bundle = {
        "schema_version": VERSION,
        "format": FORMAT,
        "blocked": blocked,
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
        "source_events": [x for x in events if x["entity_id"] in identities.get(x["entity_type"], ())],
    }
    bases = _source_bases(svc, bundle["source_events"])
    for session in canonical:
        session["exchange_origin"] = {
            "workspace_uuid": svc.repo.workspace_uuid,
            "activation_id": svc.repo.activation_id,
            "receipts": {key: json.loads(r["raw_json"]).get("sync") for key in _keys(session)
                         if (r := _import_record(svc, key))},
        }
    # A superseded note is not a proof of deletion. A digest chain suffices
    # for any session with a tombstone. Its full audit stays in the backup.
    hidden = {key for s in canonical if s["deleted_at"] or any(r["deleted_at"] for r in s["sets"])
              for key in [s["session_uuid"], *(r["set_uuid"] for r in s["sets"]),
                          *(i["id"] for i in s["exercises"])]}
    bundle["source_events"] = [e for e in bundle["source_events"] if e["entity_id"] not in hidden]
    return seal(bundle, bases)


def export_training(repo, path, *, session_ids=None, format=None, summary=None, single=False) -> Path:
    path = Path(path)
    fmt = format or path.suffix.lstrip(".").lower()
    if single and (not session_ids or len(session_ids) != 1):
        raise TrainingError("单场导出必须选择一场训练")
    bundle = (TrainingService(repo).export_session(session_ids[0]) if single
              else export_bundle(repo, session_ids))
    if summary is not None:
        summary.update(blocked=bundle["blocked"],
                       exported=[s["session_uuid"] for s in bundle["sessions"]])
    elif bundle["blocked"]:
        warnings.warn(f"以下训练未导出，请先核对冲突 {bundle['blocked']}", stacklevel=2)
    return publish(repo.path, path, fmt, bundle)


def _read(path):
    try:
        data = read_document(path)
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
        if data.get("schema_version") == LEGACY and Path(path).suffix.lower() == ".csv":
            data["requires_legacy_review"] = True

        def check_legacy(rows, parent_id=None):
            if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
                raise TrainingError("旧格式训练组必须是对象列表")
            if any(row.get("user_id", "local") != "local" or row.get("session_id", parent_id) != parent_id
                   for row in rows):
                raise TrainingError("旧组与来源场次或所有者不符，未导入")
            if any(row.get(key) is not None for row in rows
                   for key in ("set_uuid", "session_exercise_id", "parent_set_uuid", "session_uuid")):
                raise TrainingError("旧格式记录不能包含有版本的场次、动作或组引用，请使用完整训练交换文件")

        check_legacy(data.get("legacy_unassigned_sets", []))
        for item in data.get("legacy_sessions", []):
            if not isinstance(item.get("session"), dict) or item["session"].get("session_uuid") is not None:
                raise TrainingError("旧格式场次不能作为有版本的训练导入")
            if item["session"].get("user_id", "local") != "local":
                raise TrainingError("旧场次所有者不符，未导入")
            check_legacy(item.get("sets", []), item["session"].get("id"))
        disputed = {event.get("entity_id") for event in data.get("source_events", [])
                    if data.get("schema_version") == LEGACY and event.get("status") == "conflicted"}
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
                if (instance.get("id") in disputed or session["session_uuid"] in disputed
                        or any(row["set_uuid"] in disputed or row.get("conflicted")
                               for row in instance.get("sets", []))):
                    session["_invalid"] = "来源含有未能核实的冲突，请在原库核对后重新导出"
        return data
    except (
        KeyError,
        UnicodeError,
        TypeError,
        AttributeError,
        IndexError,
        json.JSONDecodeError,
        csv.Error,
    ) as exc:
        raise TrainingError("训练文件字段或结构无效: " + str(exc)) from exc


def _display_basis(row):
    if row.get("_implicit_condition"):
        return "旧 CSV 缺逐组口径，须核对来源凭据"
    return _payload(row)["condition"].get("load_basis") or "unknown"


def preview_import(path, *, repo=None) -> dict:
    data = _read(path)
    file_hash = data["_sha256"]
    for session in data.get("sessions", []):
        if session.get("_invalid"):
            raise TrainingError(session["_invalid"])
    if data.get("legacy_csv"):
        return {
            "format": "legacy_csv",
            "target": _target(repo) if repo else None,
            "sha256": file_hash,
            **preview_strength_rows(data["rows"], data["columns"], repo, file_hash),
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
    plan, legacy_plan = [], []
    if repo is not None:
        svc = TrainingService(repo, initialize=False)
        with repo.transaction():
            plan = [_plan(svc, session) for session in data.get("sessions", [])]
            legacy_plan = transfer_occurrences(repo, data.get("legacy_unassigned_sets", ()))
    return {
        "format": FORMAT,
        "schema_version": data["schema_version"],
        "plan": plan,
        "legacy_plan": legacy_plan,
        "pending": sum(x["status"] == "pending" for x in legacy_plan),
        "requires_legacy_review": data.get("requires_legacy_review", False),
        "target": _target(repo) if repo else None,
        "blocked": data.get("blocked", []),
        "sha256": file_hash,
        "sample_rows": [
            {
                "set_uuid": r.get("set_uuid"),
                "load_value": r.get("load_value"),
                "load_unit": r.get("load_unit"),
                "load_basis": _display_basis(r),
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
            {_display_basis(r) for r in records}
        ),
        "unknown_conditions": sum(
            not _payload(r)["condition"].get("condition_key") for r in records
        ),
        "identity_policy": "UUID + source revision, never name-only merge",
        "columns": list(ACTUAL_FIELDS),
        "limitations": [
            *(["旧格式没有完整性证明，旧 CSV 还缺少裁决状态。请核对原库及各组口径后才确认。"
               "旧 JSON 存在组与父项口径分歧时，将按预览中的原组快照分别定位，不换算重量。"]
              if data["schema_version"] == LEGACY else []),
            *(["来源凭据不完整，只能作为人工核对提议。"] if any(
                s.get("_unverified") for s in data.get("sessions", [])
            ) else []),
            "导入时刻是本机 available_at；源端时间及审计原文单独保留，不回填未来可用性。",
            "外部参考组声明保留原文；缺本机可验证预声明事件时不冒充已验证参考组。",
        ],
    }


def import_review_code(preview):
    if not preview.get("target"):
        raise TrainingError("请先指定目标工作区并预览")
    return digest(preview)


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


def _source_fields(svc, current, payload, now, *, reviewing=None):
    """Validate every step in the order in which the service will apply it."""
    fields, deletion = {}, None
    if current.get("deleted_at"):
        deletion, fields = svc._restore_source("set", current, now, reviewing=reviewing)
    active = {**current, **fields}
    incoming = payload["condition"]
    if active["condition"].get("reviewed_anatomy_snapshot") != incoming.get("reviewed_anatomy_snapshot"):
        raise TrainingError("历史组的肌肉关系审核快照不可通过来源修订追溯替换")
    if active["condition"] != incoming:
        raise TrainingError("单组修订不能更改整项动作的测量条件，请核对完整场次")
    plan = payload.get("planned", {})
    target_changed = active.get("planned", {}) != plan
    if target_changed:
        plan = svc._targets({"sets": [plan]})["sets"][0]
        fields.update(svc._target_fields(active, plan))
    fields.update(svc._edit_fields({**active, "planned": plan}, payload["actual"], now))
    fields["deleted_at"] = payload.get("deleted_at")
    fields["revision"] = current["revision"] + 1 + bool(deletion) + target_changed + bool(fields["deleted_at"])
    return deletion, fields


def _apply_source_revision(svc, source_uuid, payload, *, base_revision, event_id=None):
    """One conflict decision covers values, targets and the source tombstone."""
    local = svc.get_set(source_uuid)
    event_id = event_id or _id("source-revision", source_uuid, timestamp())

    def apply(old, eid, now):
        current = old
        deletion, fields = _source_fields(svc, old, payload, now)
        if deletion:
            current = svc.undo_event(
                deletion["event_id"],
                base_revision=current["revision"],
                event_id=_id(eid, "restore"),
            )
        if "planned_json" in fields:
            current = svc.update_set_target(
                source_uuid,
                json.loads(fields["planned_json"]),
                base_revision=current["revision"],
                event_id=_id(eid, "targets"),
            )
        current = svc.edit_set(
            source_uuid,
            _BeforeDeletion(payload["actual"]) if fields["deleted_at"] else payload["actual"],
            base_revision=current["revision"],
            event_id=_id(eid, "actual"),
        )
        if fields["deleted_at"]:
            current = svc.delete_set(
                source_uuid,
                base_revision=current["revision"],
                event_id=_id(eid, "delete"),
            )
        if current["revision"] != fields["revision"]:
            raise TrainingError("单组修订与核对的变更不符")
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


def _check_legacy_plan(repo, rows, preview, choices, *, attached=False):
    plan = transfer_occurrences(repo, rows, attached=attached)
    if attached:
        return {}
    if preview is not None and plan != preview.get("legacy_plan", []):
        raise TrainingError("旧原组或导入回执已变化，请重新预览")
    select_occurrences(plan, choices)
    return {item["line"]: item for item in plan}


def _import_legacy_rows(svc, rows, session_id, source_name, preview, choices):
    """Keep fingerprints and unknown semantics without inventing a session."""
    columns = {row[1] for row in svc.conn.execute("PRAGMA table_info(strength_set)")}
    occurrences = _check_legacy_plan(svc.repo, rows, preview, choices, attached=session_id is not None)
    inserted, pending = [], 0
    for index, row in enumerate(rows, 1):
        item = occurrences.get(index)
        if item and item["status"] == "pending":
            pending += 1
            continue
        if item and item.get("selected"):
            record_legacy(svc, "legacy_csv", {
                "fingerprint": item["fingerprint"], "sha256": item["sha256"],
                "line": item["source_line"], "values": item["values"], "matched": item["matched"],
                "deleted": item["deleted"],
            }, csv_line=True)
        if item and item["status"] == "duplicate":
            continue
        values = {
            k: v for k, v in row.items() if k in columns - {"id", "session_id", "import_batch_id"}
        }
        values["import_batch_id"] = None
        uid, created = svc._insert_legacy_set(session_id, values)
        if created:
            inserted.append(uid)
        record_legacy(svc, source_name, row)
    return inserted, pending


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
    bases.observe("session:" + session["session_uuid"], session, _session_proof(session), local)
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
    return source_bases(events, session_payload=_session_proof, exercise_payload=_exercise_values,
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
    if row.get("_implicit_condition") and not cursor.verified:
        raise TrainingError(f"旧 CSV 未能证明组 {uid} 的实际口径，请使用配套 JSON 原件或核对完整备份")
    local = svc.conn.execute(
        "SELECT * FROM strength_set WHERE set_uuid=? AND user_id=?", (uid, svc.user_id)
    ).fetchone()
    if local and not set(ACTUAL_FIELDS).issubset(row):
        raise TrainingError("旧记录缺少原组字段，不能自动清空已有值，请提供完整原件")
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
            instance["id"], _BeforeDeletion(actual) if payload["deleted_at"] else actual,
            payload["planned"], set_id=uid,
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
    return {key: row[key] for key in _SESSION_FIELDS if key in row}


def _session_proof(row):
    """Preserve the 1.4 lineage hashes. This projection must never be used for edits."""
    values = {key: row.get(key) for key in _SESSION_FIELDS}
    if values["feedback"] is None:
        values["feedback"] = {}
    return values


def _session_proposal(cursor, current, *, existing):
    incoming = _session_values(cursor.raw["record"])
    local = _session_values(current)
    snapshot = cursor.raw["record"]["snapshot"]
    proposed = {"fields": incoming, "snapshot": snapshot}
    if not existing:
        return proposed, True
    if cursor.state in {"retry", "older"}:
        proposed["fields"] = local
        return proposed, _inherits(cursor, current)
    prior = cursor.applied_record
    if (not snapshot or not prior or not prior.get("snapshot", True)
            or not cursor.follows_applied()
            or digest(_session_proof(prior)) != cursor.sync.get("applied_hash")):
        return proposed, False
    # Deletion is a separate command. Each copy has its own deletion time.
    local["deleted_at"] = prior.get("deleted_at")
    fields, conflicts = _session_snapshot(_session_values(prior), local, incoming)
    proposed.update(fields=fields, disputed_paths=conflicts)
    if conflicts:
        proposed["source_fields"] = incoming
    # Deleting/restoring is a decision about the entire parent and its contents.
    visibility = bool(current["deleted_at"]) != bool(incoming["deleted_at"])
    return proposed, (not conflicts and cursor.permits_replacement()
                      and (not visibility or cursor.base == current["revision"]))


def _session_changes(current, proposal):
    changes = {key: value for key, value in proposal["fields"].items()
               if key != "deleted_at" and json_text(current.get(key)) != json_text(value)}
    return _SessionSnapshot(changes) if proposal.get("snapshot") else changes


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


def _apply_session_revision(svc, sid, payload, event_id, *, keep_both=False):
    current = svc._session(sid)
    incoming = payload["fields"]
    if current.get("deleted_at") and incoming.get("deleted_at", current["deleted_at"]) is None:
        tombstone, _ = svc._restore_source("session", current, svc._timestamp())
        current = svc.undo_event(tombstone["event_id"], base_revision=current["revision"],
                                 event_id=_id(event_id, "restore"))
    proposal = payload.get("source_structure")
    if proposal:
        # Both endpoints can move past the old window. Enclose the two
        # versions while uncommitted, then close on the final child times.
        _enclose(svc, current, incoming, event_id)
        _apply_structure(svc, current, proposal, keep_both=keep_both)
        current = svc._session(sid)
    changes = _session_changes(current, payload)
    if changes:
        current = svc.update_session(sid, changes, base_revision=current["revision"],
                                     event_id=_id(event_id, "feedback"))
    if incoming.get("deleted_at") and not current.get("deleted_at"):
        current = svc.delete_session(
            sid, base_revision=current["revision"],
            expected_children=payload.get("child_digest", svc.child_digest(current["id"])),
            event_id=_id(event_id, "delete"),
        )
    if payload.get("snapshot") and (_session_changes(current, payload)
                                    or bool(current["deleted_at"]) != bool(incoming["deleted_at"])):
        raise TrainingError("训练修订结果与核对过的快照不一致，本场未导入")
    if proposal:
        key = "session:" + sid
        exported = proposal["session"]
        cursor = _Revision(svc, proposal["source"], key,
                           {**exported, "snapshot": payload.get("snapshot", False)}, _session_proof(exported),
                           _Sources(proposal["bases"], origin=proposal["session"].get("exchange_origin", {})))
        cursor.save(current)
    return current


def _import_parent(svc, cursor, exported, existing, result, bases, proposal, aligned):
    if cursor.state in {"older", "retry", "pending"}:
        result["conflicted"] += int(cursor.state == "pending")
        return False
    sid = exported["session_uuid"]
    current = svc.get_session(sid)
    incoming = proposal["fields"]
    deleting = bool(incoming.get("deleted_at") and not current.get("deleted_at"))
    restoring = bool(current.get("deleted_at") and incoming.get("deleted_at", True) is None)
    divergent = _divergent_children(svc, cursor.name, current, exported, bases) if deleting and existing else []
    payload = {**proposal, "divergent_children": divergent}
    if (not aligned and not divergent and not deleting and not restoring
            and not _session_changes(current, payload) and cursor.state != "collision"
            and (not cursor.previous or cursor.base == current["revision"])):
        return False
    if divergent or not aligned:
        # Register at most one pending parent. A child dispute permits review
        # of the tombstone, but the service still blocks the actual deletion.
        if deleting and "session" in svc._session_disputes(current).values():
            raise TrainingError("此训练有未解决的场次冲突，未删除。请先核对后重新导入")
        payload["child_digest"] = svc.child_digest(current["id"])
        changed = svc._mutate(
            "import_session_revision", "session", sid, payload,
            None, before=lambda: svc._session(sid), base_revision=0, event_id=cursor.event_id,
        )
        result["conflicted"] += 1
    else:
        changed = _apply_session_revision(svc, sid, payload, cursor.event_id)
        result["sessions_updated"] += int(bool(existing) and changed["revision"] != current["revision"]
                                          and not deleting and not restoring)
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
            if row.get("condition") != instance.get("condition") or (
                "load_basis" in row and row["load_basis"] != row["condition"].get("load_basis")
            ):
                raise TrainingError(f"原组 {key} 条件与动作不符，请核对原始口径后重试")
            if right and not row.get("deleted_at"):
                TrainingService._check_set_interval(row.get("started_at"), row.get("ended_at"), left, right)
            seen.add(key)
    for uid, instance in instances.items():
        if bool(instance.get("replaced_from_exercise_id")) != (uid in targets):
            raise TrainingError("替换动作缺少唯一的前项，本场未导入")
        if instance.get("deleted_at") and (
            uid in targets or instance.get("replaced_by_instance_id")
            or any(not row.get("deleted_at") for row in instance["sets"])
        ):
            raise TrainingError("已退出的动作仍有有效组或替换关系，本场未导入")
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


def _parallel_sets(session, exported):
    """Flag competing additions to one position, never two IDs already present together."""
    incoming = {move["id"]: move for move in exported["exercises"]}
    pairs = []
    for move in session["exercises"]:
        other = incoming.get(move["id"])
        if not other:
            continue
        local = {r["set_uuid"]: r for r in move["sets"]}
        source = {r["set_uuid"]: r for r in other["sets"]}
        if not local.keys() - source.keys() or not source.keys() - local.keys():
            continue
        slots = {}
        for rows, opposite in ((local, source), (source, local)):
            for uid in rows.keys() - opposite.keys():
                row = rows[uid]
                if not row.get("deleted_at") and row.get("completion_state") == "completed":
                    slots.setdefault(row["set_number"], []).append(uid)
        for number, ids in slots.items():
            if any(uid in local for uid in ids) and any(uid in source for uid in ids):
                pairs.append({"session_exercise_id": move["id"], "set_number": number,
                              "set_uuids": sorted(ids)})
    return pairs


def _review_structure(svc, session, exported, parent, bases, catalog, result, proposal, aligned):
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
    structural = bool(changes or additions)
    if not structural and len(rows) < 2 and parent.state == "retry":
        return False
    if structural and session.get("deleted_at") and parent.state in {"older", "retry"}:
        raise TrainingError("训练已删除，旧文件不能修改隐藏的组，请核对来源")
    needs_review = not aligned
    # A source file may independently change several groups. If some would
    # apply while others need a decision, freeze one graph before any write.
    edits = set()
    if parent.state in {"changed", "collision", "pending"}:
        edits.add(needs_review)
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
            review = not _inherits(item, rows.get(key))
            if key in rows and payload["deleted_at"]:
                _, replacing = _compare_set(svc, rows[key], payload)
                review |= replacing
            needs_review |= review
            if item.state in {"changed", "collision", "pending"}:
                edits.add(review)
    if not structural and len(edits) < 2:
        return False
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
        proposal = {**proposal, "child_digest": session["child_digest"],
                    "source_structure": {"session": exported, "bases": evidence,
                                         "catalog": catalog, "source": parent.name}}
        if review := _branch_review(session, exported):
            proposal["source_structure"]["branch_review"] = review
        svc._mutate("import_session_revision", "session", sid, proposal, None,
                    before=lambda: {k: v for k, v in session.items() if k != "child_digest"},
                    base_revision=0, event_id=event_id)
    result["invalid"] += 1
    result["conflicted"] += 1
    result["errors"].append({"session_uuid": sid, "reason":
        "来源历史不完整、两端出现分叉或组内容与删除同时变化。本场未导入，请在场次冲突中核对整场记录。"})
    return True


def _branch_review(session, exported):
    """Compare directed identity links, never names, order or repetitions."""
    local = {i["id"]: i for i in session["exercises"]}
    incoming = {i["id"]: i for i in exported["exercises"]}
    retired = []
    for uid in local.keys() & incoming.keys():
        target = local[uid]["replaced_by_instance_id"]
        while target and target not in incoming:
            if target in retired or target not in local:
                raise TrainingError("本机替换链不完整，请核对备份")
            retired.append(target)
            target = local[target]["replaced_by_instance_id"]
    if not retired:
        return None

    def rows(moves, keys):
        return [{field: r.get(field) for field in (
            "set_uuid", "session_exercise_id", "load_value", "load_unit", "load_basis", "reps",
            "revision", "deleted_at", "completion_state",
        )} for key in sorted(keys) for r in moves[key]["sets"]]

    return {"instances": sorted(retired), "retire": rows(local, retired),
            "keep": rows(local, local.keys() - set(retired)),
            "incoming": rows(incoming, incoming.keys() - local.keys())}


def _settle_branch(svc, session, exported, *, keep_both):
    """Detach the old branch explicitly, preserving the old versions and their evidence."""
    review = _branch_review(session, exported)
    if not review:
        if keep_both:
            raise TrainingError("替换关系已变化，请重新核对")
        return
    ids = review["instances"]
    local = {i["id"]: i for i in session["exercises"]}
    offset = max(i["position"] for i in [*local.values(), *exported["exercises"]]) + 1
    children = {local[i]["replaced_by_instance_id"] for i in ids}
    for index, uid in enumerate(ids):
        item = local[uid]
        changes = {"position": offset + index}
        if not keep_both:
            for row in item["sets"]:
                if not row["deleted_at"]:
                    current = svc.get_set(row["set_uuid"])
                    svc.delete_set(row["set_uuid"], base_revision=current["revision"])
            changes.update(deleted_at=timestamp(), replaced_by_instance_id=None,
                           replacement_reason="已裁决退出本次替换，原组保留于删除历史")
        if uid not in children or not keep_both:
            changes["replaced_from_exercise_id"] = None
        _change_instance(svc, item, changes)


def _change_instance(svc, instance, changes, event_id=None):
    uid = instance["id"]

    def apply(old, eid, now):
        if "deleted_at" in changes or "replaced_from_exercise_id" in changes:
            svc._write_entity("session_exercise", old, changes)
            return svc.get_session_exercise(uid)
        return svc._apply_exercise_revision(old, **changes)

    return svc._mutate(
        "import_exercise_revision", "session_exercise", uid, changes, apply,
        before=lambda: svc.get_session_exercise(uid), base_revision=instance["revision"],
        event_id=event_id,
    )


def _apply_structure(svc, current, proposal, *, keep_both):
    """Apply only the graph frozen at review, under the validated parent and child revisions."""
    svc._check_session_conflicts(current)
    exported = proposal["session"]
    bases = _Sources(proposal["bases"], origin=proposal["session"].get("exchange_origin", {}))
    _validate_structure(exported, bases)
    _catalog(svc, proposal["catalog"])
    session = svc.get_session(current["session_uuid"])
    _settle_branch(svc, session, exported, keep_both=keep_both)
    result = Counter()
    _import_children(svc, session, exported, proposal["source"], bases, {}, result,
                     reviewed=True)
    _validate_structure(svc.get_session(current["session_uuid"]), _Sources({}))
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
            current = _import_instance(svc, session, {**instance, "replaced_by_instance_id": None, "deleted_at": None},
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
            if not existing and values["deleted_at"]:
                mutable += ("deleted_at",)
            if any(v != current.get(k) for k, v in values.items() if k not in mutable):
                raise TrainingError("不能追溯更换既有动作的条件、目录或计划。本场未导入")
            update = {k: values[k] for k in mutable}
            changed = _change_instance(svc, current, update, cursor.event_id)
        cursor.save(changed)


def _enclose(svc, current, incoming, event_id):
    """Keep both the old rows and incoming rows valid until the final projection."""
    expansion = {}
    for field, direction in (("started_at", -1), ("ended_at", 1)):
        if current.get(field) and incoming.get(field):
            change = datetime.fromisoformat(incoming[field]) - datetime.fromisoformat(current[field])
            if direction * change.total_seconds() > 0:
                expansion[field] = incoming[field]
    if not expansion:
        return current
    return svc.update_session(
        current["session_uuid"], expansion, base_revision=current["revision"],
        event_id=_id(event_id, "enclosing-window"),
    )


def _keys(session):
    yield "session:" + session["session_uuid"]
    for instance in session["exercises"]:
        yield "exercise:" + instance["id"]
        yield from (r["set_uuid"] for r in instance["sets"])


def _condition_recovery(exported):
    """Plan deterministic, separate positions, never convert the historical loads."""
    return [{
        "set_uuid": row["set_uuid"], "original_instance": instance["id"],
        "revision": row["revision"], "load_value": row.get("load_value"), "load_unit": row.get("load_unit"),
        "deleted": bool(row.get("deleted_at")), "stored_condition": row["condition"], "parent_condition": instance["condition"],
        "separate_instance": _id("measurement", exported["session_uuid"], instance["id"], row["condition"]),
    } for instance in exported["exercises"] for row in instance["sets"]
        if row.get("condition") and row["condition"] != instance.get("condition")]


def _separate_conditions(exported, histories):
    recovery = {item["set_uuid"]: item for item in _condition_recovery(exported)}
    extras = {}
    position = max(i["position"] for i in exported["exercises"]) + 1
    for instance in exported["exercises"]:
        for row in list(instance["sets"]):
            uid = row["set_uuid"]
            if uid not in recovery:
                continue
            identity = recovery[uid]["separate_instance"]
            definition = instance["catalog_id"], instance["definition_version"]
            condition = row["condition"]
            if (condition["exercise_id"], condition["definition_version"]) != definition:
                raise TrainingError(f"组 {uid} 与原动作定义不一致，请先核对完整备份")
            action = extras.setdefault(identity, {
                **instance, "id": identity, "sets": [], "revision": 1,
                "condition": condition, "condition_json": json_text(condition),
                "position": position + len(extras), "replaced_from_exercise_id": None,
                "replaced_by_instance_id": None, "replacement_reason": None,
            })
            row["legacy_recovery"] = {**recovery[uid], "source_bases": histories.pop(uid, None)}
            row["session_exercise_id"] = identity
            row.pop("source_bases", None)
            instance["sets"].remove(row)
            action["sets"].append(row)
            for slot in exported.get("plan_slots", []):
                if slot["set_uuid"] == uid:
                    slot["session_exercise_id"] = identity
    exported["exercises"].extend(extras.values())
    return extras


def condition_review(svc, session):
    """Show the same split on an upgraded desktop and on a legacy file."""
    repairs = _condition_recovery(session)
    if not repairs:
        return None
    return {"session_uuid": session["session_uuid"], "target": _target(svc.repo),
            "revision": session["revision"], "children": session["child_digest"], "repairs": repairs}


def repair_condition_owners(svc, review):
    """Confirm a measured condition, retaining the prior owner and both original snapshots."""
    sid = review["session_uuid"]

    def apply(_, eid, now):
        session = svc.get_session(sid)
        if session.get("deleted_at") or condition_review(svc, session) != review:
            raise TrainingError("训练已删除或原组发生变化，请核对后重新确认")
        svc._check_session_conflicts(session)
        for uid, instance in _separate_conditions(session, {}).items():
            destination = _import_instance(svc, session, instance, eid)
            if destination["condition"] != instance["condition"]:
                raise TrainingError("原组条件与当前动作定义不符，已取消修复")
            for row in instance["sets"]:
                key = row["set_uuid"]

                def move(old, event, recorded, target=uid):
                    svc._write_entity("set", old, {"session_exercise_id": target})
                    return svc.get_set(old["set_uuid"])

                changed = svc._mutate("repair_condition_owner", "set", key, row["legacy_recovery"], move,
                    before=lambda key=key: svc.get_set(key), event_id=_id(eid, key),
                    base_revision=row["revision"], occurred_at=row.get("ended_at") or row.get("started_at"))
                if changed["status"] != "saved":
                    raise TrainingError("原组已变化，请重新核对")
        _validate_structure(svc.get_session(sid), _Sources({}))
        return {"session_uuid": sid, "repaired": [x["set_uuid"] for x in review["repairs"]]}

    return svc._mutate("review_conditions", "condition_review", sid, review, apply,
                       event_id=_id("review_conditions", review), invalidates=False)


def _target(repo):
    return digest([str(repo.path.resolve()), repo.workspace_uuid, repo.activation_id])


def _plan(svc, exported):
    sid = exported["session_uuid"]
    existing = svc.conn.execute(
        "SELECT id FROM strength_session WHERE session_uuid=? AND user_id=?", (sid, svc.user_id),
    ).fetchone()
    current = None if not existing else svc.get_session(sid)
    keys = set(_keys(exported))
    if current:
        keys.update(_keys(current))
    affected = {v.removeprefix("session:").removeprefix("exercise:") for v in keys}
    conflicts = [c["id"] for c in svc.list_conflicts() if c["entity_id"] in affected]
    if current:
        current.pop("rest_timer", None)
    baseline = {
        "target": _target(svc.repo), "current": current,
        "conflicts": conflicts,
        "heads": [dict(receipt) for key in sorted(keys) if (receipt := _import_record(svc, key))],
    }
    return {"session_uuid": sid, "basis": digest(baseline), "conflicts": conflicts,
            "revision": current and current["revision"], "incoming": exported.get("revision"),
            "deleting": bool(exported.get("deleted_at")),
            "condition_recovery": _condition_recovery(exported),
            "changes": [{"set_uuid": r["set_uuid"], "revision": r.get("revision"),
                         "deleting": bool(r.get("deleted_at")), "reps": r.get("reps"),
                         "load_value": r.get("load_value"), "load_unit": r.get("load_unit"),
                         "load_basis": _display_basis(r)}
                        for i in exported["exercises"] for r in i["sets"]],
            "parallel_sets": _parallel_sets(current, exported) if current else [],
            "branches": current and _branch_review(current, exported)}


def import_training(repo, path, *, source_name="training_file", preview=None,
                    verified_legacy_source=False, legacy_choices=None) -> dict:
    data = _read(path)
    if preview is not None and (preview["sha256"] != data["_sha256"] or preview.get("target") != _target(repo)):
        raise TrainingError("文件已改变，请重新预览")
    if data.get("legacy_csv"):
        result = import_strength_rows(data["rows"], data["columns"], repo, sha256=data["_sha256"],
                                      preview=preview, choices=legacy_choices)
        return {"format": "legacy_csv", **result, "load_basis": "unknown"}
    if legacy_choices is not None and (preview is None or not isinstance(legacy_choices, dict)
                                       or not data.get("legacy_unassigned_sets")):
        raise TrainingError("请先预览，再按行核对旧记录")
    svc = TrainingService(repo)
    result = {
        "new": 0,
        "duplicate": 0,
        "updated": 0,
        "deleted": 0,
        "restored": 0,
        "sessions_deleted": 0,
        "sessions_restored": 0,
        "sessions_updated": 0,
        "conflicted": 0,
        "invalid": 0,
        "errors": [],
    }
    events_by_entity = {}
    for event in data.get("source_events", []):
        events_by_entity.setdefault(event.get("entity_id"), []).append(event)
    histories = _source_bases(svc, data.get("source_events", [])) if data["schema_version"] == LEGACY else {}
    sessions = data.get("sessions", [])
    plans = {p["session_uuid"]: p for p in (preview or {}).get("plan", [])}
    if preview is not None:
        with repo.transaction():
            _check_legacy_plan(repo, data.get("legacy_unassigned_sets", ()), preview, legacy_choices)
            if any(_plan(svc, session) != plans.get(session["session_uuid"]) for session in sessions):
                raise TrainingError("主库、原组或冲突发生了变化，请重新预览")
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
                if exported.get("_invalid"):
                    raise TrainingError(exported["_invalid"])
                if preview is not None and _plan(svc, exported) != plans[identity]:
                    raise TrainingError("原组或冲突发生了变化，请重新预览")
                if occurrences[identity] != 1:
                    raise TrainingError("同一文件包含同一场次的多份快照，未导入该场，请核对来源")
                if data["schema_version"] == LEGACY:
                    if _condition_recovery(exported):
                        if preview is None:
                            raise TrainingError("旧组口径与动作不同，请先预览并核对逐组分开定位的方案")
                        _separate_conditions(exported, histories)
                    if data.get("requires_legacy_review"):
                        if preview is None or verified_legacy_source is not True:
                            raise TrainingError("旧 CSV 没有裁决状态，请预览并单独确认已核实原库无未决冲突")
                        exported["exchange_origin"] = {"legacy_checked": data["_sha256"]}
                bases = _Sources(histories, origin=exported.get("exchange_origin", {}))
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
                if not existing and exported.get("_unverified"):
                    raise TrainingError("来源证明已损坏，请核对原件后重新导出")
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
                snapshot = data["schema_version"] == VERSION and len(fields) == len(_SESSION_FIELDS)
                parent = _Revision(svc, source_name, key,
                                   {**fields, "revision": exported.get("revision"), "snapshot": snapshot,
                                    "source_bases": exported.get("source_bases")}, _session_proof(fields), bases)
                proposal, aligned = _session_proposal(parent, session, existing=existing)
                # For a known session, a deletion is one parent operation.
                # Its children are evidence, never writes that can advance the
                # cursor before validation, including during a retry.
                if existing and fields.get("deleted_at"):
                    _import_parent(svc, parent, exported, existing, result, bases, proposal, aligned)
                    continue
                if existing:
                    if _review_structure(svc, session, exported, parent, bases, catalog, result, proposal, aligned):
                        continue
                    _catalog(svc, catalog)
                # Expand before accepting a backfill. Contract only after its
                # sets move inside. Both directions use the same transaction.
                parent_first = session.get("deleted_at")
                if existing and not parent_first and parent.state == "changed" and aligned:
                    session = _enclose(svc, session, proposal["fields"], parent.event_id)
                if parent_first:
                    if not _import_parent(svc, parent, exported, existing, result, bases, proposal, aligned):
                        if parent.state in {"older", "retry"}:
                            raise TrainingError("训练已删除，旧文件不能修改隐藏的组，请核对来源")
                        continue
                    session = svc.get_session(identity)
                parallel = _parallel_sets(session, exported) if existing else []
                _import_children(svc, session, exported, source_name, bases, events_by_entity, result)
                result["conflicted"] += svc._review_parallel_sets(parallel)
                if not parent_first:
                    _import_parent(svc, parent, exported, existing, result, bases, proposal, aligned)
                _validate_structure(svc.get_session(identity), _Sources({}))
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
                session_id, created = None, False
                if session is not None:
                    allowed = {k: session[k] for k in
                               ("session_date", "started_at", "name", "source", "notes", "fingerprint")
                               if session.get(k) is not None}
                    if not allowed.get("session_date"):
                        raise TrainingError("旧格式场次缺少日期")
                    session_id, created = svc._insert_legacy_session(
                        **allowed, imported_deleted_at=session.get("deleted_at"),
                    )
                ids, pending = _import_legacy_rows(svc, rows, session_id, source_name, preview, legacy_choices)
                saved = len(ids)
                if session and not created and saved and session.get("source") == "manual":
                    raise TrainingError("旧整场记录已存在但原组标识不同，未追加，请核对原件")
                svc.record_legacy_creation(
                    {"session_id": session_id, "session_inserted": created, "set_ids": ids}, ids,
                    {"source": source_name, "sha256": data["_sha256"], "session": session}, imported=True)
        except (TrainingError, ValueError, TypeError, AttributeError) as exc:
            result["invalid"] += 1
            result["errors"].append({"legacy_fingerprint": (session or {}).get("fingerprint"),
                                     "reason": f"旧格式记录与本机不一致，本场未导入。{exc}"})
            continue
        result["new"] += saved
        result["duplicate"] += len(rows) - saved - pending
        if pending:
            result["pending"] = pending
    return result
