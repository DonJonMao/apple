"""Cross-window event decode reuse retains complete temporal replay semantics."""
import json
import sqlite3
from contextlib import closing
from datetime import datetime, timezone

import pytest
from test_history_query_planning import add_session

from healthzip.db.repository import Repository
from healthzip.training import service as module
from healthzip.training.history_candidates import register_history_functions
from healthzip.training.service import TrainingService, report_event_reads
from tests.synthetic_arrival import fixture_sql

CUTOFF = "2030-01-01T00:00:00+00:00"
NARROW = {"window_start": "2020-01-01T00:00:00Z", "window_end": "2020-01-04T00:00:00Z"}
WIDE = {"window_start": "2020-01-01T00:00:00Z", "window_end": "2020-01-10T00:00:00Z"}


@pytest.fixture
def svc(tmp_path):
    with closing(Repository(tmp_path / "synthetic-event-reuse.sqlite3")) as repo:
        service = TrainingService(repo)
        add_session(service, "2020-01-02T12:00:00Z", template=True)
        add_session(service, "2020-01-08T12:00:00Z", template=True)
        yield service


def _reads(service, bounds=WIDE, **kwargs):
    return service.events_as_of(cutoff_time=CUTOFF, **bounds, **kwargs)


@pytest.mark.parametrize("readonly", [False, True])
@pytest.mark.parametrize("transaction", [False, True])
def test_different_windows_decode_each_original_row_once(svc, monkeypatch, record_testsuite_property,
                                                        readonly, transaction):
    expected_narrow = _reads(svc, NARROW, _replay_only=True)
    expected_wide = _reads(svc, _replay_only=True)
    original = module._decode
    decoded = []

    def counted(row):
        decoded.append(row["event_id"])
        return original(row)

    monkeypatch.setattr(module, "_decode", counted)
    if transaction:
        svc.conn.execute("BEGIN")
    try:
        with report_event_reads(svc.repo):
            narrow = _reads(svc, NARROW, _replay_only=True, _share_report_readonly=readonly)
            wide = _reads(svc, _replay_only=True, _share_report_readonly=readonly)
            assert narrow == expected_narrow and wide == expected_wide
            assert len(decoded) == len(expected_wide)
            assert len(decoded) < len(expected_narrow) + len(expected_wide)
            # A second query is also safe in an explicit transaction: SQL is
            # re-read, but pure row decoding can still reuse unchanged values.
            assert _reads(svc, NARROW, _replay_only=True) == expected_narrow
            assert len(decoded) == len(expected_wide)
        count = len(decoded)
        with report_event_reads(svc.repo):
            assert _reads(svc, _replay_only=True) == expected_wide
        assert len(decoded) == count + len(expected_wide)
    finally:
        if transaction:
            svc.conn.rollback()
    record_testsuite_property(f"cross_window_decode_reuse_tx_{transaction}_readonly_{readonly}",
        json.dumps({"two_uncached_query_rows": len(expected_narrow) + len(expected_wide),
                    "actual_unique_row_decodes": count, "full_values_equal": True}))


def test_default_returns_cannot_mutate_memo_used_by_another_window(svc):
    expected = _reads(svc, _replay_only=True)
    with report_event_reads(svc.repo):
        narrow = _reads(svc, NARROW, _replay_only=True)
        event = next(row for row in narrow if isinstance(row.get("after"), dict))
        event["after"]["caller_private_mutation"] = {"nested": ["changed"]}
        narrow.append({"unrelated": True})
        wide = _reads(svc, _replay_only=True)
        assert wide == expected
        wide[0]["after"] = {"another": ["changed"]}
        assert _reads(svc, _replay_only=True) == expected


@pytest.mark.parametrize("other_connection", [False, True])
def test_full_row_identity_and_query_revision_see_same_id_content_changes(svc, other_connection):
    initial = _reads(svc, _replay_only=True)
    changed_id = next(row["event_id"] for row in initial
                      if row["entity_type"] == "set" and (row.get("after") or {}).get("reps") is not None)
    version = svc.data_version()
    with report_event_reads(svc.repo):
        assert _reads(svc, _replay_only=True) == initial
        db = sqlite3.connect(svc.repo.path) if other_connection else svc.conn
        if other_connection:
            register_history_functions(db)
        try:
            raw = db.execute("SELECT after_json FROM training_event WHERE event_id=?", (changed_id,)).fetchone()[0]
            value = json.loads(raw)
            value["reps"] = 17
            with db:
                db.execute("UPDATE training_event SET after_json=? WHERE event_id=?", (json.dumps(value), changed_id))
        finally:
            if other_connection:
                db.close()
        assert svc.data_version() == version  # Raw writes do not call service invalidation.
        refreshed = _reads(svc, _replay_only=True)
        assert next(row for row in refreshed if row["event_id"] == changed_id)["after"]["reps"] == 17
    assert refreshed == _reads(svc, _replay_only=True)


