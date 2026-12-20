"""Two connections independently observe the training publication boundary."""

from contextlib import closing
from datetime import datetime, timezone

import pytest
from test_v171_session_review import _capture, _facts, _plan

from healthzip.db.repository import Repository
from healthzip.training.history import report_event_reads
from healthzip.training.semantics import TrainingError
from healthzip.training.service import TrainingService
from healthzip.training.session_review import binding_as_of, issue_review

OCCURRED = "2021-04-17T08:00:00+00:00"
BOUNDS = {"window_start": "2021-04-17T00:00:00Z", "window_end": "2021-04-18T00:00:00Z"}


def now():
    return datetime.now(timezone.utc).isoformat()


@pytest.fixture
def pair(tmp_path):
    path = tmp_path / "synthetic-training.sqlite"
    with closing(Repository(path)) as writer, closing(Repository(path, read_only=True)) as reader:
        yield TrainingService(writer), TrainingService(reader, initialize=False)


def add(writer, *, completed):
    equipment = writer.create_equipment("Synthetic barbell", "barbell")
    condition = {"equipment_instance_id": equipment["id"], "load_basis": "external_total_kg",
                 "load_basis_confirmed": True, "settings_confirmed": True, "settings": {},
                 "side": "both", "repetition_semantics": "simultaneous", "rom_protocol": "declared_full"}
    session = writer.start_session("Synthetic", started_at=OCCURRED)
    exercise = writer.add_exercise(session["id"], "psa.ex.barbell_bench_press", condition)
    values = {"completion_state": "completed", "reps": 6, "load_value": 40, "load_unit": "kg",
              "started_at": OCCURRED, "ended_at": OCCURRED} if completed else {}
    return session, exercise, writer.add_set(exercise["id"], values)


def test_open_bundle_is_not_published_by_nested_savepoints_or_shared_replay(pair):
    writer, reader = pair
    with report_event_reads(reader.repo):
        with writer.repo.transaction(immediate=True):
            session, _, row = add(writer, completed=True)
            cutoff = now()
            assert reader.sessions_as_of(cutoff_time=cutoff) == []
            assert reader.history_as_of(cutoff_time=cutoff, **BOUNDS) == []
            with pytest.raises(RuntimeError, match="cancel child"):
                with writer.repo.transaction():
                    writer.edit_set(row["id"], {"reps": 20}, base_revision=row["revision"])
                    raise RuntimeError("cancel child")
        latest = now()
        observed, = reader.history_as_of(cutoff_time=latest, include_source_events=True)
        assert observed["reps"] == 6
        assert row["available_at"] <= cutoff < observed["available_at"] == observed["source_training_event_at"]
        replay = reader.session_as_of(session["id"], cutoff_time=latest)
        assert replay["sets"][0]["available_at"] == observed["available_at"]
        assert replay["recorded_available_at"] == session["available_at"] <= cutoff < replay["available_at"]
        later = reader.events_as_of(cutoff_time=latest, **BOUNDS)
        assert later and all(event["published_at"] > cutoff for event in later)
        for events in (None, later):
            assert reader.sessions_as_of(cutoff_time=cutoff, _events=events) == []
            assert reader.history_as_of(cutoff_time=cutoff, _events=events) == []
            with pytest.raises(TrainingError, match="截止"):
                reader.session_as_of(session["id"], cutoff_time=cutoff, _events=events)
        assert reader.events_as_of(cutoff_time=cutoff, **BOUNDS, required_set_ids=[row["set_uuid"]]) == []
        assert reader.history_summary_as_of(cutoff_time=cutoff, **BOUNDS) == []
    with closing(Repository(writer.repo.path, read_only=True)) as fresh:
        assert TrainingService(fresh, initialize=False).events_as_of(cutoff_time=cutoff) == []


def test_set_change_conflict_resolution_and_delete_keep_earlier_views(pair):
    writer, reader = pair
    _, exercise, row = add(writer, completed=True)
    current = writer.start_session("Latest exercise", started_at=OCCURRED)
    latest = writer.add_exercise(current["id"], exercise["catalog_id"], exercise["condition"])
    with writer.repo.transaction(immediate=True):
        updated = writer.edit_set(row["id"], {"reps": 8}, base_revision=row["revision"])
        earlier = now()
        assert reader.last_values(latest["id"], cutoff_time=earlier)["suggested_actual"]["reps"] == 6
    with writer.repo.transaction(immediate=True):
        conflict = writer.edit_set(row["id"], {"reps": 10}, base_revision=row["revision"])
        during_creation = now()
    with writer.repo.transaction(immediate=True):
        writer.resolve_conflict(conflict["conflict_id"], choice="keep_current")
        during_resolution = now()
    with writer.repo.transaction(immediate=True):
        writer.delete_set(row["id"], base_revision=updated["revision"])
        during_delete = now()
    assert reader.history_as_of(cutoff_time=now(), **BOUNDS) == []
    for cutoff, reps, conflicted in ((earlier, 6, False), (during_creation, 8, False),
                                     (during_resolution, 8, True), (during_delete, 8, False)):
        history = reader.history_as_of(cutoff_time=cutoff, **BOUNDS)
        assert [(x["reps"], x["conflicted"]) for x in history] == [(reps, conflicted)]
        assert reader.last_values(latest["id"], cutoff_time=cutoff)["suggested_actual"].get("reps") == (
            None if conflicted else reps)


