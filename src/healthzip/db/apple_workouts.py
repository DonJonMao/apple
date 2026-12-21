"""Reconcile Apple Workout headers without replacing recorded source revisions."""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from datetime import datetime, timezone
from itertools import groupby
from math import isclose

from healthzip.db import apple_measurements as measures
from healthzip.db.apple_history import (
    _child_identity,
    _entries,
    reconcile_pending_weights,
    semantic_metadata,
    uuid_weight_collisions,
)
from healthzip.db.source_writes import can_observe, update_apple_workout
from healthzip.db.temporal_schema import _revision_triggers, samples_as_of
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
    stable = measures.trusted_id(row)
    if stable:
        return row["logical_key"], stable
    return (
        row["logical_key"],
        row["source_record_id"],
        _entries(row).get("HKMetadataKeySyncIdentifier"),
        measures.physical_identity(row),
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


def _energy_projection(variants, selected, reason):
    chosen = next((entry for entry in variants if entry["key"] == selected), {})
    state = {"variants": variants, "selection": selected, "reason": reason}
    return dict(energy_value=chosen.get("value"), energy_unit=chosen.get("unit"),
                apple_energy_json=json.dumps(state, ensure_ascii=False))


def _write(conn, workout_id, variants, selected, reason):
    update_apple_workout(conn, workout_id, **_energy_projection(variants, selected, reason))


def _same_energy(a, b):
    return a is not None and b is not None and isclose(a, b, rel_tol=1e-14)


def eligible_energy_statistic(workout, kcal, *, whole):
    """Apply the header decision to attached statistics, never to independent samples."""
    state = _state(workout)
    if state.get("reason") == "pending":
        return False
    decision, chosen = measures.statistic_decision(workout)
    if decision == "pending":
        # When exactly the same competing totals appeared on both the header
        # and child ledger, the confirmed header excludes the rejected sum.
        if state.get("reason") != "confirmed" or not whole:
            return False
        variants = state["variants"]
        selected = next(v for v in variants if v["key"] == state["selection"])
        return _same_energy(selected["kcal"], kcal) and all(
            any(_same_energy(child["kcal"], v["kcal"]) for v in variants)
            for child in measures.fields(workout)["active"]["variants"]
        )
    if decision == "confirmed" and (not whole or not _same_energy(kcal, chosen)):
        return False
    if not whole or state.get("reason") != "confirmed":
        return True
    # A workout total and active energy are not generally interchangeable.
    # Do not fabricate an activity measurement from the selected total, or
    # reintroduce a rejected candidate via an identical whole-workout sum.
    return not any(
        v["key"] != state["selection"] and _same_energy(v["kcal"], kcal) for v in state["variants"]
    )


def _observe_variant(conn, original, variant):
    if change := _energy_update(original, variant):
        values, reason = change
        update_apple_workout(conn, original["id"], observed=True, **values)
        return reason


def _energy_update(original, variant):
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
        result = "pending" if reason == "pending" else "equivalent"
        return _energy_projection(variants, selected, reason), result
    variants.append(variant)
    if len(variants) == 1 and variant["kcal"] is not None:
        return _energy_projection(variants, variant["key"], "backfilled"), "backfilled"
    return _energy_projection(variants, None, "pending"), "pending"


def _confident_identity(row):
    if not (row["activity_type"] and row["start_utc"] and row["end_utc"]):
        return False
    if measures.trusted_id(row):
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


def _header(row):
    meta = _metadata(row)
    meta.pop("original_timestamps", None)  # normalized instants are already in logical_key
    return semantic_metadata(meta)


def insert_apple_workout(repo, batch, data):
    if not repo.conn.in_transaction:
        repo.conn.begin_write()
    identity = workout_identity(data)
    records = repo.rows(
        """SELECT * FROM workout WHERE source_kind='apple_zip' AND logical_key=?""",
        (data["logical_key"],),
    )
    # This is a storage key, not an identity decision. Measurements on an
    # identical header still belong together after the interval was retired.
    # Keep partial and complete identifiers on distinct source rows.
    matches = [r for r in records if workout_identity(r) == identity]
    candidates = []
    for row in matches:
        if can_observe(row):
            candidates.append(row)
        elif _header(row) == _header(data) and row["source_version"] == data["source_version"]:
            # Equivalent repacks cannot revive a manually rejected original.
            return row["id"], False, None
    if len(candidates) == 1:
        candidate = candidates[0]
        original = dict(candidate)
        measures.link_ids(repo.conn, original, data, batch)
        change = _observe_variant(repo.conn, original, _variant(data, batch))
        updated = measures.observe_fields(repo.conn, original, data, batch, data["statistics"])
        if updated == "pending" and data["energy_value"] is not None:
            updated = "measurement_updated"
        if updated == "measurement_pending" and change != "pending":
            change = updated
        change = change or updated
        if (
            change == "pending"
            and not _confident_identity(data)
            and not candidate["suspected_duplicate"]
        ):
            # A matching but incomplete physical description is reviewable.
            # Never split it purely because a calorie value changed.
            update_apple_workout(repo.conn, candidate["id"], suspected_duplicate=1)
        if candidate["record_status"] == "active" and "original_timestamps" not in _metadata(original):
            update_apple_workout(repo.conn, original["id"], metadata_json=data["metadata_json"])
        return original["id"], False, change
    if records and (
        not measures.trusted_id(data) or any(not measures.trusted_id(c) for c in records)
    ):
        data = {**data, "suspected_duplicate": 1}
    workout_id, inserted = repo.insert_workout(batch, data)
    if inserted:
        row = repo.one("SELECT * FROM workout WHERE id=?", (workout_id,))
        updated = measures.observe_fields(repo.conn, row, data, batch, data["statistics"])
        raw = _variant(data, batch)
        if raw and raw["kcal"] is None:
            _write(repo.conn, workout_id, [raw], None, "pending")
            return workout_id, True, "pending"
        if updated in ("pending", "measurement_pending"):
            return workout_id, True, updated
    return workout_id, inserted, None


def project_aliases(anchor, peers):
    """Read-only union for aliases of one interval. Never contaminate the raw
    fields of either source if later evidence makes an alias ambiguous.
    """
    merged = dict(anchor)
    state = measures.recorded_fields(anchor)
    for row in peers:
        if row["id"] == anchor["id"]:
            continue
        measures.combine_fields(state, row)
        variants = _state(row).get("variants") or [_variant(row, row["import_batch_id"])]
        for variant in variants:
            if not variant:
                continue
            for entry in (variant, *variant.get("observations", [])):
                if change := _energy_update(merged, {k: v for k, v in entry.items() if k != "observations"}):
                    merged.update(change[0])
    energy = _state(merged)
    evidence = json.loads(anchor["apple_identity_json"] or "{}")
    for name, selection in evidence.get("alias_choices", {}).items():
        group = energy if name == "energy" else state.get(name, {})
        if selection["basis"] == stable_fingerprint(group):
            group.update(reason="confirmed", selection=selection["key"])
    if energy:
        merged.update(_energy_projection(energy["variants"], energy["selection"], energy["reason"]))
    merged.update(measures.projection(state))
    merged["interval_members"] = {r["id"]: (r["record_status"], json.loads(
        r["apple_identity_json"] or "{}").get("interval_retired", {})) for r in peers}
    return merged


def energy_review(row, *, workspace=None, read_only=False):
    """Only expose choices belonging to the supplied (possibly historical) revision."""
    state = _state(row)
    if state.get("reason") != "pending":
        if row["energy_value"] is None:
            return measures.review(row, "active", workspace, read_only or workspace is None)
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
                state, row.get("review_members"),
            ]
        )
    )
    return {"token": token, "variants": state["variants"]}


