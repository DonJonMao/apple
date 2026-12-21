"""Source measurements belonging to one Apple workout, kept apart from its identity.

The raw XML spelling and version identify an observation. Exact decimal unit
conversion identifies a choice. Only the projection used by SQLite is REAL.
"""

from __future__ import annotations

import json
from collections import defaultdict
from decimal import Decimal, DecimalException, localcontext

from healthzip.db.apple_history import _entries
from healthzip.db.source_writes import update_apple_workout
from healthzip.normalize import (
    normalize_value,
    parse_apple_datetime,
    parse_number,
    stable_fingerprint,
)

ACTIVE_ENERGY = "HKQuantityTypeIdentifierActiveEnergyBurned"
_SCALES = {
    "distance": {
        "km": "1000",
        "kilometer": "1000",
        "kilometre": "1000",
        "m": "1",
        "meter": "1",
        "metre": "1",
        "cm": "0.01",
        "mi": "1609.344",
        "ft": "0.3048",
        "yd": "0.9144",
    },
    "duration": {
        "min": "60",
        "minutes": "60",
        "minute": "60",
        "mins": "60",
        "s": "1",
        "sec": "1",
        "seconds": "1",
        "second": "1",
        "h": "3600",
        "hr": "3600",
        "hour": "3600",
        "hours": "3600",
    },
}


def _decimal(raw, scale):
    if parse_number(raw) is None or not scale:
        return None
    try:
        with localcontext() as ctx:
            ctx.prec = len(str(raw)) + len(scale)
            number = Decimal(str(raw)) * Decimal(scale)
            if number < 0 or parse_number(number) is None or (number and not float(number)):
                return None
            return str(number.normalize()) if number else "0"
    except DecimalException:
        return None


def dimensions(meta):
    distance = _decimal(
        meta.get("totalDistance"),
        _SCALES["distance"].get((meta.get("totalDistanceUnit") or "").strip().lower()),
    )
    duration = _decimal(
        meta.get("duration"),
        _SCALES["duration"].get((meta.get("durationUnit") or "min").strip().lower()),
    )
    return distance, duration


def trusted_id(row):
    if not (
        (row["source_name"] or "").strip()
        and row["activity_type"]
        and row["start_utc"]
        and row["end_utc"]
    ):
        return None
    if "apple_identity_json" in row.keys() and row["apple_identity_json"]:
        if ids := json.loads(row["apple_identity_json"]).get("ids"):
            return tuple(ids)
    identifier = (row["source_record_id"] or "").strip() or None
    sync = _entries(row).get("HKMetadataKeySyncIdentifier") or None
    return (identifier, sync) if identifier or sync else None


def compatible(a, b):
    """At least one common identifier, with no contrary identifier."""
    return bool(
        a
        and b
        and any(x and x == y for x, y in zip(a, b))
        and not any(x and y and x != y for x, y in zip(a, b))
    )


def identity_groups(rows):
    """A partial identifier may extend one complete pair, never join two pairs."""
    pairs = {pair for r in rows if (pair := trusted_id(r)) and all(pair)}
    groups = defaultdict(list)
    for row in rows:
        pair = trusted_id(row)
        if pair and not all(pair):
            options = [p for p in pairs if compatible(pair, p)]
            if len(options) > 1:
                yield [row], "ambiguous_workout_identifier"
                continue
            if options:
                pair = options[0]
        groups[pair].append(row)
    for pair, members in groups.items():
        if not pair and len({r["logical_key"] for r in members}) == 1:
            # A record without a source cannot authorize a merge of measurements.
            for row in members:
                yield [row], None
        else:
            yield members, None


def link_ids(conn, row, incoming, batch):
    prior, current = trusted_id(row), trusted_id(incoming)
    if compatible(prior, current):
        merged = tuple(a or b for a, b in zip(prior, current))
        saved = json.loads(row["apple_identity_json"] or "{}")
        linked = dict(saved)
        if prior != merged:
            linked["batch"] = batch
        if row["logical_key"] == incoming["logical_key"]:
            # Version evidence belongs to this interval, independently of
            # calories, duration, distance or the presence of child data.
            key = "HKMetadataKeySyncVersion"
            version = _entries(incoming).get(key)
            versions = saved.get("versions", [])
            if version != _entries(row).get(key) and all(v["value"] != version for v in versions):
                linked["versions"] = [*versions, {"value": version, "batch": batch, "ids": current}]
        if linked != saved:
            update_apple_workout(conn, row["id"], observed=True,
                                 apple_identity_json=json.dumps(dict(linked, ids=merged)))


def _raw_dimensions(row):
    try:
        meta = json.loads(row["metadata_json"] or "{}")
    except (ValueError, TypeError):
        meta = {}
    if not isinstance(meta, dict):
        meta = {}
    dist, duration = dimensions(meta)
    if "totalDistance" not in meta and row["distance_value"] is not None:
        meta.update(
            totalDistance=str(row["distance_value"]), totalDistanceUnit=row["distance_unit"]
        )
        dist = dimensions(meta)[0]
    if "duration" not in meta and row["duration_seconds"] is not None:
        meta.update(duration=str(row["duration_seconds"]), durationUnit="s")
        duration = dimensions(meta)[1]
    return {
        "distance": (meta.get("totalDistance"), meta.get("totalDistanceUnit"), dist),
        "duration": (meta.get("duration"), meta.get("durationUnit", "min"), duration),
    }


def physical_identity(row):
    # Missing and unrecognized values are not interchangeable.
    return tuple(
        norm if norm is not None else (raw, unit)
        for raw, unit, norm in _raw_dimensions(row).values()
    )


