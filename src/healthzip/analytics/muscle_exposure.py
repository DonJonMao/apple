"""Ledger-verified muscle exposure facts over completed training parent sets."""
from __future__ import annotations

import sqlite3
from collections import defaultdict
from contextlib import closing, nullcontext

from healthzip.knowledge.store import Libraries
from healthzip.science.contracts import Window, canonical_hash, instant
from healthzip.science.semantics import flatten_record
from healthzip.science.strength import completed_work_parent_groups, prepare_strength
from healthzip.training.anatomy import AnatomyReview, verify_exposure_mapping
from healthzip.training.mapping_contract import (
    CONDITION_ALIASES,
    MAPPING_SCHEMA_VERSION,
    is_versioned_mapping,
)
from healthzip.training.ontology import muscle_target_registry
from healthzip.training.service import TrainingService

ALGORITHM_VERSION = "muscle-exposure-1.0.0"
COVERAGE_FIELDS = (
    "eligible_completed_work_parent_sets",
    "approved_mapped_parent_sets",
    "unmapped_parent_sets",
    "condition_unresolved_parent_sets",
    "condition_mismatch_parent_sets",
    "context_only_parent_sets",
    "unknown_role_parent_sets",
    "unmeasurable_completed_work_parent_sets",
    "mapping_conflict_parent_sets",
    "mapping_unresolved_parent_sets",
    "legacy_snapshot_parent_sets",
)
LIMITATIONS = [
    "approved_roles_describe_recorded_training_exposure_only",
    "unmapped_parent_sets_have_no_target_attribution",
    "no_fractional_sets_or_muscle_stimulus_estimate",
]
TARGET_ROLES = ("direct", "indirect", "context_only", "unknown", "not_applicable",
                "condition_pending", "other_target", "unmapped", "unresolved")


def _physical_snapshot(row):
    condition = row.get("condition") or {}
    fields = {alias for aliases in CONDITION_ALIASES.values() for alias in aliases}
    fields.update({"condition_key", "equipment_instance_id", "settings", "settings_confirmed",
                   "load_basis_confirmed", "side", "repetition_semantics"})
    return {
        "exercise_id": row["source_exercise_id"],
        "definition_version": row["source_exercise_definition_version"],
        "condition": {key: condition[key] for key in fields if key in condition},
    }


def _bundle(snapshot):
    if "participations" not in snapshot:
        return [snapshot]
    rows = snapshot["participations"]
    if not isinstance(rows, list) or not rows or any(
        not is_versioned_mapping(row) or "participations" in row for row in rows
    ):
        return None
    ids = [row.get("mapping_id") for row in rows]
    targets = [row["target_id"] for row in rows if isinstance(row.get("target_id"), str)]
    if (any(not isinstance(identity, str) for identity in ids) or len(set(ids)) != len(ids)
            or len(set(targets)) != len(targets)
            or any(row.get("frozen_at") != snapshot.get("frozen_at") for row in rows)):
        return None
    return rows


def _event_time(row):
    return row.get("ended_at") or row.get("started_at")


def _training_observation(row):
    normalized = flatten_record(row)
    # These measured facts come from the set itself. Condition metadata may
    # describe its setup but cannot change the measured endpoint or work role.
    fields = ("session_id", "started_at", "ended_at", "reps", "duration_s", "distance_m",
              "conflicted", "source_training_event_id")
    return {
        **normalized, **{key: row.get(key) for key in fields},
        "set_id": row["set_uuid"], "parent_set_id": row.get("parent_set_uuid"),
        "status": row.get("completion_state"), "role": row.get("set_type"),
        "condition": row.get("condition"), "reviewed_anatomy_snapshot": row.get("reviewed_anatomy_snapshot"),
        "source_exercise_id": row.get("catalog_id") or row.get("exercise_id"),
        "source_exercise_definition_version": row.get("definition_version"),
    }


def _parent_anchor(parent_id, segments, measurable):
    # A parent crossing midnight belongs to a single exposure window.
    root = next((row for row in segments if row["set_id"] == parent_id), None)
    return instant(_event_time(root)) if root else min(
        instant(_event_time(row)) for row in measurable or segments
    )


