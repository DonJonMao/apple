"""Read-only training checks. No Repository startup or inferred historical repairs."""

from __future__ import annotations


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
            "当前行无法证明未记账的来源版本或实际执行时间。请查原始导出和设备记录。",
            "软删除通常保留子项，来源分歧也可能是独立编辑。仅据这些结果不能自动恢复或覆盖。",
        ],
    }
