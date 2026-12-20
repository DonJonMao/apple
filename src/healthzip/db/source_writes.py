"""Write the reviewed source identity or fail the whole surrounding operation."""

from __future__ import annotations


def retire_incremental(conn, table, current, status):
    if table not in {"health_sample", "workout"} or status not in {"deleted", "superseded"}:
        raise ValueError("invalid_source_transition")
    if current["source_kind"] == "apple_zip" or current["record_status"] != "active":
        raise ValueError("not_an_active_incremental_record")
    changed = conn.execute(
        f"UPDATE {table} SET record_status=? WHERE id=? AND fingerprint=? "
        "AND source_kind=? AND import_batch_id IS ? AND record_status='active'",
        (status, current["id"], current["fingerprint"], current["source_kind"], current["import_batch_id"]),
    )
    if changed.rowcount != 1:
        raise ValueError("stale_source_record")


def apply_weight_status(conn, changes, *, pending):
    """Only a pending variant can be selected. Never revive a rejected one."""
    before = "pending_review" if pending else "active"
    allowed = {"superseded", "active"} if pending else {"pending_review"}
    changes = tuple(changes)
    if not changes:
        return
    if not conn.in_transaction or any(status not in allowed for status, _ in changes):
        raise ValueError("invalid_weight_transition")
    changed = conn.executemany(
        "UPDATE health_sample SET record_status=? WHERE fingerprint=? AND record_status=? "
        "AND source_kind='apple_zip' AND canonical_type='body_mass_kg'",
        [(status, fingerprint, before) for status, fingerprint in changes],
    )
    if changed.rowcount != len(changes):
        raise ValueError("stale_weight_review")


_WORKOUT_FIELDS = (
    {"apple_identity_json"}, {"metadata_json"}, {"suspected_duplicate"},
    {"energy_value", "energy_unit", "apple_energy_json"},
    {"apple_fields_json", "duration_seconds", "distance_value", "distance_unit"},
)


def update_apple_workout(conn, workout_id, **fields):
    """Update one complete projection of one active Apple workout."""
    if set(fields) not in _WORKOUT_FIELDS:
        raise ValueError("incomplete_workout_projection")
    changed = conn.execute(
        "UPDATE workout SET " + ",".join(f"{field}=?" for field in fields)
        + " WHERE id=? AND record_status='active' AND source_kind='apple_zip'",
        (*fields.values(), workout_id),
    )
    if changed.rowcount != 1:
        raise ValueError("stale_apple_workout")


def set_apple_interval_status(conn, row, status):
    """Keep a Workout and its own child observations in the same visibility class."""
    old = row["record_status"]
    if old == status:
        return
    if (not conn.in_transaction or old not in {"active", "pending_review"}
            or status not in {"active", "pending_review", "superseded"}):
        raise ValueError("invalid_workout_interval_transition")
    changed = conn.execute("""UPDATE workout SET record_status=?
        WHERE id=? AND fingerprint=? AND source_kind='apple_zip' AND record_status=?""",
        (status, row["id"], row["fingerprint"], old))
    if changed.rowcount != 1:
        raise ValueError("stale_workout_interval")
    for table in ("workout_statistic", "workout_event"):
        selection = "WHERE workout_id=? AND record_status=?"
        expected = conn.execute(f"SELECT count(*) FROM {table} {selection}", (row["id"], old)).fetchone()[0]
        if expected:
            changed = conn.execute(f"UPDATE {table} SET record_status=? {selection}", (status, row["id"], old))
            if changed.rowcount != expected:
                raise ValueError("stale_workout_interval")


def retire_statistic_revisions(conn, workout_id, ids):
    """Children do not change the archived parent or other measurements."""
    if ids:
        changed = conn.executemany("""UPDATE workout_statistic SET record_status='superseded'
            WHERE workout_id=? AND id=? AND record_status='active'""", [(workout_id, i) for i in ids])
        if changed.rowcount != len(ids):
            raise ValueError("stale_workout_statistic")


def observe_legacy_statistic(conn, row, source):
    """Append today's source proof to a matching child without replacing the old revision."""
    import json

    evidence = json.loads(row["metadata_json"] or "{}")
    evidence["$healthzip_observation"] = source
    updated = conn.execute("""UPDATE workout_statistic SET metadata_json=?
        WHERE workout_id=? AND id=? AND metadata_json IS ?""",
        (json.dumps(evidence, ensure_ascii=False), row["workout_id"], row["id"], row["metadata_json"]))
    if updated.rowcount != 1:
        raise ValueError("stale_workout_statistic")
