"""Persistent training lifecycle using the existing Repository connection.

All public mutations are local and transactional. Events identify requests, UUIDs
identify real sessions/sets, and revisions expose competing edits. Public catalog
seeds and private user edits remain separate from any literature search index.
"""

from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Optional
from uuid import uuid4
from zoneinfo import ZoneInfo

from healthzip.copying import isolated_copy
from healthzip.db.transactions import connection_transaction

from .history import TrainingHistory, child_signature, summarize
from .history import report_event_reads as report_event_reads
from .history_candidates import latest_values_as_of, register_history_functions
from .ledger import TrainingLedger, _decode, _uuid
from .ontology import (
    OUTCOME_PLAN_FIELDS,
    overlay_plan_goals,
    session_plan_goals,
    validate_plan_goals,
    validate_scoped_goals,
)
from .recommendations import TrainingRecommendations
from .rest import rest_changes
from .schema import (
    EVENT_QUERY_PROJECTION,
    TRAINING_SCHEMA_VERSION,
    migrate_training,
)
from .semantics import (
    ACTUAL_FIELDS,
    LOAD_BASES,
    MEASUREMENT_MODES,
    SCALES,
    SESSION_OBSERVATIONS,
    SESSION_SCALES,
    TrainingError,
    condition_snapshot,
    json_text,
    load_semantics,
    numeric,
    timestamp,
)

_MISSING = object()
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
# Increase this revision whenever training initialization gains an additive
# migration, including additions that retain the public training schema version.
TRAINING_INITIALIZATION_VERSION = "training-service-init-v2"
TRAINING_INITIALIZATION_KEY = "training_service_initialization"
_ACTUAL_FIELDS = {*ACTUAL_FIELDS, "source_method", "source_record_id"}


def _merge_feedback(previous, patch):
    """A sparse correction keeps unrelated answers, including nested answers."""
    if not isinstance(patch, dict):
        raise TrainingError("请按字段补记反馈，用空值明确清除对应项")
    result = dict(previous) if isinstance(previous, dict) else {}
    for key, value in patch.items():
        result[key] = _merge_feedback(result.get(key), value) if isinstance(value, dict) else value
    return result


def _session_snapshot(previous, local, incoming):
    """Compare complete observations and independent answers against one accepted base."""
    disputes = []

    def same(a, b):
        # Python considers False and 0 equal, including inside containers.
        return a is b if a is _MISSING or b is _MISSING else json_text(a) == json_text(b)

    def merge(base, current, source, path):
        if same(source, base):
            return current
        if same(current, base) or same(current, source):
            return source
        if path is None:  # A whole observation, never merge its members recursively.
            disputes.extend((k,) for k in current.keys() | source.keys()
                            if not same(current.get(k, _MISSING), source.get(k, _MISSING)))
            return source
        if isinstance(current, dict) and isinstance(source, dict) and (
            isinstance(base, dict) or base is _MISSING or (path == ("feedback",) and base is None)
        ):
            prior = base if isinstance(base, dict) else {}
            values = {}
            for key in current.keys() | source.keys():
                value = merge(prior.get(key, _MISSING), current.get(key, _MISSING),
                              source.get(key, _MISSING), (*path, key))
                if value is not _MISSING:
                    values[key] = value
            return values
        disputes.append(path)
        return source

    fields = {}
    keys = local.keys() | incoming.keys()
    for group in SESSION_OBSERVATIONS:
        if keys & group:
            observations = [{k: row[k] for k in group if k in row} for row in (previous, local, incoming)]
            fields.update(merge(*observations, None))
            keys -= group
    for key in keys:
        value = merge(previous.get(key, _MISSING), local.get(key, _MISSING), incoming.get(key, _MISSING), (key,))
        if value is not _MISSING:
            fields[key] = value
    return fields, sorted(disputes)


class _SessionSnapshot(dict):
    """A verified transfer candidate, never a flag supplied by an editing client."""


class _DraftsChanged(TrainingError):
    """The workbench must show a fresh summary before accepting a discard."""