def _observation(parent, segments, measurable, *, review, evidence, window, registry_effective):
    session_id, parent_id = parent
    record_ids = sorted({"strength_set:" + str(row["set_id"]) for row in segments})
    source_events = sorted({row["source_training_event_id"] for row in segments
                            if row.get("source_training_event_id")})
    row = (measurable or segments)[0]
    observation = {
        "parent_set_id": parent_id, "session_id": session_id,
        "exercise_id": row["source_exercise_id"],
        "exercise_definition_version": row["source_exercise_definition_version"],
        "source_record_ids": record_ids, "source_event_ids": source_events,
        "exposure_at": max(instant(_event_time(item)) for item in segments).isoformat(),
        "parent_anchor_at": _parent_anchor(parent_id, segments, measurable).isoformat(),
        "reason_codes": [], "target_roles": {}, "target_role_details": {}, "mapping_version_bindings": [],
    }
    statuses = set()
    if len(measurable) != len(segments):
        statuses.add("unmeasurable_completed_work_parent_sets")
        observation["reason_codes"].append("completed_work_measurement_missing")
    if not measurable:
        return observation, statuses
    statuses.add("eligible_completed_work_parent_sets")
    snapshots = [item.get("reviewed_anatomy_snapshot") for item in segments]
    if (any(item.get("conflicted") for item in segments) or len(segments) > 1 and (
        len({canonical_hash(_physical_snapshot(item)) for item in segments}) > 1
        or len({canonical_hash(snapshot) for snapshot in snapshots}) > 1
    )):
        observation["reason_codes"].append("parent_set_segment_condition_or_mapping_conflict")
        return observation, statuses | {"mapping_conflict_parent_sets"}
    snapshot = snapshots[0]
    if snapshot is None:
        observation["reason_codes"].append("mapping_not_approved")
        return observation, statuses | {"unmapped_parent_sets"}
    if isinstance(snapshot, dict) and not is_versioned_mapping(snapshot):
        observation["reason_codes"].append("legacy_anatomy_uses_str_05_06")
        return observation, statuses | {"legacy_snapshot_parent_sets", "unmapped_parent_sets"}
    rows = _bundle(snapshot) if isinstance(snapshot, dict) else None
    if rows is None:
        observation["reason_codes"].append("mapping_snapshot_invalid")
        return observation, statuses | {"mapping_unresolved_parent_sets"}
    if any(instant(_event_time(item)) < registry_effective for item in segments):
        observation["reason_codes"].append("muscle_target_registry_not_yet_effective")
        return observation, statuses | {"mapping_unresolved_parent_sets"}

    records = [
        [verify_exposure_mapping(
            review, mapping, condition=item.get("condition"), exercise_id=item["source_exercise_id"],
            definition_version=item["source_exercise_definition_version"],
            event_time=_event_time(item), cutoff_time=window.cutoff_time,
            **evidence,
        ) for item in segments]
        for mapping in rows
    ]
    if any(len({(item["role"], item["reason"]) for item in outcomes}) > 1 for outcomes in records):
        observation["reason_codes"].append("parent_set_segment_mapping_eligibility_conflict")
        observation["target_roles"] = {item["target_id"]: "unresolved"
                                       for outcomes in records for item in outcomes
                                       if item["target_id"] is not None}
        return observation, statuses | {"mapping_conflict_parent_sets"}
    for outcomes in records:
        item = outcomes[0]
        if item["reason"]:
            observation["reason_codes"].append(item["reason"])
        if item["target_id"] is not None:
            observation["target_roles"][item["target_id"]] = item["role"]
            observed_role = item["role"]
            if item["reason"] in {"mapping_condition_missing", "mapping_condition_mismatch"}:
                observed_role = "condition_pending"
            observation["target_role_details"][item["target_id"]] = {
                "role": observed_role, "reason": item["reason"], "reviewed": item["binding"] is not None,
            }
        if item["binding"]:
            observation["mapping_version_bindings"].append(item["binding"])
            statuses.add("approved_mapped_parent_sets")
            if item["binding"]["revoked_after_exposure"]:
                observation["reason_codes"].append("revoked_after_exposure")
        if item["role"] == "context_only":
            statuses.add("context_only_parent_sets")
        if item["role"] == "unknown" and item["binding"]:
            statuses.add("unknown_role_parent_sets")
        if item["role"] == "unresolved":
            statuses.add("mapping_unresolved_parent_sets")
        if item["reason"] == "mapping_condition_missing":
            statuses.add("condition_unresolved_parent_sets")
        if item["reason"] == "mapping_condition_mismatch":
            statuses.add("condition_mismatch_parent_sets")
    return observation, statuses


def parent_participation(row, target_id):
    """Read one eligible parent in the scope of a single target."""
    if target_id in row.get("target_role_details", {}):
        return row["target_role_details"][target_id]["role"]
    if target_id in row.get("target_roles", {}):
        role = row["target_roles"][target_id]
        if role == "unknown" and not any(
            binding["target_id"] == target_id for binding in row.get("mapping_version_bindings", ())
        ):
            return "condition_pending"
        return role
    labels = row.get("coverage_labels", ())
    if "unmapped_parent_sets" in labels:
        return "unmapped"
    if any(binding["target_id"] is not None for binding in row.get("mapping_version_bindings", ())):
        return "other_target"
    return "unresolved"


