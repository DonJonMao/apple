"""Persistent training lifecycle using the existing Repository connection.

All public mutations are local and transactional. Events identify requests, UUIDs
identify real sessions/sets, and revisions expose competing edits. Public catalog
seeds and private user edits remain separate from any literature search index.
"""

from __future__ import annotations

import hashlib
import json
from collections import OrderedDict
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Optional
from uuid import NAMESPACE_URL, uuid4, uuid5
from zoneinfo import ZoneInfo

from healthzip.copying import isolated_copy
from healthzip.db.repository import connection_transaction

from .history_candidates import latest_values_as_of, register_history_functions
from .ontology import (
    OUTCOME_PLAN_FIELDS,
    overlay_plan_goals,
    session_plan_goals,
    validate_plan_goals,
    validate_scoped_goals,
)
from .rest import infer_rest
from .schema import (
    EVENT_END_SQL,
    EVENT_QUERY_PROJECTION,
    EVENT_SESSION_SQL,
    EVENT_START_SQL,
    TRAINING_SCHEMA_VERSION,
    migrate_training,
)
from .semantics import (
    LOAD_BASES,
    MEASUREMENT_MODES,
    TrainingError,
    condition_snapshot,
    json_text,
    load_semantics,
    numeric,
    timestamp,
)

SET_STATES = {"draft", "in_progress", "completed", "aborted", "skipped"}
SET_TYPES = {"warmup", "work", "assessment", "other"}
STOP_REASONS = {
    "plan_target",
    "target_rir",
    "volitional_failure",
    "fatigue",
    "technical_limit",
    "pain",
    "other",
    "unknown",
}
SESSION_STATES = {"draft", "in_progress", "paused", "completed", "aborted"}
SCALES = {"cr10": (0, 10), "borg6_20": (6, 20), "rir_rpe10": (1, 10)}
SESSION_SCALES = {**SCALES, "Foster_modified_CR10": (0, 10)}
# Increase this revision whenever training initialization gains an additive
# migration, including additions that retain the public training schema version.
TRAINING_INITIALIZATION_VERSION = "training-service-init-v2"
TRAINING_INITIALIZATION_KEY = "training_service_initialization"
_REPORT_EVENT_READS = ContextVar("healthzip_report_training_events", default=None)
_REPORT_EVENT_ROW_CACHE_LIMIT = 32768


@contextmanager
def report_event_reads(repo):
    """Bounded, read-only replay input sharing for one explicit report."""
    # Complete query results and pure row decodes have separate lifetimes.
    # A transaction must re-read SQL after a savepoint rollback, while an exact
    # row value remains safe to decode once across different query windows.
    token = _REPORT_EVENT_READS.set((repo, OrderedDict(), OrderedDict()))
    try:
        yield
    finally:
        _REPORT_EVENT_READS.reset(token)


def _decode(row) -> Optional[dict]:
    if row is None:
        return None
    result = dict(row)
    for key, value in list(result.items()):
        if key.endswith("_json"):
            result[key[:-5]] = json.loads(value) if value is not None else None
    if "condition" in result:
        result["reviewed_anatomy_snapshot"] = (result["condition"] or {}).get(
            "reviewed_anatomy_snapshot"
        )
    return result


def _uuid(event_id: str, suffix: str) -> str:
    return str(uuid5(NAMESPACE_URL, f"healthzip:{event_id}:{suffix}"))


_ACTUAL_FIELDS = {
    "completion_state",
    "set_type",
    "load_value",
    "load_unit",
    "reps",
    "rir",
    "rpe",
    "rir_qualifier",
    "rpe_scale",
    "duration_s",
    "distance_m",
    "body_mass_kg",
    "added_load_kg",
    "assistance_value",
    "stop_reason",
    "started_at",
    "ended_at",
    "pain_flag",
    "quality_note",
    "quality_status",
    "notes",
    "source_method",
    "source_record_id",
    "relation_kind",
    "relation_group_id",
    "parent_set_uuid",
    "reference_set",
    "set_number",
    "rest_recorded_s",
    "rest_recorded_method",
}


def _merge_feedback(previous, patch):
    """A sparse correction keeps unrelated answers, including nested answers."""
    if not isinstance(patch, dict):
        raise TrainingError("请按字段补记反馈，用空值明确清除对应项")
    result = dict(previous) if isinstance(previous, dict) else {}
    for key, value in patch.items():
        result[key] = _merge_feedback(result.get(key), value) if isinstance(value, dict) else value
    return result