def test_review_written_before_start_but_published_after_cannot_authorize_work(tmp_path):
    with closing(Repository(tmp_path / "synthetic-review.sqlite")) as repo:
        svc, sid, _, draft = _plan(repo)
        request = _capture((repo, tmp_path / "no-knowledge"), sid, "review")
        with repo.transaction(immediate=True):
            review = issue_review(repo, request, build=_facts)["review"]
            started = now()
        with repo.transaction(immediate=True):
            svc.edit_set(draft["id"], {"completion_state": "in_progress", "started_at": started},
                         base_revision=draft["revision"])
            cutoff = now()
        assert binding_as_of(repo, sid, cutoff_time=cutoff)["status"] == "open"
        receipt = binding_as_of(repo, sid, cutoff_time=now())
        assert receipt["review_id"] is None
        assert receipt["status"] == "locked_without_review"
        assert any(item["review_id"] == review["review_id"] and item["reason_codes"] == ["issued_after_actual_boundary"]
                   for item in receipt["candidates"])


def test_frozen_candidate_and_feedback_use_published_sources_even_for_window_nomination(pair):
    writer, reader = pair
    with writer.repo.transaction(immediate=True):
        session, _, row = add(writer, completed=True)
        too_early = now()
    candidate = {"candidate_id": "synthetic-candidate", "target_session": session["session_uuid"],
                 "action_kind": "review_then_try", "proposed_change": {"reps": 10}, "target_range": None,
                 "reason_evidence_ids": ["synthetic"], "eligibility": "requires_user_confirmation",
                 "uncertainty": {"kind": "not_estimable"}, "verification_protocol": "synthetic",
                 "followup_window": None, "rule_version": "synthetic", "user_choice": None}
    proof = {"source_record_ids": [row["set_uuid"]]}
    with pytest.raises(TrainingError, match="截止"):
        writer.record_recommendation(candidate, proof, cutoff_time=too_early, theory_version="none_reviewed")
    with writer.repo.transaction(immediate=True):
        writer.record_recommendation(candidate, proof, cutoff_time=now(), theory_version="none_reviewed")
        creating = now()
    with writer.repo.transaction(immediate=True):
        writer.recommendation_feedback(candidate["candidate_id"], user_choice="declined", occurred_at=OCCURRED)
        entering = now()
    assert reader.list_recommendations(cutoff_time=creating) == []
    assert reader.list_recommendations(cutoff_time=entering)[0]["feedback"] == []
    assert reader.list_recommendations(cutoff_time=entering, **BOUNDS) == []
    later = now()
    saved, = reader.list_recommendations(cutoff_time=later, **BOUNDS)
    assert saved["published_at"] > creating
    assert saved["feedback"][0]["published_at"] > entering
    writer.edit_set(row["id"], {"reps": 9}, base_revision=row["revision"])
    assert reader.list_recommendations()[0]["stale"] == 1
    assert reader.list_recommendations(cutoff_time=later, **BOUNDS) == [saved]


def test_prefetched_scope_never_resolves_hidden_numeric_uuid_as_another_session(pair):
    writer, reader = pair
    first = writer.start_session("UUID", session_id="2", started_at=OCCURRED)
    second = writer.start_session("Row", session_id="stable-second", started_at=OCCURRED)
    assert (first["id"], second["id"]) == (1, 2)
    cutoff = now()
    assert reader.session_as_of(2, cutoff_time=cutoff)["session_uuid"] == "stable-second"
    assert reader.session_as_of("2", cutoff_time=cutoff)["id"] == 1
    scoped = reader.events_as_of(cutoff_time=cutoff, _session_ids=[2], _replay_only=True)
    assert reader.session_as_of(2, cutoff_time=cutoff, _events=scoped)["name"] == "Row"
    with pytest.raises(TrainingError, match="截止"):
        reader.session_as_of("2", cutoff_time=cutoff, _events=scoped)