def test_savepoint_rollback_rechecks_sql_but_reuses_only_exact_row_values(svc):
    initial = _reads(svc, _replay_only=True)
    event = next(row for row in initial if row["entity_type"] == "set" and (row.get("after") or {}).get("reps"))
    with report_event_reads(svc.repo):
        assert _reads(svc, _replay_only=True) == initial
        svc.conn.execute("BEGIN")
        try:
            svc.conn.execute("SAVEPOINT changed")
            after = {**event["after"], "reps": 29}
            svc.conn.execute("UPDATE training_event SET after_json=? WHERE event_id=?",
                             (json.dumps(after), event["event_id"]))
            changed = _reads(svc, _replay_only=True)
            assert next(row for row in changed if row["event_id"] == event["event_id"])["after"]["reps"] == 29
            changes = svc.conn.total_changes
            svc.conn.execute("ROLLBACK TO changed")
            assert svc.conn.total_changes == changes
            assert _reads(svc, _replay_only=True) == initial
            svc.conn.execute("RELEASE changed")
        finally:
            svc.conn.rollback()
        assert _reads(svc, _replay_only=True) == initial


def test_modes_users_and_workspaces_do_not_share_differently_shaped_snapshots(svc, tmp_path):
    modes = ({}, {"_replay_only": True}, {"_summary_projection": True})
    expected = [_reads(svc, **mode) for mode in modes]
    foreign = TrainingService(svc.repo, user_id="synthetic-other")
    add_session(foreign, "2020-01-02T12:00:00Z")
    other_expected = _reads(foreign, _replay_only=True)
    with closing(Repository(tmp_path / "other-workspace.sqlite3")) as repo:
        other = TrainingService(repo)
        add_session(other, "2020-01-02T12:00:00Z")
        workspace_expected = _reads(other, _replay_only=True)
        with report_event_reads(svc.repo):
            assert [_reads(svc, **mode) for mode in modes] == expected
            assert _reads(foreign, _replay_only=True) == other_expected
            assert _reads(other, _replay_only=True) == workspace_expected
            with report_event_reads(repo):
                assert _reads(other, _replay_only=True) == workspace_expected
            assert _reads(svc, _replay_only=True) == expected[1]
    assert all(row["user_id"] == "synthetic-other" for row in other_expected)
    assert not {row["event_id"] for row in workspace_expected} & {row["event_id"] for row in expected[1]}


def test_microsecond_visibility_and_membership_survive_cross_window_reuse(svc):
    fixture_sql(svc.conn, "UPDATE training_event SET recorded_at='2020-01-02T00:00:00.000001+00:00'")
    svc.conn.commit()
    late = "2020-01-02T00:00:00.000001+00:00"
    early = "2020-01-02T00:00:00+00:00"
    with report_event_reads(svc.repo):
        assert svc.events_as_of(cutoff_time=late, **WIDE, _replay_only=True)
        assert svc.events_as_of(cutoff_time=early, **WIDE, _replay_only=True) == []
        outside = {"window_start": "2020-01-03T00:00:00Z", "window_end": "2020-01-04T00:00:00Z"}
        assert svc.events_as_of(cutoff_time=late, **outside, _replay_only=True) == []


@pytest.mark.parametrize("choice", ["keep_current", "apply_proposed"])
def test_conflict_resolution_delete_and_undo_keep_the_same_historical_replays(svc, choice):
    row = svc.conn.execute("SELECT * FROM strength_set WHERE completion_state='completed' ORDER BY id LIMIT 1").fetchone()
    with report_event_reads(svc.repo):
        conflict = svc.edit_set(row["id"], {"reps": 13}, base_revision=0)
        conflict_at = datetime.now(timezone.utc).isoformat()
        conflicted = svc.history_as_of(cutoff_time=conflict_at, **WIDE)
        assert any(item.get("conflicted") for item in conflicted)
        svc.resolve_conflict(conflict["conflict_id"], choice=choice)
        resolved_at = datetime.now(timezone.utc).isoformat()
        resolved = svc.history_as_of(cutoff_time=resolved_at, **WIDE)
        assert not any(item.get("conflicted") for item in resolved)
        deleted = svc.delete_session(row["session_id"], base_revision=svc.get_session(row["session_id"])["revision"],
                                     expected_children=svc.get_session(row["session_id"])["child_digest"])
        deleted_at = datetime.now(timezone.utc).isoformat()
        hidden = svc.history_as_of(cutoff_time=deleted_at, **WIDE)
        assert all(item["session_id"] != row["session_id"] for item in hidden)
        svc.undo_event(deleted["event_id"], base_revision=svc.get_session(row["session_id"])["revision"])
        undone_at = datetime.now(timezone.utc).isoformat()
        undone = svc.history_as_of(cutoff_time=undone_at, **WIDE)
        assert any(item["set_uuid"] == row["set_uuid"] for item in undone)
    for cutoff, expected in ((conflict_at, conflicted), (resolved_at, resolved), (deleted_at, hidden), (undone_at, undone)):
        assert svc.history_as_of(cutoff_time=cutoff, **WIDE) == expected