def _descendants(entities, target_id):
    selected = {target_id}
    pending = [target_id]
    while pending:
        parent_id = pending.pop()
        for entity in entities:
            child_id = entity["target_id"]
            if entity["parent_id"] == parent_id and child_id not in selected:
                selected.add(child_id)
                pending.append(child_id)
    return selected


def _refs(rows):
    bindings = [dict(binding, parent_set_id=row["parent_set_id"], session_id=row["session_id"])
                for row in rows for binding in row["mapping_version_bindings"]]
    return {
        "mapping_version_bindings": bindings,
        "source_record_ids": sorted({identity for row in rows for identity in row["source_record_ids"]}),
        "source_event_ids": sorted(
            {identity for row in rows for identity in row["source_event_ids"]}
            | {binding["review_event_id"] for binding in bindings}
            | {binding["revocation_event_id"] for binding in bindings if binding["revocation_event_id"]}
        ),
    }


def _frequency(rows):
    session_first = {}
    for row in rows:
        session_id = row["session_id"]
        observed = instant(row["exposure_at"])
        session_first[session_id] = min(observed, session_first.get(session_id, observed))
    ordered = sorted(session_first.items(), key=lambda pair: (pair[1], str(pair[0])))
    return len(ordered), max((row["exposure_at"] for row in rows), default=None), [
        {"earlier_session_id": first[0], "later_session_id": second[0],
         "interval_seconds": (second[1] - first[1]).total_seconds()}
        for first, second in zip(ordered, ordered[1:])
    ]


def _add_identity(fact):
    return {**fact, "fact_id": canonical_hash(fact)}


def _profile(common, coverage, observations, target_id, target_ids, scope):
    by_role = defaultdict(list)
    exercises = defaultdict(lambda: defaultdict(list))
    included, reasons, bindings = [], set(), []
    for row in observations:
        roles = {parent_participation(row, key) for key in target_ids if key in row["target_roles"]}
        if not roles:
            continue
        role = next(iter(roles)) if len(roles) == 1 else "unresolved"
        if len(roles) > 1:
            reasons.add("parent_child_participation_role_conflict")
        target_bindings = [binding for binding in row["mapping_version_bindings"]
                           if binding["target_id"] in target_ids]
        bindings.extend(target_bindings)
        item = {**row, "mapping_version_bindings": target_bindings}
        by_role[role].append(item)
        included.append(item)
        reasons.update(row["reason_codes"])
        exercises[(row["exercise_id"], row["exercise_definition_version"])][role].append(row["parent_set_id"])
    direct, indirect = by_role["direct"], by_role["indirect"]
    has_exposure = bool(direct or indirect)
    if not has_exposure:
        reasons.add("no_quantitative_participation" if bindings else "mapping_not_approved")
    direct_sessions, last_direct, direct_intervals = _frequency(direct)
    indirect_sessions, last_indirect, _ = _frequency(indirect)
    return _add_identity({
        **common, "target_id": target_id, "target_scope": scope, "included_target_ids": sorted(target_ids),
        "attribution_basis": "anatomically_attributed_exposure",
        "status": ("partial" if len(direct) + len(indirect) < coverage["eligible_completed_work_parent_sets"]
                   else "available") if has_exposure else "unavailable",
        "direct_count": len(direct) if has_exposure else None,
        "indirect_count": len(indirect) if has_exposure else None,
        **{role + "_parent_set_ids": [row["parent_set_id"] for row in by_role[role]]
           for role in ("direct", "indirect", "context_only", "unknown", "not_applicable", "condition_pending")},
        "target_reviewed_parent_sets": sum(len(by_role[role]) for role in (
            "direct", "indirect", "context_only", "unknown", "not_applicable")),
        "target_role_counts": {role: len(by_role[role]) for role in (
            "direct", "indirect", "context_only", "unknown", "not_applicable", "condition_pending", "unresolved")},
        "target_unresolved_parent_set_ids": [row["parent_set_id"] for row in by_role["unresolved"]],
        "distinct_direct_sessions": direct_sessions if has_exposure else None,
        "distinct_indirect_sessions": indirect_sessions if has_exposure else None,
        "last_direct_exposure_at": last_direct, "last_indirect_exposure_at": last_indirect,
        "inter_direct_exposure_intervals": direct_intervals,
        "exercise_breakdown": [
            {"exercise_id": exercise_id, "exercise_definition_version": definition_version,
             "parent_set_ids_by_role": dict(roles)}
            for (exercise_id, definition_version), roles in exercises.items()
        ],
        "coverage": {**coverage, "scope": "global_completed_work_parent_sets"},
        "reason_codes": sorted(reasons), **_refs(included),
    })


