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
