"""Private goal readers borrow only report-owned, nontransactional replays."""

import json
import sqlite3
from contextlib import closing, nullcontext
from copy import deepcopy
from unittest.mock import patch

import pytest

from healthzip.analytics.training_performance import build_performance_profiles
from healthzip.analytics.training_progress import build_training_longitudinal_profile
from healthzip.db.repository import Repository
from healthzip.science.contracts import canonical_hash
from healthzip.training import service as module
from healthzip.training.history_candidates import register_history_functions
from healthzip.training.semantics import TrainingError, timestamp
from healthzip.training.service import TrainingService, report_event_reads
from tests.integration.test_v171_phase2_performance import TARGET, TARGET_B, WINDOW, selection
from tests.integration.test_v171_phase2_performance import temporal_workbench as temporal_workbench
from tests.synthetic_arrival import fixture_sql


def move(monkeypatch, at):
    monkeypatch.setattr(module, "timestamp", lambda value=None: timestamp(value) if value is not None else at)


def inputs(service):
    events = service.events_as_of(cutoff_time=WINDOW.cutoff_time, window_start=WINDOW.start,
                                  window_end=WINDOW.end, _replay_only=True, _share_report_readonly=True)
    history = service.history_as_of(cutoff_time=WINDOW.cutoff_time, include_incomplete=True,
                                    include_source_events=True, _events=events)
    return events, history


@pytest.mark.parametrize("scoped", [False, True])
@pytest.mark.parametrize("readonly", [False, True])
def test_only_explicit_report_owned_goal_reads_skip_the_final_copy(temporal_workbench, scoped, readonly):
    service, make, _ = temporal_workbench
    recorded = make("2026-11-02", 8)
    events, _ = inputs(service)
    expected = service.session_as_of(recorded["session_id"], cutoff_time=WINDOW.cutoff_time, _events=events)
    before = canonical_hash(events)
    with report_event_reads(service.repo) if scoped else nullcontext():
        with patch.object(module, "isolated_copy", wraps=module.isolated_copy) as copy:
            actual = service.session_as_of(recorded["session_id"], cutoff_time=WINDOW.cutoff_time,
                                           _events=events, _share_report_readonly=readonly)
        assert actual == expected
        assert copy.call_count == int(scoped and not readonly)
    assert canonical_hash(events) == before


def test_default_output_mutation_does_not_poison_borrowed_or_later_public_replays(temporal_workbench):
    service, make, _ = temporal_workbench
    recorded = make("2026-11-02", 8, goals={"muscle_target_ids": [TARGET],
                                           "outcome_selection": selection("hypertrophy", 1)})
    with report_event_reads(service.repo):
        events, _ = inputs(service)
        before = canonical_hash(events)
        expected = service.session_as_of(recorded["session_id"], cutoff_time=WINDOW.cutoff_time, _events=events)
        exposed = service.session_as_of(recorded["session_id"], cutoff_time=WINDOW.cutoff_time, _events=events)
        exposed["sets"][0]["reps"] = 999
        exposed["exercises"][0]["condition"]["settings"] = {"caller": ["changed"]}
        exposed["plan_snapshot"]["session_goals"]["muscle_target_ids"].append("caller")
        for readonly in (True, False):
            later = service.session_as_of(recorded["session_id"], cutoff_time=WINDOW.cutoff_time,
                                          _events=events, _share_report_readonly=readonly)
            assert later == expected
        assert canonical_hash(events) == before


def test_transaction_and_savepoint_retain_copies_and_read_exact_rolled_back_rows(temporal_workbench):
    service, make, _ = temporal_workbench
    recorded = make("2026-11-02", 8)
    with report_event_reads(service.repo):
        initial = service.session_as_of(recorded["session_id"], cutoff_time=WINDOW.cutoff_time,
                                        _share_report_readonly=True)
        event = service.conn.execute("SELECT event_id,after_json FROM training_event WHERE entity_type='set' "
                                     "AND action='edit_set' ORDER BY rowid DESC LIMIT 1").fetchone()
        service.conn.execute("BEGIN")
        try:
            service.conn.execute("SAVEPOINT changed")
            after = {**json.loads(event["after_json"]), "reps": 29}
            service.conn.execute("UPDATE training_event SET after_json=? WHERE event_id=?",
                                 (json.dumps(after), event["event_id"]))
            with patch.object(module, "isolated_copy", wraps=module.isolated_copy) as copy:
                changed = service.session_as_of(recorded["session_id"], cutoff_time=WINDOW.cutoff_time,
                                                _share_report_readonly=True)
            assert copy.call_count == 1
            assert changed["sets"][0]["reps"] == 29
            changed["sets"][0]["reps"] = 999
            assert service.session_as_of(recorded["session_id"], cutoff_time=WINDOW.cutoff_time,
                                         _share_report_readonly=True)["sets"][0]["reps"] == 29
            changes = service.conn.total_changes
            service.conn.execute("ROLLBACK TO changed")
            assert service.conn.total_changes == changes
            assert service.session_as_of(recorded["session_id"], cutoff_time=WINDOW.cutoff_time,
                                         _share_report_readonly=True) == initial
            service.conn.execute("RELEASE changed")
        finally:
            service.conn.rollback()
        assert service.session_as_of(recorded["session_id"], cutoff_time=WINDOW.cutoff_time,
                                     _share_report_readonly=True) == initial


