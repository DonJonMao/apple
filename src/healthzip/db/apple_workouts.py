"""Reconcile Apple Workout headers without replacing recorded source revisions."""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from itertools import groupby
from math import isclose

from healthzip.db.apple_history import _child_identity, _entries, reconcile_pending_weights
from healthzip.db.temporal_schema import _revision_triggers
from healthzip.normalize import normalize_value, parse_number, stable_fingerprint


def _metadata(row):
    try:
        obj = json.loads(row["metadata_json"] or "{}")
    except (ValueError, TypeError):
        return {}
    return obj if isinstance(obj, dict) else {}


def workout_identity(row):
    # logical_key contains activity, exact start/end, source and device.
    # Keep simultaneous sessions with different identifiers separate. For
    # id-less exports require all available physical measurements to match.
    identifier = row["source_record_id"]
    sync = _entries(row).get("HKMetadataKeySyncIdentifier") if not identifier else None
    return (
        row["logical_key"],
        identifier,
        sync,
        row["duration_seconds"],
        row["distance_value"],
        row["distance_unit"],
    )


def _variant(row, batch):
    value, unit = row["energy_value"], row["energy_unit"]
    raw = _metadata(row).get("totalEnergyBurned")
    if value is None and not raw:
        return None
    if not raw or parse_number(raw) != value:
        raw = str(value)
    kcal, _, _ = normalize_value("HKQuantityTypeIdentifierActiveEnergyBurned", value, unit)
    return {
        "key": stable_fingerprint([raw, unit]),
        "raw": raw,
        "unit": unit,
        "value": value,
        "kcal": kcal if kcal is not None and kcal >= 0 else None,
        "batch": batch,
    }


def _state(row):
    if "apple_energy_json" not in row.keys() or not row["apple_energy_json"]:
        return {}
    return json.loads(row["apple_energy_json"])


def _write(conn, workout_id, variants, selected, reason):
    chosen = next((entry for entry in variants if entry["key"] == selected), {})
    state = {"variants": variants, "selection": selected, "reason": reason}
    conn.execute(
        """UPDATE workout SET energy_value=?,energy_unit=?,apple_energy_json=?
                    WHERE id=? AND record_status='active' AND source_kind='apple_zip'""",
        (
            chosen.get("value"),
            chosen.get("unit"),
            json.dumps(state, ensure_ascii=False),
            workout_id,
        ),
    )


def _observe(conn, original, arrival, batch):
    variant = _variant(arrival, batch)
    if not variant:
        return
    state = _state(original)
    variants = state.get("variants")
    if not variants:
        first = _variant(original, original["import_batch_id"])
        variants = [first] if first else []
    for entry in variants:
        if entry["key"] == variant["key"]:
            return
        if (
            entry["kcal"] is not None
            and variant["kcal"] is not None
            and isclose(variant["kcal"], entry["kcal"], rel_tol=1e-14)
        ):
            return
    variants.append(variant)
    if len(variants) == 1:
        _write(conn, original["id"], variants, variant["key"], "backfilled")
        return "backfilled"
    else:
        # Neither arrival order nor an overlapping WorkoutStatistics total
        # can decide between disagreeing versions of the same header.
        _write(conn, original["id"], variants, None, "pending")
        return "pending"


def insert_apple_workout(repo, batch, data):
    if not repo.conn.in_transaction:
        repo.conn.execute("BEGIN IMMEDIATE")
    identity = workout_identity(data)
    candidates = repo.rows(
        """SELECT * FROM workout WHERE source_kind='apple_zip'
                             AND logical_key=? AND record_status='active'""",
        (data["logical_key"],),
    )
    for candidate in candidates:
        if identity != workout_identity(candidate):
            continue
        if not (
            data["start_utc"]
            and data["end_utc"]
            and data["activity_type"]
            and (data["source_name"] or data["source_record_id"])
        ):
            if not (
                candidate["energy_value"] == data["energy_value"]
                and candidate["energy_unit"] == data["energy_unit"]
            ):
                continue
        original = dict(candidate)
        change = _observe(repo.conn, original, data, batch)
        if "original_timestamps" not in _metadata(original):
            repo.conn.execute(
                "UPDATE workout SET metadata_json=? WHERE id=?",
                (data["metadata_json"], original["id"]),
            )
        return original["id"], False, change
    workout_id, inserted = repo.insert_workout(batch, data)
    return workout_id, inserted, None


def energy_review(row):
    """Only expose choices belonging to the supplied (possibly historical) revision."""
    state = _state(row)
    if state.get("reason") != "pending":
        return None
    token = stable_fingerprint([row["id"], row["fingerprint"], state])
    return {"token": token, "variants": state["variants"]}


