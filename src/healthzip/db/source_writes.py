"""Write the reviewed source identity or fail the whole surrounding operation."""

from __future__ import annotations

import json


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


def can_observe(row):
    if row["record_status"] in ("active", "pending_review"):
        return True
    state = json.loads(row["apple_identity_json"] or "{}")
    return (row["record_status"] == "superseded" and "interval_retired" in state
            and not state.get("interval_rejected"))


def update_apple_workout(conn, workout_id, *, observed=False, **fields):
    """A new observation may extend a pending or automatically retired candidate.

    This cannot activate the row. Manual decisions require an active target.
    """
    if set(fields) not in _WORKOUT_FIELDS:
        raise ValueError("incomplete_workout_projection")
    changed = conn.execute(
        "UPDATE workout SET " + ",".join(f"{field}=?" for field in fields)
        + """ WHERE id=? AND source_kind='apple_zip' AND (record_status='active' OR
          (? AND (record_status='pending_review' OR
           (record_status='superseded' AND json_type(apple_identity_json,'$.interval_retired')='object'
           AND NOT coalesce(json_extract(apple_identity_json,'$.interval_rejected'),0)))))""",
        (*fields.values(), workout_id, observed),
    )
    if changed.rowcount != 1:
        raise ValueError("stale_apple_workout")


def set_apple_interval_status(conn, row, status, *, decision=None):
    """Retire with proof. Never restore independently superseded children."""
    old = row["record_status"]
    identity = json.loads(row["apple_identity_json"] or "{}")
    overlap = decision and decision.get("kind") == "cross_source"
    if overlap:
        if status != old or row["id"] not in decision["scope"] or old != "active":
            raise ValueError("invalid_workout_overlap_decision")
    elif row["source_kind"] != "apple_zip":
        raise ValueError("invalid_workout_interval_transition")
    retired = identity.pop("interval_retired", None)
    # An explicit decision may seal an already archived version. Only an
    # automatic retirement with a child exclusion list can go the other way.
    if (not conn.in_transaction or status not in {"active", "pending_review", "superseded"}
            or old not in {"active", "pending_review", "superseded"}
            or old == "superseded" and (identity.get("interval_rejected") or
                retired is None and not (decision and status == old))):
        raise ValueError("invalid_workout_interval_transition")
    tables = ("workout_statistic", "workout_event")
    if status == "superseded":
        identity["interval_retired"] = retired or {
            table: [r[0] for r in conn.execute(
                f"SELECT id FROM {table} WHERE workout_id=? AND record_status='superseded'", (row["id"],))]
            for table in tables}
    if overlap:
        identity["overlap_decision"] = decision
    elif decision:
        identity.update(interval_decision=decision, interval_rejected=status == "superseded")
    changed = conn.execute("""UPDATE workout SET record_status=?,apple_identity_json=?
        WHERE id=? AND fingerprint=? AND source_kind=? AND record_status=?
          AND apple_identity_json IS ?""",
        (status, json.dumps(identity), row["id"], row["fingerprint"], row["source_kind"], old, row["apple_identity_json"]))
    if changed.rowcount != 1:
        raise ValueError("stale_workout_interval")
    if old == status:
        return
    for table in tables:
        selection = "WHERE workout_id=? AND record_status=? AND id NOT IN (SELECT value FROM json_each(?))"
        params = (row["id"], old, json.dumps((retired or {}).get(table, [])))
        expected = conn.execute(f"SELECT count(*) FROM {table} {selection}", params).fetchone()[0]
        if expected:
            changed = conn.execute(f"UPDATE {table} SET record_status=? {selection}", (status, *params))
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
    evidence = json.loads(row["metadata_json"] or "{}")
    evidence["$healthzip_observation"] = source
    updated = conn.execute("""UPDATE workout_statistic SET metadata_json=?
        WHERE workout_id=? AND id=? AND metadata_json IS ?""",
        (json.dumps(evidence, ensure_ascii=False), row["workout_id"], row["id"], row["metadata_json"]))
    if updated.rowcount != 1:
        raise ValueError("stale_workout_statistic")