@pytest.mark.parametrize("external", [False, True])
def test_same_event_id_revision_is_visible_without_a_new_session_cache(temporal_workbench, external):
    service, make, _ = temporal_workbench
    recorded = make("2026-11-02", 8)
    with report_event_reads(service.repo):
        assert service.session_as_of(recorded["session_id"], cutoff_time=WINDOW.cutoff_time,
                                     _share_report_readonly=True)["sets"][0]["reps"] == 8
        writer = sqlite3.connect(service.repo.path) if external else service.conn
        if external:
            register_history_functions(writer)
        try:
            event = writer.execute("SELECT event_id,after_json FROM training_event WHERE entity_type='set' "
                                    "AND action='edit_set' ORDER BY rowid DESC LIMIT 1").fetchone()
            after = {**json.loads(event[1]), "reps": 17}
            with writer:
                writer.execute("UPDATE training_event SET after_json=? WHERE event_id=?", (json.dumps(after), event[0]))
        finally:
            if external:
                writer.close()
        refreshed = service.session_as_of(recorded["session_id"], cutoff_time=WINDOW.cutoff_time,
                                          _share_report_readonly=True)
        assert refreshed["sets"][0]["reps"] == 17


def test_scope_user_workspace_and_microsecond_cutoff_remain_independent(temporal_workbench, tmp_path):
    service, make, _ = temporal_workbench
    recorded = make("2026-11-02", 8)
    fixture_sql(service.conn, "UPDATE training_event SET recorded_at='2026-11-02T02:00:00.000001+00:00'")
    service.conn.commit()
    early, late = "2026-11-02T02:00:00+00:00", "2026-11-02T02:00:00.000001+00:00"
    foreign = TrainingService(service.repo, user_id="synthetic-foreign")
    with closing(Repository(tmp_path / "different-workspace.sqlite3")) as repo:
        other = TrainingService(repo, user_id=service.user_id)
        with report_event_reads(service.repo):
            for target in (service, foreign, other):
                with pytest.raises(TrainingError):
                    target.session_as_of(recorded["session_id"], cutoff_time=early, _share_report_readonly=True)
            expected = service.session_as_of(recorded["session_id"], cutoff_time=late)
            assert service.session_as_of(recorded["session_id"], cutoff_time=late,
                                         _share_report_readonly=True) == expected
            for target in (foreign, other):
                with pytest.raises(TrainingError):
                    target.session_as_of(recorded["session_id"], cutoff_time=late, _share_report_readonly=True)
            # A different active repo scope ignores this service's private flag.
            with report_event_reads(repo), patch.object(module, "isolated_copy", wraps=module.isolated_copy) as copy:
                assert service.session_as_of(recorded["session_id"], cutoff_time=late,
                                             _share_report_readonly=True) == expected
                assert copy.call_count == 0