class TrainingService:
    def __init__(self, repo, user_id: str = "local", device_id: str = "local", *, initialize=True):
        if not user_id.strip() or not device_id.strip():
            raise TrainingError("user_id/device_id 不能为空")
        self.repo, self.conn = repo, repo.conn
        self.user_id, self.device_id = user_id, device_id
        register_history_functions(self.conn)
        # Repository already ensures the schema. Read-only summaries do not
        # need catalog seeding and must not wait for an unrelated writer.
        if not initialize:
            return
        seed_bytes = Path(__file__).with_name("exercise_catalog_seed.json").read_bytes()
        initialization = (
            TRAINING_INITIALIZATION_VERSION + ":" + hashlib.sha256(seed_bytes).hexdigest()
        )
        if self._initialization_ready(initialization):
            return
        with self._transaction():
            # A concurrent initializer may have completed while we waited for
            # the write lock. Read its committed markers before running DDL.
            if self._initialization_ready(initialization):
                return
            migrate_training(self.conn)
            self._seed_catalog(json.loads(seed_bytes))
            from .catalog_import import migrate_default_recording_modes

            migrate_default_recording_modes(self.conn)
            self.conn.execute(
                "INSERT INTO schema_meta(key,value) VALUES(?,?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (TRAINING_INITIALIZATION_KEY, initialization),
            )

    def _initialization_ready(self, initialization):
        metadata = dict(self.conn.execute(
            "SELECT key,value FROM schema_meta WHERE key IN (?,?,?,?,?)",
            (TRAINING_INITIALIZATION_KEY, "training_schema_version", "training_data_version",
             "training_event_query_projection", "training_last_values_projection"),
        ))
        return (
            metadata.get(TRAINING_INITIALIZATION_KEY) == initialization
            and metadata.get("training_schema_version") == str(TRAINING_SCHEMA_VERSION)
            and "training_data_version" in metadata
            and metadata.get("training_event_query_projection") == EVENT_QUERY_PROJECTION
            and metadata.get("training_last_values_projection") == "1"
        )

    def _transaction(self):
        return connection_transaction(self.conn, immediate=True)

    def _seed_catalog(self, seed=None):
        if seed is None:
            seed = json.loads(Path(__file__).with_name("exercise_catalog_seed.json").read_text())
        with self._transaction():
            for item in seed["exercises"]:
                self.conn.execute(
                    "INSERT OR IGNORE INTO exercise_catalog(exercise_id,definition_version,owner_id,name,definition_json,custom,active,created_at) VALUES(?,?,?,?,?,0,1,?)",
                    (
                        item["exercise_id"],
                        item["definition_version"],
                        "public",
                        item["name_zh"],
                        json_text(item),
                        seed["created_date"],
                    ),
                )
            self.conn.execute(
                "INSERT OR IGNORE INTO schema_meta(key,value) VALUES('training_data_version','0')"
            )

    def data_version(self) -> str:
        row = self.conn.execute(
            "SELECT value FROM schema_meta WHERE key='training_data_version'"
        ).fetchone()
        return row[0] if row is not None else "0"

    def _invalidate(
        self,
        event_id: str,
        entity_type: str,
        entity_id: str,
        affected_from=None,
        *,
        mark_recommendations_stale=True,
    ):
        self.conn.execute(
            "UPDATE schema_meta SET value=CAST(value AS INTEGER)+1 WHERE key='training_data_version'"
        )
        self.conn.execute(
            "INSERT INTO training_invalidation(event_id,user_id,entity_type,entity_id,affected_from,created_at) VALUES(?,?,?,?,?,?)",
            (event_id, self.user_id, entity_type, entity_id, affected_from, timestamp()),
        )
        # Frozen inputs are never rewritten; current display may flag them stale.
        if mark_recommendations_stale:
            self.conn.execute(
                "UPDATE training_recommendation SET stale=1 WHERE user_id=?", (self.user_id,)
            )
        if self.conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='analysis_run'"
        ).fetchone():
            columns = {r[1] for r in self.conn.execute("PRAGMA table_info(analysis_run)")}
            if "invalidated_at" in columns:
                self.conn.execute(
                    "UPDATE analysis_run SET invalidated_at=? WHERE invalidated_at IS NULL",
                    (timestamp(),),
                )
        for table in ("daily_feature", "insight"):
            if self.conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)
            ).fetchone():
                # These caches have no revision history; preserve source facts and
                # immutable recommendations, rebuild caches on the next analysis.
                self.conn.execute(f"DELETE FROM {table}")

    def pending_invalidations(self) -> list[dict]:
        return [
            dict(r)
            for r in self.conn.execute(
                "SELECT * FROM training_invalidation WHERE user_id=? AND status='pending' ORDER BY id",
                (self.user_id,),
            )
        ]

    def mark_recomputed(self, analysis_version: str, through_id: int):
        with self._transaction():
            self.conn.execute(
                "UPDATE training_invalidation SET status='recomputed',analysis_version=? WHERE user_id=? AND status='pending' AND id<=?",
                (analysis_version, self.user_id, through_id),
            )

    def _mutate(
        self,
        action: str,
        kind: str,
        identity: str,
        payload: dict,
        apply: Callable,
        *,
        event_id: Optional[str] = None,
        base_revision=None,
        before: Optional[Callable] = None,
        occurred_at=None,
        invalidates=True,
        force_conflict=False,
        verify_fields=False,
    ) -> dict:
        event_id = event_id or str(uuid4())
        request = {
            "action": action,
            "kind": kind,
            "identity": str(identity),
            "payload": payload,
            "base_revision": base_revision,
        }
        digest = hashlib.sha256(json_text(request).encode()).hexdigest()
        with self._transaction():
            saved = self.conn.execute(
                "SELECT * FROM training_event WHERE event_id=?", (event_id,)
            ).fetchone()
            if saved:
                if saved["user_id"] != self.user_id or saved["payload_hash"] != digest:
                    raise TrainingError("event_id 已用于其他请求；重试必须使用相同请求内容")
                result = json.loads(saved["result_json"])
                return {**result, "replayed": True}
            current = before() if before else None
            # Read-modify-write needs a real observed revision. Only inverses and
            # multi-entity field checks validate their read set inside apply().
            if base_revision is not None:
                if type(base_revision) is not int or not 0 <= base_revision < 2**63:
                    raise TrainingError("修订必须为非负整数，请重新核对记录")
            elif current is not None and not verify_fields:
                raise TrainingError("缺少已核对的修订，请保留输入并刷新后确认")
            recorded = timestamp()
            occurred = timestamp(occurred_at) if occurred_at else recorded
            if force_conflict or (base_revision is not None and (
                current is None or current.get("revision") != base_revision
            )):
                conflict_id = _uuid(event_id, "conflict")
                result = {
                    "status": "conflicted",
                    "conflict_id": conflict_id,
                    "event_id": event_id,
                    "current_revision": current.get("revision") if current else None,
                    "current": current,
                    "proposed": payload,
                }
                self.conn.execute(
                    "INSERT INTO training_conflict(id,user_id,event_id,entity_type,entity_id,base_revision,current_revision,current_json,proposed_json,created_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
                    (
                        conflict_id,
                        self.user_id,
                        event_id,
                        kind,
                        str(identity),
                        base_revision,
                        current.get("revision") if current else None,
                        json_text(current),
                        json_text(payload),
                        recorded,
                    ),
                )
                after, status = current, "conflicted"
                if kind in {"set", "session"}:
                    self._invalidate(event_id, kind, str(identity), recorded)
            else:
                result = apply(current, event_id, recorded)
                if result is None:
                    result = {}
                if (
                    kind == "set"
                    and action in {"add_set", "edit_set", "delete_set", "undo_event"}
                    and result.get("set_uuid")
                ):
                    self._rederive_session_rest(
                        result["session_id"], event_id, recorded, result["id"]
                    )
                    result = {**result, **self.get_set(result["id"])}
                result = {"status": "saved", **result, "event_id": event_id}
                after, status = result, "applied"
                if (kind == "set" and action in {"add_set", "edit_set", "undo_event"}
                        and result.get("completion_state") in {"completed", "in_progress", "aborted"}
                        or kind == "session" and action == "update_session"
                        and result.get("session_status") in {"completed", "aborted"}):
                    from .session_review import record_work_boundary

                    record_work_boundary(self, kind=kind, action=action, result=result,
                                         source_event_id=event_id, recorded_at=recorded)
                if invalidates:
                    self._invalidate(event_id, kind, str(identity), occurred)
            self.conn.execute(
                "INSERT INTO training_event(event_id,user_id,device_id,entity_type,entity_id,action,base_revision,payload_hash,payload_json,occurred_at,recorded_at,status,before_json,after_json,result_json) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    event_id,
                    self.user_id,
                    self.device_id,
                    kind,
                    str(identity),
                    action,
                    base_revision,
                    digest,
                    json_text(payload),
                    occurred,
                    recorded,
                    status,
                    json_text(current) if current is not None else None,
                    json_text(after) if after is not None else None,
                    json_text(result),
                ),
            )
            # Ordinary recording and plan edits never create, revoke or move a
            # research reference designation. Existing identities remain in
            # their original events; new designations require the explicit
            # optional reference action.
            return result

    def get_exercise(self, exercise_id: str, version: Optional[int] = None) -> dict:
        sql = "SELECT * FROM exercise_catalog WHERE exercise_id=? AND owner_id IN ('public',?)"
        args = [exercise_id, self.user_id]
        if version is not None:
            sql += " AND definition_version=?"
            args.append(version)
        row = self.conn.execute(sql + " ORDER BY definition_version DESC LIMIT 1", args).fetchone()
        if row is None:
            raise TrainingError("找不到此动作")
        result = json.loads(row["definition_json"])
        result.update(
            custom=bool(row["custom"]),
            owner_id=row["owner_id"],
            name=row["name"],
            revision=row["revision"],
            active=bool(row["active"]),
        )
        return result

    def search_exercises(
        self,
        query: str = "",
        *,
        regions=None,
        equipment=None,
        patterns=None,
        load_bases=None,
        view: str = "all",
    ) -> list[dict]:
        if view not in {"all", "recent", "favorites", "custom"}:
            raise TrainingError("未知动作视图")
        rows = self.conn.execute(
            "SELECT c.* FROM exercise_catalog c WHERE owner_id IN ('public',?) AND active=1 "
            "AND definition_version=(SELECT MAX(definition_version) FROM exercise_catalog x WHERE x.exercise_id=c.exercise_id)",
            (self.user_id,),
        )
        prefs = {
            r["exercise_id"]: dict(r)
            for r in self.conn.execute(
                "SELECT * FROM exercise_preference WHERE user_id=?", (self.user_id,)
            )
        }
        aliases = {}
        for r in self.conn.execute("SELECT * FROM exercise_alias WHERE user_id=?", (self.user_id,)):
            aliases.setdefault(r["exercise_id"], []).append(r["alias"])
        result = []
        presentations = {
            r["local_exercise_id"]: json.loads(r["content_json"])
            for r in self.conn.execute(
                "SELECT local_exercise_id,content_json FROM catalog_presentation WHERE is_current=1"
            )
        }
        for row in rows:
            item = json.loads(row["definition_json"])
            key = item["exercise_id"]
            item.update(presentations.get(key, {}))
            pref = prefs.get(key, {})
            item.update(
                name=item.get("name_zh", row["name"]),
                revision=row["revision"],
                custom=bool(row["custom"]),
                favorite=bool(pref.get("favorite")),
                last_used_at=pref.get("last_used_at"),
                user_aliases=aliases.get(key, []),
            )
            haystack = " ".join(
                [
                    item["name"],
                    item.get("name_en", ""),
                    key,
                    *item.get("aliases_zh", []),
                    *item["user_aliases"],
                ]
            ).casefold()
            if query.casefold() not in haystack:
                continue
            if regions and not set(regions).intersection(item.get("display_regions", [])):
                continue
            if equipment and item["equipment_type"] not in equipment:
                continue
            if patterns and not set(patterns).intersection(item.get("movement_patterns", [])):
                continue
            if load_bases and item["default_load_basis"] not in load_bases:
                continue
            if view == "favorites" and not item["favorite"]:
                continue
            if view == "recent" and not item["last_used_at"]:
                continue
            if view == "custom" and not item["custom"]:
                continue
            result.append(item)
        if query:

            def score(item):
                names = [
                    item["name"],
                    item.get("name_en", ""),
                    item["exercise_id"],
                    *item.get("aliases_zh", []),
                    *item["user_aliases"],
                ]
                query_folded = query.casefold()
                return (
                    0
                    if any(x.casefold() == query_folded for x in names)
                    else 1
                    if any(x.casefold().startswith(query_folded) for x in names)
                    else 2,
                    item["name"],
                )

            return sorted(result, key=score)
        return sorted(
            result, key=lambda x: (x.get("last_used_at") or "", x["name"]), reverse=view == "recent"
        )

    def search_catalog(self, query="", *, offset=0, limit=30, **filters):
        from .catalog_import import published_snapshot

        if offset < 0 or not 1 <= limit <= 200:
            raise TrainingError("目录分页参数无效")
        rows = self.search_exercises(query, **filters)
        return {
            "items": rows[offset : offset + limit],
            "total": len(rows),
            "offset": offset,
            "limit": limit,
            "snapshot_id": published_snapshot(self.conn),
        }

    def exercise_details(self, exercise_id, version=None):
        from .catalog_import import presentation
        from .catalog_media import media_for

        item = self.get_exercise(exercise_id, version)
        item.update(presentation(self.conn, exercise_id))
        item["name"] = item.get("name_zh", item["name"])
        item["media"] = media_for(self.conn, exercise_id)
        item["media_availability"] = (
            "none_in_source"
            if not item["media"]
            else "ready"
            if any(m["local_path"] for m in item["media"])
            else "unavailable"
        )
        return item

    def create_exercise(
        self,
        name: str,
        recording_mode: str,
        equipment_type: str,
        load_basis: str,
        *,
        regions=None,
        aliases=None,
        exercise_id=None,
        event_id=None,
        movement_patterns=None,
        derived_from=None,
        variant_notes=None,
        side=None,
    ) -> dict:
        if not name.strip() or not equipment_type.strip():
            raise TrainingError("动作名称和器械类型必填")
        if recording_mode not in MEASUREMENT_MODES or load_basis not in LOAD_BASES:
            raise TrainingError("请选择有效记录模式与负荷口径")
        event_id = event_id or str(uuid4())
        exercise_id = exercise_id or "custom." + _uuid(event_id, "exercise")
        definition = {
            "exercise_id": exercise_id,
            "definition_version": 1,
            "name_zh": name.strip(),
            "recording_mode": recording_mode,
            "equipment_type": equipment_type,
            "default_load_basis": load_basis,
            "display_regions": regions or [],
            "aliases_zh": aliases or [],
            "movement_patterns": movement_patterns or [],
            "scientific_review": {"status": "unreviewed", "source_ids": []},
            "muscle_participation_proposals": [],
            "status": "private_custom",
            "derived_from": derived_from,
            "variant_notes": variant_notes,
            "side": side,
        }

        def apply(current, eid, now):
            self.conn.execute(
                "INSERT INTO exercise_catalog(exercise_id,definition_version,owner_id,name,definition_json,custom,active,created_at) VALUES(?,1,?,?,?,1,1,?)",
                (exercise_id, self.user_id, name.strip(), json_text(definition), now),
            )
            return self.get_exercise(exercise_id)

        return self._mutate(
            "create_exercise", "exercise", exercise_id, definition, apply, event_id=event_id
        )

    def update_exercise(
        self, exercise_id: str, changes: dict, *, base_revision: int, event_id=None
    ) -> dict:
        allowed = {
            "name_zh",
            "aliases_zh",
            "recording_mode",
            "equipment_type",
            "default_load_basis",
            "display_regions",
            "movement_patterns",
            "variant_of",
        }
        if set(changes) - allowed:
            raise TrainingError("只能修改明确的动作目录字段；科学审核须走证据审核流程")
        existing = self.get_exercise(exercise_id)
        if not existing["custom"] or existing["owner_id"] != self.user_id:
            raise TrainingError("公共动作请添加用户别名或复制为自定义变式")

        def before():
            item = self.get_exercise(exercise_id)
            return item

        def apply(old, eid, now):
            changed = {**old, **changes}
            if (
                changed["recording_mode"] not in MEASUREMENT_MODES
                or changed["default_load_basis"] not in LOAD_BASES
            ):
                raise TrainingError("无效记录模式或口径")
            # Label-only edits preserve semantic version and therefore comparison identity.
            semantic = any(
                key in changes and changes[key] != old.get(key)
                for key in ("recording_mode", "equipment_type", "default_load_basis", "variant_of")
            )
            if semantic:
                changed["definition_version"] += 1
                changed["revision"] = old["revision"] + 1
                self.conn.execute(
                    "INSERT INTO exercise_catalog(exercise_id,definition_version,owner_id,name,definition_json,custom,active,created_at,revision) VALUES(?,?,?,?,?,1,1,?,?)",
                    (
                        exercise_id,
                        changed["definition_version"],
                        self.user_id,
                        changed["name_zh"],
                        json_text(changed),
                        now,
                        changed["revision"],
                    ),
                )
            else:
                self.conn.execute(
                    "UPDATE exercise_catalog SET name=?,definition_json=?,revision=revision+1 WHERE exercise_id=? AND definition_version=?",
                    (
                        changed["name_zh"],
                        json_text(changed),
                        exercise_id,
                        old["definition_version"],
                    ),
                )
            return self.get_exercise(exercise_id)

        return self._mutate(
            "update_exercise",
            "exercise",
            exercise_id,
            changes,
            apply,
            event_id=event_id,
            base_revision=base_revision,
            before=before,
        )

    def add_alias(self, exercise_id: str, alias: str):
        self.get_exercise(exercise_id)
        if not alias.strip():
            raise TrainingError("别名不能为空")
        with self._transaction():
            self.conn.execute(
                "INSERT OR IGNORE INTO exercise_alias(user_id,exercise_id,alias) VALUES(?,?,?)",
                (self.user_id, exercise_id, alias.strip()),
            )

    def favorite(self, exercise_id: str, enabled: bool = True):
        self.get_exercise(exercise_id)
        with self._transaction():
            self.conn.execute(
                "INSERT INTO exercise_preference(user_id,exercise_id,favorite) VALUES(?,?,?) ON CONFLICT(user_id,exercise_id) DO UPDATE SET favorite=excluded.favorite",
                (self.user_id, exercise_id, int(enabled)),
            )

    def create_equipment(
        self,
        label: str,
        equipment_type: str,
        configuration=None,
        *,
        equipment_id=None,
        event_id=None,
    ) -> dict:
        if not label.strip() or not equipment_type.strip():
            raise TrainingError("器械标签和类型必填")
        event_id = event_id or str(uuid4())
        identity = equipment_id or _uuid(event_id, "equipment")
        config = configuration or {}
        if config.get("load_step") is not None:
            if numeric(config["load_step"], "load_step") == 0:
                raise TrainingError("器械步长必须大于0")
            if config.get("step_basis") not in LOAD_BASES or not config.get("step_source"):
                raise TrainingError("器械步长须记录口径和用户确认/厂家来源")
        if config.get("available_loads") is not None:
            if not isinstance(config["available_loads"], list):
                raise TrainingError("可用负荷档位须为列表")
            for value in config["available_loads"]:
                numeric(value, "available_loads")
            if not config.get("step_source") or config.get("step_basis") not in LOAD_BASES:
                raise TrainingError("可用档位须记录物理口径和确认来源")

        def apply(old, eid, now):
            self.conn.execute(
                "INSERT INTO equipment_instance(id,user_id,label,equipment_type,configuration_json,revision,created_at) VALUES(?,?,?,?,?,1,?)",
                (identity, self.user_id, label.strip(), equipment_type, json_text(config), now),
            )
            return self.get_equipment(identity)

        return self._mutate(
            "create_equipment",
            "equipment",
            identity,
            {"label": label, "equipment_type": equipment_type, "configuration": config},
            apply,
            event_id=event_id,
            invalidates=False,
        )

    def get_equipment(self, equipment_id: str) -> dict:
        item = _decode(
            self.conn.execute(
                "SELECT * FROM equipment_instance WHERE id=? AND user_id=?",
                (equipment_id, self.user_id),
            ).fetchone()
        )
        if not item:
            raise TrainingError("找不到此器械实例")
        return item

    def list_equipment(self) -> list[dict]:
        return [
            _decode(r)
            for r in self.conn.execute(
                "SELECT * FROM equipment_instance WHERE user_id=? ORDER BY label", (self.user_id,)
            )
        ]

    def _condition(self, exercise_id: str, condition: dict, version=None) -> dict:
        exercise = self.get_exercise(exercise_id, version)
        if condition.get("equipment_instance_id"):
            equipment = self.get_equipment(condition["equipment_instance_id"])
            if equipment["equipment_type"] != exercise["equipment_type"]:
                raise TrainingError("器械实例与所选动作器械类型不一致")
        return condition_snapshot(exercise, condition, self.user_id)

    def _anatomy_condition(self, condition):
        """Derive instrument provenance from the recorded equipment instance."""
        identity = condition.get("equipment_instance_id")
        equipment = self.get_equipment(identity) if identity else {}
        return {
            **condition, "equipment_type": equipment.get("equipment_type"),
            "machine_model": (equipment.get("configuration") or {}).get("machine_model"),
        }

    def _items(self, items: list[dict]) -> list[dict]:
        if not isinstance(items, list):
            raise TrainingError("模板动作必须是列表")
        result = []
        for item in items:
            exercise = self.get_exercise(item["exercise_id"], item.get("definition_version"))
            frozen = item.get("exercise_snapshot") or exercise
            if any(
                frozen.get(key) != exercise.get(key)
                for key in (
                    "exercise_id",
                    "definition_version",
                    "recording_mode",
                    "equipment_type",
                    "default_load_basis",
                )
            ):
                raise TrainingError("模板冻结定义与指定版本不一致")
            condition = self._condition(
                item["exercise_id"], item.get("condition") or {}, item.get("definition_version")
            )
            from .anatomy import bind_mapping, template_mapping_reference
            from .mapping_contract import is_versioned_mapping

            original_mapping = (item.get("condition") or {}).get("reviewed_anatomy_snapshot")
            has_frozen_time = isinstance(original_mapping, dict) and bool(
                original_mapping.get("frozen_at")
            )
            anatomy_condition = (self._anatomy_condition(condition)
                                 if is_versioned_mapping(original_mapping) and not has_frozen_time
                                 else condition)
            mapping = bind_mapping(self, original_mapping, anatomy_condition, timestamp(),
                                   historical=has_frozen_time)
            if mapping is not None:
                if not has_frozen_time:
                    # A template is a plan. Binding time belongs to its future
                    # training instance and must not alter an idempotent request.
                    mapping = template_mapping_reference(mapping)
                condition["reviewed_anatomy_snapshot"] = mapping
            targets = self._targets(item.get("targets") or {})
            self._validate_target_mode(targets, exercise["recording_mode"])
            result.append(
                {
                    "exercise_id": item["exercise_id"],
                    "definition_version": exercise["definition_version"],
                    "exercise_snapshot": frozen,
                    "condition": condition,
                    "targets": targets,
                }
            )
        return result

    @staticmethod
    def _validate_target_mode(targets, mode):
        forbidden = {
            "repetitions": {"duration_s", "distance_m"},
            "duration": {"reps_min", "reps_max", "distance_m"},
            "distance": {"reps_min", "reps_max", "duration_s"},
        }
        if mode not in forbidden:
            raise TrainingError("此目录动作的记录模式尚未核对，请明确选择模式并保存个人记录定义")
        if any(
            entry.get(key) is not None
            for entry in targets.get("sets", [])
            for key in forbidden[mode]
        ):
            raise TrainingError("目标与动作测量模式不符，请明确迁移目标")

    def _targets(self, targets: dict) -> dict:
        result = json.loads(json_text(targets))
        result.update(validate_plan_goals(result))
        for entry in result.get("sets", []):
            if entry.get("set_type", "work") not in SET_TYPES:
                raise TrainingError("目标组类型无效")
            for key in (
                "reps_min",
                "reps_max",
                "rir",
                "rest_seconds",
                "load_value",
                "duration_s",
                "distance_m",
            ):
                if key in entry:
                    entry[key] = numeric(entry[key], key, integer=key.startswith("reps"))
            if (
                entry.get("reps_min") is not None
                and entry.get("reps_max") is not None
                and entry["reps_min"] > entry["reps_max"]
            ):
                raise TrainingError("目标次数下限不能超过上限")
        return result

    @staticmethod
    def _template_content(items: list[dict], goals: dict) -> list[dict] | dict:
        # Legacy template versions store only the item array.
        return {"items": items, "template_goals": goals} if goals else items

    def create_template(
        self, name: str, items: list[dict], *, template_goals=None, template_id=None, event_id=None
    ) -> dict:
        if not name.strip():
            raise TrainingError("模板名称不能为空")
        normalized = self._items(items)
        goals = validate_scoped_goals(template_goals)
        content = self._template_content(normalized, goals)
        event_id = event_id or str(uuid4())
        identity = template_id or _uuid(event_id, "template")

        def apply(current, eid, now):
            self.conn.execute(
                "INSERT INTO training_template(id,user_id,name,current_version,created_at) VALUES(?,?,?,1,?)",
                (identity, self.user_id, name.strip(), now),
            )
            self.conn.execute(
                "INSERT INTO training_template_version(template_id,version,name,items_json,created_at) VALUES(?,1,?,?,?)",
                (identity, name.strip(), json_text(content), now),
            )
            return self.get_template(identity)

        return self._mutate(
            "create_template",
            "template",
            identity,
            {"name": name, "items": normalized, **({"template_goals": goals} if goals else {})},
            apply,
            event_id=event_id,
        )

    def get_template(self, template_id: str, version=None) -> dict:
        item = self.conn.execute(
            "SELECT * FROM training_template WHERE id=? AND user_id=?", (template_id, self.user_id)
        ).fetchone()
        if item is None:
            raise TrainingError("找不到此模板")
        rev = self.conn.execute(
            "SELECT * FROM training_template_version WHERE template_id=? AND version=?",
            (template_id, version or item["current_version"]),
        ).fetchone()
        if rev is None:
            raise TrainingError("找不到此模板版本")
        result = {**dict(item), **_decode(rev), "id": template_id, "revision": rev["version"]}
        if isinstance(result["items"], dict):
            content = result["items"]
            result["items"], result["template_goals"] = content["items"], content["template_goals"]
        return result

    def list_templates(self) -> list[dict]:
        return [
            self.get_template(r["id"])
            for r in self.conn.execute(
                "SELECT id FROM training_template WHERE user_id=? AND deleted_at IS NULL ORDER BY name",
                (self.user_id,),
            )
        ]

    def update_template(
        self, template_id: str, name: str, items: list[dict], *, base_revision: int,
        template_goals=None, event_id=None,
    ) -> dict:
        if not name.strip():
            raise TrainingError("模板名称不能为空")
        normalized = self._items(items)
        goals = validate_scoped_goals(template_goals)

        def apply(current, eid, now):
            version = current["revision"] + 1
            defaults = current.get("template_goals", {}) if template_goals is None else goals
            content = self._template_content(normalized, defaults)
            self.conn.execute(
                "INSERT INTO training_template_version(template_id,version,name,items_json,created_at) VALUES(?,?,?,?,?)",
                (template_id, version, name, json_text(content), now),
            )
            self.conn.execute(
                "UPDATE training_template SET name=?,current_version=? WHERE id=?",
                (name, version, template_id),
            )
            return self.get_template(template_id)

        return self._mutate(
            "update_template",
            "template",
            template_id,
            {"name": name, "items": normalized,
             **({"template_goals": goals} if template_goals is not None else {})},
            apply,
            event_id=event_id,
            base_revision=base_revision,
            before=lambda: self.get_template(template_id),
        )

    def copy_template(self, template_id: str, name: str, *, event_id=None) -> dict:
        source = self.get_template(template_id)
        return self.create_template(name, source["items"], template_goals=source.get("template_goals"),
                                    event_id=event_id)

    def _session(self, session_id) -> dict:
        row = self.conn.execute(
            "SELECT * FROM strength_session WHERE (session_uuid=? OR id=?) AND user_id=?",
            (str(session_id), session_id, self.user_id),
        ).fetchone()
        if row is None:
            raise TrainingError("找不到此训练会话")
        return _decode(row)

    def start_session(
        self,
        name: str = "",
        *,
        template_id=None,
        started_at=None,
        session_id=None,
        event_id=None,
        template_version=None,
        populate_template=True,
        client_plan_slots=None,
        session_goals=None,
    ) -> dict:
        event_id = event_id or str(uuid4())
        identity = session_id or _uuid(event_id, "session")
        started = timestamp(started_at)
        template = self.get_template(template_id, template_version) if template_id else None
        goals = validate_scoped_goals(session_goals)
        if client_plan_slots is not None:
            expected = [
                (item["exercise_id"], target)
                for item in (template or {}).get("items", [])
                for target in item.get("targets", {}).get("sets", [])
            ]
            if (
                populate_template
                or not isinstance(client_plan_slots, list)
                or len(client_plan_slots) != len(expected)
            ):
                raise TrainingError("离线计划槽必须与冻结模板逐组对应，不能重复自动生成")
            identities = set()
            for slot, (exercise_id, target) in zip(client_plan_slots, expected):
                if (
                    not slot.get("set_uuid")
                    or not slot.get("session_exercise_id")
                    or slot.get("exercise_id") != exercise_id
                    or slot.get("targets") != target
                    or slot["set_uuid"] in identities
                ):
                    raise TrainingError("离线计划槽身份、顺序或目标与模板不一致")
                identities.add(slot["set_uuid"])
            template = {**template, "client_plan_slots": client_plan_slots} if template else None
        plan = {**(template or {}), **({"session_goals": goals} if goals else {})}
        # Hash caller input, not the generated current time, to permit retries.
        payload = {
            "name": name,
            "template_id": template_id,
            "template_version": template_version,
            "populate_template": populate_template,
            "client_plan_slots": client_plan_slots,
            "started_at": started_at,
            "session_id": identity,
            **({"session_goals": goals} if goals else {}),
        }

        def apply(current, eid, now):
            title = name or (template["name"] if template else "临时训练")
            cursor = self.conn.execute(
                "INSERT INTO strength_session(fingerprint,session_date,started_at,name,source,notes,session_uuid,user_id,revision,session_status,template_id,template_version,plan_snapshot_json,recorded_at,available_at) VALUES(?,?,?,?,?,?,?,?,1,'in_progress',?,?,?,?,?)",
                (
                    "v13:" + str(identity),
                    started[:10],
                    started,
                    title,
                    "manual_v13",
                    "",
                    str(identity),
                    self.user_id,
                    template_id,
                    template["version"] if template else None,
                    json_text(plan) if plan else None,
                    now,
                    now,
                ),
            )
            sid = cursor.lastrowid
            for position, item in enumerate(
                template["items"] if template and populate_template else []
            ):
                instance_id = _uuid(eid, f"exercise:{position}")
                self._insert_exercise(
                    sid,
                    instance_id,
                    item["exercise_id"],
                    item["condition"],
                    item["targets"],
                    position,
                    item["definition_version"],
                    exercise_snapshot=item.get("exercise_snapshot"),
                    bound_at=now,
                    anatomy_from_plan=True,
                )
                for number, target in enumerate(item["targets"].get("sets", [])):
                    self._insert_set(
                        instance_id, _uuid(eid, f"set:{position}:{number}"), {}, target, now
                    )
            return self.get_session(sid)

        return self._mutate(
            "start_session",
            "session",
            str(identity),
            payload,
            apply,
            event_id=event_id,
            occurred_at=started_at,
        )

    @staticmethod
    def copy_proposal(source, target):
        """Keep the source role. A changed quantity convention needs an explicit decision."""
        old, new = source["condition"], target["condition"]
        labels = {
            "load_basis": "负荷口径", "side": "侧别", "measurement_mode": "测量方式",
            "repetition_semantics": "计次方式", "equipment_instance_id": "器械",
            "definition_version": "动作版本", "effective_bar_mass_kg": "杆重",
            "implement_count": "器具数量", "symmetric_loading": "对称装片",
            "assistance_method": "助力方式", "settings": "器械设置",
        }
        differences = {k for k in labels if old.get(k) != new.get(k)}
        actual = {key: source[key] for key in ("load_value", "load_unit", "reps", "duration_s",
                                               "distance_m", "set_type") if source.get(key) is not None}
        if "measurement_mode" in differences:
            actual = {"set_type": source["set_type"]}
        converted = False
        if differences:
            actual.pop("load_value", None)
            actual.pop("load_unit", None)
            if (differences == {"load_basis"} and source["load_unit"] == "kg"
                    and old.get("equipment_instance_id") and old.get("load_basis_confirmed") is True):
                conversion = {
                    ("per_dumbbell_kg", "dumbbells_total_kg"): "implements_mass_sum_kg",
                    ("plates_per_side_kg", "external_total_kg"): "external_total_kg",
                }.get((old.get("load_basis"), new.get("load_basis")))
                if conversion:
                    physical = load_semantics(source["load_value"], source["load_unit"], old["load_basis"], **old)
                    if physical[conversion] is not None:
                        actual.update(load_value=physical[conversion], load_unit="kg")
                        converted = True
        return {"actual": actual, "converted": converted,
                "changes": [label for k, label in labels.items() if k in differences]}

    def copy_set_draft(self, source_set_id, source_revision, instance_id, *, base_revision,
                       confirm_conditions=False, planned=None, event_id=None):
        """Read, validate and insert as one write, including a retry after source correction."""
        request = {"source_set_id": source_set_id, "source_revision": source_revision,
                   "instance_id": instance_id, "base_revision": base_revision,
                   "confirm_conditions": confirm_conditions, "planned": planned}

        def apply(_, eid, now):
            row = self.get_set(source_set_id)
            target = self.get_session_exercise(instance_id)
            if row.get("deleted_at") or row["catalog_id"] != target["catalog_id"]:
                raise TrainingError("不能复制已删除或不同动作的记录")
            self._set_parent(row)
            if (type(source_revision) is not int or source_revision != row["revision"]
                    or base_revision != target["revision"]):
                raise TrainingError("来源组或本次动作已更新，未生成草稿。请重新打开记录核对")
            if self.conn.execute(
                "SELECT 1 FROM training_conflict WHERE user_id=? AND entity_type='set' "
                "AND entity_id=? AND resolved_by_event_id IS NULL", (self.user_id, row["set_uuid"])
            ).fetchone():
                raise TrainingError("原组存在修订冲突，请先核对原组")
            proposal = self.copy_proposal(row, target)
            if proposal["changes"] and confirm_conditions is not True:
                raise TrainingError("、".join(proposal["changes"]) + "发生变化，请核对新的草稿含义")
            return self.add_set(instance_id, proposal["actual"], planned, event_id=_uuid(eid, "draft"),
                                expected_exercise_revision=base_revision)

        return self._mutate("copy_set_draft", "copy", source_set_id, request, apply,
                            event_id=event_id, invalidates=False)

    def copy_session(
        self, source_session_id, *, timezone_name="Asia/Shanghai", allow_active=False,
        source_revision=None, expected_children=None,
        started_at=None, event_id=None,
    ) -> dict:
        """Copy one explicitly selected session into independent draft rows.

        A single existing session event freezes the source identity and all
        inserted children. Its stable request ID makes retries safe even after
        the source changes or the browser loses the acknowledgement.
        """
        event_id = event_id or str(uuid4())
        identity = _uuid(event_id, "session")
        zone = ZoneInfo(timezone_name)
        payload = {"source_session_id": source_session_id, "timezone_name": timezone_name,
                   "allow_active": allow_active, "started_at": started_at}
        if source_revision is not None or expected_children is not None:
            payload.update(source_revision=source_revision, expected_children=expected_children)

        def apply(current, eid, now):
            source = self.get_session(source_session_id)
            if source.get("deleted_at"):
                raise TrainingError("来源训练已删除，请先撤销删除")
            if "source_revision" in payload and (source_revision != source["revision"]
                    or expected_children != source["child_digest"]):
                raise TrainingError("来源训练或原组已变化，未复制。请重新核对来源训练")
            if not allow_active and self.list_sessions(active_only=True):
                raise TrainingError("已有进行中的训练，请选择继续这场训练或另开一场副本")
            local_start = datetime.fromisoformat(timestamp(started_at or now)).astimezone(zone)
            items = [item for item in source["exercises"]
                     if not item.get("deleted_at") and not item.get("replaced_by_instance_id")]
            # Allocate the entire visible graph before inserting any child. A
            # cross-exercise parent may occur after its child in exercise order.
            set_ids = {row["set_uuid"]: _uuid(eid, f"set:{position}:{number}")
                for position, item in enumerate(items)
                for number, row in enumerate(r for r in item["sets"] if not r.get("deleted_at"))}
            groups, adjustments = {}, []

            def copy_arrangement(value):
                if isinstance(value, list):
                    return [copy_arrangement(child) for child in value]
                if not isinstance(value, dict):
                    return value
                result = {key: copy_arrangement(child) for key, child in value.items()}
                if value.get("relation_group_id"):
                    original = str(value["relation_group_id"])
                    result["relation_group_id"] = groups.setdefault(original,
                        _uuid(eid, "relation:" + original))
                if value.get("parent_set_uuid"):
                    result["parent_set_uuid"] = set_ids.get(value["parent_set_uuid"])
                return result

            source_ref = {"session_id": source["id"], "session_uuid": source["session_uuid"],
                          "revision": source["revision"], "name": source["name"],
                          "started_at": source["started_at"], "copied_at": now, "sets": [],
                          "copy_semantics_version": "whole-session-draft-arrangements-2",
                          "relation_adjustments": adjustments}
            goals = session_plan_goals(source)
            plan = {"copy_source": source_ref, **({"session_goals": goals} if goals else {})}
            cursor = self.conn.execute(
                "INSERT INTO strength_session(fingerprint,session_date,started_at,name,source,notes,"
                "session_uuid,user_id,revision,session_status,plan_snapshot_json,recorded_at,available_at) "
                "VALUES(?,?,?,?,?,?,?,?,1,'in_progress',?,?,?)",
                ("v13:" + identity, local_start.date().isoformat(), local_start.isoformat(),
                 source["name"], "manual_v13", "", identity, self.user_id,
                 json_text(plan), now, now),
            )
            sid = cursor.lastrowid
            for position, item in enumerate(items):
                instance_id = _uuid(eid, f"exercise:{position}")
                self._insert_exercise(sid, instance_id, item["catalog_id"], item["condition"],
                    copy_arrangement(item.get("planned") or {}), position, item["definition_version"],
                    exercise_snapshot=item["exercise"], bound_at=now, anatomy_from_plan=True)
                for row in (r for r in item["sets"] if not r.get("deleted_at")):
                    set_id = set_ids[row["set_uuid"]]
                    # These are editable suggestions, never prior effort,
                    # personal body mass, quality, timestamps or completed work.
                    fields = ("load_value", "load_unit", "reps", "duration_s", "distance_m",
                              "set_type", "added_load_kg", "assistance_value")
                    actual = {key: row[key] for key in fields if row.get(key) is not None}
                    # Relations describe the arrangement, not completed effort.
                    # A current row overrides its original target arrangement.
                    relation = row if row.get("relation_kind") else row.get("planned") or {}
                    structure = {key: relation.get(key) for key in
                        ("relation_kind", "relation_group_id", "parent_set_uuid")}
                    actual.update(copy_arrangement(structure))
                    parent = structure.get("parent_set_uuid")
                    if parent and parent not in set_ids:
                        # Deleted/replaced parents are not recreated or guessed.
                        # The surviving visible group remains an arrangement
                        # with an explicitly absent predecessor in this copy.
                        adjustments.append({"source_set_uuid": row["set_uuid"],
                            "source_parent_set_uuid": parent,
                            "reason": "parent_not_in_current_visible_copy"})
                    planned = copy_arrangement(row.get("planned") or {})
                    if any(key in planned for key in structure):
                        planned.update(copy_arrangement(structure))
                    self._insert_set(instance_id, set_id, actual, planned, now)
                    source_ref["sets"].append({"set_uuid": set_id,
                        "source_set_uuid": row["set_uuid"], "source_revision": row["revision"],
                        "source_instance_id": item["id"]})
            source_ref["relation_groups"] = [{"source_group_id": old, "group_id": new}
                                               for old, new in groups.items()]
            self.conn.execute("UPDATE strength_session SET plan_snapshot_json=? WHERE id=?",
                (json_text(plan), sid))
            return self.get_session(sid)

        return self._mutate("copy_session", "session", identity, payload, apply,
                            event_id=event_id, occurred_at=started_at)

    def _insert_exercise(
        self,
        session_id: int,
        identity: str,
        exercise_id: str,
        condition: dict,
        targets: dict,
        position: int,
        version=None,
        replaced_from=None,
        reason=None,
        exercise_snapshot=None,
        reviewed_anatomy_snapshot=None,
        bound_at=None,
        preserve_anatomy_time=False,
        anatomy_from_plan=False,
        reuse_approved_anatomy=False,
    ):
        from .anatomy import assert_mapping_version, bind_mapping, reusable_mapping
        from .mapping_contract import is_versioned_mapping
        snapshot = self._condition(exercise_id, condition, version)
        mapping = reviewed_anatomy_snapshot
        if mapping is None:
            mapping = condition.get("reviewed_anatomy_snapshot")
        snapshot.pop("reviewed_anatomy_snapshot", None)
        if reuse_approved_anatomy:
            snapshot["anatomy_adoption_origin"] = "approved_for_recorded_conditions"
            if mapping is None:
                mapping = reusable_mapping(self, snapshot, bound_at)
        if is_versioned_mapping(mapping) and not preserve_anatomy_time:
            snapshot = self._anatomy_condition(snapshot)
        frozen_mapping = bind_mapping(self, mapping, snapshot, bound_at or timestamp(),
                                     historical=preserve_anatomy_time, from_plan=anatomy_from_plan)
        assert_mapping_version(self.conn, self.user_id, frozen_mapping)
        if frozen_mapping is not None:
            snapshot["reviewed_anatomy_snapshot"] = frozen_mapping
        exercise_snapshot = exercise_snapshot or self.get_exercise(exercise_id, version)
        if (
            exercise_snapshot["exercise_id"] != exercise_id
            or exercise_snapshot["definition_version"] != snapshot["definition_version"]
        ):
            raise TrainingError("冻结动作定义身份不匹配")
        targets = {**targets, **validate_plan_goals(targets)}
        self._validate_target_mode(targets, exercise_snapshot["recording_mode"])
        self.conn.execute(
            "INSERT INTO training_session_exercise(id,session_id,user_id,position,catalog_id,definition_version,condition_json,condition_key,comparability_status,planned_json,replaced_from_exercise_id,replacement_reason) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                identity,
                session_id,
                self.user_id,
                position,
                exercise_id,
                snapshot["definition_version"],
                json_text(snapshot),
                snapshot["condition_key"],
                snapshot["comparability_status"],
                json_text(targets),
                replaced_from,
                reason,
            ),
        )
        self.conn.execute(
            "UPDATE training_session_exercise SET definition_snapshot_json=? WHERE id=?",
            (json_text(exercise_snapshot), identity),
        )
        self.conn.execute(
            "INSERT INTO exercise_preference(user_id,exercise_id,last_used_at) VALUES(?,?,?) ON CONFLICT(user_id,exercise_id) DO UPDATE SET last_used_at=excluded.last_used_at",
            (self.user_id, exercise_id, timestamp()),
        )

    def add_exercise(
        self,
        session_id,
        exercise_id: str,
        condition: dict,
        targets=None,
        *,
        event_id=None,
        position=None,
        replaced_from_exercise_id=None,
        replacement_reason=None,
        session_exercise_id=None,
        populate_sets=True,
        definition_version=None,
        reviewed_anatomy_snapshot=None,
    ) -> dict:
        session = self._session(session_id)
        event_id = event_id or str(uuid4())
        identity = session_exercise_id or _uuid(event_id, "session_exercise")
        snapshot, targets = (
            self._condition(exercise_id, condition, definition_version),
            self._targets(targets or {}),
        )
        if reviewed_anatomy_snapshot is None:
            reviewed_anatomy_snapshot = condition.get("reviewed_anatomy_snapshot")
        payload = {
            "session_id": session["id"],
            "exercise_id": exercise_id,
            "condition": snapshot,
            "targets": targets,
            "position": position,
            "replaced_from_exercise_id": replaced_from_exercise_id,
            "replacement_reason": replacement_reason,
            "populate_sets": populate_sets,
            "definition_version": definition_version,
        }
        if reviewed_anatomy_snapshot is not None:
            payload["reviewed_anatomy_snapshot"] = reviewed_anatomy_snapshot

        def apply(current, eid, now):
            session = self._session(session_id)
            if session.get("deleted_at") or session.get("session_status") not in {
                "draft",
                "in_progress",
                "paused",
            }:
                raise TrainingError("只有进行中的训练可添加动作")
            index = position
            if index is None:
                index = self.conn.execute(
                    "SELECT COALESCE(MAX(position),-1)+1 FROM training_session_exercise WHERE session_id=?",
                    (session["id"],),
                ).fetchone()[0]
            frozen_exercise = None
            mapping_from_plan = False
            bound_targets = targets
            plan = session.get("plan_snapshot") or {}
            if "client_plan_slots" in plan:
                items = plan.get("items", [])
                slot_items = [
                    item for item in items for _ in item.get("targets", {}).get("sets", [])
                ]
                matches = [
                    item
                    for slot, item in zip(plan["client_plan_slots"], slot_items)
                    if slot["session_exercise_id"] == identity
                ]
                planned_item = matches[0] if matches else None
                if any(item is not planned_item for item in matches):
                    raise TrainingError("离线动作身份对应多个模板动作")
                # Templates without planned sets have no set-slot identity. Their
                # initial exercise order still identifies the frozen template item.
                if planned_item is None and index < len(items):
                    candidate = items[index]
                    if not candidate.get("targets", {}).get("sets"):
                        planned_item = candidate
                if planned_item is not None:
                    if (
                        planned_item["exercise_id"] != exercise_id
                        or planned_item["definition_version"] != snapshot["definition_version"]
                    ):
                        raise TrainingError("离线动作与冻结模板身份或定义版本不一致")
                    frozen_exercise = planned_item.get("exercise_snapshot")
                    mapping_from_plan = (reviewed_anatomy_snapshot ==
                                         planned_item["condition"].get("reviewed_anatomy_snapshot"))
                    plan_goals = {key: planned_item["targets"][key]
                                  for key in OUTCOME_PLAN_FIELDS if key in planned_item["targets"]}
                    if any(key in targets and (key not in plan_goals or targets[key] != plan_goals[key])
                           for key in OUTCOME_PLAN_FIELDS):
                        raise TrainingError("离线动作的结局域或解剖目标与冻结模板不一致")
                    bound_targets = {**targets, **plan_goals}
            self._insert_exercise(
                session["id"],
                identity,
                exercise_id,
                snapshot,
                bound_targets,
                index,
                version=definition_version,
                replaced_from=replaced_from_exercise_id,
                reason=replacement_reason,
                exercise_snapshot=frozen_exercise,
                reviewed_anatomy_snapshot=reviewed_anatomy_snapshot,
                bound_at=now,
                anatomy_from_plan=mapping_from_plan,
            )
            for number, target in enumerate(targets.get("sets", []) if populate_sets else []):
                self._insert_set(identity, _uuid(eid, f"set:{number}"), {}, target, now)
            return self.get_session_exercise(identity)

        return self._mutate(
            "add_exercise", "session_exercise", identity, payload, apply, event_id=event_id
        )

    def _current_sets(self, *, session_id=None, exercise_id=None):
        clause, key = (("session_id", session_id) if session_id is not None
                       else ("session_exercise_id", exercise_id))
        rows = [_decode(r) for r in self.conn.execute(
            "SELECT s.*, EXISTS(SELECT 1 FROM training_conflict c WHERE c.user_id=s.user_id "
            "AND c.entity_type='set' AND c.entity_id=s.set_uuid AND c.resolved_by_event_id IS NULL) "
            f"AS conflicted FROM strength_set s WHERE {clause}=? AND user_id=? ORDER BY set_number,id",
            (key, self.user_id),
        )]
        for row in rows:
            if not row["conflicted"]:
                del row["conflicted"]  # Preserve the public raw set shape outside conflicts.
        return rows

    def get_session_exercise(self, identity: str) -> dict:
        item = _decode(
            self.conn.execute(
                "SELECT * FROM training_session_exercise WHERE id=? AND user_id=?",
                (identity, self.user_id),
            ).fetchone()
        )
        if item is None:
            raise TrainingError("找不到此训练动作")
        item["exercise"] = item.get("definition_snapshot") or self.get_exercise(
            item["catalog_id"], item["definition_version"]
        )
        item["exercise"].setdefault("name", item["exercise"].get("name_zh", item["catalog_id"]))
        item["catalog_active"] = bool(
            self.conn.execute(
                "SELECT MAX(active) FROM exercise_catalog WHERE exercise_id=?",
                (item["catalog_id"],),
            ).fetchone()[0]
        )
        item["sets"] = self._current_sets(exercise_id=identity)
        return item

    def get_session(self, session_id) -> dict:
        item = self._session(session_id)
        item["exercises"] = [
            self.get_session_exercise(r["id"])
            for r in self.conn.execute(
                "SELECT id FROM training_session_exercise WHERE session_id=? AND user_id=? ORDER BY position,id",
                (item["id"], self.user_id),
            )
        ]
        item["sets"] = self._current_sets(session_id=item["id"])
        item["completed_sets"] = (
            0
            if item.get("deleted_at")
            else sum(
                r.get("completion_state") == "completed" and not r.get("deleted_at")
                for r in item["sets"]
            )
        )
        item["rest_timer"] = self.timer_status(item["id"])
        item["child_digest"] = self.child_digest(item["id"])
        return item

    def _session_inventory_filter(self, include_deleted, active_only):
        sql, args = " FROM strength_session WHERE user_id=?", [self.user_id]
        if not include_deleted:
            sql += " AND deleted_at IS NULL"
        if active_only:
            sql += " AND session_status IN ('draft','in_progress','paused')"
        return sql, args

    def count_sessions(self, *, include_deleted=False, active_only=False) -> int:
        sql, args = self._session_inventory_filter(include_deleted, active_only)
        return self.conn.execute("SELECT COUNT(*)" + sql, args).fetchone()[0]

    def list_sessions(self, *, include_deleted=False, active_only=False,
                      limit=None, offset=0) -> list[dict]:
        """Current inventory; optional paging never limits export or historical replay."""
        if limit is not None and (type(limit) is not int or limit < 1):
            raise TrainingError("每页条数必须为正整数")
        if type(offset) is not int or offset < 0:
            raise TrainingError("查询起点必须为非负整数")
        sql, args = self._session_inventory_filter(include_deleted, active_only)
        sql = "SELECT *" + sql + " ORDER BY session_date DESC,id DESC"
        if limit is not None or offset:
            sql += " LIMIT ? OFFSET ?"
            args.extend((limit if limit is not None else -1, offset))
        return [_decode(r) for r in self.conn.execute(sql, args)]

    def legacy_records(self, *, include_deleted=False) -> list[dict]:
        """Raw legacy observations for display and explicit analytical exclusions.

        This is a current inventory, not an as-of reconstruction. Callers must
        not infer availability, execution status, or measurement conditions.
        """
        sql = "SELECT * FROM strength_set WHERE user_id=? AND set_uuid IS NULL"
        if not include_deleted:
            sql += " AND deleted_at IS NULL"
        return [_decode(row) for row in self.conn.execute(sql + " ORDER BY id", (self.user_id,))]

    def edit_legacy_set(self, set_id, changes: dict, *, base_revision: int, event_id=None):
        """Correct explicitly supplied raw fields without inventing v1.3 meaning."""
        allowed = {
            "exercise_name",
            "equipment",
            "variation",
            "side",
            "range_of_motion",
            "weight_kg",
            "reps",
            "rir",
            "rpe",
            "set_number",
            "notes",
            "warmup",
        }
        if set(changes) - allowed:
            raise TrainingError("旧记录只支持原始字段更正；动作口径与完成状态保持未知")
        original = self.get_set(set_id)
        if original.get("set_uuid"):
            raise TrainingError("v1.3 记录请使用逐组更正")
        checked = dict(changes)
        if "exercise_name" in checked and not str(checked["exercise_name"] or "").strip():
            raise TrainingError("原始动作名称不能为空")
        for key in ("exercise_name", "equipment", "variation", "side", "range_of_motion", "notes"):
            if key in checked:
                checked[key] = str(checked[key] or "")
        for key in ("weight_kg", "reps", "rir", "rpe", "set_number"):
            if key in checked:
                checked[key] = numeric(checked[key], key, integer=key in {"reps", "set_number"})
        if "warmup" in checked and checked["warmup"] not in {True, False, None}:
            raise TrainingError("热身字段只能是真/假或未知")

        def apply(old, eid, now):
            if old.get("deleted_at"):
                raise TrainingError("请先撤销删除，再编辑此组")
            fields = {**checked, "revision": old["revision"] + 1, "available_at": now}
            if "weight_kg" in checked:
                fields["legacy_raw_value"] = (
                    None if checked["weight_kg"] is None else str(checked["weight_kg"])
                )
            self.conn.execute(
                "UPDATE strength_set SET " + ",".join(f"{k}=?" for k in fields) + " WHERE id=?",
                (*fields.values(), old["id"]),
            )
            return self.get_set(old["id"])

        return self._mutate(
            "edit_legacy_set",
            "set",
            str(original["id"]),
            changes,
            apply,
            event_id=event_id,
            base_revision=base_revision,
            before=lambda: self.get_set(original["id"]),
        )

    def _actual(self, actual: dict, condition: dict, planned=None, *, prior=None) -> dict:
        allowed = _ACTUAL_FIELDS
        if set(actual) - allowed:
            raise TrainingError("未识别的实际记录字段: " + ",".join(sorted(set(actual) - allowed)))
        result = dict(actual)
        result["completion_state"] = result.get("completion_state", "draft")
        result["set_type"] = result.get("set_type", (planned or {}).get("set_type", "work"))
        if result["completion_state"] not in SET_STATES or result["set_type"] not in SET_TYPES:
            raise TrainingError("组状态或组类型无效")
        for field in (
            "reps",
            "rir",
            "rpe",
            "duration_s",
            "distance_m",
            "body_mass_kg",
            "added_load_kg",
            "assistance_value",
            "set_number",
            "rest_recorded_s",
        ):
            if field in result:
                result[field] = numeric(
                    result[field], field, integer=field in {"reps", "set_number"}
                )
        if result.get("set_number") is not None and result["set_number"] < 1:
            raise TrainingError("组序号必须大于0")
        if result.get("rir_qualifier") not in {None, "exact", "at_least"}:
            raise TrainingError("RIR 限定词必须是 exact/at_least")
        if result.get("rpe") is not None:
            scale = SCALES.get(result.get("rpe_scale"))
            if scale is None or not scale[0] <= result["rpe"] <= scale[1]:
                raise TrainingError("RPE 必须声明有效量表且在该量表范围内")
        if result.get("stop_reason") not in STOP_REASONS | {None}:
            raise TrainingError("停止原因无效")
        if result.get("quality_status") not in {None, "acceptable", "technique_limited", "unknown"}:
            raise TrainingError("动作质量须明确 acceptable/technique_limited/unknown")
        if result.get("rest_recorded_method") is not None and not isinstance(
            result["rest_recorded_method"], str
        ):
            raise TrainingError("主动记录休息的方法应为文字或未知")
        if result.get("pain_flag") not in {None, True, False}:
            raise TrainingError("疼痛标记必须是真/假或未知")
        for field in ("started_at", "ended_at"):
            if result.get(field) and result[field] != (prior or {}).get(field):
                result[field] = timestamp(result[field])
        self._check_set_interval(result.get("started_at"), result.get("ended_at"))
        if result.get("relation_kind") not in {None, "drop", "superset"}:
            raise TrainingError("组关系必须是 drop/superset")
        if result.get("relation_kind") and not result.get("relation_group_id"):
            raise TrainingError("递减/超级组必须记录关联组标识")
        if result["completion_state"] == "completed":
            field = {"repetitions": "reps", "duration": "duration_s", "distance": "distance_m"}[
                condition["measurement_mode"]
            ]
            if result.get(field) is None or result[field] <= 0:
                raise TrainingError(f"完成组的 {field} 必须大于0；零次失败请标记 aborted")
        semantics = load_semantics(
            result.get("load_value"),
            result.get("load_unit"),
            condition.get("load_basis"),
            **{k: v for k, v in condition.items() if k != "load_basis"},
        )
        result["load_value"] = semantics["raw_value"]
        result["weight_kg"] = semantics["normalized_recorded_kg"]
        # A draft's suggestions remain visibly present, but legacy aggregate
        # queries must not see an executed weight/repetition before completion.
        if result["completion_state"] in {"draft", "in_progress", "skipped"}:
            result["weight_kg"] = None
        return result

    def _set_parent(self, row, *, executing=False):
        session = self._session(row["session_id"])
        if session.get("deleted_at"):
            raise TrainingError("所属训练已删除，原组未改，请恢复后核对")
        action = self.conn.execute(
            "SELECT * FROM training_session_exercise WHERE id=? AND session_id=? AND user_id=?",
            (row["session_exercise_id"], session["id"], self.user_id),
        ).fetchone()
        if (not action or action["deleted_at"] or action["catalog_id"] != row["catalog_id"]
                or action["definition_version"] != row["definition_version"]
                or (executing and action["replaced_by_instance_id"])):
            raise TrainingError("所属动作已替换、删除或版本不符，请核对原组")
        return session

    @staticmethod
    def _check_set_interval(start, end, left=None, right=None):
        """Apply the same inclusive bounds in either write direction, at offset-aware precision."""
        first = datetime.fromisoformat(start) if start else None
        last = datetime.fromisoformat(end) if end else None
        if first and last and last < first:
            raise TrainingError("组结束时间早于开始时间")
        if any(t and ((left and t < left) or (right and t > right)) for t in (first, last)):
            raise TrainingError("组执行时刻超出训练起止范围，请核对训练及本组实际时间，原记录未改")

    def _implicit_opening(self, session):
        # An undated, still open entry permits backfill. Absence of a receipt
        # is not proof of an automatic start. Explicit corrections take priority.
        return self.conn.execute(
            "SELECT 1 FROM training_event WHERE user_id=? AND entity_type='session' "
            "AND entity_id=? AND status='applied' AND action='start_session' "
            "AND json_type(payload_json,'$.started_at')='null' "
            "AND json_extract(after_json,'$.started_at')=?",
            (self.user_id, session["session_uuid"], session["started_at"]),
        ).fetchone() is not None

    def _validate_session_time(self, current, changes):
        """Validate against live children inside the parent mutation's write transaction."""
        if (not current.get("deleted_at") and "started_at" not in changes and "ended_at" not in changes
                and changes.get("session_status") not in {"completed", "aborted"}):
            return
        start = changes.get("started_at", current.get("started_at"))
        end = changes.get("ended_at", current.get("ended_at"))
        left = datetime.fromisoformat(start) if start else None
        right = datetime.fromisoformat(end) if end else None
        if left and right and right < left:
            raise TrainingError("训练结束不能早于开始")
        # Restoring visibility alone must not require a clock correction that
        # cannot be made while deleted. Closing still checks the full interval.
        if (current.get("deleted_at") and changes == {"deleted_at": None}
                and current["session_status"] in {"draft", "in_progress", "paused"}
                and left and not right and self._implicit_opening(current)):
            left = None
        rows = self.conn.execute(
            "SELECT started_at,ended_at FROM strength_set WHERE session_id=? AND user_id=? "
            "AND deleted_at IS NULL AND completion_state IN ('in_progress','completed','aborted')",
            (current["id"], self.user_id),
        )
        for first, last in rows:
            self._check_set_interval(first, last, left, right)

    def _execution_time(self, session, fields, now, *, prior=None):
        """A delayed historical write has two clocks. Only an open session can use now."""
        state = fields["completion_state"]
        if state not in {"in_progress", "completed", "aborted"}:
            return
        closed = session.get("session_status") in {"completed", "aborted"}
        if (not closed and state in {"completed", "aborted"} and "ended_at" not in fields
                and (prior or {}).get("completion_state") not in {"completed", "aborted"}):
            fields["ended_at"] = now
        if (prior and not prior.get("deleted_at") and prior["completion_state"] == state
                and all(fields.get(key) in (None, prior.get(key)) for key in ("started_at", "ended_at"))):
            # A correction can withdraw a timestamp. It cannot create an execution
            # or supply a replacement endpoint without validation below.
            return
        if closed and (state == "in_progress" or not fields.get("ended_at")
                       or not session.get("started_at") or not session.get("ended_at")):
            raise TrainingError("训练已结束，请补填本组在场内的实际结束时间，原组未改")
        left = datetime.fromisoformat(session["started_at"]) if session.get("started_at") else None
        right = datetime.fromisoformat(session["ended_at"]) if session.get("ended_at") else None
        first = fields.get("started_at") or fields.get("ended_at")
        if (left and not right and not closed and session["revision"] == 1
                and first and datetime.fromisoformat(first) < left and self._implicit_opening(session)):
            left = None
        self._check_set_interval(fields.get("started_at"), fields.get("ended_at"), left, right)

    def _insert_set(
        self, session_exercise_id: str, identity: str, actual: dict, planned: dict, now: str
    ) -> dict:
        exercise = self.get_session_exercise(session_exercise_id)
        session = self._session(exercise["session_id"])
        condition = exercise["condition"]
        fields = self._actual(actual, condition, planned)
        if fields.get("reference_set"):
            if fields["completion_state"] != "draft" or fields.get("started_at") or fields.get("ended_at"):
                raise TrainingError("参考组必须在开始之前预先指定")
            fields["reference_declared_at"] = now
        self._execution_time(session, fields, now)
        number = fields.pop("set_number", None)
        if number is None:
            number = self.conn.execute(
                "SELECT COALESCE(MAX(set_number),0)+1 FROM strength_set WHERE session_exercise_id=?",
                (session_exercise_id,),
            ).fetchone()[0]
        values = {
            "fingerprint": "v13:" + identity,
            "session_id": session["id"],
            "set_date": session["session_date"],
            "exercise_id": exercise["catalog_id"],
            "exercise_name": exercise["exercise"]["name_zh"],
            "equipment": exercise["exercise"]["equipment_type"],
            "variation": condition.get("variant_id"),
            "side": condition.get("side"),
            "set_number": number,
            "warmup": int(fields["set_type"] == "warmup"),
            "range_of_motion": condition.get("rom_protocol"),
            "set_uuid": identity,
            "user_id": self.user_id,
            "revision": 1,
            "catalog_id": exercise["catalog_id"],
            "definition_version": exercise["definition_version"],
            "catalog_mapping_status": "user_confirmed",
            "session_exercise_id": session_exercise_id,
            "condition_json": json_text(condition),
            "condition_key": condition["condition_key"],
            "comparability_status": condition["comparability_status"],
            "planned_json": json_text(planned),
            "load_basis": condition["load_basis"],
            "repetition_semantics": condition.get("repetition_semantics"),
            "recorded_at": now,
            "available_at": now,
            "source_method": "manual",
            **fields,
        }
        columns = list(values)
        self.conn.execute(
            f"INSERT INTO strength_set({','.join(columns)}) VALUES({','.join('?' for _ in columns)})",
            tuple(values.values()),
        )
        if fields.get("reference_set"):
            from .reference import manual_selection
            meta = manual_selection(self, self.get_set(identity), now)
            self.conn.execute("UPDATE strength_set SET reference_selection_json=? WHERE set_uuid=?",
                (json_text(meta), identity))
        elif "reference_set" in actual and actual["reference_set"] is False:
            self.conn.execute("UPDATE strength_set SET reference_selection_json=? WHERE set_uuid=?",
                (json_text({"state": "withdrawn_by_user", "invalidated_at": now,
                    "reason": "user_explicit_withdrawal"}), identity))
        return self.get_set(identity)

    def add_set(
        self,
        session_exercise_id: str,
        actual=None,
        planned=None,
        *,
        event_id=None,
        set_id=None,
        allow_completed_session=False,
        expected_exercise_revision=None,
    ) -> dict:
        event_id = event_id or str(uuid4())
        identity = set_id or _uuid(event_id, "set")
        payload = {
            "session_exercise_id": session_exercise_id,
            "actual": actual or {},
            "planned": planned or {},
            "allow_completed_session": allow_completed_session,
        }

        # Preserve hashes of old receipts. A missing version can only denote
        # the original, never-revised exercise, never the latest version.
        if expected_exercise_revision is not None:
            payload["expected_exercise_revision"] = expected_exercise_revision

        def apply(old, eid, now):
            exercise = self.get_session_exercise(session_exercise_id)
            expected = 1 if expected_exercise_revision is None else expected_exercise_revision
            if type(expected) is not int or expected != exercise["revision"]:
                raise TrainingError("动作条件已变化或未确认，请保留输入并核对重量口径后再添加组")
            session = self._session(exercise["session_id"])
            if exercise.get("deleted_at"):
                raise TrainingError("动作已删除，请核对原训练")
            allowed_states = {"draft", "in_progress", "paused"}
            if allow_completed_session:
                allowed_states |= {"completed", "aborted"}
            if session.get("deleted_at") or session.get("session_status") not in allowed_states:
                raise TrainingError("训练结束后请通过历史修订记录变更")
            if exercise.get("replaced_by_instance_id"):
                raise TrainingError("此动作已替换，请记录到新动作")
            return self._insert_set(
                session_exercise_id, str(identity), actual or {}, planned or {}, now
            )

        return self._mutate(
            "add_set",
            "set",
            str(identity),
            payload,
            apply,
            event_id=event_id,
            occurred_at=(actual or {}).get("ended_at") or (actual or {}).get("started_at"),
        )

    def get_set(self, set_id) -> dict:
        row = self.conn.execute(
            "SELECT * FROM strength_set WHERE (set_uuid=? OR id=?) AND user_id=?",
            (str(set_id), set_id, self.user_id),
        ).fetchone()
        if row is None:
            raise TrainingError("找不到此训练组")
        return _decode(row)

    def confirm_set_target_attribution(self, set_id, target_id, *, base_revision: int,
                                       attribution_revision: int, event_id=None) -> dict:
        """First explicit assignment is a separate, as-of event on an unassigned set."""
        from .target_attribution import correct_target_attribution

        return correct_target_attribution(self, set_id, None, target_id, base_revision=base_revision,
                                          attribution_revision=attribution_revision, event_id=event_id,
                                          first_assignment=True)

    def correct_set_target_attribution(self, set_id, from_target_id, to_target_id, *, base_revision: int,
                                       attribution_revision: int, event_id=None) -> dict:
        from .target_attribution import correct_target_attribution

        return correct_target_attribution(self, set_id, from_target_id, to_target_id, base_revision=base_revision,
                                          attribution_revision=attribution_revision, event_id=event_id)

    def edit_set(self, set_id, changes: dict, *, base_revision: int, event_id=None) -> dict:
        original = self.get_set(set_id)
        identity = original["set_uuid"] or str(original["id"])
        allowed = _ACTUAL_FIELDS
        if set(changes) - allowed:
            raise TrainingError("组条件不能通过数值编辑改变；替换动作需另建条件快照")

        def apply(old, eid, now):
            if old.get("deleted_at"):
                raise TrainingError("请先撤销删除，再编辑此组")
            condition = old.get("condition")
            if condition is None:
                raise TrainingError("旧记录口径未知，请先显式关联并确认动作条件")
            actual = {k: old.get(k) for k in allowed if old.get(k) is not None}
            actual.update(changes)
            checked = self._actual(actual, condition, old.get("planned"), prior=old)
            session = self._set_parent(old, executing=(
                checked["completion_state"] in {"completed", "in_progress", "aborted"}
                and old["completion_state"] not in {"completed", "aborted"}
            ))
            self._execution_time(session, checked, now, prior=old)
            if changes.get("reference_set") and (not old.get("reference_set") or set(changes) == {"reference_set"}):
                from .reference import manual_selection
                if checked["completion_state"] != "draft" or checked.get("started_at") or checked.get("ended_at"):
                    raise TrainingError("参考组必须在开始之前预先指定")
                meta = manual_selection(self, old, now)
                checked["reference_declared_at"] = now
                checked["reference_selection_json"] = json_text(meta)
            elif "reference_set" in changes and not changes["reference_set"]:
                checked["reference_selection_json"] = json_text({**(old.get("reference_selection") or {}),
                    "state": "withdrawn_by_user", "invalidated_at": now, "reason": "user_explicit_withdrawal"})
            checked.update(
                revision=old["revision"] + 1,
                available_at=now,
                warmup=int(checked["set_type"] == "warmup"),
            )
            self.conn.execute(
                "UPDATE strength_set SET " + ",".join(f"{k}=?" for k in checked) + " WHERE id=?",
                (*checked.values(), old["id"]),
            )
            return self.get_set(old["id"])

        return self._mutate(
            "edit_set",
            "set",
            identity,
            changes,
            apply,
            event_id=event_id,
            base_revision=base_revision,
            before=lambda: self.get_set(identity),
            occurred_at=changes.get("ended_at") or changes.get("started_at"),
        )

    def _rederive_session_rest(self, session_id, source_event_id, now, edited_id):
        """Recompute dependent endpoints and audit each affected neighbour.

        Missing endpoints never become timer targets or user-entered rest. A
        previous unfinished/overlapping execution prevents using an older end.
        """
        rows = [_decode(row) for row in self.conn.execute(
            "SELECT * FROM strength_set WHERE session_id=? AND user_id=? AND set_uuid IS NOT NULL",
            (session_id, self.user_id),
        )]
        for row, seconds, provenance in infer_rest(rows):
            if row.get("rest_actual_s") == seconds and row.get("rest_derivation") == provenance:
                continue
            fields = {"rest_actual_s": seconds, "rest_derivation_json": json_text(provenance)}
            if row["id"] == edited_id:
                self.conn.execute(
                    "UPDATE strength_set SET rest_actual_s=?,rest_derivation_json=? WHERE id=?",
                    (seconds, json_text(provenance), edited_id),
                )
                continue

            def apply(old, eid, recorded, fields=fields, identity=row["id"]):
                self.conn.execute(
                    "UPDATE strength_set SET rest_actual_s=?,rest_derivation_json=?,revision=revision+1,available_at=? WHERE id=?",
                    (fields["rest_actual_s"], fields["rest_derivation_json"], recorded, identity),
                )
                return self.get_set(identity)

            self._mutate(
                "derive_rest",
                "set",
                row["set_uuid"],
                {"source_event_id": source_event_id, **fields},
                apply,
                event_id=_uuid(source_event_id, "rest:" + row["set_uuid"]),
                base_revision=row["revision"],
                before=lambda identity=row["id"]: self.get_set(identity),
            )

    def delete_set(self, set_id, *, base_revision: int, event_id=None) -> dict:
        original = self.get_set(set_id)
        identity = original["set_uuid"] or str(original["id"])

        def apply(old, eid, now):
            if old.get("session_exercise_id"):
                self._set_parent(old)
            self.conn.execute(
                "UPDATE strength_set SET deleted_at=?,revision=revision+1,available_at=? WHERE id=?",
                (now, now, old["id"]),
            )
            return self.get_set(old["id"])

        return self._mutate(
            "delete_set",
            "set",
            identity,
            {},
            apply,
            event_id=event_id,
            base_revision=base_revision,
            before=lambda: self.get_set(identity),
        )

    def undo_event(self, original_event_id: str, *, base_revision: Optional[int], event_id=None) -> dict:
        """The event defines the inverse. Versioned callers also require an exact row revision."""
        from .undo import inverse_fields

        event = self.conn.execute(
            "SELECT rowid,* FROM training_event WHERE event_id=? AND user_id=? AND status='applied'",
            (original_event_id, self.user_id),
        ).fetchone()
        if event is None or event["entity_type"] not in {"set", "session"}:
            raise TrainingError("此事件不可撤销")
        kind, identity = event["entity_type"], event["entity_id"]
        fetch = self.get_set if kind == "set" else self._session
        table = "strength_set" if kind == "set" else "strength_session"

        def apply(current, eid, now):
            columns = {r[1] for r in self.conn.execute(f"PRAGMA table_info({table})")}
            changes = inverse_fields(self.conn, event, current, columns, now)
            candidate = {**current, **changes}
            if kind == "session":
                if candidate.get("deleted_at"):
                    snapshot = json.loads(event["after_json"])
                    self._check_delete_scope(current, snapshot.get("child_digest"))
                else:
                    self._validate_session_time(current, changes)
            elif current.get("session_exercise_id"):
                parent = self._set_parent(current)
                if not candidate.get("deleted_at"):
                    if current["revision"] != json.loads(event["after_json"])["revision"]:
                        # The inverse and later edits must also form a valid execution together.
                        self._actual({k: candidate[k] for k in _ACTUAL_FIELDS
                                      if candidate.get(k) is not None},
                                     candidate["condition"], candidate.get("planned"), prior=current)
                    self._execution_time(parent, candidate, now, prior=current)
            changes.update(revision=current["revision"] + 1, available_at=now)
            self.conn.execute(
                f"UPDATE {table} SET " + ",".join(f"{k}=?" for k in changes) + " WHERE id=?",
                (*changes.values(), current["id"]),
            )
            result = fetch(identity)
            if kind == "session":
                result["child_digest"] = self.child_digest(current["id"])
            return result

        return self._mutate(
            "undo_event",
            kind,
            identity,
            {"original_event_id": original_event_id},
            apply,
            event_id=event_id,
            base_revision=base_revision,
            before=lambda: fetch(identity),
            verify_fields=True,
        )

    def last_values(self, session_exercise_id: str, *, cutoff_time=None) -> dict:
        instance = self.get_session_exercise(session_exercise_id)
        condition_key = instance.get("condition_key")
        if condition_key is None:
            return {
                "status": "incompatible",
                "reason": "comparability_unknown",
                "missing": instance["condition"]["missing_comparability_fields"],
                "suggested_actual": {},
                "completion_state": "draft",
            }
        cutoff = timestamp(cutoff_time)
        row = latest_values_as_of(self, condition_key, instance["session_id"], cutoff)
        if row is None:
            return {
                "status": "insufficient",
                "reason": "no_comparable_history_available_before_cutoff",
                "suggested_actual": {},
                "completion_state": "draft",
            }
        suggested = {
            k: row[k]
            for k in ("load_value", "load_unit", "reps", "duration_s", "distance_m")
            if row[k] is not None
        }
        return {
            "status": "available",
            "source_set_id": row["set_uuid"] or row["id"],
            "source_event_time": row["ended_at"] or row["started_at"],
            "source_available_at": row["available_at"],
            "suggested_actual": {**suggested, "completion_state": "draft"},
            "completion_state": "draft",
            "limitations": ["历史完成值只是待确认草稿，不保证今天可完成；RIR和停止原因重新记录。"],
        }

    def update_session(
        self, session_id, changes: dict, *, base_revision: int, event_id=None
    ) -> dict:
        allowed = {
            "name",
            "notes",
            "session_status",
            "started_at",
            "ended_at",
            "session_rpe",
            "session_rpe_scale",
            "session_rpe_collected_at",
            "duration_seconds",
            "duration_protocol",
            "feedback",
        }
        if set(changes) - allowed:
            raise TrainingError("未知训练反馈字段")
        identity = self._session(session_id)["session_uuid"] or str(session_id)

        def apply(old, eid, now):
            values = dict(changes)
            if old.get("deleted_at"):
                raise TrainingError("这场训练已删除，请先恢复后再修订")
            if values.get("session_status") == "completed" and old["session_status"] == "completed":
                raise TrainingError("训练已结束，请更新离线页并使用补记反馈，原结束时刻和反馈已保留")
            if "session_status" in values and values["session_status"] not in SESSION_STATES:
                raise TrainingError("训练状态无效")
            for key in ("started_at", "ended_at", "session_rpe_collected_at"):
                if values.get(key):
                    values[key] = timestamp(values[key])
            if values.get("started_at"):
                values["session_date"] = values["started_at"][:10]
            self._validate_session_time(old, values)
            rpe = values.get("session_rpe", old.get("session_rpe"))
            if rpe is not None:
                rpe = numeric(rpe, "session_rpe")
                scale = SESSION_SCALES.get(values.get("session_rpe_scale", old.get("session_rpe_scale")))
                if not scale or not scale[0] <= rpe <= scale[1]:
                    raise TrainingError("整次训练 RPE 必须独立填报并指定量表")
            if "duration_seconds" in values:
                values["duration_seconds"] = numeric(values["duration_seconds"], "duration_seconds")
                if values["duration_seconds"] is not None and not values.get(
                    "duration_protocol", old.get("duration_protocol")
                ):
                    raise TrainingError("训练时长须明确计算协议")
            if "feedback" in values:
                values["feedback_json"] = json_text(
                    _merge_feedback(old.get("feedback"), values.pop("feedback"))
                )
            values.update(revision=old["revision"] + 1, available_at=now)
            self.conn.execute(
                "UPDATE strength_session SET " + ",".join(f"{k}=?" for k in values) + " WHERE id=?",
                (*values.values(), old["id"]),
            )
            return self.get_session(identity)

        return self._mutate(
            "update_session",
            "session",
            identity,
            changes,
            apply,
            event_id=event_id,
            base_revision=base_revision,
            before=lambda: self._session(identity),
            occurred_at=changes.get("ended_at"),
        )

    def end_session(
        self,
        session_id,
        *,
        feedback=None,
        ended_at=None,
        session_rpe=None,
        rpe_scale=None,
        rpe_collected_at=None,
        duration_seconds=None,
        duration_protocol=None,
        base_revision=None,
        event_id=None,
        notes=None,
    ) -> dict:
        current = self._session(session_id)
        if event_id:
            prior = self.conn.execute(
                "SELECT * FROM training_event WHERE event_id=?", (event_id,)
            ).fetchone()
            if prior:
                expected = {
                    "session_status": "completed",
                    "feedback": feedback or {},
                    "session_rpe": session_rpe,
                    "session_rpe_scale": rpe_scale,
                    "session_rpe_collected_at": rpe_collected_at,
                    "duration_seconds": duration_seconds,
                    "duration_protocol": duration_protocol,
                }
                if notes is not None:
                    expected["notes"] = notes
                payload = json.loads(prior["payload_json"])
                valid = (
                    prior["user_id"] == self.user_id
                    and prior["entity_id"] == (current["session_uuid"] or str(current["id"]))
                    and prior["action"] == "update_session"
                    and all(payload.get(key) == value for key, value in expected.items())
                    and ("notes" in payload) == (notes is not None)
                )
                if ended_at is not None:
                    valid = valid and payload.get("ended_at") == ended_at
                if base_revision is not None:
                    valid = valid and prior["base_revision"] == base_revision
                if not valid:
                    raise TrainingError("event_id 已用于不同的结束训练请求")
                return {**json.loads(prior["result_json"]), "replayed": True}
        changes = {
            "session_status": "completed",
            "ended_at": ended_at or timestamp(),
            "feedback": feedback or {},
            "session_rpe": session_rpe,
            "session_rpe_scale": rpe_scale,
            "session_rpe_collected_at": rpe_collected_at,
            "duration_seconds": duration_seconds,
            "duration_protocol": duration_protocol,
        }
        if notes is not None:
            changes["notes"] = notes
        return self.update_session(
            session_id,
            changes,
            base_revision=base_revision if base_revision is not None else current["revision"],
            event_id=event_id,
        )

    def child_digest(self, session_id):
        """Optimistic confirmation scope, including draft, deleted and restored children."""
        rows = self.conn.execute(
            "SELECT 'exercise',id,revision FROM training_session_exercise WHERE session_id=? AND user_id=? "
            "UNION ALL SELECT 'set',COALESCE(set_uuid,id),revision FROM strength_set "
            "WHERE session_id=? AND user_id=? ORDER BY 1,2",
            (session_id, self.user_id, session_id, self.user_id),
        )
        return hashlib.sha256(json_text([tuple(row) for row in rows]).encode()).hexdigest()

    def _check_delete_scope(self, current, expected):
        if not expected or expected != self.child_digest(current["id"]):
            raise TrainingError("缺少快照或此训练的组或动作已变化，未删除任何记录。请核对最新组数后重新确认")
        # A pending proposal need not change any row revision. Never hide it
        # behind a session tombstone, including one created by undo or import.
        if self.conn.execute(
            "SELECT 1 FROM training_conflict c WHERE user_id=? AND resolved_by_event_id IS NULL AND ("
            "(entity_type='session' AND entity_id=?) OR "
            "(entity_type='session_exercise' AND entity_id IN "
            "(SELECT id FROM training_session_exercise WHERE session_id=? AND user_id=c.user_id)) OR "
            "(entity_type='set' AND entity_id IN "
            "(SELECT COALESCE(set_uuid,CAST(id AS TEXT)) FROM strength_set "
            "WHERE session_id=? AND user_id=c.user_id))) LIMIT 1",
            (self.user_id, current["session_uuid"] or str(current["id"]), current["id"], current["id"]),
        ).fetchone():
            raise TrainingError("此训练还有未解决的冲突，请先核对冲突再确认整场删除")

    def delete_session(self, session_id, *, base_revision: int, expected_children=None, event_id=None) -> dict:
        current = self._session(session_id)
        identity = current["session_uuid"] or str(current["id"])

        def apply(old, eid, now):
            if old.get("deleted_at"):
                raise TrainingError("此训练已经删除，请核对历史")
            self._check_delete_scope(old, expected_children)
            self.conn.execute(
                "UPDATE strength_session SET deleted_at=?,revision=revision+1,available_at=? WHERE id=?",
                (now, now, old["id"]),
            )
            return self._session(identity)

        return self._mutate(
            "delete_session",
            "session",
            identity,
            {"expected_children": expected_children} if expected_children is not None else {},
            apply,
            event_id=event_id,
            base_revision=base_revision,
            before=lambda: self._session(identity),
        )

    def save_session_as_template(self, session_id, name: str, *, event_id=None) -> dict:
        session = self.get_session(session_id)
        items = [
            {
                "exercise_id": x["catalog_id"],
                "definition_version": x["definition_version"],
                "exercise_snapshot": x["exercise"],
                "condition": x["condition"],
                "targets": self.targets_from_instance(x)["targets"],
            }
            for x in session["exercises"]
            if not x.get("deleted_at") and not x.get("replaced_by_instance_id")
        ]
        # Actual reps, failures, and RIR are deliberately not copied to targets.
        return self.create_template(name, items, template_goals=session_plan_goals(session),
                                    event_id=event_id)

    def current_targets(self, session_exercise_id: str) -> dict:
        """Read explicitly edited targets without rewriting the original plan.

        ``revision`` identifies target content, while each row's ``revision`` is
        its optimistic record revision. Actual performance never fills targets.
        """
        instance = self.get_session_exercise(session_exercise_id)
        return self.targets_from_instance(instance, session=self._session(instance["session_id"]))

    @staticmethod
    def targets_from_instance(instance: dict, *, session=None) -> dict:
        """The same target identity for current objects and frozen event replay."""
        rows = [
            {
                "set_uuid": row["set_uuid"],
                "revision": row["revision"],
                "completion_state": row["completion_state"],
                "target": row.get("planned") or {},
            }
            for row in instance["sets"]
            if not row.get("deleted_at")
        ]
        content = [{"set_uuid": row["set_uuid"], "target": row["target"]} for row in rows]
        explicit = [row["target"] for row in rows if row["target"]]
        original = instance.get("planned") or {}
        goals = overlay_plan_goals(session_plan_goals(session or {}), original)
        return {
            "session_exercise_id": instance["id"],
            "revision": hashlib.sha256(json_text({"sets": content, **goals} if goals else content).encode()).hexdigest(),
            "sets": rows,
            "targets": {**({"sets": explicit} if explicit else {}), **goals},
            "original_targets": original,
        }

    def reorder_exercises(
        self, session_id, ordered_ids: list[str], *, base_revision: int, event_id=None
    ) -> dict:
        session = self.get_session(session_id)
        original_ids = {x["id"] for x in session["exercises"] if not x.get("deleted_at")}
        if len(ordered_ids) != len(original_ids) or set(ordered_ids) != original_ids:
            raise TrainingError("排序必须恰好包含本会话的全部有效动作")
        identity = session["session_uuid"] or str(session["id"])

        def apply(old, eid, now):
            for position, instance_id in enumerate(ordered_ids):
                self.conn.execute(
                    "UPDATE training_session_exercise SET position=?,revision=revision+1 WHERE id=?",
                    (position, instance_id),
                )
            self.conn.execute(
                "UPDATE strength_session SET revision=revision+1,available_at=? WHERE id=?",
                (now, session["id"]),
            )
            return self.get_session(identity)

        return self._mutate(
            "reorder_exercises",
            "session",
            identity,
            {"ordered_ids": ordered_ids},
            apply,
            event_id=event_id,
            base_revision=base_revision,
            before=lambda: self._session(identity),
        )

    def timer_status(self, session_id, *, as_of=None) -> Optional[dict]:
        session = self._session(session_id)
        item = _decode(
            self.conn.execute(
                "SELECT * FROM training_rest_timer WHERE session_id=? AND user_id=?",
                (session["id"], self.user_id),
            ).fetchone()
        )
        if item is None:
            return None
        now = datetime.fromisoformat(timestamp(as_of))
        end = datetime.fromisoformat(item["paused_at"]) if item["paused_at"] else now
        delta = (end - datetime.fromisoformat(item["anchor_at"])).total_seconds()
        item["clock_anomaly"] = delta < 0
        item["elapsed_seconds"] = None if delta < 0 else item["accumulated_seconds"] + delta
        item["remaining_seconds"] = (
            max(0, item["target_seconds"] - item["elapsed_seconds"])
            if item["target_seconds"] is not None and item["elapsed_seconds"] is not None
            else None
        )
        item["actual_rest_s"] = None
        return item

    def rest_timer(self, session_id, action: str, *, target_seconds=None, at=None) -> dict:
        session = self._session(session_id)
        now = timestamp(at)
        if action not in {"start", "pause", "resume", "extend", "skip"}:
            raise TrainingError("未知计时动作")
        target = numeric(target_seconds, "target_seconds")
        with self._transaction():
            current = self.timer_status(session["id"], as_of=now)
            if action == "start":
                self.conn.execute(
                    "INSERT INTO training_rest_timer(session_id,user_id,anchor_at,target_seconds,state) VALUES(?,?,?,?,'running') ON CONFLICT(session_id) DO UPDATE SET anchor_at=excluded.anchor_at,target_seconds=excluded.target_seconds,paused_at=NULL,accumulated_seconds=0,state='running',revision=revision+1",
                    (session["id"], self.user_id, now, target),
                )
            elif current is None:
                raise TrainingError("尚未开始休息计时")
            elif current["clock_anomaly"]:
                raise TrainingError("系统时间倒退，请重新确认计时起点")
            elif action == "pause":
                if current["state"] == "running":
                    self.conn.execute(
                        "UPDATE training_rest_timer SET paused_at=?,state='paused',revision=revision+1 WHERE session_id=?",
                        (now, session["id"]),
                    )
            elif action == "resume":
                if current["state"] == "paused":
                    self.conn.execute(
                        "UPDATE training_rest_timer SET accumulated_seconds=?,anchor_at=?,paused_at=NULL,state='running',revision=revision+1 WHERE session_id=?",
                        (current["elapsed_seconds"], now, session["id"]),
                    )
            elif action == "extend":
                if target is None:
                    raise TrainingError("延长计时需要明确增加秒数")
                self.conn.execute(
                    "UPDATE training_rest_timer SET target_seconds=?,revision=revision+1 WHERE session_id=?",
                    ((current["target_seconds"] or 0) + target, session["id"]),
                )
            elif action == "skip":
                self.conn.execute(
                    "UPDATE training_rest_timer SET paused_at=?,state='skipped',revision=revision+1 WHERE session_id=?",
                    (now, session["id"]),
                )
            return self.timer_status(session["id"], as_of=now)

    def queue_event(self, operation: str, arguments: dict, *, event_id=None) -> dict:
        """Durably save a local draft event before attempting replay.

        The outbox is a local retry protocol; it does not imply a cloud sync or
        permission to send health records anywhere.
        """
        allowed = {
            "start_session",
            "add_exercise",
            "add_set",
            "edit_set",
            "delete_set",
            "update_session",
            "delete_session",
            "create_template",
            "update_template",
            "undo_event",
        }
        if operation not in allowed:
            raise TrainingError("此操作不能进入离线队列")
        identity = event_id or str(uuid4())
        args = dict(arguments)
        args["event_id"] = identity
        if operation == "delete_session" and not args.get("expected_children"):
            raise TrainingError("删除前请核对本场组数和动作")
        with self._transaction():
            old = self.conn.execute(
                "SELECT * FROM training_outbox WHERE event_id=?", (identity,)
            ).fetchone()
            if old:
                if (
                    old["user_id"] != self.user_id
                    or old["arguments_json"] != json_text(args)
                    or old["operation"] != operation
                ):
                    raise TrainingError("离线 event_id 的请求内容不一致")
                return _decode(old)
            self.conn.execute(
                "INSERT INTO training_outbox(event_id,user_id,operation,arguments_json,status,created_at) VALUES(?,?,?,?,'pending',?)",
                (identity, self.user_id, operation, json_text(args), timestamp()),
            )
        return {"event_id": identity, "status": "pending", "operation": operation}

    def replay_outbox(self) -> list[dict]:
        rows = list(
            self.conn.execute(
                "SELECT * FROM training_outbox WHERE user_id=? AND status IN ('pending','failed','conflicted') ORDER BY created_at,rowid",
                (self.user_id,),
            )
        )
        results = []
        for row in rows:
            if row["status"] == "conflicted":
                conflict = self.conn.execute(
                    "SELECT resolved_by_event_id FROM training_conflict WHERE event_id=? AND user_id=?",
                    (row["event_id"], self.user_id),
                ).fetchone()
                if conflict is None or conflict["resolved_by_event_id"] is None:
                    results.append(
                        {
                            "event_id": row["event_id"],
                            "status": "conflicted",
                            "result": json.loads(row["result_json"]),
                        }
                    )
                    break
                with self._transaction():
                    self.conn.execute(
                        "UPDATE training_outbox SET status='resolved' WHERE event_id=?",
                        (row["event_id"],),
                    )
                continue
            try:
                arguments = json.loads(row["arguments_json"])
                from .offline import apply_deferred

                result = apply_deferred(self, row["operation"], arguments)
                state = "conflicted" if result.get("status") == "conflicted" else "applied"
                with self._transaction():
                    self.conn.execute(
                        "UPDATE training_outbox SET status=?,attempts=attempts+1,last_error=NULL,result_json=? WHERE event_id=?",
                        (state, json_text(result), row["event_id"]),
                    )
                results.append({"event_id": row["event_id"], "status": state, "result": result})
                if state == "conflicted":
                    break
            except (TrainingError, ValueError, KeyError, TypeError) as exc:
                with self._transaction():
                    self.conn.execute(
                        "UPDATE training_outbox SET status='failed',attempts=attempts+1,last_error=? WHERE event_id=?",
                        (str(exc), row["event_id"]),
                    )
                results.append({"event_id": row["event_id"], "status": "failed", "error": str(exc)})
                break
        return results

    def list_outbox(self) -> list[dict]:
        return [
            _decode(row)
            for row in self.conn.execute(
                "SELECT * FROM training_outbox WHERE user_id=? ORDER BY created_at", (self.user_id,)
            )
        ]

    def list_conflicts(self, *, unresolved_only=True) -> list[dict]:
        sql = "SELECT * FROM training_conflict WHERE user_id=?"
        if unresolved_only:
            sql += " AND resolved_by_event_id IS NULL"
        return [
            _decode(r) for r in self.conn.execute(sql + " ORDER BY created_at", (self.user_id,))
        ]

    def resolve_conflict(
        self, conflict_id: str, *, choice: str, changes=None, event_id=None, expected_revision=None
    ) -> dict:
        """Freeze the decision and its accepted row together, including on a lost reply.

        The decision has its own request digest. A proposed edit is a separate
        entity event in the same transaction, so replay can neither edit twice
        nor mistake another choice for a retry of the original edit.
        """
        request = {"choice": choice, "changes": changes, "expected_revision": expected_revision}

        def decide(_, identity, now):
            conflict = _decode(self.conn.execute(
                "SELECT * FROM training_conflict WHERE id=? AND user_id=?",
                (conflict_id, self.user_id),
            ).fetchone())
            if not conflict:
                raise TrainingError("找不到此冲突")
            if conflict.get("resolved_by_event_id"):
                raise TrainingError("此冲突已解决，请重新核对电脑端的记录")
            if choice not in {"keep_current", "apply_proposed", "merge_explicit"}:
                raise TrainingError("请明确选择冲突解决方式")
            kind, entity = conflict["entity_type"], conflict["entity_id"]
            if kind == "set":
                current = self.get_set(entity)
            elif kind == "session":
                current = self._session(entity)
            else:
                current = conflict["current"]
            if expected_revision is not None and (
                type(expected_revision) is not int or (current or {}).get("revision") != expected_revision
            ):
                raise TrainingError("电脑端又有更新，请核对最新值后重新选择")
            # Claim just this decision under the write lock. Nested operations
            # must still see every other pending proposal. Failure rolls it back.
            self.conn.execute(
                "UPDATE training_conflict SET resolved_by_event_id=? WHERE id=?",
                (identity, conflict_id),
            )
            result = current or {}
            if choice != "keep_current":
                selected = changes if choice == "merge_explicit" else conflict["proposed"]
                if not isinstance(selected, dict):
                    raise TrainingError("显式合并必须给出字段")
                if expected_revision is None and current and any(
                    current.get(key) != (conflict.get("current") or {}).get(key) for key in selected
                ):
                    raise TrainingError("电脑端拟覆盖的字段又有更新，请核对最新值后重新选择")
                event = self.conn.execute(
                    "SELECT action FROM training_event WHERE event_id=?", (conflict["event_id"],)
                ).fetchone()
                child_id = _uuid(identity, "accepted-change")
                if event and event["action"] == "import_session_revision":
                    from .exchange import _apply_session_revision

                    if (choice != "apply_proposed" or current["revision"] != conflict["current_revision"]
                            or self.child_digest(current["id"]) != selected["child_digest"]):
                        raise TrainingError("场次或子项已变化，请保留本地并重新核对")
                    result = _apply_session_revision(self, entity, selected, child_id)
                elif kind == "session" and event and event["action"] == "update_session":
                    result = self.update_session(
                        entity, selected, base_revision=current["revision"], event_id=child_id
                    )
                elif kind != "set":
                    raise TrainingError("此实体请按当前版本显式重新提交")
                elif event and event["action"] == "import_set_revision":
                    from .exchange import _apply_source_revision, _matches_local

                    if expected_revision is None and not _matches_local(self, current, conflict["current_revision"]):
                        raise TrainingError("此组在导入冲突后又有修订，请核对最新记录后再选择")
                    result = _apply_source_revision(
                        self,
                        conflict["entity_id"],
                        selected,
                        base_revision=current["revision"],
                        event_id=child_id,
                    )
                elif event and event["action"] == "delete_set":
                    # The proposal is empty, but deleting hides every field.
                    if expected_revision is None and current["revision"] != conflict["current_revision"]:
                        raise TrainingError("这组记录已更新，请核对最新版本后再确认删除")
                    result = self.delete_set(
                        conflict["entity_id"], base_revision=current["revision"], event_id=child_id
                    )
                elif event and event["action"] == "undo_event":
                    result = self.undo_event(
                        selected["original_event_id"],
                        base_revision=current["revision"],
                        event_id=child_id,
                    )
                elif event and event["action"] == "update_set_target":
                    result = self.update_set_target(
                        conflict["entity_id"],
                        selected["planned"],
                        base_revision=current["revision"],
                        event_id=child_id,
                    )
                else:
                    operation = (
                        self.edit_legacy_set
                        if event and event["action"] == "edit_legacy_set"
                        else self.edit_set
                    )
                    result = operation(
                        conflict["entity_id"],
                        selected,
                        base_revision=current["revision"],
                        event_id=child_id,
                    )
            if kind in {"session", "set"}:
                from .exchange import _record_decision

                _record_decision(self, conflict, choice, result)
            return {**result, "resolution": choice, "conflict_id": conflict_id}

        return self._mutate(
            "resolve_conflict", "conflict", conflict_id, request, decide,
            event_id=event_id,
        )

    def audit_events(self, entity_id=None) -> list[dict]:
        sql, args = "SELECT * FROM training_event WHERE user_id=?", [self.user_id]
        if entity_id is not None:
            sql += " AND entity_id=?"
            args.append(str(entity_id))
        return [_decode(r) for r in self.conn.execute(sql + " ORDER BY recorded_at,rowid", args)]

    @staticmethod
    def _query_window(window_start, window_end):
        if bool(window_start) != bool(window_end):
            raise TrainingError("查询窗口必须同时指定起止时间")
        if not window_start:
            return None
        start, end = (datetime.fromisoformat(timestamp(value)) for value in (window_start, window_end))
        if start >= end:
            raise TrainingError("查询窗口结束时间必须晚于开始时间")
        return start, end

    def events_as_of(self, *, cutoff_time, window_start=None, window_end=None,
                     support_windows=(), required_set_ids=(), _session_ids=None, _share_report_readonly=False,
                     _summary_projection=False, _replay_only=False):
        """Read one availability-safe event stream for sets, sessions and plans.

        Any visible revision can nominate a session, but *all* its visible events are
        replayed, including later moves and tombstones. Old session starts do
        not hide later completed sets. Required execution/baseline IDs and
        declared follow-up windows expand support explicitly, without sampling.
        """
        cutoff = datetime.fromisoformat(timestamp(cutoff_time))
        cutoff_time = cutoff.isoformat()
        window = self._query_window(window_start, window_end)
        clauses, args = ["user_id=?", "julianday(recorded_at)<=julianday(?)+0.001/86400"], [self.user_id, cutoff_time]
        if _session_ids is not None:
            if not _session_ids:
                return []
            clauses.append(f"({EVENT_SESSION_SQL}) IN (SELECT value FROM json_each(?))")
            args.append(json_text(sorted(set(_session_ids))))
        elif window:
            windows = {tuple(value.isoformat() for value in window)}
            for first, last in support_windows:
                parsed = self._query_window(first, last)
                if parsed:
                    windows.add(tuple(value.isoformat() for value in parsed))
            fields = (f"{EVENT_SESSION_SQL} AS session_id,recorded_at,"
                      "COALESCE(json_extract(after_json,'$.ended_at'),json_extract(after_json,'$.started_at')) AS support_end,"
                      "COALESCE(json_extract(after_json,'$.started_at'),json_extract(after_json,'$.ended_at')) AS support_start")
            # SQLite dates have millisecond precision. Fetch only indexed scalar
            # metadata first, and check exact time before nominating a session.
            # A future correction cannot change a past snapshot's support set.
            candidates = [f"SELECT {fields},0 AS required FROM json_each(?) bounds CROSS JOIN training_event "
                f"ON user_id=? AND {EVENT_END_SQL}>=julianday(json_extract(bounds.value,'$[0]'))-0.001/86400 "
                f"AND {EVENT_START_SQL}<=julianday(json_extract(bounds.value,'$[1]'))+0.001/86400 "
                "WHERE julianday(recorded_at)<=julianday(?)+0.001/86400"]
            candidate_args = [json_text(sorted(windows)), self.user_id, cutoff_time]
            if required_set_ids:
                candidates.append(f"SELECT {fields},1 AS required FROM training_event "
                    "WHERE user_id=? AND entity_type='set' AND entity_id IN (SELECT value FROM json_each(?)) "
                    "AND julianday(recorded_at)<=julianday(?)+0.001/86400")
                candidate_args.extend((self.user_id, json_text(sorted({str(x) for x in required_set_ids})), cutoff_time))
            parsed_windows = [(datetime.fromisoformat(first), datetime.fromisoformat(last)) for first, last in windows]
            session_ids = set()
            for candidate in self.conn.execute(" UNION ALL ".join(candidates), candidate_args):
                if candidate["session_id"] is None or datetime.fromisoformat(candidate["recorded_at"]) > cutoff:
                    continue
                if not candidate["required"]:
                    first, last = datetime.fromisoformat(candidate["support_start"]), datetime.fromisoformat(candidate["support_end"])
                    if not any(start <= last < end or (last > start and first < end) for start, end in parsed_windows):
                        continue
                session_ids.add(candidate["session_id"])
            if not session_ids:
                return []
            clauses.append(f"({EVENT_SESSION_SQL}) IN (SELECT value FROM json_each(?))")
            args.append(json_text(sorted(session_ids)))
        else:
            clauses.append("entity_type IN ('session','session_exercise','set','conflict')")
        scope = _REPORT_EVENT_READS.get()
        active_scope = scope if scope and scope[0] is self.repo else None
        # total_changes catches this connection's raw writes; data_version
        # catches other connections. Never retain whole query results inside a
        # transaction: rollback does not rewind total_changes.
        cache = active_scope[1] if active_scope and not self.conn.in_transaction else None
        row_cache = active_scope[2] if active_scope else None
        key = ((self.data_version(), self.conn.execute("PRAGMA data_version").fetchone()[0],
                self.conn.total_changes, _summary_projection, _replay_only, tuple(clauses),
                tuple([args[0], cutoff.astimezone(timezone.utc).isoformat(), *args[2:]]))
               if cache is not None else None)
        if cache is not None and key in cache:
            cache.move_to_end(key)
            return cache[key] if _share_report_readonly else isolated_copy(cache[key])
        selected = "SELECT rowid AS event_order,* FROM training_event WHERE " + " AND ".join(clauses)
        # Keep-current conflict decisions have no session payload. Join their
        # explicit conflict identity to the already selected original event.
        sql = ("WITH selected AS (" + selected + ") SELECT * FROM selected UNION ALL "
               "SELECT e.rowid AS event_order,e.* FROM training_event e "
               "JOIN training_conflict c ON c.id=e.entity_id AND c.user_id=e.user_id "
               "WHERE e.user_id=? AND e.entity_type='conflict' "
               "AND c.event_id IN (SELECT event_id FROM selected) "
               "AND e.event_id NOT IN (SELECT event_id FROM selected) "
               "AND julianday(e.recorded_at)<=julianday(?)+0.001/86400")
        if _summary_projection:
            # Project the same availability-safe stream, including tombstones,
            # conflict decisions and nested child snapshots. Summary replay does
            # not need request/before payloads or complete equipment metadata.
            fields = ("id", "set_uuid", "session_id", "revision", "set_number", "exercise_name",
                      "ended_at", "started_at", "completion_state",
                      "set_type", "session_exercise_id", "deleted_at", "session_status", "sets")
            projection = ",".join(f"'{name}'," + (
                "coalesce(json_extract(after_json,'$.sets'),json('[]'))" if name == "sets"
                else f"json_extract(after_json,'$.{name}')") for name in fields)
            sql = ("SELECT event_order,event_id,user_id,entity_type,entity_id,action,status,recorded_at,"
                   f"CASE WHEN after_json IS NOT NULL THEN json_object({projection}) END AS after_json,"
                   # Only conflicts consume result; skip exact duplicate snapshots.
                   "CASE WHEN status<>'conflicted' AND result_json=after_json "
                   "THEN NULL ELSE result_json END AS result_json FROM (" + sql + ")")
        elif _replay_only:
            # History/analysis replay consumes final snapshots and conflict
            # results, never the duplicate request and before payloads.
            sql = ("SELECT event_order,event_id,user_id,entity_type,entity_id,action,status,recorded_at,"
                   "after_json,CASE WHEN status<>'conflicted' AND result_json=after_json "
                   "THEN NULL ELSE result_json END AS result_json FROM (" + sql + ")")
        rows = [row for row in self.conn.execute(sql, (*args, self.user_id, cutoff_time))
                if datetime.fromisoformat(row["recorded_at"]) <= cutoff]
        rows.sort(key=lambda row: (datetime.fromisoformat(row["recorded_at"]), row["event_order"]))
        if row_cache is None:
            decoded = [_decode(row) for row in rows]
        else:
            decoded = []
            for row in rows:
                # Include every selected scalar, not merely an event ID or its
                # ordering. Direct edits, rollback and projection differences
                # cannot reuse a differently valued after/result snapshot.
                row_key = (self.user_id, _summary_projection, _replay_only,
                           tuple(row.keys()), tuple(row))
                if row_key in row_cache:
                    row_cache.move_to_end(row_key)
                    value = row_cache[row_key]
                else:
                    value = _decode(row)
                    row_cache[row_key] = value
                    while len(row_cache) > _REPORT_EVENT_ROW_CACHE_LIMIT:
                        row_cache.popitem(last=False)
                decoded.append(value)
        if cache is not None:
            cache[key] = decoded
            while len(cache) > 4:
                cache.popitem(last=False)
        return isolated_copy(decoded) if active_scope and not _share_report_readonly else decoded

    def history_summary_as_of(self, *, cutoff_time, window_start, window_end):
        """Minimal calendar facts with the exact normal event replay semantics."""
        events = self.events_as_of(cutoff_time=cutoff_time, window_start=window_start,
                                   window_end=window_end, _summary_projection=True)
        return self.history_as_of(cutoff_time=cutoff_time, window_start=window_start,
                                  window_end=window_end, _events=events)

    def history_as_of(
        self,
        *,
        cutoff_time: str,
        condition_key=None,
        include_incomplete: bool = False,
        include_deleted: bool = False,
        include_source_events: bool = False,
        window_start=None,
        window_end=None,
        _events=None,
    ) -> list[dict]:
        """Replay only facts and revisions available by the decision cutoff.

        Planned/draft/aborted records remain available when requested for metric
        denominators. Session tombstones hide all child facts until an undo event;
        future corrections, deletion, and conflicts never rewrite prior snapshots.
        """
        cutoff = datetime.fromisoformat(timestamp(cutoff_time))
        window = self._query_window(window_start, window_end)
        events = self.events_as_of(cutoff_time=cutoff_time, window_start=window_start,
                                  window_end=window_end, _replay_only=True) if _events is None else _events
        state, sessions, conflicts = {}, {}, {}
        resolutions = {}

        def save_observation(row, event):
            state[row["set_uuid"]] = (
                {**row, "source_training_event_id": event["event_id"],
                 "source_training_event_at": event["recorded_at"]}
                if include_source_events else row
            )

        conflict_ids = [(event.get("result") or {}).get("conflict_id") for event in events
                        if event["status"] == "conflicted"]
        for conflict in self.conn.execute(
            "SELECT id,resolved_by_event_id FROM training_conflict WHERE user_id=? "
            "AND id IN (SELECT value FROM json_each(?))", (self.user_id, json_text(conflict_ids))
        ):
            conflict = dict(conflict)
            if conflict.get("resolved_by_event_id"):
                resolutions.setdefault(conflict["resolved_by_event_id"], []).append(conflict["id"])
        for event in events:
            if datetime.fromisoformat(event["recorded_at"]) > cutoff:
                continue
            row = event.get("after")
            if event["status"] == "conflicted":
                result = event.get("result") or {}
                conflicts[result.get("conflict_id")] = event["entity_id"]
                continue
            if event["status"] != "applied" or not isinstance(row, dict):
                continue
            if event["entity_type"] == "session" and row.get("id"):
                sessions[row["id"]] = row
                for child in row.get("sets", []):
                    if child.get("set_uuid") and child["set_uuid"] not in state:
                        save_observation(child, event)
            elif event["entity_type"] == "session_exercise":
                for child in row.get("sets", []):
                    if child.get("set_uuid"):
                        save_observation(child, event)
            elif event["entity_type"] == "set" and row.get("set_uuid"):
                save_observation(row, event)
                # An independent correction or derived-rest revision does not
                # resolve a saved user conflict. Only its explicit decision can.
                for conflict_id in resolutions.get(event["event_id"], []):
                    conflicts.pop(conflict_id, None)
            elif event["entity_type"] == "conflict" and event["action"] == "resolve_conflict":
                conflicts.pop(event["entity_id"], None)
        conflicting_ids = set(conflicts.values())
        # A pre-v3 inferred value may have depended on insertion order. Derive
        # from this cutoff's visible session only, leaving saved events intact.
        legacy = {r["session_id"] for r in state.values()
                  if (r.get("rest_derivation") or {}).get("algorithm_version") == "adjacent_endpoints_v2"}
        if legacy:
            groups = {sid: [] for sid in legacy}
            for row in state.values():
                occurrence = row.get("ended_at") or row.get("started_at")
                if row["session_id"] in groups and (not occurrence or datetime.fromisoformat(occurrence) <= cutoff):
                    groups[row["session_id"]].append(row)
            for group in groups.values():
                for row, seconds, derivation in infer_rest(group):
                    state[row["set_uuid"]] = {**row, "rest_actual_s": seconds,
                                              "rest_derivation": derivation,
                                              "rest_derivation_json": json_text(derivation)}
        result = []
        for row in state.values():
            session = sessions.get(row["session_id"], {})
            when = row.get("ended_at") or row.get("started_at")
            if not when and include_incomplete:
                when = session.get("started_at")
            if not when or datetime.fromisoformat(when) > cutoff:
                continue
            if window and not window[0] <= datetime.fromisoformat(when) < window[1]:
                continue
            if not include_incomplete and row.get("completion_state") != "completed":
                continue
            session_deleted = session.get("deleted_at")
            if not include_deleted and (row.get("deleted_at") or session_deleted):
                continue
            if condition_key and row.get("condition_key") != condition_key:
                continue
            result.append(
                {
                    **row,
                    "session_deleted_at": session_deleted,
                    "session_status": session.get("session_status"),
                    "session_started_at": session.get("started_at"),
                    "conflicted": row["set_uuid"] in conflicting_ids,
                }
            )
        return sorted(
            result,
            key=lambda x: (
                datetime.fromisoformat(x.get("ended_at") or x.get("started_at") or x["session_started_at"]),
                x["set_uuid"],
            ),
        )

    def record_recommendation(
        self,
        candidate: dict,
        input_snapshot: dict,
        *,
        cutoff_time: str,
        theory_version: str,
        data_version=None,
    ) -> dict:
        required = {
            "candidate_id",
            "target_session",
            "action_kind",
            "proposed_change",
            "target_range",
            "reason_evidence_ids",
            "eligibility",
            "uncertainty",
            "verification_protocol",
            "followup_window",
            "rule_version",
            "user_choice",
        }
        missing = required - set(candidate)
        if missing:
            raise TrainingError("候选缺少字段: " + ",".join(sorted(missing)))
        cutoff = timestamp(cutoff_time)
        if not theory_version:
            raise TrainingError("必须记录理论版本或明确 none_reviewed")
        for identity in input_snapshot.get("source_record_ids", []):
            row = self.get_set(identity)
            actual_time = row.get("ended_at") or row.get("started_at")
            if not actual_time or not row.get("available_at"):
                raise TrainingError("来源记录缺少事件时间或可用时间")
            if max(
                datetime.fromisoformat(actual_time), datetime.fromisoformat(row["available_at"])
            ) > datetime.fromisoformat(cutoff):
                raise TrainingError("来源记录在建议截止时间之后发生或才可用")
        frozen = {
            "candidate": candidate,
            "input_snapshot": input_snapshot,
            "cutoff_time": cutoff,
            "theory_version": theory_version,
            "data_version": str(data_version if data_version is not None else self.data_version()),
        }
        identity = str(candidate["candidate_id"])
        with self._transaction():
            old = self.conn.execute(
                "SELECT * FROM training_recommendation WHERE candidate_id=?", (identity,)
            ).fetchone()
            if old:
                if (
                    old["user_id"] != self.user_id
                    or old["candidate_json"] != json_text(candidate)
                    or old["input_snapshot_json"] != json_text(input_snapshot)
                    or old["cutoff_time"] != cutoff
                    or old["theory_version"] != theory_version
                    or (data_version is not None and old["data_version"] != frozen["data_version"])
                ):
                    raise TrainingError("已冻结建议不得重写；请创建新 candidate_id")
                return _decode(old)
            from .followup import validate_frozen_window
            created_at = timestamp()
            validate_frozen_window(candidate["followup_window"], created_at=created_at)
            self.conn.execute(
                "INSERT INTO training_recommendation(candidate_id,user_id,target_session,cutoff_time,data_version,theory_version,rule_version,input_snapshot_json,candidate_json,created_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
                (
                    identity,
                    self.user_id,
                    candidate["target_session"],
                    cutoff,
                    frozen["data_version"],
                    theory_version,
                    candidate["rule_version"],
                    json_text(input_snapshot),
                    json_text(candidate),
                    created_at,
                ),
            )
            self._invalidate(
                "recommendation:" + identity,
                "recommendation",
                identity,
                timestamp(),
                mark_recommendations_stale=False,
            )
            return _decode(
                self.conn.execute(
                    "SELECT * FROM training_recommendation WHERE candidate_id=?", (identity,)
                ).fetchone()
            )

    def recommendation_feedback(
        self,
        candidate_id: str,
        *,
        user_choice=None,
        execution_state=None,
        nonexecution_reason=None,
        actual_record_ids=None,
        outcome=None,
        occurred_at=None,
        event_id=None,
    ) -> dict:
        candidate = self.conn.execute(
            "SELECT * FROM training_recommendation WHERE candidate_id=? AND user_id=?",
            (candidate_id, self.user_id),
        ).fetchone()
        if candidate is None:
            raise TrainingError("找不到此建议")
        if user_choice not in {None, "accepted", "declined", "modified", "deferred"}:
            raise TrainingError("用户选择无效")
        if execution_state not in {
            None,
            "executed",
            "partially_executed",
            "not_executed",
            "unknown",
        }:
            raise TrainingError("执行状态无效")
        if execution_state == "not_executed" and not nonexecution_reason:
            raise TrainingError("未执行须记录原因或明确 unknown")
        actual_record_ids = actual_record_ids or []
        for identity in actual_record_ids:
            self.get_set(identity)
        payload = {
            "candidate_id": candidate_id,
            "user_choice": user_choice,
            "execution_state": execution_state,
            "nonexecution_reason": nonexecution_reason,
            "actual_record_ids": actual_record_ids,
            "outcome": outcome or {},
            "occurred_at": occurred_at,
        }

        def apply(old, eid, now):
            self.conn.execute(
                "INSERT INTO training_recommendation_feedback(event_id,candidate_id,user_id,user_choice,execution_state,nonexecution_reason,actual_record_ids_json,outcome_json,occurred_at,recorded_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
                (
                    eid,
                    candidate_id,
                    self.user_id,
                    user_choice,
                    execution_state,
                    nonexecution_reason,
                    json_text(actual_record_ids),
                    json_text(outcome or {}),
                    timestamp(occurred_at) if occurred_at else now,
                    now,
                ),
            )
            self._invalidate(
                eid,
                "recommendation_feedback",
                candidate_id,
                now,
                mark_recommendations_stale=False,
            )
            return {**payload, "recorded_at": now}

        with self._transaction():
            if event_id is None:
                latest = self.conn.execute("SELECT payload_json,result_json,event_id FROM training_event "
                    "WHERE user_id=? AND entity_type='recommendation' AND entity_id=? AND action='recommendation_feedback' "
                    "AND status='applied' ORDER BY recorded_at DESC,rowid DESC LIMIT 1",
                    (self.user_id, candidate_id)).fetchone()
                if latest and json.loads(latest["payload_json"]) == payload:
                    return {**json.loads(latest["result_json"]), "replayed": True}
                event_id = _uuid(candidate_id, json_text({"previous": latest["event_id"] if latest else None, "payload": payload}))
            return self._mutate(
                "recommendation_feedback", "recommendation", candidate_id, payload, apply,
                event_id=event_id, occurred_at=occurred_at, invalidates=False,
            )

    def list_recommendations(self, *, cutoff_time=None, window_start=None, window_end=None) -> list[dict]:
        window = self._query_window(window_start, window_end)
        if window:
            window_start, window_end = (value.isoformat() for value in window)
        cutoff_time = timestamp(cutoff_time) if cutoff_time else None
        sql, args = "SELECT * FROM training_recommendation WHERE user_id=?", [self.user_id]
        if window:
            sql += (" AND candidate_id IN ("
                "SELECT candidate_id FROM training_recommendation WHERE user_id=? "
                "AND julianday(created_at)>=julianday(?)-0.001/86400 AND julianday(created_at)<=julianday(?)+0.001/86400 UNION "
                "SELECT candidate_id FROM training_recommendation_feedback WHERE user_id=? "
                "AND julianday(occurred_at)>=julianday(?)-0.001/86400 AND julianday(occurred_at)<=julianday(?)+0.001/86400 UNION "
                "SELECT candidate_id FROM training_recommendation WHERE user_id=? "
                "AND julianday(json_extract(candidate_json,'$.followup_window.end'))>=julianday(?)-0.001/86400 "
                "AND julianday(json_extract(candidate_json,'$.followup_window.start'))<=julianday(?)+0.001/86400)")
            args.extend((self.user_id, window_start, window_end) * 3)
        if cutoff_time:
            sql += " AND julianday(created_at)<=julianday(?)+0.001/86400"
            args.append(cutoff_time)
        rows = [
            _decode(r)
            for r in self.conn.execute(sql + " ORDER BY created_at DESC", args)
            if not cutoff_time or datetime.fromisoformat(r["created_at"]) <= datetime.fromisoformat(timestamp(cutoff_time))
        ]
        for row in rows:
            row["feedback"] = [
                _decode(r)
                for r in self.conn.execute(
                    "SELECT * FROM training_recommendation_feedback WHERE candidate_id=? AND user_id=? ORDER BY recorded_at",
                    (row["candidate_id"], self.user_id),
                )
            ]
        return rows

    def mapping_preview(self, from_exercise: str, to_exercise: str) -> dict:
        left, right = self.get_exercise(from_exercise), self.get_exercise(to_exercise)
        keys = {"recording_mode", "equipment_type", "default_load_basis", "definition_version"}
        differences = {
            k: {"from": left.get(k), "to": right.get(k)}
            for k in sorted(keys)
            if left.get(k) != right.get(k)
        }
        count = self.conn.execute(
            "SELECT COUNT(*) FROM strength_set WHERE user_id=? AND catalog_id=?",
            (self.user_id, from_exercise),
        ).fetchone()[0]
        return {
            "from_exercise": from_exercise,
            "to_exercise": to_exercise,
            "differences": differences,
            "affected_records": count,
            "automatic_comparison_merge": False,
            "limitations": ["关联仅保留人工声明；旧记录不改写，条件不同仍不合并趋势。"],
        }

    def declare_mapping(self, from_exercise: str, to_exercise: str, *, confirmed: bool) -> dict:
        preview = self.mapping_preview(from_exercise, to_exercise)
        if not confirmed:
            raise TrainingError("动作关联必须在查看差异后明确确认")
        identity = str(uuid4())
        with self._transaction():
            self.conn.execute(
                "INSERT INTO exercise_mapping(id,user_id,from_exercise,to_exercise,differences_json,confirmed,created_at) VALUES(?,?,?,?,?,1,?)",
                (
                    identity,
                    self.user_id,
                    from_exercise,
                    to_exercise,
                    json_text(preview["differences"]),
                    timestamp(),
                ),
            )
            self._invalidate(identity, "mapping", identity)
        return {"id": identity, **preview}

    def revoke_mapping(self, mapping_id: str):
        with self._transaction():
            result = self.conn.execute(
                "UPDATE exercise_mapping SET revoked_at=? WHERE id=? AND user_id=? AND revoked_at IS NULL",
                (timestamp(), mapping_id, self.user_id),
            )
            if not result.rowcount:
                raise TrainingError("动作关联不存在或已撤销")
            self._invalidate(str(uuid4()), "mapping", mapping_id)

    def export_session(self, session_id) -> dict:
        from .exchange import export_bundle

        bundle = export_bundle(self.repo, [session_id], user_id=self.user_id)
        session = (bundle["sessions"] or [x["session"] for x in bundle["legacy_sessions"]])[0]
        return {
            **bundle,
            "user_id": self.user_id,
            "session": session,
            "events": bundle["source_events"],
        }

    def start_timer(self, session_id, *, target_seconds=None, at=None) -> dict:
        """Convenience UI entry; timer never fills actual_rest_s."""
        return self.rest_timer(session_id, "start", target_seconds=target_seconds, at=at)

    def sessions_as_of(self, *, cutoff_time: str, include_deleted: bool = False, _events=None) -> list[dict]:
        """Availability-safe session metadata, including independently recorded sRPE."""
        cutoff = datetime.fromisoformat(timestamp(cutoff_time))
        sessions = {}
        if _events is None:
            # Session replay only consumes applied parent revisions. Read their
            # snapshots directly without deserializing every historical set.
            rows = self.conn.execute("SELECT rowid,recorded_at,after_json FROM training_event "
                "WHERE user_id=? AND entity_type='session' AND status='applied' AND "
                "julianday(recorded_at)<=julianday(?)+0.001/86400", (self.user_id, cutoff.isoformat()))
            ordered = sorted(rows, key=lambda row: (datetime.fromisoformat(row["recorded_at"]), row["rowid"]))
            events = ({"entity_type": "session", "status": "applied", "recorded_at": row["recorded_at"],
                       "after": json.loads(row["after_json"]) if row["after_json"] else None} for row in ordered)
        else:
            events = _events
        for event in events:
            if event["entity_type"] != "session" or event["status"] != "applied":
                continue
            if datetime.fromisoformat(event["recorded_at"]) > cutoff:
                continue
            row = event.get("after")
            if isinstance(row, dict) and row.get("id"):
                sessions[row["id"]] = row
        return [
            row
            for row in sessions.values()
            if row.get("started_at")
            and datetime.fromisoformat(row["started_at"]) <= cutoff
            and (include_deleted or not row.get("deleted_at"))
        ]

    def session_as_of(self, session_id, *, cutoff_time: str, include_deleted: bool = False,
                      _events=None, _share_report_readonly=False) -> dict:
        """Reconstruct session, exercise definitions/conditions and set targets.

        Never resolve historical objects through today's catalog or targets.
        Session events may contain full nested snapshots (start, reorder, undo);
        later visible exercise/set events supersede those snapshots in order.
        """
        if _events is None:
            key = self.conn.execute("SELECT id FROM strength_session WHERE user_id=? AND "
                "(id=? OR session_uuid=?)", (self.user_id, session_id, str(session_id))).fetchone()
            events = self.events_as_of(cutoff_time=cutoff_time, _session_ids=[key[0]] if key else None,
                                       _share_report_readonly=True, _replay_only=True)
        else:
            cutoff = datetime.fromisoformat(timestamp(cutoff_time))
            events = [event for event in _events if event["user_id"] == self.user_id
                      and datetime.fromisoformat(event["recorded_at"]) <= cutoff]
        visible = self.sessions_as_of(cutoff_time=cutoff_time, include_deleted=include_deleted, _events=events)
        session = next((row for row in visible if str(session_id) in
                        {str(row["id"]), str(row.get("session_uuid"))}), None)
        if session is None:
            raise TrainingError("该训练在截止时点不可见或已删除")
        instances, known_sets = {}, {}
        for event in events:
            row = event.get("after")
            if event["status"] != "applied" or not isinstance(row, dict):
                continue
            if event["entity_type"] == "session" and row.get("id") == session["id"]:
                for item in row.get("exercises", []):
                    instances[item["id"]] = item
                for child in row.get("sets", []):
                    known_sets[child["set_uuid"]] = child
            elif event["entity_type"] == "session_exercise" and row.get("session_id") == session["id"]:
                if event["action"] == "replace_exercise" and (previous := instances.get(event["entity_id"])):
                    instances[event["entity_id"]] = {**previous, "replaced_by_instance_id": row["id"],
                        "replacement_reason": row.get("replacement_reason"), "revision": previous["revision"] + 1}
                instances[row["id"]] = row
                for child in row.get("sets", []):
                    known_sets[child["set_uuid"]] = child
            elif event["entity_type"] == "set" and row.get("session_id") == session["id"]:
                known_sets[row["set_uuid"]] = row
        # A target can already be visible although its planned/entered execution
        # time is future. This is the object/plan view; scientific observations
        # still go through history_as_of's independent event-time checks.
        sets = list(known_sets.values())
        exercises = []
        for item in instances.values():
            rows = [row for row in sets if row.get("session_exercise_id") == item["id"]]
            rows.sort(key=lambda row: (row["set_number"], row["id"]))
            exercises.append({**item, "sets": rows})
        exercises.sort(key=lambda item: (item["position"], item["id"]))
        result = {**session, "exercises": exercises, "sets": sets,
                  "snapshot_cutoff": timestamp(cutoff_time)}
        scope = _REPORT_EVENT_READS.get()
        # Only audited read-only goal consumers may borrow the report's replay
        # inputs. Public results retain isolation, including during savepoints.
        if scope and scope[0] is self.repo:
            if _share_report_readonly and not self.conn.in_transaction:
                return result
            return isolated_copy(result)
        return result

    def check_session_review_option(self, payload, *, current_session_id, context_id=None, event_id=None):
        """Record a deliberate review of one exact change, without writing any plan."""
        from .review_option import resolve_review_option

        def check(_, eid, now):
            _, _, option = resolve_review_option(
                self, payload, current_session_id=current_session_id, context_id=context_id, checking=True)
            return {"checked_option": option, "checked_at": now}

        return self._mutate("check_session_review_option", "session_review_check", payload["review_id"],
                            {"selector": payload, "context_id": context_id, "session_id": current_session_id},
                            check, event_id=event_id, invalidates=False)

    def record_option_refusal(self, payload, event_id, reason):
        """Store the rejected selector and reason, never an adoption or questionnaire text."""
        scope = {key: payload.get(key) for key in ("session_id", "review_id", "set_id", "instance_id",
                                                     "base_revision", "group_index", "option_index", "candidate_id")}
        audit_id = _uuid(event_id or str(uuid4()), "review-refusal:" + json_text(scope))
        self._mutate("reject_session_review_option", "session_review_refusal", scope["review_id"], scope,
                     lambda *_: {"status": "rejected", "reason": reason}, event_id=audit_id, invalidates=False)

    def apply_session_review_option(self, payload, *, current_session_id, context_id=None, event_id=None):
        """Confirm a frozen selector; never accept client-supplied load or repetitions."""
        from .review_option import resolve_review_option

        def apply(_, eid, now):
            row, planned, adoption = resolve_review_option(
                self, payload, current_session_id=current_session_id, context_id=context_id)
            updated = self.update_set_target(row["set_uuid"], planned, base_revision=row["revision"],
                                             event_id=_uuid(eid, "planned-target"))
            if updated["status"] != "saved":
                raise TrainingError("本组已更新，请重新核对")
            return {**updated, "adoption": {**adoption, "recorded_at": now,
                    "target_event_id": updated["event_id"], "revision_after": updated["revision"]}}

        try:
            return self._mutate("apply_session_review_option", "session_review_adoption", payload["review_id"],
                                {"selector": payload, "context_id": context_id, "session_id": current_session_id},
                                apply, event_id=event_id, invalidates=False)
        except TrainingError as exc:
            if not self.conn.in_transaction:
                self.record_option_refusal(payload, event_id, str(exc))
            raise

    def update_set_target(
        self, set_id, planned: dict, *, base_revision: int, event_id=None
    ) -> dict:
        target = self._targets({"sets": [planned]})["sets"][0]
        original = self.get_set(set_id)
        self._validate_target_mode({"sets": [target]}, original["condition"]["measurement_mode"])
        identity = original["set_uuid"] or str(original["id"])

        def apply(old, eid, now):
            if old.get("session_exercise_id"):
                self._set_parent(old)
            if old.get("completion_state") not in {"draft", "in_progress"}:
                raise TrainingError("已完成或中止组的当时目标不可事后重写")
            self.conn.execute(
                "UPDATE strength_set SET planned_json=?,revision=revision+1,available_at=? WHERE id=?",
                (json_text(target), now, old["id"]),
            )
            return self.get_set(identity)

        return self._mutate(
            "update_set_target",
            "set",
            identity,
            {"planned": target},
            apply,
            event_id=event_id,
            base_revision=base_revision,
            before=lambda: self.get_set(identity),
        )

    def update_condition(
        self, session_exercise_id: str, condition: dict, *, base_revision: int, event_id=None
    ) -> dict:
        instance = self.get_session_exercise(session_exercise_id)
        normalized = self._condition(
            instance["catalog_id"], condition, instance["definition_version"]
        )
        if condition.get("reviewed_anatomy_snapshot") not in (
            None, instance.get("reviewed_anatomy_snapshot"),
        ):
            raise TrainingError("更新条件不能采用新的肌肉关系")
        normalized.pop("reviewed_anatomy_snapshot", None)

        def apply(old, eid, now):
            if any(
                row.get("completion_state") in {"in_progress", "completed", "aborted", "failed"}
                for row in old["sets"]
                if not row.get("deleted_at")
            ):
                raise TrainingError("已有执行记录的测量条件不可覆盖；请使用替换动作建立新条件")
            from .anatomy import (
                assert_mapping_version,
                bind_mapping,
                freeze_mapping,
                reusable_mapping,
            )
            from .mapping_contract import is_versioned_mapping

            mapping = old.get("reviewed_anatomy_snapshot")
            snapshot = dict(normalized)
            if old["condition"].get("anatomy_adoption_origin") == "approved_for_recorded_conditions":
                snapshot["anatomy_adoption_origin"] = "approved_for_recorded_conditions"
                mapping = reusable_mapping(self, snapshot, now)
                if mapping is not None:
                    snapshot = self._anatomy_condition(snapshot)
                    mapping = bind_mapping(self, mapping, snapshot, now, from_plan=True)
                    assert_mapping_version(self.conn, self.user_id, mapping)
            elif is_versioned_mapping(mapping):
                snapshot = self._anatomy_condition(snapshot)
                freeze_mapping(mapping, old["catalog_id"], old["definition_version"], now,
                               preserve_time=True, condition=snapshot)
            if mapping is not None:
                snapshot["reviewed_anatomy_snapshot"] = mapping
            self.conn.execute(
                "UPDATE training_session_exercise SET condition_json=?,condition_key=?,comparability_status=?,revision=revision+1 WHERE id=?",
                (
                    json_text(snapshot),
                    snapshot["condition_key"],
                    snapshot["comparability_status"],
                    session_exercise_id,
                ),
            )
            self.conn.execute(
                "UPDATE strength_set SET condition_json=?,condition_key=?,comparability_status=?,load_basis=?,side=?,range_of_motion=?,repetition_semantics=?,revision=revision+1,available_at=? WHERE session_exercise_id=? AND deleted_at IS NULL",
                (
                    json_text(snapshot),
                    snapshot["condition_key"],
                    snapshot["comparability_status"],
                    snapshot["load_basis"],
                    snapshot.get("side"),
                    snapshot.get("rom_protocol"),
                    snapshot.get("repetition_semantics"),
                    now,
                    session_exercise_id,
                ),
            )
            return self.get_session_exercise(session_exercise_id)

        return self._mutate(
            "update_condition",
            "session_exercise",
            session_exercise_id,
            {"condition": normalized},
            apply,
            event_id=event_id,
            base_revision=base_revision,
            before=lambda: self.get_session_exercise(session_exercise_id),
        )

    def replace_exercise(
        self,
        session_exercise_id: str,
        exercise_id: str,
        condition: dict,
        *,
        reason: str,
        targets=None,
        base_revision: int,
        event_id=None,
    ) -> dict:
        if not reason.strip():
            raise TrainingError("请记录替换原因")
        event_id = event_id or str(uuid4())
        identity = _uuid(event_id, "replacement")
        snapshot = self._condition(exercise_id, condition)
        normalized = self._targets(targets or {})

        def apply(old, eid, now):
            if old.get("replaced_by_instance_id"):
                raise TrainingError("此动作已经替换")
            session = self._session(old["session_id"])
            if session.get("session_status") not in {"draft", "in_progress", "paused"}:
                raise TrainingError("已结束训练不能替换动作")
            for row in old["sets"]:
                if row.get("completion_state") in {"draft", "in_progress"} and not row.get(
                    "deleted_at"
                ):
                    if row["completion_state"] == "draft" and not row.get("started_at") and not row.get("ended_at"):
                        # Internal provenance, never inferred from editable notes.
                        # Skipping an unstarted slot solely to replace its action
                        # is a plan change, not a new observed performance.
                        selection = {**(row.get("reference_selection") or {}), "replacement_before_start_event_id": eid}
                        self.conn.execute("UPDATE strength_set SET reference_selection_json=? WHERE id=?",
                            (json_text(selection), row["id"]))
                    self.edit_set(
                        row["id"],
                        {
                            "completion_state": "skipped",
                            "stop_reason": "other",
                            "notes": "替换动作: " + reason,
                        },
                        base_revision=row["revision"],
                        event_id=_uuid(eid, "skip:" + str(row["id"])),
                    )
            # Replacing the action does not by itself replace the stated goal.
            prior = old.get("planned") or {}
            inherited_goals = {key: prior[key] for key in OUTCOME_PLAN_FIELDS if key in prior}
            self._insert_exercise(
                old["session_id"],
                identity,
                exercise_id,
                snapshot,
                {**inherited_goals, **normalized},
                old["position"] + 1,
                replaced_from=old["catalog_id"],
                reason=reason,
            )
            self.conn.execute(
                "UPDATE training_session_exercise SET replaced_by_instance_id=?,replacement_reason=?,revision=revision+1 WHERE id=?",
                (identity, reason, session_exercise_id),
            )
            for index, target in enumerate(normalized.get("sets", [])):
                self._insert_set(identity, _uuid(eid, "draft:" + str(index)), {}, target, now)
            return self.get_session_exercise(identity)

        return self._mutate(
            "replace_exercise",
            "session_exercise",
            session_exercise_id,
            {
                "exercise_id": exercise_id,
                "condition": snapshot,
                "reason": reason,
                "targets": normalized,
            },
            apply,
            event_id=event_id,
            base_revision=base_revision,
            before=lambda: self.get_session_exercise(session_exercise_id),
        )
