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
    entries = _entries(row)
    version = entries.get("HKMetadataKeySyncVersion")
    return {
        "key": stable_fingerprint([raw, unit]),
        "version": version
        if row["source_record_id"] or entries.get("HKMetadataKeySyncIdentifier")
        else None,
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


def _same_energy(a, b):
    return a is not None and b is not None and isclose(a, b, rel_tol=1e-14)


def eligible_energy_statistic(workout, kcal, *, whole):
    """Apply the header decision to attached statistics, never to independent samples."""
    state = _state(workout)
    if state.get("reason") == "pending":
        return False
    if not whole or state.get("reason") != "confirmed":
        return True
    # A workout total and active energy are not generally interchangeable.
    # Do not fabricate an activity measurement from the selected total, or
    # reintroduce a rejected candidate via an identical whole-workout sum.
    return not any(
        v["key"] != state["selection"] and _same_energy(v["kcal"], kcal) for v in state["variants"]
    )


def _observe(conn, original, arrival, batch):
    return _observe_variant(conn, original, _variant(arrival, batch))


def _observe_variant(conn, original, variant):
    if not variant:
        return
    state = _state(original)
    variants = state.get("variants")
    if not variants:
        first = _variant(original, original["import_batch_id"])
        variants = [first] if first else []
    for entry in variants:
        if entry["key"] != variant["key"] and not _same_energy(entry["kcal"], variant["kcal"]):
            continue
        # A measurement may have several source spellings or explicit sync
        # versions. Preserve them under a single choice, with no arrival-order
        # preference. A newly versioned rejected value needs renewed consent.
        seen = [entry, *entry.get("observations", [])]
        version = variant.get("version")
        if any(v["key"] == variant["key"] and v.get("version") == version for v in seen):
            return
        selected = state.get("selection", entry["key"])
        reason = state.get("reason", "recorded")
        if (
            reason == "confirmed"
            and selected != entry["key"]
            and version
            and not any(v.get("version") == version for v in seen)
        ):
            reason, selected = "pending", None
        entry.setdefault("observations", []).append(variant)
        _write(conn, original["id"], variants, selected, reason)
        return "pending" if reason == "pending" else "equivalent"
    variants.append(variant)
    if len(variants) == 1 and variant["kcal"] is not None:
        _write(conn, original["id"], variants, variant["key"], "backfilled")
        return "backfilled"
    _write(conn, original["id"], variants, None, "pending")
    return "pending"


def _confident_identity(row):
    if not (row["activity_type"] and row["start_utc"] and row["end_utc"]):
        return False
    if row["source_record_id"]:
        return True
    # A sync identifier is scoped to the originating source. Without either
    # identifier, require device evidence and an actual matching duration.
    return bool(
        row["source_name"]
        and (
            _entries(row).get("HKMetadataKeySyncIdentifier")
            or (row["device"] and (row["duration_seconds"] or 0) > 0)
        )
    )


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
        original = dict(candidate)
        change = _observe(repo.conn, original, data, batch)
        if (
            change == "pending"
            and not _confident_identity(data)
            and not candidate["suspected_duplicate"]
        ):
            # A matching but incomplete physical description is reviewable.
            # Never split it purely because a calorie value changed.
            repo.conn.execute(
                "UPDATE workout SET suspected_duplicate=1 WHERE id=?", (candidate["id"],)
            )
        if "original_timestamps" not in _metadata(original):
            repo.conn.execute(
                "UPDATE workout SET metadata_json=? WHERE id=?",
                (data["metadata_json"], original["id"]),
            )
        return original["id"], False, change
    workout_id, inserted = repo.insert_workout(batch, data)
    if inserted:
        raw = _variant(data, batch)
        if raw and raw["kcal"] is None:
            _write(repo.conn, workout_id, [raw], None, "pending")
            return workout_id, True, "pending"
    return workout_id, inserted, None


def energy_review(row, *, workspace=None, read_only=False):
    """Only expose choices belonging to the supplied (possibly historical) revision."""
    state = _state(row)
    if state.get("reason") != "pending":
        return None
    token = (
        None
        if read_only
        else stable_fingerprint(
            [
                str(workspace),
                row["id"],
                row["fingerprint"],
                row["source_revision_id"] if "source_revision_id" in row.keys() else None,
                state,
            ]
        )
    )
    return {"token": token, "variants": state["variants"]}


def resolve_energy(repo, workout_id, token, choice, *, read_only=False):
    if read_only:
        raise ValueError("read_only_energy_review")
    with repo.transaction() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = repo.one(
            """SELECT w.*, (SELECT max(revision_id) FROM source_revision
                       WHERE table_name='workout' AND record_id=w.id) AS source_revision_id
                   FROM workout w WHERE id=? AND source_kind='apple_zip'
                      AND record_status='active'""",
            (workout_id,),
        )
        review = energy_review(dict(row), workspace=repo.path.resolve()) if row else None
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


def _legacy_variants(conn, row):
    """Recover only source facts which were actually retained by an older reader."""
    state = _state(row)
    if state:
        for entry in state["variants"]:
            yield {k: v for k, v in entry.items() if k != "observations"}
            yield from entry.get("observations", [])
        return
    first = _variant(row, row["import_batch_id"])
    if not first:
        return
    yield first
    # 4.24 could update the raw unit in metadata but keep the first numeric
    # column and unit. Even a later return to the first spelling must not hide
    # the intervening evidence. The overwritten batch is unknowable.
    for (payload,) in conn.execute(
        """SELECT payload_json FROM source_revision
           WHERE table_name='workout' AND record_id=? ORDER BY revision_id""",
        (row["id"],),
    ):
        old = json.loads(payload)
        if (
            not {
                "metadata_json",
                "source_record_id",
                "logical_key",
                "energy_value",
                "duration_seconds",
                "distance_unit",
                "distance_value",
            }
            <= old.keys()
        ):
            continue
        meta = _metadata(old)
        if (
            "totalEnergyBurnedUnit" in meta
            and meta["totalEnergyBurnedUnit"] != row["energy_unit"]
            and parse_number(meta.get("totalEnergyBurned")) == row["energy_value"]
            and (meta.get("uuid") or meta.get("id")) == row["source_record_id"]
            and workout_identity(old) == workout_identity(row)
        ):
            yield _variant({**old, "energy_unit": meta["totalEnergyBurnedUnit"]}, None)


def migrate_apple_workouts(conn):
    """Append corrections atomically for original exports and revision-11 databases."""
    columns = [r[1] for r in conn.execute("PRAGMA table_info(workout)")]
    if "apple_energy_json" not in columns:
        conn.execute("ALTER TABLE workout ADD COLUMN apple_energy_json TEXT")
        _revision_triggers(conn, "workout", [*columns, "apple_energy_json"])
        _flag_legacy_permutations(conn)
    reconcile_pending_weights(conn, independent_only="apple_energy_json" in columns)

    # Group by the indexed logical key, then compare stable IDs, duration
    # and distance. Do not archive an unidentified, ambiguous legacy session.
    rows = conn.execute("""SELECT * FROM workout WHERE source_kind='apple_zip'
             AND record_status='active' AND logical_key IS NOT NULL
             ORDER BY logical_key,id""")
    for _, group in groupby(rows, key=lambda r: r["logical_key"]):
        members = list(group)
        leaders = {}
        for row in members:
            first_id = row["id"]
            if _confident_identity(row):
                first_id = leaders.setdefault(workout_identity(row), row["id"])
            elif len(members) > 1 and not row["suspected_duplicate"]:
                conn.execute("UPDATE workout SET suspected_duplicate=1 WHERE id=?", (row["id"],))
            merging = first_id != row["id"]
            state = _state(row)
            if not merging and state.get("reason") in ("confirmed", "pending"):
                continue
            # Materialize the few versions of one row before appending
            # revisions; never iterate over our own freshly appended facts.
            variants = list(_legacy_variants(conn, row))
            if not merging and variants:
                initial = variants.pop(0)
                if initial and initial["kcal"] is None:
                    _write(conn, first_id, [initial], None, "pending")
            for variant in variants:
                current = dict(
                    conn.execute("SELECT * FROM workout WHERE id=?", (first_id,)).fetchone()
                )
                _observe_variant(conn, current, variant)
            if merging:
                _merge_children(conn, row["id"], first_id)
                conn.execute(
                    "UPDATE workout SET record_status='superseded' WHERE id=?", (row["id"],)
                )
