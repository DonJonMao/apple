"""One transaction for each training command, its facts and its receipt.

The ledger owns event and conflict transitions and the durable local outbox.
Business methods provide the mutation callback, the read set and the clock.
A transaction alone is insufficient authority to insert child rows.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from typing import Callable, Optional
from uuid import NAMESPACE_URL, uuid4, uuid5

from healthzip.db.publication import check_training_receipt, training_publication_time
from healthzip.db.revision16 import condition_version, legacy_identity
from healthzip.db.training_events import append_event
from healthzip.normalize import LEGACY_SET_FIELDS, stable_fingerprint

from .semantics import TrainingError, json_text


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


class _BeforeDeletion(dict):
    """Actuals immediately followed by a deletion in the same import transaction."""


@dataclass
class _WriteScope:
    action: str
    kind: str
    identity: str
    event_id: str
    payload: dict
    before: Optional[dict]
    recorded: str
    new_exercises: set[str] = field(default_factory=set)
    inserted: set[tuple[str, int, Optional[str]]] = field(default_factory=set)
    updates: dict = field(default_factory=dict)
    children: list = field(default_factory=list)
    observed: set[tuple] = field(default_factory=set)

    def __post_init__(self):
        if self.before and self.kind in _ENTITIES:
            self.observed.add(_observation(self.kind, self.before))
            if self.action == "reorder_exercises":
                self.observed.update(_observation("session_exercise", x) for x in self.before["exercises"])
            if self.action in {"replace_exercise", "update_condition"} or self.legacy_session:
                self.observed.update(_observation("set", x) for x in self.before["sets"])

    @property
    def legacy_session(self):
        return (self.kind == "session" and self.before and self.before.get("session_uuid") is None
                and self.action in {"update_session", "delete_session", "undo_event", "revise_legacy_session"})


# First key is the stable event identity. Remaining keys bind the parent(s)
# and the physical row, including standalone legacy rows with NULL UUIDs.
_ENTITIES = {
    "set": ("strength_set", ("set_uuid", "id", "session_id", "session_exercise_id")),
    "session": ("strength_session", ("session_uuid", "id")),
    "session_exercise": ("training_session_exercise", ("id", "session_id")),
}
_PROTECTED = {"user_id", "revision", "recorded_at", "available_at", "fingerprint",
              "catalog_id", "definition_version"}
_CONDITION_FIELDS = {"condition_json", "condition_key", "comparability_status", "load_basis",
                     "side", "range_of_motion", "repetition_semantics"}


def _observation(kind, row):
    """Freeze an entity's identity and revision before any nested command can run."""
    return (kind, *(row.get(key) for key in _ENTITIES[kind][1]),
            row.get("user_id"), row.get("revision"), row.get("deleted_at"))