def fields(row):
    if "apple_fields_json" in row.keys() and row["apple_fields_json"]:
        return json.loads(row["apple_fields_json"])
    return {}


def _add(state, name, raw, unit, exact, version, batch):
    if raw is None or raw == "":
        return
    key = stable_fingerprint([name, exact] if exact is not None else [name, raw, unit])
    group = state.setdefault(name, {"variants": [], "reason": "recorded", "selection": key})
    variants = group["variants"]
    variant = next((v for v in variants if v["key"] == key), None)
    observation = {"raw": str(raw), "unit": unit, "version": version, "batch": batch}
    if variant is None:
        variant = {**observation, "key": key, "normalized": exact, "value": parse_number(raw)}
        if name == "active":
            variant["kcal"] = (
                normalize_value(ACTIVE_ENERGY, raw, unit)[0] if exact is not None else None
            )
        variants.append(variant)
        if len(variants) > 1 or exact is None:
            group.update(reason="pending", selection=None)
        return
    seen = [variant, *variant.get("observations", [])]
    if any(all(v[k] == observation[k] for k in ("raw", "unit", "version")) for v in seen):
        return
    if (
        group["reason"] == "confirmed"
        and key != group["selection"]
        and version
        and all(v["version"] != version for v in seen)
    ):
        group.update(reason="pending", selection=None)
    variant.setdefault("observations", []).append(observation)


def _selected(state, name):
    group = state.get(name, {})
    return next((v for v in group.get("variants", []) if v["key"] == group["selection"]), {})


def projection(state):
    distance = parse_number(_selected(state, "distance").get("normalized"))
    duration = parse_number(_selected(state, "duration").get("normalized"))
    return dict(apple_fields_json=json.dumps(state, ensure_ascii=False), duration_seconds=duration,
                distance_value=distance, distance_unit="m" if distance is not None else None)


def recorded_fields(row):
    state = fields(row)
    if not state:
        version = _entries(row).get("HKMetadataKeySyncVersion") if trusted_id(row) else None
        for name, (raw, unit, exact) in _raw_dimensions(row).items():
            _add(state, name, raw, unit, exact, version, row["import_batch_id"])
    return state


def combine_fields(state, row):
    for name, group in recorded_fields(row).items():
        for variant in group["variants"]:
            for v in (variant, *variant.get("observations", [])):
                _add(state, name, v["raw"], v["unit"], variant["normalized"], v["version"], v["batch"])


def observe_fields(conn, row, arrival, batch, statistics, *, legacy=False):
    """Attach source variants, including conflicts within just one export.

    Legacy child rows have neither a batch nor a version. Do not attribute
    them to the parent header's original batch during an upgrade.
    """
    state = recorded_fields(row)
    version = _entries(arrival).get("HKMetadataKeySyncVersion") if trusted_id(arrival) else None
    for name, (raw, unit, exact) in _raw_dimensions(arrival).items():
        _add(state, name, raw, unit, exact, version, batch)
    for stat in statistics:
        if (
            stat["raw_type"] != ACTIVE_ENERGY
            or not arrival["start_utc"]
            or not arrival["end_utc"]
            or parse_apple_datetime(stat["start"])[0] != arrival["start_utc"]
            or parse_apple_datetime(stat["end"])[0] != arrival["end_utc"]
        ):
            continue
        raw, unit = stat.get("raw_sum", stat["sum"]), stat["unit"]
        # Compare exact kJ equivalents. Display and project in kcal.
        scale = {"kcal": "4.184", "kj": "1", "kilojoule": "1", "kilojoules": "1"}.get(
            (unit or "").strip().lower()
        )
        _add(
            state,
            "active",
            raw,
            unit,
            _decimal(raw, scale),
            None if legacy else version,
            None if legacy else batch,
        )
    if state == fields(row):
        return None
    # The initial header already stores raw values, units and versions.
    # Avoid an extra ledger revision until new evidence actually arrives.
    if (
        not fields(row)
        and "active" not in state
        and all(
            v["reason"] == "recorded" and not v["variants"][0].get("observations")
            for v in state.values()
        )
        and ("distance" in state) == (row["distance_value"] is not None)
        and ("duration" in state) == (row["duration_seconds"] is not None)
        and parse_number(_selected(state, "duration").get("normalized")) == row["duration_seconds"]
        and parse_number(_selected(state, "distance").get("normalized")) == row["distance_value"]
        and (row["distance_value"] is None or row["distance_unit"] == "m")
    ):
        return None
    update_apple_workout(conn, row["id"], observed=True, **projection(state))
    if state.get("active", {}).get("reason") == "pending" and row["energy_value"] is None:
        return "pending"
    if any(v["reason"] == "pending" for k, v in state.items() if k != "active"):
        return "measurement_pending"
    return "measurement_updated"


def review(row, name, workspace, read_only):
    group = fields(row).get(name)
    if not group or group["reason"] != "pending":
        return None
    token = None
    if not read_only and trusted_id(row):
        token = stable_fingerprint(
            [str(workspace), row["id"], row["fingerprint"], row["source_revision_id"], name, group,
             row.get("review_members")]
        )
    return {"token": token, "field": name, "variants": group["variants"]}


def reviews(row, workspace, read_only=False):
    return [
        r for name in ("distance", "duration") if (r := review(row, name, workspace, read_only))
    ]


def statistic_decision(row):
    state = fields(row)
    return state.get("active", {}).get("reason"), _selected(state, "active").get("kcal")