def resolve_energy(repo, workout_id, token, choice):
    with repo.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = repo.one(
            """SELECT * FROM workout WHERE id=? AND source_kind='apple_zip'
                      AND record_status='active'""",
            (workout_id,),
        )
        review = energy_review(dict(row)) if row else None
        if not review or review["token"] != token:
            raise ValueError("stale_energy_review")
        if not any(v["key"] == choice and v["kcal"] is not None for v in review["variants"]):
            raise ValueError("invalid_energy_choice")
        _write(conn, workout_id, review["variants"], choice, "confirmed")


def _merge_children(conn, old, target):
    for table in ("workout_event", "workout_statistic"):
        sql = f"SELECT * FROM {table} WHERE workout_id=? AND record_status='active'"
        present = Counter(_child_identity(table, row) for row in conn.execute(sql, (target,)))
        for row in conn.execute(sql, (old,)).fetchall():
            identity = _child_identity(table, row)
            if present[identity] > 0:
                present[identity] -= 1
                conn.execute(
                    f"UPDATE {table} SET record_status='superseded' WHERE id=?", (row["id"],)
                )
            else:
                conn.execute(f"UPDATE {table} SET workout_id=? WHERE id=?", (target, row["id"]))


def _flag_legacy_permutations(conn):
    # 4.24 tracked duplicate occurrences within each exact ordering, but
    # provided no batch ID to decide whether permutations were additional
    # occurrences. Retain the largest proven multiplicity and archive excess.
    for table in ("workout_event", "workout_statistic"):
        children = conn.execute(f"""SELECT c.* FROM {table} c JOIN workout w ON c.workout_id=w.id
                  WHERE w.source_kind='apple_zip' AND c.record_status='active'
                  AND c.metadata_json LIKE '%MetadataEntry%' ORDER BY c.workout_id,c.id""")
        for _, group in groupby(children, key=lambda row: row["workout_id"]):
            sequences = defaultdict(lambda: defaultdict(list))
            for child in group:
                entries = _metadata(child).get("MetadataEntry")
                if isinstance(entries, list) and len(entries) > 1:
                    sequences[_child_identity(table, child)][stable_fingerprint(entries)].append(
                        child["id"]
                    )
            for variants in sequences.values():
                if len(variants) > 1:
                    keep = max(variants, key=lambda key: len(variants[key]))
                    conn.executemany(
                        f"UPDATE {table} SET record_status='legacy_duplicate_unverified' WHERE id=?",
                        [
                            (identity,)
                            for key, ids in variants.items()
                            if key != keep
                            for identity in ids
                        ],
                    )


def migrate_apple_workouts(conn):
    """Add review state to future workout revisions only. Never rewrite prior ledger entries."""
    columns = [r[1] for r in conn.execute("PRAGMA table_info(workout)")]
    if "apple_energy_json" in columns:
        return
    conn.execute("ALTER TABLE workout ADD COLUMN apple_energy_json TEXT")
    _revision_triggers(conn, "workout", [*columns, "apple_energy_json"])
    reconcile_pending_weights(conn)
    _flag_legacy_permutations(conn)
    # Legacy exact-ID collisions can be repaired without merging two
    # independently identified activities. Do not guess for ambiguous old rows.
    leaders = {}
    for row in conn.execute("""SELECT * FROM workout WHERE source_kind='apple_zip'
             AND record_status='active' AND logical_key IS NOT NULL AND source_record_id <> ''
             AND start_utc IS NOT NULL AND end_utc IS NOT NULL ORDER BY id"""):
        identity = workout_identity(row)
        first_id = leaders.setdefault(identity, row["id"])
        if first_id != row["id"]:
            first = dict(conn.execute("SELECT * FROM workout WHERE id=?", (first_id,)).fetchone())
            _observe(conn, first, row, row["import_batch_id"])
            _merge_children(conn, row["id"], first_id)
            conn.execute("UPDATE workout SET record_status='superseded' WHERE id=?", (row["id"],))
        # 4.24 could update the raw unit but leave the original header
        # unchanged. Preserve both readings, with unknown second batch.
        meta = _metadata(row)
        if (
            meta.get("totalEnergyBurnedUnit")
            and meta["totalEnergyBurnedUnit"] != row["energy_unit"]
            and parse_number(meta.get("totalEnergyBurned")) == row["energy_value"]
        ):
            first = dict(conn.execute("SELECT * FROM workout WHERE id=?", (first_id,)).fetchone())
            _observe(conn, first, {**dict(row), "energy_unit": meta["totalEnergyBurnedUnit"]}, None)