@pytest.mark.parametrize("choice", ["keep_current", "apply_proposed"])
def test_conflict_delete_undo_and_distinct_cutoffs_match_independent_replays(temporal_workbench, monkeypatch, choice):
    service, make, _ = temporal_workbench
    recorded = make("2026-11-02", 8)
    original_cutoff = "2026-11-02T23:00:00+00:00"
    with report_event_reads(service.repo):
        original = service.session_as_of(recorded["session_id"], cutoff_time=original_cutoff,
                                         _share_report_readonly=True)
        move(monkeypatch, "2026-11-03T02:00:00+00:00")
        conflict = service.edit_set(recorded["set_uuid"], {"reps": 13}, base_revision=0)
        service.resolve_conflict(conflict["conflict_id"], choice=choice)
        resolved_cutoff = "2026-11-03T23:00:00+00:00"
        move(monkeypatch, "2026-11-04T02:00:00+00:00")
        deleted = service.delete_session(recorded["session_id"],
                                          base_revision=service.get_session(recorded["session_id"])["revision"],
                                         expected_children=service.get_session(recorded["session_id"])["child_digest"])
        with pytest.raises(TrainingError):
            service.session_as_of(recorded["session_id"], cutoff_time="2026-11-04T23:00:00+00:00",
                                   _share_report_readonly=True)
        move(monkeypatch, "2026-11-05T02:00:00+00:00")
        service.undo_event(deleted["event_id"], base_revision=service.get_session(recorded["session_id"])["revision"])
        assert service.session_as_of(recorded["session_id"], cutoff_time=original_cutoff,
                                     _share_report_readonly=True) == original
        for cutoff in (original_cutoff, resolved_cutoff, WINDOW.cutoff_time):
            actual = service.session_as_of(recorded["session_id"], cutoff_time=cutoff, _share_report_readonly=True)
            with report_event_reads(object()):
                expected = service.session_as_of(recorded["session_id"], cutoff_time=cutoff)
            assert actual == expected
            if cutoff == resolved_cutoff:
                assert actual["sets"][0]["reps"] == (13 if choice == "apply_proposed" else 8)


@pytest.mark.parametrize("multiple", [False, True])
@pytest.mark.parametrize("prefetched", [False, True])
def test_historical_goal_output_lists_do_not_alias_the_borrowed_plan(temporal_workbench, multiple, prefetched):
    service, make, _ = temporal_workbench
    goals = {"muscle_target_ids": [TARGET, TARGET_B] if multiple else [TARGET]}
    if multiple:
        goals["outcome_selections"] = [{**selection("hypertrophy", 1), "priority": 1},
                                       {**selection("maximal_strength", 2), "priority": 2}]
    else:
        goals["outcome_selection"] = selection("hypertrophy", 1)
    make("2026-11-02", 8, goals=goals)
    with report_event_reads(service.repo):
        events, history = inputs(service)
        before = canonical_hash(events)
        args = dict(window=WINDOW, training_events=events if prefetched else None,
                    reference_inventory=history, include_goal_index=True)
        first = build_performance_profiles(service, history, **args)
        frozen = deepcopy(first)
        goal = next(iter(first["goal_bindings"].values()))
        goal["reason_codes"].append("caller mutation")
        goal["target_ids"].append("caller mutation")
        if multiple:
            goal["possible_target_ids"].append("caller mutation")
            goal["outcome_options"][0]["domain_id"] = "caller mutation"
        assert canonical_hash(events) == before
        assert build_performance_profiles(service, history, **args) == frozen


@pytest.mark.parametrize("prefetched", [False, True])
def test_complete_longitudinal_output_and_hash_match_original_copying_path(temporal_workbench, prefetched):
    service, make, _ = temporal_workbench
    for day, reps, domain, revision in [(2, 8, "hypertrophy", 1), (4, 9, "hypertrophy", 1),
                                       (6, 10, "maximal_strength", 2)]:
        make(f"2026-11-{day:02d}", reps, goals={"muscle_target_ids": [TARGET],
                                                "outcome_selection": selection(domain, revision)})
    args = dict(cutoff_time=WINDOW.cutoff_time, window_start=WINDOW.start, window_end=WINDOW.end,
                timezone_name="UTC", include_goal_index=True)
    if prefetched:
        events, history = inputs(service)
        args.update(history=history, training_events=events,
                    sessions=service.sessions_as_of(cutoff_time=WINDOW.cutoff_time, _events=events))
    with patch("healthzip.analytics.training_progress.TrainingService", return_value=service), report_event_reads(service.repo):
        actual = build_training_longitudinal_profile(service.repo, **args)
    assert actual["coverage"]["performance"]["work_set_records"] == 3
    assert {goal["revision"] for goal in actual["goal_bindings"].values()} == {1, 2}
    original = TrainingService.session_as_of

    def copying(self, *positional, **kwargs):
        kwargs["_share_report_readonly"] = False
        return original(self, *positional, **kwargs)

    with patch.object(TrainingService, "session_as_of", copying), \
            patch("healthzip.analytics.training_progress.TrainingService", return_value=service), report_event_reads(service.repo):
        expected = build_training_longitudinal_profile(service.repo, **args)
    assert actual == expected
    assert canonical_hash(actual) == canonical_hash(expected)