def resolve_energy(repo, workout_id, token, choice, *, read_only=False):
    return resolve_measurement(repo, workout_id, "energy", token, choice, read_only=read_only)


def resolve_measurement(repo, workout_id, name, token, choice, *, read_only=False):
    if read_only:
        raise ValueError(
            "read_only_energy_review" if name == "energy" else "read_only_measurement_review"
        )
    with repo.transaction(immediate=True) as conn:
        # Read all published peers in the write transaction before checking
        # the target. The original address can now be retired or ambiguous.
        rows = samples_as_of(repo, datetime.now(timezone.utc).isoformat(), "workout", include_revision_ids=True)
        row = next((w for w in rows if w["id"] == workout_id and w["source_kind"] == "apple_zip"), None)
        if name not in ("duration", "distance", "energy"):
            raise ValueError("invalid_measurement")
        if name == "energy":
            review = energy_review(row, workspace=repo.path.resolve()) if row else None
            if review:
                name = review.get("field", name)
        else:
            review = measures.review(row, name, repo.path.resolve(), False) if row else None
        kind = "energy" if name in ("active", "energy") else "measurement"
        if not token or not review or review["token"] != token:
            raise ValueError(f"stale_{kind}_review")
        field = "kcal" if name == "energy" else "normalized"
        if not any(v["key"] == choice and v[field] is not None for v in review["variants"]):
            raise ValueError(f"invalid_{kind}_choice")
        state = measures.fields(row)
        if "interval_members" in row:
            group = _state(row) if name == "energy" else state[name]
            evidence = json.loads(row["apple_identity_json"] or "{}")
            evidence.setdefault("alias_choices", {})[name] = dict(basis=stable_fingerprint(group), key=choice)
            update_apple_workout(conn, workout_id, apple_identity_json=json.dumps(evidence))
        elif name == "energy":
            _write(conn, workout_id, review["variants"], choice, "confirmed")
        else:
            state[name].update(reason="confirmed", selection=choice)
            update_apple_workout(conn, workout_id, **measures.projection(state))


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


