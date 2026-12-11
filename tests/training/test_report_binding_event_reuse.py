"""Calendar binding reuses decoded events without changing historical authority."""
import json
from contextlib import closing
from datetime import timedelta

import pytest
from test_v171_phase4_review_binding import clock
from test_v171_session_review import _capture, _facts, _phase3_receipt, _plan

from healthzip.db.repository import Repository
from healthzip.science.contracts import canonical_hash, instant
from healthzip.training import service as training_service
from healthzip.training import session_review
from healthzip.training.service import TrainingService, report_event_reads


@pytest.mark.parametrize("legacy", [False, True], ids=["current-receipt", "legacy-receipt"])
def test_prefetched_events_preserve_early_late_and_foreign_user_bindings(tmp_path, monkeypatch, legacy):
    move = clock(monkeypatch)
    with closing(Repository(tmp_path / "synthetic.sqlite3")) as repo:
        svc, sid, _, target = _plan(repo)
        review = session_review.issue_review(repo, _capture((repo, tmp_path / "missing"), sid, "before-work"),
                                             build=_facts)["review"]
        early = move(1)
        actual = instant(early) + timedelta(minutes=1)
        move(2)
        svc.edit_set(target["set_uuid"], {"completion_state": "completed", "reps": 8,
                     "started_at": actual.isoformat(), "ended_at": (actual + timedelta(seconds=30)).isoformat()},
                     base_revision=target["revision"])
        late = move(1)
        if legacy:
            _phase3_receipt(repo, review["review_id"])
        foreign = TrainingService(repo, user_id="synthetic-other")
        foreign_session = foreign.start_session("Synthetic other owner")
        latest = move(1)
        events = svc.events_as_of(cutoff_time=latest, _replay_only=True)
        events += foreign.events_as_of(cutoff_time=latest, _replay_only=True)
        events.sort(key=lambda event: (instant(event["recorded_at"]), event["event_order"]))
        before = canonical_hash(events)
        for cutoff in (early, late):
            with report_event_reads(repo):
                expected = session_review.binding_as_of(repo, sid, cutoff_time=cutoff)
            with report_event_reads(repo):
                actual = session_review.binding_as_of(repo, sid, cutoff_time=cutoff, _events=events)
            assert actual == expected and canonical_hash(actual) == canonical_hash(expected)
            assert actual["status"] == ("open" if cutoff == early else "locked")
            assert actual["review_id"] == (None if cutoff == early else review["review_id"])
        assert session_review.binding_as_of(repo, sid, cutoff_time=latest, user_id="synthetic-other", _events=events)["review_id"] is None
        assert session_review.binding_as_of(repo, foreign_session["id"], cutoff_time=latest, _events=events)["review_id"] is None
        assert canonical_hash(events) == before


@pytest.mark.parametrize("legacy", [False, True], ids=["current-receipt", "legacy-boundary-fallback"])
def test_calendar_reuse_counts_actual_decodes_and_queries_inside_the_report_scope(tmp_path, monkeypatch, record_testsuite_property, legacy):
    from healthzip.workflows.calendar_facts import _session_fact

    move = clock(monkeypatch)
    with closing(Repository(tmp_path / "synthetic.sqlite3")) as repo:
        svc, sid, _, target = _plan(repo)
        move(1)
        svc.edit_set(target["set_uuid"], {"completion_state": "completed", "reps": 8},
                     base_revision=target["revision"])
        if legacy:
            repo.conn.execute("DELETE FROM training_event WHERE entity_type=? AND action=?",
                              (session_review._KIND, session_review._BOUNDARY))
            repo.conn.commit()
        cutoff = move(1)
        events = svc.events_as_of(cutoff_time=cutoff, _session_ids=[sid], _replay_only=True)
        source = svc.session_as_of(sid, cutoff_time=cutoff, _events=events)
        original_binding = session_review.binding_as_of
        original_decode = training_service._decode
        observed = {"decoded_rows": 0, "json_values": 0, "selects": 0}

        def decoded(row):
            observed["decoded_rows"] += row is not None
            if row is not None:
                observed["json_values"] += sum(key.endswith("_json") and value is not None for key, value in dict(row).items())
            return original_decode(row)

        def sql(statement):
            observed["selects"] += statement.lstrip().upper().startswith(("SELECT", "WITH"))

        def legacy_binding(repo, session_id, *, cutoff_time, _events=None):
            return original_binding(repo, session_id, cutoff_time=cutoff_time)

        def fact():
            return _session_fact(repo, svc, source, cutoff_time=cutoff, events=events, history_context=None)

        monkeypatch.setattr(training_service, "_decode", decoded)
        repo.conn.set_trace_callback(sql)
        with monkeypatch.context() as before_patch, report_event_reads(repo):
            before_patch.setattr(session_review, "binding_as_of", legacy_binding)
            old = fact()
        before = dict(observed)
        observed.update(decoded_rows=0, json_values=0, selects=0)
        with report_event_reads(repo):
            new = fact()
        after = dict(observed)
        record_testsuite_property(f"event_reuse_counts_legacy_{legacy}", json.dumps({
            "legacy_boundary_fallback": legacy, "before": before, "after": after}))
        repo.conn.set_trace_callback(None)
        assert new == old and canonical_hash(new) == canonical_hash(old)
        assert after["decoded_rows"] <= before["decoded_rows"]
        assert after["json_values"] <= before["json_values"]
        assert after["selects"] < before["selects"]
        # No stream was passed into legacy boundary resolution in this change.
        # Its own first read still runs, preserving the original fallback path.
        if legacy:
            assert after["decoded_rows"] > 1
            assert after["decoded_rows"] == before["decoded_rows"]
        else:
            assert after["decoded_rows"] == 1
            assert after["json_values"] < before["json_values"]
