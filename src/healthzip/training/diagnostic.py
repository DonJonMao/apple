"""Read-only training checks. No Repository startup or inferred historical repairs."""

from __future__ import annotations

import json

from .exchange_receipts import _id
from .semantics import SESSION_OBSERVATIONS


def _mixed_observations(conn):
    """Only a retained complete source and its own automatic application can show a split."""
    for key, payload in conn.execute(
        "SELECT source_uuid,raw_json FROM training_import_record WHERE source_uuid LIKE 'session:%' "
        "AND json_extract(raw_json,'$.sync.decision')='applied' "
        "AND json_extract(raw_json,'$.record.snapshot')=1 ORDER BY source_uuid"
    ):
        raw = json.loads(payload)
        origin = raw["record"]
        event_id = _id(raw["sync"].get("event_id"), "feedback")
        event = conn.execute(
            "SELECT before_json,after_json FROM training_event WHERE entity_type='session' "
            "AND entity_id=? AND event_id=? AND action='update_session' AND status='applied'",
            (key[8:], event_id),
        ).fetchone()
        if not event:
            continue
        before, after = [json.loads(row or "null") or {} for row in event]
        for fields in SESSION_OBSERVATIONS:
            if not fields <= before.keys() & after.keys() & origin.keys():
                continue
            local, source, saved = [{k: row[k] for k in sorted(fields)} for row in (before, origin, after)]
            if saved not in (local, source) and all(saved[k] in (local[k], source[k]) for k in fields):
                yield {"session_uuid": key[8:], "revision": after["revision"], "event_id": event_id,
                       "before": local, "source": source, "saved": saved}


def diagnose(conn):
    def records(sql):
        cursor = conn.execute(sql)
        columns = [item[0] for item in cursor.description]
        return [dict(zip(columns, row, strict=True)) for row in cursor]

    return {
        "confirmed": {
            "open_conflicts": records(
                "SELECT id,entity_type,entity_id,base_revision,current_revision FROM training_conflict "
                "WHERE resolved_by_event_id IS NULL ORDER BY id"
            ),
            "duplicate_active_ids": records(
                "SELECT 'set' AS kind,set_uuid AS identity,count(*) AS n FROM strength_set "
                "WHERE deleted_at IS NULL AND set_uuid IS NOT NULL GROUP BY set_uuid HAVING count(*)>1 "
                "UNION ALL SELECT 'session',session_uuid,count(*) FROM strength_session "
                "WHERE deleted_at IS NULL AND session_uuid IS NOT NULL GROUP BY session_uuid HAVING count(*)>1"
            ),
        },
        "review": {
            "mixed_observations": list(_mixed_observations(conn)),
            "legacy_aliases": records(
                "SELECT i.source_uuid,i.local_uuid,a.id AS matched_id,a.deleted_at AS matched_deleted,"
                "b.id AS duplicate_id,b.deleted_at AS duplicate_deleted "
                "FROM training_import_record i "
                "LEFT JOIN strength_set a ON a.fingerprint=substr(i.local_uuid,8) AND a.user_id='local' "
                "LEFT JOIN strength_set b ON b.fingerprint=substr(i.source_uuid,12) AND b.user_id='local' "
                "WHERE i.source_name='legacy_csv' AND i.source_uuid LIKE 'legacy:csv:%' "
                "AND (a.id IS NULL OR a.session_id IS NOT NULL OR a.set_uuid IS NOT NULL OR b.id<>a.id) "
                "ORDER BY i.source_uuid"
            ),
            "legacy_dates": records(
                "SELECT s.id AS session_id,r.id AS set_id,s.session_date,r.set_date,"
                "s.deleted_at AS session_deleted,r.deleted_at AS set_deleted "
                "FROM strength_set r JOIN strength_session s ON r.session_id=s.id "
                "WHERE s.session_uuid IS NULL AND (s.session_date IS NOT r.set_date "
                "OR (s.deleted_at IS NOT NULL AND r.deleted_at IS NULL)) ORDER BY s.id,r.id"
            ),
            "unbound_legacy": records(
                "SELECT id,fingerprint FROM strength_set WHERE set_uuid IS NULL"
            ),
            "missing_execution_time": records(
                "SELECT id,set_uuid,revision,deleted_at FROM strength_set "
                "WHERE completion_state IN ('completed','failed','aborted') "
                "AND started_at IS NULL AND ended_at IS NULL"
            ),
            "divergent_conditions": records(
                "SELECT s.set_uuid,s.revision,s.load_basis,e.id,e.condition_json,s.condition_json AS recorded "
                "FROM strength_set s JOIN training_session_exercise e ON s.session_exercise_id=e.id "
                "WHERE s.condition_json IS NOT e.condition_json OR s.user_id IS NOT e.user_id"
            ),
            "hidden_children": records(
                "SELECT s.session_uuid,r.set_uuid, r.revision, "
                "julianday(r.available_at)>julianday(s.deleted_at) AS changed_after_deletion "
                "FROM strength_set r JOIN strength_session s ON r.session_id=s.id "
                "WHERE s.deleted_at IS NOT NULL AND r.deleted_at IS NULL ORDER BY s.id,r.id"
            ),
            "outside_session": records(
                "SELECT s.session_uuid,r.set_uuid,r.revision FROM strength_set r "
                "JOIN strength_session s ON r.session_id=s.id "
                "WHERE r.completion_state IN ('completed','aborted') AND "
                "(julianday(coalesce(r.started_at,r.ended_at))<julianday(s.started_at) "
                "OR julianday(coalesce(r.ended_at,r.started_at))>julianday(s.ended_at) "
                "OR julianday(r.started_at)>julianday(r.ended_at)) ORDER BY s.id,r.id"
            ),
            "source_divergence": records(
                "WITH entity AS (SELECT set_uuid AS id,revision FROM strength_set "
                "UNION ALL SELECT 'session:'||session_uuid,revision FROM strength_session "
                "UNION ALL SELECT 'exercise:'||id,revision FROM training_session_exercise) "
                "SELECT source_name,source_uuid,source_revision,local_revision,revision AS current_revision, "
                "json_extract(raw_json,'$.sync.decision') AS decision "
                "FROM training_import_record LEFT JOIN entity ON local_uuid=entity.id "
                "WHERE source_uuid NOT LIKE 'legacy:%' AND "
                "(revision IS NOT local_revision OR json_extract(raw_json,'$.sync.decision')='pending') "
                "ORDER BY source_name,source_uuid"
            ),
        },
        "unrecoverable": [
            "疑似混合观测只核对仍有完整来源和对应自动写入事件的版本。请查原始记录，不能由此断定错误或恢复旧值。",
            "当前行无法证明未记账的来源版本或实际执行时间。请查原始导出和设备记录。",
            "软删除通常保留子项，来源分歧也可能是独立编辑。仅据这些结果不能自动恢复或覆盖。",
        ],
    }
