"""Read-only inspection of incremental identity and ledger health. No measurements in output."""


def diagnose(conn):
    from healthzip.db.apple_intervals import interval_groups

    duplicate, unresolved, no_owner = [], [], []
    for table in ("health_sample", "workout"):
        rows = conn.execute(f"""
            WITH owners AS (SELECT batch_id,min(source_id) owner FROM ingest_event GROUP BY batch_id)
            SELECT owner,group_concat(id),count(*),source_record_id IS NULL
            FROM {table} LEFT JOIN owners ON owners.batch_id=import_batch_id
            WHERE record_status='active' AND source_kind<>'apple_zip'
            GROUP BY owner,source_kind,source_record_id,CASE WHEN source_record_id IS NULL THEN logical_key END
            HAVING owner IS NULL OR count(*)>1
        """)
        for owner, ids, count, anonymous in rows:
            target = no_owner if owner is None else unresolved if anonymous else duplicate
            target.append({"table": table, "row_ids": sorted(map(int, ids.split(","))), "count": count})
    failed = [dict(batch_id=r[0], status=r[1], invalid=r[2]) for r in conn.execute(
        "SELECT id,status,records_invalid FROM import_batch WHERE source_kind<>'apple_zip' AND status<>'completed'"
    )]
    intervals = interval_groups(conn.execute("""SELECT * FROM workout WHERE source_kind='apple_zip'
            AND record_status IN ('active','pending_review') ORDER BY id"""))
    return {
        "confirmed": {"duplicate_active_identities": duplicate},
        "needs_review": {"ambiguous_logical_keys": unresolved, "incomplete_batches": failed,
                         "workout_intervals": [[r["id"] for r in group] for group in intervals]},
        "not_recoverable": {"missing_origin": no_owner,
                            "limits": "缺原始文件或上游版本时，无法仅凭当前值确认历史覆盖、删除或先后顺序。"},
    }
