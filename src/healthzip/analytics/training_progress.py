"""The versioned Phase 2 analysis fact shared by calendar reports and analyses."""

import sqlite3
from contextlib import closing, nullcontext

from healthzip.science.contracts import Window, canonical_hash, instant
from healthzip.training.ontology import muscle_target_registry, outcome_domain_registry
from healthzip.training.service import TrainingService

VERSION = "training-longitudinal-profile-1.1.0"


def build_training_longitudinal_profile(
    repo, *, cutoff_time, window_start, window_end, timezone_name="Asia/Shanghai",
    knowledge_root=None, source_filter=(), protocol_reliability=None,
    history=None, training_events=None, sessions=(), strength=(), sleep_strength=None, session_context=None,
    include_goal_index=False, workout_revisions=None,
):
    """Build a bounded as-of fact from the existing private workspace ledgers."""
    from .muscle_exposure import build_muscle_exposure
    from .training_associations import build_body_training_associations
    from .training_performance import build_performance_profiles
    from .workouts import build_activity_profiles

    window = Window(window_start, window_end, cutoff_time, timezone_name)
    service = TrainingService(repo)
    if history is None:
        training_events = service.events_as_of(cutoff_time=cutoff_time, window_start=window_start,
                                               window_end=window_end, _replay_only=True)
        history = service.history_as_of(cutoff_time=cutoff_time, include_incomplete=True,
                                        include_source_events=True, _events=training_events)
        sessions = service.sessions_as_of(cutoff_time=cutoff_time, _events=training_events)
    start, end = instant(window_start), instant(window_end)
    window_rows = [row for row in history
                   if (when := row.get("ended_at") or row.get("started_at") or row.get("session_started_at"))
                   and start <= instant(when) < end]
    scope = {"window_start": window_start, "window_end": window_end, "cutoff_time": cutoff_time}
    exposure = build_muscle_exposure(repo, **scope, knowledge_root=knowledge_root, history=history)
    library = nullcontext()
    if window_rows and knowledge_root is not None:
        from healthzip.knowledge.store import Libraries

        try:
            library = closing(Libraries(knowledge_root, readonly=True))
        except (OSError, sqlite3.Error):
            pass
    with library as source_library:
        if protocol_reliability is None and source_library is not None:
            from healthzip.knowledge.measurement_reliability import available_contracts

            protocol_reliability = available_contracts(source_library, instant(cutoff_time))
        performance = build_performance_profiles(
            service, window_rows, window=window, protocol_reliability=protocol_reliability,
            reference_inventory=history, training_events=training_events, source_library=source_library,
            include_goal_index=include_goal_index,
        )
    activity = build_activity_profiles(repo, **scope, source_filter=source_filter, revisions=workout_revisions)
    if not strength and performance["reference_observations"] and start < min(end, instant(cutoff_time)):
        from healthzip.workflows.multi_period import strength_facts

        observed_end = min(end, instant(cutoff_time)).isoformat()
        bounds = {"start": window_start, "end": window_end, "observed_end": observed_end, "fair_end": observed_end,
                  "timezone": timezone_name}
        strength, _ = strength_facts(window_rows, training_events or (), [bounds], observed_end)
    associations = build_body_training_associations(
        repo, **scope, timezone_name=timezone_name, source_filter=source_filter,
        sessions=sessions, strength=strength, sleep_strength=sleep_strength, session_context=session_context,
        reference_observations=performance["reference_observations"],
        action_profiles=performance["action_performance_profiles"],
        activity_profiles=activity["profiles"], muscle_exposures=exposure["profiles"],
    )
    association_facts = associations["associations"]
    payload = {
        **scope, "timezone": timezone_name, "algorithm_version": VERSION,
        "action_performance_profiles": performance["action_performance_profiles"],
        "ordinary_performance_descriptions": performance["ordinary_descriptions"],
        "user_intent_target_profiles": performance["user_intent_target_profiles"],
        **({"goal_bindings": performance["goal_bindings"]} if include_goal_index else {}),
        "muscle_exposure_profiles": exposure["profiles"],
        "muscle_exposure_status": exposure["status"],
        "muscle_exposure_parent_sets": exposure["parent_set_observations"],
        "legacy_muscle_exposure": exposure.get("legacy"),
        "body_training_associations": association_facts,
        "competing_explanations": associations["competing_explanations"],
        "non_strength_activity_profiles": activity["profiles"],
        "coverage": {"exposure": exposure["coverage"], "performance": performance["coverage"],
                     "activity": activity["coverage"]},
        "missingness": {"mapping": exposure["reason_codes"],
                        "associations": {fact["relationship_id"]: fact["reason_codes"]
                                         for fact in association_facts if fact["reason_codes"]}},
        "exclusions": {"performance": performance["exclusions"], "activity": activity["exclusions"],
                       "exposure": exposure.get("exclusions", [])},
        "source_bindings": {
            "training_records": [{"set_uuid": row["set_uuid"], "revision": row.get("revision"),
                                  "source_event_id": row.get("source_training_event_id"),
                                  "source_event_available_at": row.get("source_training_event_at"),
                                  "available_at": row.get("available_at")} for row in window_rows],
            "workout_revisions": [obs["source_revision_id"] for profile in activity["profiles"]
                                  for obs in profile["observations"]],
            "association_fact_ids": [fact["fact_id"] for fact in association_facts],
        },
        "mapping_versions": exposure["mapping_version_bindings"],
        "target_registry_version": muscle_target_registry()["registry_version"],
        "outcome_domain_versions": performance.get("outcome_domain_versions") or
        [outcome_domain_registry()["registry_version"]],
        "limitations": ["recorded_performance_only", "local_adaptation_not_measured",
                        "observational_associations_only", "no_prescription_or_cross_modality_load"],
        "reason_codes": exposure.get("reason_codes", []),
    }
    return {**payload, "fact_id": canonical_hash(payload)}