class TrainingService(TrainingLedger, TrainingHistory, TrainingRecommendations):
    @staticmethod
    def _decode_event(row):
        return _decode(row)

    @staticmethod
    def _copy_history(value):
        return isolated_copy(value)

    @staticmethod
    def _timestamp(*args):
        return timestamp(*args)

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

        def _insert_equipment(old, eid, now):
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
            _insert_equipment,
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

    @staticmethod
    def _targets(targets: dict) -> dict:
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

    def _entity_row(self, kind, key):
        """Integers are SQLite keys. Text addresses stable IDs before legacy row aliases."""
        table, uuid_column = {
            "session": ("strength_session", "session_uuid"),
            "set": ("strength_set", "set_uuid"),
        }[kind]
        if isinstance(key, str):
            row = self.conn.execute(
                f"SELECT * FROM {table} WHERE {uuid_column}=? AND user_id=?",
                (key, self.user_id),
            ).fetchone()
            if row is not None or not (key.isascii() and key.isdecimal()):
                return row
            # Another user's stable identity is not a local row alias.
            if self.conn.execute(
                f"SELECT 1 FROM {table} WHERE {uuid_column}=?", (key,)
            ).fetchone():
                return None
        elif type(key) is not int or not 0 < key < 2**63:
            return None
        return self.conn.execute(
            f"SELECT * FROM {table} WHERE id=? AND user_id=?", (key, self.user_id)
        ).fetchone()

    def _session(self, session_id) -> dict:
        row = self._entity_row("session", session_id)
        if row is None:
            raise TrainingError("找不到此训练会话")
        return _decode(row)

    def _insert_session(self, started, title, plan, *, template_id=None, template_version=None):
        scope = self._write_scope()
        if scope.kind != "session" or scope.action not in {"start_session", "copy_session"}:
            raise TrainingError("新训练缺少对应的开始或复制事件")
        result = self.conn.execute(
            "INSERT INTO strength_session(fingerprint,session_date,started_at,name,source,notes,"
            "session_uuid,user_id,revision,session_status,template_id,template_version,"
            "plan_snapshot_json,recorded_at,available_at) "
            "VALUES(?,?,?,?,?,?,?,?,1,'in_progress',?,?,?,?,?)",
            ("v13:" + scope.identity, started[:10], started, title, "manual_v13", "",
             scope.identity, self.user_id, template_id, template_version,
             json_text(plan) if plan else None, scope.recorded, scope.recorded),
        )
        return self._created("session", result, scope.identity)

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
        goals = validate_scoped_goals(session_goals)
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
            started = timestamp(started_at)
            template = self.get_template(template_id, template_version) if template_id else None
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
            title = name or (template["name"] if template else "临时训练")
            sid = self._insert_session(started, title, plan, template_id=template_id,
                                       template_version=template["version"] if template else None)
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
                       confirm_conditions=False, planned=None, event_id=None, append_observation=None):
        """Read, validate and insert as one write, including a retry after source correction."""
        request = {"source_set_id": source_set_id, "source_revision": source_revision,
                   "instance_id": instance_id, "base_revision": base_revision,
                   "confirm_conditions": confirm_conditions, "planned": planned}
        if append_observation is not None:
            request["append_observation"] = append_observation

        def apply(_, eid, now):
            row = self.get_set(source_set_id)
            target = self.get_session_exercise(instance_id)
            if row.get("deleted_at") or row["catalog_id"] != target["catalog_id"]:
                raise TrainingError("不能复制已删除或不同动作的记录")
            self._set_parent(row)
            if any(r.get("conflicted") for r in self._current_sets(exercise_id=row["session_exercise_id"])
                   if r["set_uuid"] == row["set_uuid"]):
                raise TrainingError("原组存在修订冲突或口径分歧，请先核对原组")
            if (type(source_revision) is not int or source_revision != row["revision"]
                    or base_revision != target["revision"]):
                raise TrainingError("来源组或本次动作已更新，未生成草稿。请重新打开记录核对")
            proposal = self.copy_proposal(row, target)
            if proposal["changes"] and confirm_conditions is not True:
                raise TrainingError("、".join(proposal["changes"]) + "发生变化，请核对新的草稿含义")
            return self.add_set(instance_id, proposal["actual"], planned, event_id=_uuid(eid, "draft"),
                                expected_exercise_revision=base_revision, append_observation=append_observation)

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
            self._check_session_conflicts(source)
            if source["disputed_sets"]:
                raise TrainingError("来源训练有口径分歧，请先在历史中核对原组")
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
            sid = self._insert_session(local_start.isoformat(), source["name"], plan)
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
            self._write_entity("session", self._session(sid), {"plan_snapshot_json": json_text(plan)})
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
        *,
        replaced_by_instance_id=None,
        deleted_at=None,
    ):
        from .anatomy import assert_mapping_version, bind_mapping, reusable_mapping
        from .mapping_contract import is_versioned_mapping

        scope = self._exercise_scope(session_id, identity)
        if scope.action != "import_exercise" and (
            replaced_by_instance_id is not None or deleted_at is not None
        ):
            raise TrainingError("仅可导入已有的动作替换或删除状态")
        if scope.action in {"add_exercise", "replace_exercise"}:
            # The request already contains the normalized snapshot bound into its hash.
            if exercise_id != scope.payload["exercise_id"] or condition != scope.payload["condition"]:
                raise TrainingError("动作条件与原请求不符")
            snapshot = dict(condition)
            version = snapshot["definition_version"]
        else:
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
        inserted = self.conn.execute(
            "INSERT INTO training_session_exercise(id,session_id,user_id,position,catalog_id,definition_version,condition_json,condition_key,comparability_status,planned_json,replaced_from_exercise_id,replacement_reason,"
            "definition_snapshot_json,replaced_by_instance_id,deleted_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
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
                json_text(exercise_snapshot),
                replaced_by_instance_id,
                deleted_at,
            ),
        )
        self._require_one(inserted)
        scope.new_exercises.add(identity)
        self.conn.execute(
            "INSERT INTO exercise_preference(user_id,exercise_id,last_used_at) VALUES(?,?,?) ON CONFLICT(user_id,exercise_id) DO UPDATE SET last_used_at=excluded.last_used_at",
            (self.user_id, exercise_id, timestamp()),
        )

    def require_active(self, session_id):
        session = self._session(session_id)
        if session.get("deleted_at") or session["session_status"] not in {"draft", "in_progress", "paused"}:
            raise TrainingError("这场训练已结束或删除，请通过历史更正修改已有记录")
        return session

    def add_exercises(self, session_id, items, base_revision, event_id):
        session = self._session(session_id)
        if not isinstance(items, list) or not 1 <= len(items) <= 50:
            raise TrainingError("请选择 1–50 个动作")
        identity = session["session_uuid"]

        def apply(current, eid, now):
            self.require_active(identity)
            existing = {item["catalog_id"] for item in self.get_session(identity)["exercises"]}
            added = []
            position = self._next_position(current["id"])
            for index, item in enumerate(items):
                exercise_id = item["exercise_id"] if isinstance(item, dict) else item
                repeat = isinstance(item, dict) and item.get("allow_repeat") is True
                if exercise_id in existing and not repeat:
                    raise TrainingError("所选动作已在本场训练中，请明确选择“再次添加此动作”")
                exercise = self.get_exercise(exercise_id)
                condition = {}
                # v1 commands predate the per-session choice. Preserve their
                # reviewed mapping contract. The current free picker defers reuse
                # until the chosen previous set has been explicitly confirmed.
                if not (isinstance(item, dict) and item.get("defer_conditions") is True):
                    previous = self.conn.execute(
                        "SELECT condition_json FROM training_session_exercise WHERE user_id=? "
                        "AND catalog_id=? AND definition_version=? ORDER BY rowid DESC LIMIT 1",
                        (self.user_id, exercise_id, exercise["definition_version"]),
                    ).fetchone()
                    if previous:
                        candidate = json.loads(previous[0])
                        if candidate.get("load_basis_confirmed") is True:
                            condition = candidate
                            condition.pop("reviewed_anatomy_snapshot", None)
                instance_id = _uuid(f"workbench:{eid}", f"exercise:{index}")
                # As in TrainingService.start_session, all rows of this single
                # atomic operation share its visibility timestamp. Nested public
                # mutations would have later timestamps than the parent snapshot.
                target = item.get("target_id") if isinstance(item, dict) else None
                plan = {"muscle_target_ids": [target]} if target is not None else {}
                self._insert_exercise(current["id"], instance_id, exercise_id, condition,
                    plan, position + index, exercise["definition_version"], bound_at=now,
                    anatomy_from_plan=True, reuse_approved_anatomy=True)
                self._insert_set(instance_id, _uuid(f"workbench:{eid}", f"blank:{index}"), {}, {}, now)
                existing.add(exercise_id)
                added.append(instance_id)
            self._advance_session_revision(current, now)
            return {**self.get_session(identity), "added_instance_ids": added}

        return self._mutate("add_exercises", "session", identity, {"exercises": items}, apply,
            event_id=event_id, base_revision=base_revision, before=lambda: self._session(identity))

    def _next_position(self, session_id):
        return self.conn.execute(
            "SELECT COALESCE(MAX(position),-1)+1 FROM training_session_exercise WHERE session_id=?",
            (session_id,),
        ).fetchone()[0]

    def _command_condition(self, exercise_id, condition, event_id, version=None):
        # Original requests hashed a normalized condition even when the catalog
        # version was implicit. Only recover that version, never the user's fields.
        if version is None:
            prior = self.conn.execute(
                "SELECT payload_json FROM training_event WHERE user_id=? AND event_id=? "
                "AND action IN ('add_exercise','replace_exercise')",
                (self.user_id, event_id),
            ).fetchone()
            if prior:
                original = json.loads(prior[0])
                if original["exercise_id"] == exercise_id:
                    version = original["condition"]["definition_version"]
        return self._condition(exercise_id, condition, version)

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
        snapshot = self._command_condition(exercise_id, condition, event_id, definition_version)
        targets = self._targets(targets or {})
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
            if replaced_from_exercise_id is not None:
                raise TrainingError("请从原动作发起替换，不能单独添加替换关系")
            session = self.require_active(session_id)
            index = self._next_position(session["id"]) if position is None else position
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

    def _instances(self, key, *, session_id=None):
        selector = "e.id" if session_id is None else "e.session_id"
        groups = defaultdict(list)
        sets = self._current_sets(session_id=session_id, exercise_id=key)
        for row in sets:
            groups[row["session_exercise_id"]].append(row)
        items = []
        for raw in self.conn.execute(
            "SELECT e.*, (SELECT MAX(active) FROM exercise_catalog WHERE exercise_id=e.catalog_id) "
            f"AS catalog_active FROM training_session_exercise e WHERE {selector}=? AND e.user_id=? ORDER BY position,id",
            (session_id if session_id is not None else key, self.user_id),
        ):
            item = _decode(raw)
            item["exercise"] = item.get("definition_snapshot") or self.get_exercise(
                item["catalog_id"], item["definition_version"])
            item["exercise"].setdefault("name", item["exercise"].get("name_zh", item["catalog_id"]))
            item["catalog_active"] = bool(item["catalog_active"])
            item["sets"] = groups[item["id"]]
            items.append(item)
        return items, sets

    def get_session_exercise(self, identity: str) -> dict:
        with self._current_snapshot():
            items, _ = self._instances(identity)
            if not items:
                raise TrainingError("找不到此训练动作")
            return items[0]

    def get_session(self, session_id) -> dict:
        with self._current_snapshot():
            item = self._session(session_id)
            item["exercises"], item["sets"] = self._instances(None, session_id=item["id"])
            summarize(item)
            item["rest_timer"] = self.timer_status(item["id"])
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
            sql += (" AND deleted_at IS NULL AND (session_id IS NULL OR EXISTS "
                    "(SELECT 1 FROM strength_session s WHERE s.id=strength_set.session_id "
                    "AND s.user_id=strength_set.user_id AND s.deleted_at IS NULL))")
        return [_decode(row) for row in self.conn.execute(sql + " ORDER BY id", (self.user_id,))]

    @staticmethod
    def _legacy_fields(changes):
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

        if "weight_kg" in checked:
            checked["legacy_raw_value"] = None if checked["weight_kg"] is None else str(checked["weight_kg"])
        return checked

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
        fields = self._legacy_fields(changes)

        def apply(old, eid, now):
            if old.get("deleted_at"):
                raise TrainingError("请先撤销删除，再编辑此组")
            self._write_entity("set", old, fields)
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

    @staticmethod
    def _closing(changes):
        return isinstance(changes, dict) and changes.get("session_status") in {"completed", "aborted"}

    def _check_session_change(self, current, changes, *, preview=None, discard=()):
        """Check a state transition, including inverses and imported corrections."""
        if self._closing(changes):
            if changes["session_status"] != current["session_status"]:
                self._check_session_conflicts(current, preview=preview)
        elif not current.get("deleted_at") and "started_at" not in changes and "ended_at" not in changes:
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
            "SELECT set_uuid,started_at,ended_at FROM strength_set WHERE session_id=? AND user_id=? "
            "AND deleted_at IS NULL AND completion_state IN ('in_progress','completed','aborted')",
            (current["id"], self.user_id),
        )
        for uid, first, last in rows:
            if uid not in discard:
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
        endpoints = fields.get("started_at"), fields.get("ended_at")
        if (state in {"completed", "aborted"} and prior
                and (prior.get("started_at") or prior.get("ended_at")) and not any(endpoints)):
            raise TrainingError("不能清空唯一的执行时间，请保留或更正实际时刻")
        if prior and prior["completion_state"] == state:
            if not prior.get("deleted_at") and all(
                fields.get(k) in (None, prior.get(k)) for k in ("started_at", "ended_at")
            ):
                return
            if prior.get("deleted_at") and (not any(endpoints) or state == "in_progress"):
                # Recovery of an old unknown time stays explicitly pending.
                self._check_set_interval(*endpoints,
                    *(datetime.fromisoformat(session[k]) if session.get(k) else None
                      for k in ("started_at", "ended_at")))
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

    def _append_number(self, exercise, observed):
        """Use the observed predecessor. Arrival order cannot allocate an offline slot."""
        anchor = observed.get("anchor", [None, 0])
        if not isinstance(anchor, list) or len(anchor) != 2 or type(anchor[1]) is not int or anchor[1] < 0:
            raise TrainingError("新增组缺少原组位，请核对本机记录")
        uid, number = anchor
        if uid is not None:
            if not isinstance(uid, str):
                raise TrainingError("新增组的前序身份无效")
            row = self.get_set(uid)
            if row["session_exercise_id"] != exercise["id"] or row["set_number"] != number:
                raise TrainingError("原动作的前序组位已改变，请核对本机记录")
        elif number:
            raise TrainingError("新增组缺少前序记录")
        # Multiple writes from one device can share a snapshot, but advance
        # only along the device's already committed predecessor chain.
        if observed.get("previous"):
            from .offline_basis import mobile_receipt

            prior = mobile_receipt(self, observed["previous"])
            if prior.get("session_exercise_id") == exercise["id"] and prior.get("set_uuid"):
                number = max(number, prior["set_number"])
        if "anchor" not in observed and not number:
            # Legacy clients have no predecessor. Preserve the row, and have
            # the user check it against the occupied tail before counting it.
            return max((r["set_number"] for r in exercise["sets"] if not r["deleted_at"]), default=1)
        return number + 1

    def _insert_set(
        self, session_exercise_id: str, identity: str, actual: dict, planned: dict, now: str
    ) -> dict:
        scope = self._check_set_scope(session_exercise_id, identity, now)
        exercise = self.get_session_exercise(session_exercise_id)
        session = self._session(exercise["session_id"])
        if scope.action == "add_set":
            expected = scope.payload.get("expected_exercise_revision", 1)
            if type(expected) is not int or expected != exercise["revision"]:
                raise TrainingError("动作条件已变化或未确认，请保留输入并核对重量口径后再添加组")
            if actual != scope.payload.get("actual") or planned != scope.payload.get("planned"):
                raise TrainingError("组内容与原请求不符")
        if exercise.get("deleted_at"):
            raise TrainingError("动作已删除，请核对原训练")
        allowed_states = {"draft", "in_progress", "paused"}
        if scope.action == "add_set" and scope.payload.get("allow_completed_session") is True:
            allowed_states |= {"completed", "aborted"}
        if session.get("deleted_at") or session.get("session_status") not in allowed_states:
            raise TrainingError("训练结束后请通过历史修订记录变更")
        if exercise.get("replaced_by_instance_id"):
            raise TrainingError("此动作已替换，请记录到新动作")
        condition = exercise["condition"]
        fields = self._actual(actual, condition, planned)
        if fields.get("reference_set"):
            if fields["completion_state"] != "draft" or fields.get("started_at") or fields.get("ended_at"):
                raise TrainingError("参考组必须在开始之前预先指定")
            fields["reference_declared_at"] = now
        self._execution_time(session, fields, now)
        number = fields.pop("set_number", None)
        if number is None and "append_observation" in scope.payload:
            number = self._append_number(exercise, scope.payload["append_observation"])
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
        if "reference_set" in actual and actual["reference_set"] is False:
            values["reference_selection_json"] = json_text({
                "state": "withdrawn_by_user", "invalidated_at": now, "reason": "user_explicit_withdrawal",
            })
        columns = list(values)
        cursor = self.conn.execute(
            f"INSERT INTO strength_set({','.join(columns)}) VALUES({','.join('?' for _ in columns)})",
            tuple(values.values()),
        )
        self._created("set", cursor, identity, values)
        if fields.get("reference_set"):
            from .reference import manual_selection
            row = self.get_set(identity)
            meta = manual_selection(self, row, now)
            self._write_entity("set", row, {"reference_selection_json": json_text(meta)})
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
        append_observation=None,
    ) -> dict:
        event_id = event_id or str(uuid4())
        identity = str(set_id or _uuid(event_id, "set"))
        actual = {} if actual is None else actual
        planned = {} if planned is None else planned
        if not isinstance(actual, dict) or not isinstance(planned, dict):
            raise TrainingError("组记录与计划须为字段对象")
        payload = {
            "session_exercise_id": session_exercise_id,
            "actual": actual,
            "planned": planned,
            "allow_completed_session": allow_completed_session,
        }

        if append_observation is not None:
            payload["append_observation"] = append_observation
        # Preserve hashes of old receipts. A missing version can only denote
        # the original, never-revised exercise, never the latest version.
        if expected_exercise_revision is not None:
            payload["expected_exercise_revision"] = expected_exercise_revision

        def apply(old, eid, now):
            return self._insert_set(session_exercise_id, identity, actual, planned, now)

        return self._mutate(
            "add_set",
            "set",
            identity,
            payload,
            apply,
            event_id=event_id,
            occurred_at=actual.get("ended_at") or actual.get("started_at"),
        )

    def get_set(self, set_id) -> dict:
        row = self._entity_row("set", set_id)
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

    def _edit_fields(self, old, changes, now):
        """Normalize the business fields once for preview and commit."""
        allowed = _ACTUAL_FIELDS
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
        checked["warmup"] = int(checked["set_type"] == "warmup")
        return checked

    def edit_set(self, set_id, changes: dict, *, base_revision: int, event_id=None) -> dict:
        original = self.get_set(set_id)
        identity = original["set_uuid"] or str(original["id"])
        allowed = _ACTUAL_FIELDS
        if set(changes) - allowed:
            raise TrainingError("组条件不能通过数值编辑改变；替换动作需另建条件快照")

        def apply(old, eid, now):
            checked = self._edit_fields(old, changes, now)
            self._write_entity("set", old, checked)
            return self.get_set(old["id"])

        return self._mutate(
            "edit_set",
            "set",
            identity,
            changes,
            apply,
            event_id=event_id,
            base_revision=base_revision,
            before=lambda: self.get_set(original["id"]),
            occurred_at=changes.get("ended_at") or changes.get("started_at"),
        )

    def _rest_rows(self, session_id):
        return [_decode(row) for row in self.conn.execute(
            "SELECT * FROM strength_set WHERE session_id=? AND user_id=? AND set_uuid IS NOT NULL ORDER BY id",
            (session_id, self.user_id),
        )]

    def _rederive_session_rest(self, session_id, source_event_id, edited_id, *, intermediate=False, planned=None):
        """Recompute dependent endpoints and audit each affected neighbour.

        Missing endpoints never become timer targets or user-entered rest. A
        previous unfinished/overlapping execution prevents using an older end.
        """
        if planned is None:
            # Keep the command's own receipt accurate. Only the final state
            # of a compound edit can change a neighbour's published revision.
            row = self.get_set(edited_id) if intermediate else None
            rows = [row] if row and row["deleted_at"] else self._rest_rows(session_id)
            planned = rest_changes(rows)
        for row, seconds, provenance in planned:
            fields = {"rest_actual_s": seconds, "rest_derivation_json": json_text(provenance)}
            if row["id"] == edited_id:
                self._write_entity("set", row, fields)
                continue
            if intermediate:
                continue

            def apply(old, eid, recorded, fields=fields, identity=row["id"]):
                self._write_entity("set", old, fields)
                return self.get_set(identity)

            derived = self._mutate(
                "derive_rest",
                "set",
                row["set_uuid"],
                {"source_event_id": source_event_id, **fields},
                apply,
                event_id=_uuid(source_event_id, "rest:" + row["set_uuid"]),
                base_revision=row["revision"],
                before=lambda identity=row["id"]: self.get_set(identity),
            )
            if derived["status"] != "saved":
                raise TrainingError("相邻组发生变化，请重新核对实际休息时间")

    def delete_set(self, set_id, *, base_revision: int, event_id=None) -> dict:
        original = self.get_set(set_id)
        identity = original["set_uuid"] or str(original["id"])

        def apply(old, eid, now):
            if old.get("deleted_at"):
                raise TrainingError("该组已删除，请先撤销删除")
            if old.get("session_exercise_id"):
                self._set_parent(old)
            self._write_entity("set", old, {"deleted_at": now})
            return self.get_set(old["id"])

        return self._mutate(
            "delete_set",
            "set",
            identity,
            {},
            apply,
            event_id=event_id,
            base_revision=base_revision,
            before=lambda: self.get_set(original["id"]),
        )

    def _undo_source(self, original_event_id, subject=None):
        event = self.conn.execute(
            "SELECT rowid,* FROM training_event WHERE event_id=? AND user_id=? AND status='applied'",
            (original_event_id, self.user_id),
        ).fetchone()
        if not event or event["entity_type"] not in {"set", "session"}:
            raise TrainingError("此事件不可撤销")
        if subject and (event["entity_type"], event["entity_id"]) != subject:
            raise TrainingError("原始事件与当前训练记录身份不符，无法安全撤销")
        source = dict(event)
        source["after"] = json.loads(source.pop("after_json") or "null")
        return source

    @staticmethod
    def _undo_row(event, current):
        # Validate before even creating a stale-revision conflict. A legacy
        # numeric ID and a later UUID can name different physical rows.
        snapshot, kind = event["after"], event["entity_type"]
        if (not isinstance(snapshot, dict) or snapshot.get("id") != current["id"]
                or snapshot.get(f"{kind}_uuid") != current.get(f"{kind}_uuid")):
            raise TrainingError("原始事件与当前训练记录身份不符，无法安全撤销")
        return current

    def _restore_source(self, kind, current, now, *, reviewing=None):
        """Find the transition into this tombstone, including an inverse of creation."""
        uid = current[f"{kind}_uuid"] or str(current["id"])
        if kind == "session":
            pending = self._session_disputes(current)
        else:
            if current["session_exercise_id"]:
                parent = self._set_parent(current)
            else:
                # The undo command resolves the event's text ID. A historical
                # integer alias may since have become a different set's UUID.
                if self.get_set(uid)["id"] != current["id"]:
                    raise TrainingError("旧组编号与另一组的标识重叠，无法安全恢复，请核对原件")
                parent = self._session(current["session_id"]) if current["session_id"] else {}
                if parent.get("deleted_at"):
                    raise TrainingError("请先恢复这场训练，再核对旧组")
            pending = [row[0] for row in self.conn.execute(
                "SELECT id FROM training_conflict WHERE user_id=? AND resolved_by_event_id IS NULL "
                "AND ((entity_type='set' AND entity_id=?) OR (entity_type='session' AND entity_id=?) "
                "OR (entity_type='session_exercise' AND entity_id=?))",
                (self.user_id, uid, parent.get("session_uuid"), current["session_exercise_id"]),
            )]
        if any(key != reviewing for key in pending):
            raise TrainingError("恢复涉及的记录仍有其他冲突，请先核对")
        # Old migrations can lack an effect link. Even then, require exactly
        # one applied before/after pair on this physical row and revision.
        matches = self.conn.execute(
            "SELECT e.event_id FROM training_event e LEFT JOIN training_effect f "
            "ON f.kind=e.entity_type AND f.identity=e.entity_id AND f.user_id=e.user_id "
            "AND f.revision=json_extract(e.after_json,'$.revision') "
            "WHERE e.user_id=? AND e.entity_type=? AND e.entity_id=? AND e.status='applied' "
            "AND (f.event_id IS NULL OR f.event_id=e.event_id) "
            "AND json_extract(e.after_json,'$.id')=? "
            "AND json_extract(e.after_json,'$.deleted_at')=? "
            "AND json_extract(e.before_json,'$.deleted_at') IS NULL "
            "AND json_extract(e.after_json,'$.revision') BETWEEN ? AND ?",
            (self.user_id, kind, uid, current["id"], current["deleted_at"], current["revision"] - 1, current["revision"]),
        ).fetchall()
        if len(matches) != 1:
            raise TrainingError("无法唯一核对当前删除事件，请先核对原件")
        event = self._undo_source(matches[0][0], (kind, uid))
        link = event
        while True:
            self._undo_row(link, current)
            if link["action"] != "undo_event":
                allowed = {f"delete_{kind}", "start_session" if kind == "session" else "add_set"}
                if kind == "session" and current["session_uuid"] is None:
                    allowed.add("revise_legacy_session")
                if link["action"] not in allowed:
                    raise TrainingError("无法核对原始删除操作")
                break
            predecessor = self._undo_source(json.loads(link["payload_json"]).get("original_event_id"), (kind, uid))
            before = json.loads(link["before_json"] or "null")
            if (not before or predecessor["rowid"] >= link["rowid"] or not predecessor["after"]
                    or before.get("revision") != predecessor["after"].get("revision")
                    or before.get("deleted_at") != predecessor["after"].get("deleted_at")):
                raise TrainingError("删除与原撤销操作的历史不完整")
            link = predecessor
        fields = self._undo_fields(event, current, now)
        if fields != {"deleted_at": None}:
            raise TrainingError("恢复还会改变其他字段，请先核对删除记录")
        return event, fields

    def _undo_fields(self, event, current, now, repair_time=None, *, preview=None):
        from .undo import inverse_fields

        kind, snapshot = event["entity_type"], event["after"]
        table = "strength_set" if kind == "set" else "strength_session"
        columns = {r[1] for r in self.conn.execute(f"PRAGMA table_info({table})")}
        changes = inverse_fields(self.conn, event, current, columns, now)
        if repair_time is not None:
            if (kind != "set" or not current.get("deleted_at") or changes.get("deleted_at", True) is not None
                    or not current.get("session_exercise_id") or not isinstance(repair_time, dict)
                    or not repair_time.get("ended_at") or set(repair_time) - {"started_at", "ended_at"}):
                raise TrainingError("恢复并补时仅适用于已删除的组，请核对实际时间")
            changes.update({k: timestamp(v) for k, v in repair_time.items() if v})
            if current["completion_state"] == "in_progress":
                changes["completion_state"] = "aborted"
        candidate = {**current, **changes}
        if kind == "session":
            if candidate.get("deleted_at"):
                self._check_delete_scope(current, snapshot.get("child_digest"), preview=preview)
            else:
                self._check_session_change(current, changes, preview=preview)
        elif current.get("session_exercise_id"):
            parent = self._set_parent(current)
            if not candidate.get("deleted_at"):
                if current["revision"] != snapshot["revision"]:
                    # The inverse and later edits must also form a valid execution together.
                    self._actual({k: candidate[k] for k in _ACTUAL_FIELDS
                                  if candidate.get(k) is not None},
                                 candidate["condition"], candidate.get("planned"), prior=current)
                self._execution_time(parent, candidate, now, prior=current)
        return changes

    def undo_event(self, original_event_id: str, *, base_revision: Optional[int], event_id=None,
                   repair_time=None) -> dict:
        """The event defines the inverse. Versioned callers also require an exact row revision."""
        event = self._undo_source(original_event_id)
        kind, identity = event["entity_type"], event["entity_id"]
        fetch = self.get_set if kind == "set" else self._session_for_write

        def apply(current, eid, now):
            changes = self._undo_fields(event, current, now, repair_time)
            if kind == "session":
                self._write_session(current, changes, inverse=event)
            else:
                self._write_entity(kind, current, changes)
            result = fetch(identity)
            if kind == "session":
                result["child_digest"] = self.child_digest(current["id"])
            return result

        return self._mutate(
            "undo_event",
            kind,
            identity,
            {"original_event_id": original_event_id,
             **({"repair_time": repair_time} if repair_time is not None else {})},
            apply,
            event_id=event_id,
            base_revision=base_revision,
            before=lambda: self._undo_row(event, fetch(identity)),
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

    def _session_fields(self, old, changes, *, preview=None):
        values = dict(changes)
        related = []
        discard = {}
        if old.get("deleted_at"):
            raise TrainingError("这场训练已删除，请先恢复后再修订")
        if values.get("session_status") == "completed" and old["session_status"] == "completed":
            raise TrainingError("训练已结束，请更新离线页并使用补记反馈，原结束时刻和反馈已保留")
        if "session_status" in values and values["session_status"] not in SESSION_STATES:
            raise TrainingError("训练状态无效")
        if "expected_children" in values:
            self._check_children(old, values.pop("expected_children"))
        if "discard_drafts" in values:
            discard = values.pop("discard_drafts")
            live = dict(self.conn.execute(
                "SELECT set_uuid,revision FROM strength_set WHERE user_id=? AND session_id=? "
                "AND completion_state IN ('draft','in_progress') AND deleted_at IS NULL",
                (self.user_id, old["id"]),
            ))
            if (values.get("session_status") != "completed" or not isinstance(discard, dict)
                    or any(type(v) is not int for v in discard.values()) or live != discard):
                raise _DraftsChanged("未完成组已变化，请重新核对结束摘要")
            if discard:
                rows = self._rest_rows(old["id"])
                for row in rows:
                    if row["set_uuid"] in discard:
                        row["deleted_at"] = True
                related = list(rest_changes(rows))
        for key in ("started_at", "ended_at", "session_rpe_collected_at"):
            if values.get(key):
                values[key] = timestamp(values[key])
        if values.get("started_at"):
            values["session_date"] = values["started_at"][:10]
        self._check_session_change(old, values, preview=preview, discard=discard)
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
            feedback = values.pop("feedback")
            if not isinstance(changes, _SessionSnapshot):
                feedback = _merge_feedback(old.get("feedback"), feedback)
            if feedback is not None and not isinstance(feedback, dict):
                raise TrainingError("训练反馈必须是字段对象")
            values["feedback_json"] = None if feedback is None else json_text(feedback)
        return values, related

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
            "expected_children",
            "discard_drafts",
        }
        if set(changes) - allowed:
            raise TrainingError("未知训练反馈字段")
        session = self._session(session_id)
        identity = session["session_uuid"] or str(session["id"])

        def apply(old, eid, now):
            values, related = self._session_fields(old, changes)
            discard = changes.get("discard_drafts", {})
            for uid, revision in discard.items():
                deleted = self.delete_set(uid, base_revision=revision, event_id=_uuid(eid, "discard:" + uid))
                if deleted["status"] != "saved":
                    raise _DraftsChanged("草稿在结束前已变更，请重新核对")
            if discard:
                self._rederive_session_rest(old["id"], eid, None, planned=(
                    change for change in related if change[0]["set_uuid"] not in discard
                ))
            self._write_session(old, values)
            result = self.get_session(old["id"])
            if "discard_drafts" in changes:
                result["discarded_draft_count"] = len(changes["discard_drafts"])
            return result

        try:
            return self._mutate(
                "update_session",
                "session",
                identity,
                {**changes, "source_snapshot": True} if isinstance(changes, _SessionSnapshot) else changes,
                apply,
                event_id=event_id,
                base_revision=base_revision,
                before=lambda: self._session_for_write(session["id"]),
                occurred_at=changes.get("ended_at"),
            )
        except _DraftsChanged as exc:
            return {"status": "conflicted", "message": str(exc)}

    def end_session(
        self,
        session_id,
        *,
        feedback=None,
        ended_at=None,
        session_rpe=_MISSING,
        rpe_scale=_MISSING,
        rpe_collected_at=_MISSING,
        duration_seconds=_MISSING,
        duration_protocol=_MISSING,
        base_revision=None,
        expected_children=_MISSING,
        event_id=None,
        notes=None,
    ) -> dict:
        # Reuse only server-assigned defaults. The ledger verifies the complete
        # request, physical target and publication, including on old receipts.
        prior = self.conn.execute(
            "SELECT base_revision,payload_json FROM training_event WHERE user_id=? AND event_id=?",
            (self.user_id, event_id),
        ).fetchone() if event_id else None
        original = json.loads(prior["payload_json"]) if prior else {}
        if base_revision is None:
            base_revision = prior["base_revision"] if prior else self._session(session_id)["revision"]
        changes = {
            "session_status": "completed",
            "ended_at": ended_at or original.get("ended_at") or timestamp(),
            "feedback": {} if feedback is None else feedback,
        }
        # A confirmed child inventory is caller input. Never infer it from a
        # newer session or an old receipt. Unbound legacy calls retain their hash.
        if expected_children is not _MISSING:
            changes["expected_children"] = expected_children
        if notes is not None:
            changes["notes"] = notes
        for key, value in (
            ("session_rpe", session_rpe), ("session_rpe_scale", rpe_scale),
            ("session_rpe_collected_at", rpe_collected_at),
            ("duration_seconds", duration_seconds), ("duration_protocol", duration_protocol),
        ):
            if value is not _MISSING:
                changes[key] = value
            elif original.get(key, _MISSING) is None:
                changes[key] = None  # older clients serialized omitted answers as null
        return self.update_session(session_id, changes, base_revision=base_revision, event_id=event_id)

    def child_digest(self, session_id):
        """Optimistic confirmation scope, including draft, deleted and restored children."""
        if type(session_id) is not int:
            session_id = self._session(session_id)["id"]
        rows = self.conn.execute(
            "SELECT 'exercise',id,revision FROM training_session_exercise WHERE session_id=? AND user_id=? "
            "UNION ALL SELECT 'set',COALESCE(set_uuid,id),revision FROM strength_set "
            "WHERE session_id=? AND user_id=? ORDER BY 1,2",
            (session_id, self.user_id, session_id, self.user_id),
        )
        return child_signature(tuple(row) for row in rows)

    def _check_children(self, current, expected):
        if not expected or expected != self.child_digest(current["id"]):
            raise TrainingError("缺少快照或此训练的组或动作已变化，请核对最新记录后重新确认")

    def _check_delete_scope(self, current, expected, *, preview=None):
        self._check_children(current, expected)
        self._check_session_conflicts(current, preview=preview)

    def _session_disputes(self, current):
        # A pending proposal need not change any row revision. Never hide it
        # behind a session tombstone, including one created by undo or import.
        return dict(self.conn.execute(
            "SELECT id,entity_type FROM training_conflict c WHERE user_id=? AND resolved_by_event_id IS NULL AND ("
            "(entity_type='session' AND entity_id=?) OR "
            "(entity_type='session_exercise' AND entity_id IN "
            "(SELECT id FROM training_session_exercise WHERE session_id=? AND user_id=c.user_id)) OR "
            "(entity_type='set' AND entity_id IN "
            "(SELECT COALESCE(set_uuid,CAST(id AS TEXT)) FROM strength_set "
            "WHERE session_id=? AND user_id=c.user_id))) ORDER BY id",
            (self.user_id, current["session_uuid"] or str(current["id"]), current["id"], current["id"]),
        ))

    def _check_session_conflicts(self, current, *, preview=None):
        # Only the server's read-only preview sees its own pending row.
        # A writer must first claim that row, then pass this check without exclusions.
        disputes = self._session_disputes(current) if preview is None else preview
        if disputes:
            raise TrainingError("此训练还有未解决的冲突，请先核对冲突再确认整场操作")

    def delete_session(self, session_id, *, base_revision: int, expected_children=None, event_id=None) -> dict:
        current = self._session(session_id)
        identity = current["session_uuid"] or str(current["id"])

        def apply(old, eid, now):
            if old.get("deleted_at"):
                raise TrainingError("此训练已经删除，请核对历史")
            self._check_delete_scope(old, expected_children)
            self._write_session(old, {"deleted_at": now})
            return self._session_for_write(old["id"])

        return self._mutate(
            "delete_session",
            "session",
            identity,
            {"expected_children": expected_children} if expected_children is not None else {},
            apply,
            event_id=event_id,
            base_revision=base_revision,
            before=lambda: self._session_for_write(current["id"]),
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

    def _apply_exercise_revision(
        self, current, *, position, replaced_by_instance_id, replacement_reason
    ):
        """An imported action revision may only update its checked local instance."""
        scope = self._write_scope()
        if (scope.action != "import_exercise_revision" or scope.kind != "session_exercise"
                or scope.before is not current or scope.identity != current["id"]):
            raise TrainingError("导入动作与已核对的事件不符")
        if type(position) is not int or not 0 <= position < 2**63:
            raise TrainingError("导入的动作顺序无效")
        if replaced_by_instance_id is not None and not self.conn.execute(
            "SELECT 1 FROM training_session_exercise "
            "WHERE user_id=? AND session_id=? AND id=? AND id<>?",
            (self.user_id, current["session_id"], replaced_by_instance_id, current["id"]),
        ).fetchone():
            raise TrainingError("替换目标与原动作不在同一场训练")
        self._write_entity("session_exercise", current, {
            "position": position, "replaced_by_instance_id": replaced_by_instance_id,
            "replacement_reason": replacement_reason,
        })
        return self.get_session_exercise(current["id"])

    def _advance_session_revision(self, current, now):
        scope = self._write_scope()
        if (scope.action not in {"add_exercises", "reorder_exercises"}
                or scope.kind != "session" or scope.identity != current["session_uuid"]
                or scope.before is not current or scope.recorded != now):
            raise TrainingError("本次操作未核对该训练的修订")
        if current.get("deleted_at"):
            raise TrainingError("本场训练已删除，请重新核对")
        self._write_entity("session", current, {})

    def reorder_exercises(
        self, session_id, ordered_ids: list[str], *, base_revision: int, event_id=None
    ) -> dict:
        session = self._session(session_id)
        identity = session["session_uuid"] or str(session["id"])

        def apply(old, eid, now):
            # Individual additions need not bump the session revision. Validate
            # the exact membership under the same lock as the position changes.
            members = {x["id"]: x for x in old["exercises"] if not x.get("deleted_at")}
            if len(ordered_ids) != len(members) or set(ordered_ids) != members.keys():
                raise TrainingError("排序必须恰好包含本会话的全部有效动作")
            self._advance_session_revision(old, now)
            for position, instance_id in enumerate(ordered_ids):
                self._write_entity("session_exercise", members[instance_id], {"position": position})
            return self.get_session(old["id"])

        return self._mutate(
            "reorder_exercises",
            "session",
            identity,
            {"ordered_ids": ordered_ids},
            apply,
            event_id=event_id,
            base_revision=base_revision,
            before=lambda: self.get_session(session["id"]),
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

    @classmethod
    def _target_fields(cls, current, planned):
        """A target replaces the entire plan. Never fill execution fields from it."""
        if current.get("deleted_at"):
            raise TrainingError("请先撤销删除，再编辑此组")
        if current.get("completion_state") not in {"draft", "in_progress"}:
            raise TrainingError("已完成或中止组的当时目标不可事后重写")
        cls._validate_target_mode({"sets": [planned]}, current["condition"]["measurement_mode"])
        return {"planned_json": json_text(planned)}

    def update_set_target(
        self, set_id, planned: dict, *, base_revision: int, event_id=None
    ) -> dict:
        if not isinstance(planned, dict):
            raise TrainingError("目标必须按字段提交")
        target = self._targets({"sets": [planned]})["sets"][0]
        original = self.get_set(set_id)
        identity = original["set_uuid"] or str(original["id"])

        def apply(old, eid, now):
            if old.get("session_exercise_id"):
                self._set_parent(old)
            self._write_entity("set", old, self._target_fields(old, target))
            return self.get_set(identity)

        return self._mutate(
            "update_set_target",
            "set",
            identity,
            {"planned": target},
            apply,
            event_id=event_id,
            base_revision=base_revision,
            before=lambda: self.get_set(original["id"]),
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
            from .reference import executed, historical_sets

            if old["deleted_at"] or old["replaced_by_instance_id"] or self._session(old["session_id"])["deleted_at"]:
                raise TrainingError("场次或动作已删除或替换，原条件未改")
            if any(executed(row) and row.get("session_exercise_id") == old["id"]
                   for rows in (old["sets"], historical_sets(self, old["session_id"])) for row in rows):
                raise TrainingError("已有执行记录的测量条件不可覆盖；请使用替换动作建立新条件")
            # A tombstone still belongs to this instance and may be restored.
            # Changing just the active children would leave an unexportable session.
            if any(row.get("deleted_at") for row in old["sets"]):
                raise TrainingError("有已删除的草稿，请先撤销删除再更改条件，或另建动作")
            load_keys = ("load_basis", "effective_bar_mass_kg", "symmetric_loading", "implement_count")
            if any(old["condition"].get(k) != normalized.get(k) for k in load_keys) and any(
                row.get("load_value") is not None or (row.get("planned") or {}).get("load_value") is not None
                for row in old["sets"]
            ):
                raise TrainingError("已有重量的草稿或目标不能改用新口径，请另建动作并重新确认输入")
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
            conditions = {
                "condition_json": json_text(snapshot),
                "condition_key": snapshot["condition_key"],
                "comparability_status": snapshot["comparability_status"],
            }
            self._write_entity("session_exercise", old, conditions)
            child_conditions = {
                **conditions,
                "load_basis": snapshot["load_basis"],
                "side": snapshot.get("side"),
                "range_of_motion": snapshot.get("rom_protocol"),
                "repetition_semantics": snapshot.get("repetition_semantics"),
            }
            for row in old["sets"]:
                self._write_entity("set", row, child_conditions)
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
        snapshot = self._command_condition(exercise_id, condition, event_id)
        normalized = self._targets(targets or {})

        def apply(old, eid, now):
            if old.get("replaced_by_instance_id"):
                raise TrainingError("此动作已经替换")
            session = self._session(old["session_id"])
            if old.get("deleted_at") or session.get("deleted_at"):
                raise TrainingError("已删除的动作或场次不能替换")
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
                        self._write_entity("set", row, {"reference_selection_json": json_text(selection)})
                    skipped = self.edit_set(
                        row["id"],
                        {
                            "completion_state": "skipped",
                            "stop_reason": "other",
                            **({"notes": "替换动作: " + reason} if row.get("notes") is None else {}),
                        },
                        base_revision=row["revision"],
                        event_id=_uuid(eid, "skip:" + str(row["id"])),
                    )
                    if skipped["status"] != "saved":
                        raise TrainingError("待替换的原组已变化，请重新核对")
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
            self._write_entity("session_exercise", old, {
                "replaced_by_instance_id": identity, "replacement_reason": reason,
            })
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