def workout_groups(conn):
    rows = conn.execute("""SELECT * FROM workout WHERE source_kind='apple_zip'
             AND record_status='active' AND logical_key IS NOT NULL
             ORDER BY logical_key,id""")
    for _, group in groupby(rows, key=lambda r: r["logical_key"]):
        yield list(group)


def _leaders(members):
    """Only fold identical storage keys. Readers resolve partial identifiers."""
    leaders = {}
    for row in members:
        target = row["id"]
        if _confident_identity(row):
            target = leaders.setdefault(workout_identity(row), target)
        yield row, target


def migration_impact(conn):
    """Preview the actual collision groups on a read-only pre-upgrade connection."""
    workouts = []
    for members in workout_groups(conn):
        groups = defaultdict(list)
        for row, target in _leaders(members):
            groups[target].append(row["id"])
        workouts.extend(ids for ids in groups.values() if len(ids) > 1)
    return {"workout_groups": workouts, "weight_groups": list(uuid_weight_collisions(conn))}


def migrate_apple_workouts(conn):
    """Append corrections atomically for original exports and revision-11 databases."""
    columns = [r[1] for r in conn.execute("PRAGMA table_info(workout)")]
    if "apple_energy_json" not in columns:
        conn.execute("ALTER TABLE workout ADD COLUMN apple_energy_json TEXT")
        _flag_legacy_permutations(conn)
    if "apple_fields_json" not in columns:
        conn.execute("ALTER TABLE workout ADD COLUMN apple_fields_json TEXT")
        conn.execute("ALTER TABLE workout ADD COLUMN apple_identity_json TEXT")
        _revision_triggers(
            conn, "workout", [r[1] for r in conn.execute("PRAGMA table_info(workout)")]
        )
    for members in uuid_weight_collisions(conn):
        conn.executemany(
            "UPDATE health_sample SET record_status='pending_review' WHERE id=?",
            [(i,) for i in members],
        )
    reconcile_pending_weights(conn, independent_only="apple_energy_json" in columns)

    # Retain the first identified row as the parent. Do not infer the order
    # of conflicting versions or rewrite the original revision ledger.
    for members in workout_groups(conn):
        for row, first_id in _leaders(members):
            if not _confident_identity(row) and len(members) > 1 and not row["suspected_duplicate"]:
                conn.execute("UPDATE workout SET suspected_duplicate=1 WHERE id=?", (row["id"],))
            merging = first_id != row["id"]
            if "apple_fields_json" not in columns or merging:
                stats = [
                    dict(r)
                    for r in conn.execute(
                        """SELECT raw_type,statistic_start AS start,
                    statistic_end AS end,sum_value AS sum,unit FROM workout_statistic
                    WHERE workout_id=? AND record_status='active'""",
                        (row["id"],),
                    )
                ]
                target = conn.execute("SELECT * FROM workout WHERE id=?", (first_id,)).fetchone()
                measures.link_ids(conn, target, row, row["import_batch_id"])
                measures.observe_fields(
                    conn, target, row, row["import_batch_id"], stats, legacy=True
                )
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