def build_muscle_exposure(repo, *, cutoff_time, window_start, window_end, user_id="local",
                          source_library=None, knowledge_root=None, usage_scope="local_noncommercial",
                          history=None):
    """Build exact and parent-inclusive facts from the user's temporal training replay.

    A report may supply its shared session-complete
    `history_as_of(include_source_events=True)` result.
    Source verification opens the existing SourceLibrary read-only when given a root.
    """
    window = Window(window_start, window_end, cutoff_time)
    cutoff = instant(cutoff_time)
    start, end = instant(window_start), instant(window_end)
    service = TrainingService(repo, user_id=user_id, initialize=False)
    if history is None or any(not row.get("source_training_event_id") for row in history):
        events = service.events_as_of(cutoff_time=cutoff_time, window_start=window_start,
                                      window_end=window_end, _replay_only=True)
        history = service.history_as_of(cutoff_time=cutoff_time, _events=events,
                                        include_source_events=True)
    records = [_training_observation(row) for row in history
               if row.get("user_id") == user_id and not row.get("deleted_at")
               and not row.get("session_deleted_at") and row.get("source_training_event_id")
               and (at := _event_time(row)) and instant(at) <= cutoff]
    groups = {key: (segments, measurable)
              for key, (segments, measurable) in completed_work_parent_groups(records).items()
              if start <= _parent_anchor(key[1], segments, measurable) < end}
    work, _ = prepare_strength(records, {}, work_groups=groups)
    coverage = dict.fromkeys(COVERAGE_FIELDS, 0)
    review = AnatomyReview(service)
    registry = muscle_target_registry()
    registry_effective = instant(registry["effective_from"])
    library = nullcontext(source_library)
    if source_library is None and knowledge_root is not None and any(
        is_versioned_mapping(row.get("reviewed_anatomy_snapshot")) for row in work
    ):
        try:
            library = closing(Libraries(knowledge_root, readonly_sources=True))
        except (OSError, sqlite3.Error):
            pass
    observations, legacy = [], []
    with library as active_library:
        evidence = {"source_library": active_library, "usage_scope": usage_scope, "evidence_checks": {}}
        for parent, (segments, measurable) in groups.items():
            row, counted = _observation(parent, segments, measurable, review=review, evidence=evidence,
                                        window=window, registry_effective=registry_effective)
            for category in counted:
                coverage[category] += 1
            row["coverage_labels"] = sorted(counted)
            observations.append(row)
            if "legacy_snapshot_parent_sets" in counted:
                legacy.append(row)
    assert coverage["eligible_completed_work_parent_sets"] == len(work)
    common = {"algorithm_version": ALGORITHM_VERSION, "target_registry_version": registry["registry_version"],
              "target_registry_effective_from": registry["effective_from"],
              "mapping_schema_version": MAPPING_SCHEMA_VERSION, "window_start": window_start,
              "window_end": window_end, "cutoff_time": cutoff_time, "usage_scope": usage_scope,
              "limitations": list(LIMITATIONS)}
    entities = [r for r in registry["entities"] if r.get("use") != "explicit_training_goal_only"]
    profiles = []
    for entity in entities:
        target_id = entity["target_id"]
        profiles.append(_profile(common, coverage, observations, target_id, {target_id}, "exact"))
        children = _descendants(entities, target_id)
        if len(children) > 1:
            profiles.append(_profile(common, coverage, observations, target_id, children, "parent_inclusive"))
    reasons = {reason for row in observations for reason in row["reason_codes"]}
    available = any(profile["status"] in {"available", "partial"} for profile in profiles)
    if not available:
        reasons.add("insufficient_coverage" if coverage["approved_mapped_parent_sets"] else "mapping_not_approved")
    return _add_identity({
        **common, "status": "available" if available else "unavailable", "profiles": profiles,
        "coverage": coverage, "parent_set_observations": observations, "reason_codes": sorted(reasons),
        "exclusions": [
            {"parent_set_id": row["parent_set_id"], "source_record_ids": row["source_record_ids"],
             "reason_codes": sorted(set(row["reason_codes"]) - {"revoked_after_exposure"})}
            for row in observations if set(row["reason_codes"]) - {"revoked_after_exposure"}
        ],
        "legacy": {"mapping_schema_version": "legacy-v1.4", "metric_ids": ["STR-05", "STR-06"],
                   "parent_set_ids": [row["parent_set_id"] for row in legacy],
                   "source_record_ids": _refs(legacy)["source_record_ids"]},
        **_refs(observations),
    })