class TrainingLedger:
    _scope: Optional[_WriteScope] = None

    def _write_scope(self):
        if self._scope is None or not self.conn.in_transaction:
            raise TrainingError("子项写入必须属于已核对的训练事件")
        return self._scope

    @staticmethod
    def _require_one(cursor):
        if cursor.rowcount != 1:
            raise TrainingError("未能按已核对的身份和修订写入，已取消本次操作")
        return cursor.lastrowid

    def _created(self, kind, cursor, identity, values=None):
        row_id = self._require_one(cursor)
        scope = self._write_scope()
        scope.inserted.add((kind, row_id, identity))
        scope.updates[kind, row_id] = (None, {_ENTITIES[kind][1][0]: identity,
                                             "deleted_at": None, **(values or {})})
        return row_id

    def _write_entity(self, kind, old, changes):
        """Compare-and-swap precisely the row this command read.

        Only the original object or a member of its read set can advance a
        revision. The few same-revision writes complete a new row or annotate
        an already checked edit inside this one transaction.
        """
        scope = self._write_scope()
        table, keys = _ENTITIES[kind]
        identity = str(old.get(keys[0]) or old["id"])
        version = old["revision"]
        fields = set(changes)
        # The sole owner change permitted is an explicitly reviewed split.
        # Compare against the old owner in the UPDATE just like any other CAS.
        moving = (kind == "set" and scope.action == "repair_condition_owner"
                  and fields == {"session_exercise_id"})
        if moving:
            new = self.get_session_exercise(changes["session_exercise_id"])
            prior = self.get_session_exercise(old["session_exercise_id"])
            if (new["id"] != scope.payload.get("separate_instance")
                    or prior["id"] != scope.payload.get("original_instance")
                    or new["session_id"] != old["session_id"] or prior["session_id"] != old["session_id"]
                    or scope.payload.get("set_uuid") != old["set_uuid"] or new["deleted_at"]
                    or new["condition"] != old["condition"] or new["condition"] == prior["condition"]
                    or scope.payload.get("stored_condition") != old["condition"]
                    or scope.payload.get("parent_condition") != prior["condition"]):
                raise TrainingError("原组口径、动作或场次不符，未改变原组归属")
        if (old["user_id"] != self.user_id or type(version) is not int
                or not 0 <= version < 2**63 - 1 or (fields.intersection(keys) and not moving)
                or fields & _PROTECTED or not fields <= old.keys()
                or not all(k.isidentifier() for k in fields)):
            raise TrainingError("训练记录的身份、版本或字段不符")

        primary = scope.kind == kind and scope.identity == identity
        if primary and kind == "set":
            self._check_legacy_parent(old)
        created = version == 1 and (kind, old["id"], identity) in scope.inserted
        observed = _observation(kind, old) in scope.observed
        child = observed and not primary and not old.get("deleted_at")
        if primary and observed:
            advance = True
        elif (observed and scope.legacy_session and kind == "set"
              and not old["set_uuid"] and old["session_id"] == scope.before["id"]
              and fields <= {"set_date", "started_at", "deleted_at"}):
            advance = True
        elif child and scope.action == "reorder_exercises" and kind == "session_exercise" and fields == {"position"}:
            advance = True
        elif child and scope.action == "update_condition" and kind == "set" and fields == _CONDITION_FIELDS:
            advance = True
        elif (kind == "set" and fields == {"reference_selection_json"}
              and (created or (child and scope.action == "replace_exercise"))):
            advance = False
        elif created and scope.action == "copy_session" and kind == "session" and fields == {"plan_snapshot_json"}:
            advance = False
        elif (primary and kind == "set" and fields == {"rest_actual_s", "rest_derivation_json"}
              and (created or (scope.before and scope.before["id"] == old["id"]
                               and version == scope.before["revision"] + 1))):
            advance = False
        else:
            raise TrainingError("本次事件未核对该训练记录或变更范围")

        values = dict(changes)
        if advance:
            values["revision"] = version + 1
            if kind != "session_exercise":
                values["available_at"] = scope.recorded
            scope.updates[kind, old["id"]] = (old, values)
        elif (kind, old["id"]) in scope.updates:
            # A same-revision annotation completes this command's expected row.
            scope.updates[kind, old["id"]][1].update(values)
        where = (*keys, "user_id", "revision", "deleted_at")
        assignment = ",".join(f"{key}=?" for key in values)
        predicate = " AND ".join(f"{key} IS ?" for key in where)
        self._require_one(self.conn.execute(
            f"UPDATE {table} SET {assignment} WHERE {predicate}",
            (*values.values(), *(old[key] for key in where)),
        ))

    def _effects(self, scope):
        """Collect only physical changes owned by this event, after in-place annotations."""
        created = {(kind, key): (None, {}) for kind, key, _ in scope.inserted}
        created.update({("session_exercise", key): (None, {}) for key in scope.new_exercises})
        for (kind, key), (before, values) in {**created, **scope.updates}.items():
            prior = before["revision"] if before else 0
            table, keys = _ENTITIES[kind]
            row = self.conn.execute(f"SELECT * FROM {table} WHERE user_id=? AND id=?",
                                    (self.user_id, key)).fetchone()
            imported = (scope.action == "import_legacy" and not prior and kind == "set" and row
                        and row["set_uuid"] is None and row["revision"] > 0)
            if not row or not imported and row["revision"] != prior + 1:
                raise TrainingError("写入后版本不符，请核对记录")
            # A revision alone cannot prove that the observed owner and the
            # requested values survived the whole command, including child edits.
            expected = {**(before or {}), **values}
            if any(row[k] != expected[k] for k in row.keys() if k in expected):
                raise TrainingError("写入后记录与已核对的内容或归属不符，已取消本次操作")
            uid = row[keys[0]] or legacy_identity(self.conn, kind, row["fingerprint"], key)
            effect = {"event_id": scope.event_id, "kind": kind, "identity": uid,
                      "old_revision": prior, "new_revision": row["revision"],
                      "deleted": bool(row["deleted_at"])}
            if kind == "set":
                effect["set_uuid"] = uid
                if row["session_exercise_id"]:
                    snapshot = json.loads(row["condition_json"])
                    if any(row[col] != snapshot.get(attr) for col, attr in (
                        ("load_basis", "load_basis"), ("side", "side"),
                        ("range_of_motion", "rom_protocol"), ("repetition_semantics", "repetition_semantics"),
                    )):
                        raise TrainingError("原组与条件快照不一致，请核对口径")
                    effect["instance_id"] = row["session_exercise_id"]
                    effect["condition_version_id"] = condition_version(self.conn, row, scope.event_id)
            # Main event already contains both images. Inline child edits need a delta.
            delta = None
            if before and (kind, uid) != (scope.kind, scope.identity):
                delta = json_text({k: [before[k], v] for k, v in values.items() if before[k] != v})
            yield effect, delta

    def _record_effects(self, owned):
        for effect, delta in owned:
            self._require_one(self.conn.execute(
                "INSERT INTO training_effect(kind,identity,revision,event_id,user_id,instance_id,"
                "condition_version_id,delta_json) VALUES(?,?,?,?,?,?,?,?)",
                (effect["kind"], effect["identity"], effect["new_revision"], effect["event_id"],
                 self.user_id, effect.get("instance_id"), effect.get("condition_version_id"), delta),
            ))

    def _legacy_retry(self, digest, request_key=None):
        """A retransmission belongs to the original operation, even after a later edit."""
        if request_key:
            prior = self.repo.one("SELECT * FROM training_event WHERE event_id=?", (request_key,))
        else:
            prior = self.repo.one("SELECT * FROM training_event WHERE user_id=? AND payload_hash=? "
                                  "AND action='save_legacy_session'", (self.user_id, digest))
        if not prior:
            return None
        action = "append_legacy_set" if request_key else "save_legacy_session"
        if (prior["user_id"] != self.user_id or prior["action"] != action
                or prior["payload_hash"] != digest or prior["status"] != "applied"):
            raise TrainingError("client_event_id was reused with different content")
        check_training_receipt(self.conn, prior["event_id"])
        saved = json.loads(prior["result_json"])
        sid = saved["session_id"]
        keys = [saved["set_id"]] if request_key else saved["set_ids"]
        parent = self.repo._legacy_session(sid)
        image = json.loads(prior["after_json"] or "{}")
        children = [image] if request_key else image.get("sets", [])
        fingerprints = {r["id"]: r["fingerprint"] for r in children}
        if (not parent or not request_key and image.get("fingerprint") != parent["fingerprint"]
                or any(not self.repo.one(
                    "SELECT 1 FROM strength_set WHERE id=? AND session_id=? AND user_id=? AND set_uuid IS NULL "
                    "AND session_exercise_id IS NULL AND fingerprint=?", (uid, sid, self.user_id, fingerprints.get(uid)))
                    for uid in keys)):
            raise TrainingError("旧记录与原回执不符，请核对原件")
        counts = {"set_inserted": False} if request_key else {"sets_inserted": 0}
        return {**saved, **counts, "session_inserted": False, "replayed": True}

    def _insert_legacy_session(self, *, session_date, started_at=None, name="", source="manual",
                               notes="", fingerprint=None, imported_deleted_at=None):
        if not self.conn.in_transaction or self.user_id != "local":
            raise TrainingError("旧记录须在本地训练事务内写入")
        if imported_deleted_at is not None and (not fingerprint or not imported_deleted_at):
            raise TrainingError("旧场次删除记录缺少来源指纹或时间")
        fingerprint = fingerprint or stable_fingerprint(
            [session_date, started_at or "", name.strip(), source.strip(), notes.strip()])
        fields = (session_date, started_at or session_date, name.strip(), source.strip(),
                  notes.strip(), imported_deleted_at)
        cursor = self.conn.execute(
            "INSERT INTO strength_session(fingerprint,session_date,started_at,name,source,notes,deleted_at) "
            "VALUES(?,?,?,?,?,?,?) ON CONFLICT(fingerprint) DO NOTHING", (fingerprint, *fields))
        row = self.repo.one("SELECT id,session_date,started_at,name,source,notes,deleted_at "
                            "FROM strength_session WHERE fingerprint=?", (fingerprint,))
        if row is None:
            raise TrainingError("旧场次未写入")
        self.repo._legacy_session(row["id"])
        if row["deleted_at"] != imported_deleted_at:
            raise TrainingError("旧场次删除状态不一致，请先核对恢复")
        if tuple(row)[1:] != fields:
            raise TrainingError("legacy_session_fingerprint_conflict")
        return row["id"], bool(cursor.rowcount)

    def _insert_legacy_set(self, session_id, values, *, form=False, occurrence=None):
        """One physical insertion for forms, imported occurrences and compatibility calls."""
        if not self.conn.in_transaction or self.user_id != "local":
            raise TrainingError("旧记录须在本地训练事务内写入")
        if (values.get("session_id", session_id) != session_id or values.get("user_id", "local") != self.user_id
                or any(values.get(k) is not None for k in ("set_uuid", "session_exercise_id", "parent_set_uuid"))):
            raise TrainingError("invalid_legacy_identity")
        if form and session_id is None:
            raise TrainingError("旧表单缺少所属场次")
        fields = dict(values, session_id=session_id, user_id=self.user_id)
        fingerprint = fields.get("fingerprint")
        if session_id is not None:
            parent = self.repo._legacy_session(session_id)
            if not parent or (parent["deleted_at"] and (form or not fields.get("deleted_at"))):
                raise TrainingError("训练记录不存在或已删除")
            if (fields.get("set_date") or parent["session_date"]) != parent["session_date"]:
                raise TrainingError("旧格式场次与原组日期不同，请先核对原库")
            fields["set_date"] = parent["session_date"]
            if form and not fingerprint:
                if not parent["fingerprint"]:
                    raise TrainingError("旧场次没有稳定标识，请核对原件")
                original = [fields[k] for k in LEGACY_SET_FIELDS]
                # Pre-upgrade integer fingerprints are meaningful only in this parent.
                old = stable_fingerprint([session_id, *original])
                local = self.repo.one("SELECT 1 FROM strength_set WHERE session_id=? AND fingerprint=?",
                                      (session_id, old))
                fields["fingerprint"] = old if local else stable_fingerprint([
                    "legacy_set", parent["fingerprint"], occurrence, fields["exercise_id"], *original])
        if not isinstance(fields.get("fingerprint"), str) or not fields["fingerprint"]:
            raise TrainingError("旧格式记录缺少来源指纹")
        version = fields.get("revision", 1)
        if type(version) is not int or not 1 <= version < 2**63:
            raise TrainingError("旧格式记录修订无效")
        columns = {r[1] for r in self.conn.execute("PRAGMA table_info(strength_set)")} - {"id"}
        if not fields.keys() <= columns:
            raise TrainingError("invalid_legacy_columns")
        cursor = self.conn.execute(
            f"INSERT INTO strength_set({','.join(fields)}) VALUES({','.join('?' for _ in fields)}) "
            "ON CONFLICT(fingerprint) DO NOTHING", tuple(fields.values()))
        row = self.repo.one("SELECT * FROM strength_set WHERE fingerprint=?", (fields["fingerprint"],))
        if (not row or row["user_id"] != self.user_id or row["session_id"] != session_id
                or row["set_uuid"] is not None or row["session_exercise_id"] is not None):
            raise TrainingError("此组已属于其他训练或已启用修订记录")
        if cursor.rowcount and row["revision"] != version:
            raise TrainingError("旧组入库修订与来源不符")
        # The immutable original form can outlive a local edit or deletion.
        if not cursor.rowcount and form and (not fingerprint or fields.get("source_method") == "legacy_quick"):
            if row["exercise_id"] != fields["exercise_id"]:
                raise TrainingError("旧组动作标识不同，请核对原件")
        elif any(row[k] != v for k, v in fields.items()):
            raise TrainingError("legacy_fingerprint_conflict")
        return row["id"], bool(cursor.rowcount)

    def record_legacy_creation(self, result, inserted, payload, request_key=None, *, imported=False):
        """Index newly accepted rows at their observed revisions, with no synthetic predecessors."""
        if not self.conn.in_transaction:
            raise TrainingError("旧记录须与回执同时保存")
        if not result.get("session_inserted") and not inserted:
            return
        sid, set_id = result.get("session_id"), result.get("set_id")
        key, stamp = request_key or str(uuid4()), self._timestamp()
        if imported:
            action, kind, identity = "import_legacy", "legacy_import", key
        elif set_id:
            action, kind, identity = "append_legacy_set", "set", str(set_id)
        else:
            action, kind, identity = "save_legacy_session", "session", str(sid)
        scope = _WriteScope(action, kind, identity, key, payload, None, stamp)
        if result.get("session_inserted"):
            scope.inserted.add(("session", sid, None))
        for uid in inserted:
            scope.inserted.add(("set", uid, None))
        owned = list(self._effects(scope))
        after = dict(self.repo.one("SELECT * FROM strength_session WHERE id=?", (sid,))) if sid else {}
        after["sets"] = [dict(self.repo.one("SELECT * FROM strength_set WHERE id=?", (uid,)))
                         for uid in inserted]
        result.update(request_event_id=key, workspace_uuid=self.repo.workspace_uuid,
                      activation_id=self.repo.activation_id, effects=[e for e, _ in owned],
                      applied_event_ids=[key], undo_target=None)
        # The first legacy request can predate the exercise catalog. Start the
        # clock once, never recreate a missing version after a prior invalidation.
        self.conn.execute(
            "INSERT OR IGNORE INTO schema_meta(key,value) SELECT 'training_data_version','0' "
            "WHERE NOT EXISTS (SELECT 1 FROM training_invalidation)")
        self._invalidate(key, kind, identity, stamp)
        self._require_one(append_event(
            self.conn, event_id=key, user_id=self.user_id, device_id="legacy_quick" if set_id else self.device_id,
            kind=kind, identity=identity, action=action, base_revision=None, digest=stable_fingerprint(payload),
            payload=json_text(payload), occurred=stamp, recorded=stamp, status="applied", before=None,
            after=json_text(after["sets"][0] if set_id else after), result=json_text(result)))
        self._record_effects(owned)

    def _check_legacy_parent(self, row):
        if not row["set_uuid"] and row["session_id"]:
            parent = self.repo._legacy_session(row["session_id"])
            if not parent or parent["deleted_at"]:
                raise TrainingError("请先恢复这场训练，再核对旧组")

    def _session_for_write(self, sid):
        current = self._session(sid)
        if current["session_uuid"] is None:
            self.repo._legacy_session(current["id"])
            current["sets"] = self._current_sets(session_id=current["id"])
            if any(r["set_uuid"] or r["session_exercise_id"] for r in current["sets"]):
                raise TrainingError("旧场次包含已启用修订的组，请核对")
            current["child_digest"] = self.child_digest(current["id"])
        return current

    def _legacy_children(self, current, values, *, inverse=None, preview=None):
        """A legacy session owns its day and tombstone. Invert the exact children it changed."""
        if current["session_uuid"] or not values.keys() & {"session_date", "deleted_at", "started_at"}:
            return
        self._check_session_conflicts(current, preview=preview)
        originals = None
        if inverse:
            before, after = json.loads(inverse["before_json"] or "null"), inverse["after"]
            if not before or "sets" not in before or "sets" not in after:
                raise TrainingError("缺少旧场次修改前后的组快照，无法安全撤销")
            originals = {r["id"]: r for r in before["sets"]}
            expected = {r["id"]: (r["fingerprint"], r["revision"]) for r in after["sets"]}
            if (originals.keys() != expected.keys() or
                    expected != {r["id"]: (r["fingerprint"], r["revision"]) for r in current["sets"]}):
                raise TrainingError("旧场次的组或修订已变化，不能撤销整场操作")
        for row in current["sets"]:
            child = {}
            if originals is not None:
                old = originals[row["id"]]
                child = {k: old[k] for k in ("set_date", "started_at", "deleted_at") if old[k] != row[k]}
            else:
                if "session_date" in values and values["session_date"] != current["session_date"]:
                    child["set_date"] = values["session_date"]
                    if row["started_at"] == row["set_date"]:
                        child["started_at"] = values["session_date"]
                if ("started_at" in values and row["started_at"] == current["started_at"]
                        and row["started_at"] != values["started_at"] and row["started_at"] != row["set_date"]):
                    child["started_at"] = values["started_at"]
                if ("deleted_at" in values and row["deleted_at"] == current["deleted_at"]
                        and row["deleted_at"] != values["deleted_at"]):
                    child["deleted_at"] = values["deleted_at"]
            if child:
                yield row, child

    def _write_session(self, current, values, *, inverse=None):
        self._write_entity("session", current, values)
        for row, child in self._legacy_children(current, values, inverse=inverse):
            self._write_entity("set", row, child)

    def revise_legacy_session(self, sid, changes, *, restoring=None, event_id=None):
        """Keep old physical IDs and fingerprints. All edits go through the same CAS."""
        if set(changes) - {"session_date", "started_at", "name", "notes", "deleted_at"}:
            raise TrainingError("未知旧场次字段")
        if (restoring or "deleted_at" in changes) and changes != {"deleted_at": None if restoring else True}:
            raise TrainingError("请单独核对旧场次的删除或恢复操作")

        def read():
            self.repo._legacy_session(sid)
            return self._session_for_write(sid)

        def apply(current, eid, now):
            self._check_session_conflicts(current)
            if bool(current["deleted_at"]) != bool(restoring):
                raise TrainingError("场次删除状态已变化")
            values, inverse = dict(changes), None
            if restoring:
                if current["deleted_at"] != restoring:
                    raise TrainingError("请核对删除修订")
                inverse, _ = self._restore_source("session", current, now)
                values["deleted_at"] = None
            elif "deleted_at" in values:
                values["deleted_at"] = now
            self._write_session(current, values, inverse=inverse)
            return read()

        with self._transaction():
            initial = read()
            return self._mutate("revise_legacy_session", "session", str(sid), changes, apply,
                                event_id=event_id, base_revision=initial["revision"], before=read)

    def _exercise_scope(self, session_id, instance_id):
        scope = self._write_scope()
        if scope.kind == "session" and scope.action in {"start_session", "copy_session"}:
            allowed = ("session", session_id, scope.identity) in scope.inserted
        elif scope.kind == "session" and scope.action == "add_exercises":
            allowed = (scope.before is not None and scope.before["id"] == session_id
                       and scope.before["session_uuid"] == scope.identity and not scope.before.get("deleted_at"))
        elif scope.kind == "session_exercise" and scope.action == "replace_exercise":
            allowed = (scope.before is not None and scope.before["session_id"] == session_id
                       and instance_id == _uuid(scope.event_id, "replacement")
                       and not self._session(session_id).get("deleted_at"))
        elif scope.kind == "session_exercise" and scope.action in {"add_exercise", "import_exercise"}:
            allowed = scope.identity == instance_id and (
                (scope.action == "import_exercise" and self._session(session_id)["id"] == session_id)
                or scope.payload.get("session_id") == session_id
            )
        else:
            allowed = False
        if not allowed:
            raise TrainingError("动作与本次已核对的训练事件不符")
        return scope

    def _check_set_scope(self, instance_id, set_id, now):
        scope = self._write_scope()
        direct = (scope.kind == "set" and scope.action == "add_set" and scope.identity == set_id
                  and scope.payload.get("session_exercise_id") == instance_id)
        # A batch may only populate actions inserted by this very event.
        if now != scope.recorded or (not direct and instance_id not in scope.new_exercises):
            raise TrainingError("组与本次已核对的训练事件不符")
        return scope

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
        self._require_one(self.conn.execute(
            "UPDATE schema_meta SET value=CAST(value AS INTEGER)+1 WHERE key='training_data_version'"
        ))
        self._require_one(self.conn.execute(
            "INSERT INTO training_invalidation(event_id,user_id,entity_type,entity_id,affected_from,created_at) VALUES(?,?,?,?,?,?)",
            (event_id, self.user_id, entity_type, entity_id, affected_from, self._timestamp()),
        ))
        # Frozen inputs are never rewritten; current display may flag them stale.
        if mark_recommendations_stale:
            self._mark_recommendations_stale()
        if self.conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='analysis_run'"
        ).fetchone():
            columns = {r[1] for r in self.conn.execute("PRAGMA table_info(analysis_run)")}
            if "invalidated_at" in columns:
                self.conn.execute(
                    "UPDATE analysis_run SET invalidated_at=? WHERE invalidated_at IS NULL",
                    (self._timestamp(),),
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
                    raise TrainingError("event_id 已用于其他请求，本次内容不同。重试必须使用相同请求内容")
                # A numeric UUID and a legacy row number can share the same
                # historical entity_id text. The physical target must agree too.
                if before and kind in {"session", "set"} and str(identity).isdecimal():
                    original = json.loads(saved["before_json"] or "null")
                    current = before()
                    if (not isinstance(original, dict) or not current
                            or current["id"] != original.get("id")
                            or current.get(f"{kind}_uuid") != original.get(f"{kind}_uuid")):
                        raise TrainingError("该请求原来指向另一条记录，请重新核对")
                check_training_receipt(self.conn, event_id)
                result = json.loads(saved["result_json"])
                return {**result, "replayed": True}
            if self.conn.execute("SELECT 1 FROM training_outbox WHERE event_id=? "
                                 "AND status='mobile_rejected'", (event_id,)).fetchone():
                raise TrainingError("此请求已拒绝，请保留原件并以新编号提交修正")
            current = before() if before else None
            owned = []
            children = []
            # Read-modify-write needs a real observed revision. Only inverses and
            # multi-entity field checks validate their read set inside apply().
            if base_revision is not None:
                if type(base_revision) is not int or not 0 <= base_revision < 2**63:
                    raise TrainingError("修订必须为非负整数，请重新核对记录")
            elif current is not None and not (verify_fields and action in {
                "undo_event", "confirm_set_target_attribution", "correct_set_target_attribution",
            }):
                raise TrainingError("缺少已核对的修订，请保留输入并刷新后确认")
            recorded = self._timestamp()
            occurred = self._timestamp(occurred_at) if occurred_at else recorded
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
                self._require_one(self.conn.execute(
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
                ))
                after, status = current, "conflicted"
                if kind in {"set", "session"}:
                    self._invalidate(event_id, kind, str(identity), recorded)
            else:
                # A nested command temporarily loses its parent's insertion
                # rights. Neither success nor exceptions may leak these rights.
                previous = self._scope
                self._scope = _WriteScope(action, kind, str(identity), event_id, payload, current, recorded)
                try:
                    result = apply(current, event_id, recorded)
                    if result is None:
                        result = {}
                    if (
                        kind == "set"
                        and action in {"add_set", "edit_set", "delete_set", "undo_event"}
                        and result.get("set_uuid")
                    ):
                        # A restored row is edited before it is exposed, and
                        # the imported edit can itself carry a final deletion.
                        actual = payload.get("actual") if action == "add_set" else payload
                        intermediate = isinstance(actual, _BeforeDeletion) or previous and (
                            previous.action == "update_session" and action == "delete_set"
                            or previous.action == "import_set_revision" and action == "undo_event"
                        )
                        self._rederive_session_rest(result["session_id"], event_id, result["id"],
                                                    intermediate=intermediate)
                        result = {**result, **self.get_set(result["id"])}
                    owned = list(self._effects(self._scope))
                    primary_change = self._scope.updates.get((kind, (current or {}).get("id")))
                    children = self._scope.children
                finally:
                    self._scope = previous
                result = {"status": "saved", **result, "event_id": event_id}
                after, status = result, "applied"
                if (kind == "set" and action in {"add_set", "edit_set", "undo_event"}
                        and result.get("completion_state") in {"completed", "in_progress", "aborted"}
                        or kind == "session" and action == "update_session"
                        and result.get("session_status") in {"completed", "aborted"}):
                    from .review_binding import record_work_boundary

                    record_work_boundary(self, kind=kind, action=action, result=result,
                                         source_event_id=event_id, recorded_at=recorded)
                if invalidates:
                    self._invalidate(event_id, kind, str(identity), occurred)
            effects = [effect for effect, _ in owned] + children
            # A resolution is a receipt for a decision. Its child owns the actual edit.
            undo = None
            if action in {"resolve_conflict", "import_set_revision"}:
                if result.get("resolution") != "keep_current":
                    undo = result.get("undo_target")
            elif kind in {"set", "session"} and action in {
                "edit_set", "add_set", "delete_set", "undo_event", "update_session",
                "start_session", "delete_session", "edit_legacy_set", "restore_set", "update_set_target",
                "revise_legacy_session",
            } and status == "applied" and owned:
                from .undo import changed_fields

                fields = set(primary_change[1]) if primary_change else set()
                if current is None or changed_fields(current, result, fields):
                    undo = event_id
            result = {**result, "request_event_id": event_id, "effects": effects,
                      "applied_event_ids": list(dict.fromkeys(e["event_id"] for e in effects)),
                      "undo_target": undo, "workspace_uuid": self.repo.workspace_uuid,
                      "activation_id": self.repo.activation_id}
            if status == "applied":
                after = result
            self._require_one(append_event(
                self.conn, event_id=event_id, user_id=self.user_id, device_id=self.device_id,
                kind=kind, identity=str(identity), action=action, base_revision=base_revision,
                digest=digest, payload=json_text(payload), occurred=occurred, recorded=recorded,
                status=status, before=json_text(current) if current is not None else None,
                after=json_text(after) if after is not None else None, result=json_text(result),
            ))
            self._record_effects(owned)
            if self._scope:
                self._scope.children.extend(effects)
            if kind == "set" and status == "applied" and result.get("session_exercise_id") and not result.get("deleted_at"):
                inserted = action == "add_set" and "append_observation" in payload
                moved = action in {"edit_set", "undo_event"} and current and (
                    current.get("deleted_at") or current["set_number"] != result["set_number"]
                )
                if inserted or moved:
                    self._review_slot(result, inserted=inserted)
            # Ordinary recording and plan edits never create, revoke or move a
            # research reference designation. Existing identities remain in
            # their original events; new designations require the explicit
            # optional reference action.
            return result

    def _pending_slots(self):
        return {r[0] for r in self.conn.execute(
            "SELECT c.entity_id FROM training_conflict c JOIN training_event e USING(user_id,event_id) "
            "WHERE c.user_id=? AND c.entity_type='set' AND c.resolved_by_event_id IS NULL "
            "AND e.action='review_concurrent_set' AND json_extract(e.payload_json,'$.offline_append')",
            (self.user_id,),
        )}

    def _review_parallel_sets(self, pairs):
        from .exchange_receipts import _id

        # Each distinct original stays addressable. Confirming or excluding one
        # cannot settle another, and the common prefix remains usable in analytics.
        count = 0
        for pair in pairs:
            pending = self._pending_slots() if pair.get("offline_append") else ()
            for uid in pair["set_uuids"]:
                row = self.get_set(uid)
                if row["session_exercise_id"] != pair["session_exercise_id"] or row["set_number"] != pair["set_number"]:
                    raise TrainingError("同组位的原组归属已改变，请核对两个来源")
                if uid in pending:
                    continue
                self._mutate("review_concurrent_set", "set", uid, pair, None,
                             event_id=_id("concurrent-set", uid, pair), force_conflict=True,
                             base_revision=row["revision"], before=lambda row=row: row)
                count += 1
        return count

    def _review_slot(self, row, *, inserted):
        exercise, number = row["session_exercise_id"], row["set_number"]
        peers = self.conn.execute(
            "SELECT set_uuid,revision FROM strength_set WHERE session_exercise_id=? AND user_id=? "
            "AND set_number=? AND deleted_at IS NULL ORDER BY set_uuid", (exercise, self.user_id, number),
        ).fetchall()
        identities = [r[0] for r in peers]
        if len(peers) > 1 and (inserted or self.conn.execute(
            "SELECT 1 FROM training_event WHERE user_id=? AND entity_type='set' "
            "AND entity_id IN (SELECT value FROM json_each(?)) "
            "AND action='add_set' AND json_type(payload_json,'$.append_observation') IS NOT NULL",
            (self.user_id, json_text(identities)),
        ).fetchone()):
            self._review_parallel_sets([{
                "set_uuids": identities, "revisions": [r[1] for r in peers], "set_number": number,
                "session_exercise_id": exercise, "offline_append": True,
            }])

    def queue_event(self, operation: str, arguments: dict, *, event_id=None) -> dict:
        """Persist the checked request, including the original observations."""
        from .offline_basis import QUEUED_ACTIONS, freeze_outbox_arguments

        identity = str(uuid4()) if event_id is None else event_id
        if not isinstance(operation, str) or operation not in QUEUED_ACTIONS:
            raise TrainingError("此操作不能进入离线队列")
        if (not isinstance(arguments, dict) or not isinstance(identity, str) or not identity
                or arguments.get("event_id", identity) != identity):
            raise TrainingError("离线请求身份不一致")
        args = {**arguments, "event_id": identity}
        if operation == "delete_session" and not args.get("expected_children"):
            raise TrainingError("删除前请核对本场组数和动作")
        with self._transaction():
            old = self.conn.execute(
                "SELECT * FROM training_outbox WHERE event_id=?", (identity,)
            ).fetchone()
            if old and (old["user_id"] != self.user_id or old["operation"] != operation):
                raise TrainingError("离线 event_id 的请求内容不一致")
            args = freeze_outbox_arguments(self, operation, args, old=old)
            encoded = json_text(args)
            if old:
                if old["arguments_json"] != encoded:
                    raise TrainingError("离线 event_id 的请求内容不一致")
                return _decode(old)
            self._require_one(self.conn.execute(
                "INSERT INTO training_outbox(event_id,user_id,operation,arguments_json,status,created_at) "
                "VALUES(?,?,?,?,'pending',?)",
                (identity, self.user_id, operation, encoded, self._timestamp()),
            ))
        return {"event_id": identity, "status": "pending", "operation": operation}

    def replay_outbox(self) -> list[dict]:
        """Each receipt commits with its facts. Unresolved predecessors block dependent commands."""
        from .offline_basis import QUEUED_ACTIONS, DeliveryOrder, apply_deferred

        order = DeliveryOrder(self)
        results = []
        # Bound this pass. A later enqueue is handled by the next pass.
        rows = self.conn.execute(
            "SELECT event_id FROM training_outbox WHERE user_id=? "
            "AND status IN ('pending','failed','conflicted') ORDER BY created_at,rowid",
            (self.user_id,),
        ).fetchall()
        for (identity,) in rows:
            with self._transaction():
                # Another connection can finish this command between enumeration and replay.
                row = self.conn.execute(
                    "SELECT * FROM training_outbox WHERE event_id=? AND user_id=?",
                    (identity, self.user_id),
                ).fetchone()
                if not row or row["status"] in {"applied", "resolved"}:
                    continue
                args = json.loads(row["arguments_json"])
                key = order.session(args) if isinstance(args, dict) else None
                if order.waiting(key, row["operation"], args):
                    continue
                if row["status"] == "conflicted":
                    resolved = self.conn.execute(
                        "SELECT 1 FROM training_conflict WHERE event_id=? AND user_id=? "
                        "AND resolved_by_event_id IS NOT NULL",
                        (identity, self.user_id),
                    ).fetchone()
                    if not resolved:
                        result = json.loads(row["result_json"])
                        results.append({"event_id": identity, "status": "conflicted", "result": result})
                        order.block(key, (result.get("current") or {}).get("set_uuid"))
                        continue
                    self._require_one(self.conn.execute(
                        "UPDATE training_outbox SET status='resolved' WHERE event_id=? AND user_id=?",
                        (identity, self.user_id),
                    ))
                    continue
                try:
                    # A rejected multi-step command must leave only a failed receipt.
                    with self._transaction():
                        if (row["status"] not in {"pending", "failed"}
                                or row["operation"] not in QUEUED_ACTIONS
                                or not isinstance(args, dict) or args.get("event_id") != identity):
                            raise TrainingError("离线请求与原始队列身份不一致")
                        result = apply_deferred(self, row["operation"], args)
                        state = "conflicted" if result.get("status") == "conflicted" else "applied"
                        encoded = json_text(result)
                except (ValueError, KeyError, TypeError) as exc:
                    state, encoded, error = "failed", None, str(exc)
                    receipt = {"error": error}
                else:
                    error = None
                    receipt = {"result": result}
                changed = self.conn.execute(
                    "UPDATE training_outbox SET status=?,attempts=attempts+1,last_error=?,result_json=? "
                    "WHERE event_id=? AND user_id=? AND status=?",
                    (state, error, encoded, identity, self.user_id, row["status"]),
                )
                if changed.rowcount != 1:
                    raise TrainingError("离线队列状态发生变化，请重试")
                results.append({"event_id": identity, "status": state, **receipt})
                if state == "conflicted":
                    order.block(key, (result.get("current") or {}).get("set_uuid"))
                elif state != "applied":
                    order.block(key, args.get("set_id") if isinstance(args, dict) else None)
        return results

    def list_outbox(self) -> list[dict]:
        return [
            _decode(row)
            for row in self.conn.execute(
                "SELECT * FROM training_outbox WHERE user_id=? AND status NOT LIKE 'mobile_%' ORDER BY created_at,rowid", (self.user_id,)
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
        self, conflict_id: str, *, choice: str, changes=None, event_id=None, expected_revision=None,
        decision_basis=None,
    ) -> dict:
        """Freeze the decision and its accepted row together, including on a lost reply.

        The decision has its own request digest. A proposed edit is a separate
        entity event in the same transaction, so replay can neither edit twice
        nor mistake another choice for a retry of the original edit.
        """
        request = {"choice": choice, "changes": changes, "expected_revision": expected_revision}

        if decision_basis is not None:
            request["decision_basis"] = decision_basis

        def decide(_, identity, now):
            conflict = _decode(self.conn.execute(
                "SELECT * FROM training_conflict WHERE id=? AND user_id=?",
                (conflict_id, self.user_id),
            ).fetchone())
            if not conflict:
                raise TrainingError("找不到此冲突")
            if conflict.get("resolved_by_event_id"):
                raise TrainingError("此冲突已解决，请重新核对电脑端的记录")
            if choice not in {"keep_current", "apply_proposed", "merge_explicit", "keep_both", "exclude_set", "place_last"}:
                raise TrainingError("请明确选择冲突解决方式")
            kind, entity = conflict["entity_type"], conflict["entity_id"]
            # A pending row is a projection of exactly one immutable event.
            # Never let a swapped proposal or a merge redirect an inverse.
            event = self.conn.execute(
                "SELECT action FROM training_event WHERE event_id=? AND user_id=? "
                "AND entity_type=? AND entity_id=? AND status='conflicted' "
                "AND payload_json=? AND COALESCE(before_json,'null')=? AND base_revision IS ?",
                (conflict["event_id"], self.user_id, kind, entity, conflict["proposed_json"],
                 conflict["current_json"], conflict["base_revision"]),
            ).fetchone()
            if (not event or _uuid(conflict["event_id"], "conflict") != conflict_id
                    or (conflict["current"] or {}).get("revision") != conflict["current_revision"]):
                raise TrainingError("冲突与原始事件不一致，请重新核对")
            if choice != "keep_current" and (choice in {"exclude_set", "place_last"}) != (event["action"] == "review_concurrent_set"):
                raise TrainingError("仅同组位的分叉记录可以单独排除")
            if decision_basis is None and (choice == "place_last" or (
                event["action"] == "review_concurrent_set" and conflict["proposed"].get("offline_append")
            )):
                raise TrainingError("请先核对同组位的全部新增记录")
            if choice == "keep_both" and (
                event["action"] != "import_session_revision"
                or not conflict["proposed"].get("source_structure", {}).get("branch_review")
            ):
                raise TrainingError("仅分叉替换动作可以同时保留")
            if choice == "merge_explicit" and event["action"] not in {
                "edit_set", "edit_legacy_set", "update_session", "update_set_target",
            }:
                raise TrainingError("此提议不能合并其他操作，请重新核对")
            if kind == "set":
                current = self.get_set(entity)
            elif kind == "session":
                current = self._session(entity)
            else:
                current = conflict["current"]
            if kind in {"session", "set"} and (
                current["id"] != (conflict["current"] or {}).get("id")
                or current.get(f"{kind}_uuid") != (conflict["current"] or {}).get(f"{kind}_uuid")
            ):
                raise TrainingError("冲突对应的训练记录身份已变化，未执行裁决")
            if expected_revision is not None and (
                type(expected_revision) is not int or (current or {}).get("revision") != expected_revision
            ):
                raise TrainingError("电脑端又有更新，请核对最新值后重新选择")
            if decision_basis is not None:
                from .offline_basis import decision_state

                preview = decision_state(self, conflict_id)
                if preview.get("decision_basis") != decision_basis:
                    raise TrainingError("电脑端又有更新，请核对最新值后重新选择")
                if choice != "merge_explicit" and choice not in preview["allowed_decisions"]:
                    raise TrainingError(preview.get("preview_warning") or "请核对可用选项")
            elif expected_revision is None and current and current.get("revision") != conflict["current_revision"]:
                from .exchange_receipts import _matches_local

                if (event["action"] not in {"edit_set", "import_set_revision"}
                        or not _matches_local(self, current, conflict["current_revision"])):
                    raise TrainingError("电脑端又有更新，请核对最新版本后重新选择")
            # Claim just this decision under the write lock. Nested operations
            # must still see every other pending proposal. Failure rolls it back.
            claimed = self.conn.execute(
                "UPDATE training_conflict SET resolved_by_event_id=? "
                "WHERE id=? AND user_id=? AND resolved_by_event_id IS NULL",
                (identity, conflict_id, self.user_id),
            )
            if claimed.rowcount != 1:
                raise TrainingError("冲突处理状态已变化，请重新核对")
            result = current or {}
            if choice != "keep_current":
                selected = changes if choice == "merge_explicit" else conflict["proposed"]
                if not isinstance(selected, dict):
                    raise TrainingError("显式合并必须给出字段")
                child_id = _uuid(identity, "accepted-change")
                if event["action"] == "import_session_revision":
                    from .exchange import _apply_session_revision

                    if (choice not in {"apply_proposed", "keep_both"} or current["revision"] != conflict["current_revision"]
                            or self.child_digest(current["id"]) != selected["child_digest"]):
                        raise TrainingError("场次或子项已变化，请保留本地并重新核对")
                    result = _apply_session_revision(
                        self, entity, selected, child_id, keep_both=choice == "keep_both",
                    )
                elif kind == "session" and event["action"] == "delete_session":
                    if decision_basis is None:
                        raise TrainingError("删除整场前必须重新核对当前场次和原组")
                    result = self.delete_session(
                        entity, expected_children=selected.get("expected_children"),
                        base_revision=current["revision"], event_id=child_id,
                    )
                elif kind == "session" and event["action"] == "update_session":
                    if self._closing(selected) and decision_basis is None:
                        raise TrainingError("结束整场前必须重新核对当前场次和原组")
                    result = self.update_session(
                        entity, selected, base_revision=current["revision"], event_id=child_id
                    )
                elif event["action"] == "undo_event":
                    if decision_basis is None:
                        self._undo_source(selected["original_event_id"], (kind, entity))
                    result = self.undo_event(
                        selected["original_event_id"],
                        repair_time=selected.get("repair_time"),
                        base_revision=current["revision"],
                        event_id=child_id,
                    )
                elif kind != "set":
                    raise TrainingError("此实体请按当前版本显式重新提交")
                elif event["action"] == "import_set_revision":
                    from .exchange import _apply_source_revision
                    from .exchange_receipts import _matches_local

                    if expected_revision is None and decision_basis is None and not _matches_local(self, current, conflict["current_revision"]):
                        raise TrainingError("此组在导入冲突后又有修订，请核对最新记录后再选择")
                    result = _apply_source_revision(
                        self,
                        conflict["entity_id"],
                        selected,
                        base_revision=current["revision"],
                        event_id=child_id,
                    )
                elif choice == "place_last":
                    result = self.edit_set(
                        entity, {"set_number": preview["append_number"]},
                        base_revision=current["revision"], event_id=child_id,
                    )
                elif event["action"] in {"delete_set", "review_concurrent_set"}:
                    result = self.delete_set(
                        conflict["entity_id"], base_revision=current["revision"], event_id=child_id
                    )
                elif event["action"] == "update_set_target":
                    result = self.update_set_target(
                        conflict["entity_id"],
                        selected["planned"],
                        base_revision=current["revision"],
                        event_id=child_id,
                    )
                elif event["action"] in {"edit_set", "edit_legacy_set"}:
                    operation = (
                        self.edit_legacy_set
                        if event["action"] == "edit_legacy_set"
                        else self.edit_set
                    )
                    result = operation(
                        conflict["entity_id"],
                        selected,
                        base_revision=current["revision"],
                        event_id=child_id,
                    )
                else:
                    raise TrainingError("未知冲突类型，请按当前版本重新提交")
                if result.get("status") == "conflicted":
                    raise TrainingError("采纳的提议又有冲突，请核对最新记录")
            if event["action"] in {"import_session_revision", "import_set_revision"}:
                from .exchange_receipts import _record_decision

                _record_decision(self, conflict, choice, result)
            return {**result, "resolution": choice, "conflict_id": conflict_id}

        return self._mutate(
            "resolve_conflict", "conflict", conflict_id, request, decide,
            event_id=event_id,
        )

    def audit_events(self, entity_id=None) -> list[dict]:
        published = training_publication_time(self.conn)
        sql = f"SELECT *, {published} AS published_at FROM training_event WHERE user_id=?"
        args = [self.user_id]
        if entity_id is not None:
            sql += " AND entity_id=?"
            args.append(str(entity_id))
        return [_decode(r) for r in self.conn.execute(sql + " ORDER BY recorded_at,rowid", args)]
