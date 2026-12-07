"""Session review receipts share the same transaction as ordinary recording."""

import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import timedelta
from threading import Barrier

import pytest

from healthzip.db.repository import Repository
from healthzip.science.contracts import instant
from healthzip.training import service as training_service
from healthzip.training import session_review
from healthzip.training.current import save_equipment_loads
from healthzip.training.semantics import TrainingError, timestamp
from healthzip.training.service import TrainingService
from healthzip.training.session_review import (
    capture_request,
    issue_review,
    load_review,
    review_state,
)

EXERCISE = "psa.ex.barbell_bench_press"
TARGET = {"reps_min": 8, "reps_max": 8}


@pytest.fixture
def workspace(tmp_path):
    with closing(Repository(tmp_path / "synthetic.sqlite")) as repo:
        yield repo, tmp_path / "no-knowledge"


def _plan(repo):
    svc = TrainingService(repo)
    session = svc.start_session("Synthetic training review")
    action = svc.add_exercise(session["id"], EXERCISE, {})
    row = svc.add_set(action["id"], planned=TARGET)
    return svc, session["id"], action["id"], row


def _capture(workspace, session_id, request_id, *, refresh=False, expected_plan_revision=None):
    repo, root = workspace
    return capture_request(repo, session_id, request_id=request_id, refresh=refresh,
                           expected_plan_revision=expected_plan_revision, knowledge_root=root)


def _read(workspace, session_id):
    repo, root = workspace
    return review_state(repo, session_id, knowledge_root=root)


def _facts(repo, session, *, cutoff_time, **_):
    return {"actions": [{"instance_id": item["id"], "cutoff_time": cutoff_time} for item in session["exercises"]]}


def _complete(svc, row):
    return svc.edit_set(row["set_uuid"], {"completion_state": "completed", "reps": 8},
                        base_revision=row["revision"])


def test_p3_07_draft_warmup_real_start_and_corrections_preserve_bound_version(workspace):
    repo, root = workspace
    svc, session_id, action_id, row = _plan(repo)
    planned = _read(workspace, session_id)
    assert planned["status"] == "not_generated" and planned["boundary"] is None
    request = _capture(workspace, session_id, "first", expected_plan_revision=planned["plan_revision"])
    report = issue_review(repo, request, build=_facts)["review"]
    svc.add_set(action_id, {"set_type": "warmup", "completion_state": "completed", "reps": 5,
                            "quality_status": "acceptable", "pain_flag": False, "stop_reason": "plan_target"})
    assert _read(workspace, session_id)["status"] == "ready"
    edited = svc.edit_set(row["set_uuid"], {"reps": 6}, base_revision=row["revision"])
    assert _read(workspace, session_id)["status"] == "ready"
    started = svc.edit_set(row["set_uuid"], {"completion_state": "in_progress", "started_at": timestamp()},
                           base_revision=edited["revision"])
    locked = _read(workspace, session_id)
    assert locked["status"] == "locked" and locked["review"] == report
    assert locked["boundary"]["kind"] == "recorded_work_set_start"
    assert locked["boundary"]["event_id"] == started["event_id"]
    completed = _complete(svc, started)
    revised = svc.edit_set(row["set_uuid"], {"reps": 7}, base_revision=completed["revision"])
    assert revised["reps"] == 7
    removed = svc.delete_set(row["set_uuid"], base_revision=revised["revision"])
    restored = svc.undo_event(removed["event_id"], base_revision=removed["revision"])
    assert restored["reps"] == 7
    with closing(Repository(repo.path)) as reopened:
        reopened_state = review_state(reopened, session_id, knowledge_root=root)
        assert reopened_state["boundary"] == locked["boundary"]
        assert reopened_state["review"] == report
        assert load_review(reopened, session_id, report["review_id"]) == report
        assert issue_review(reopened, _capture((reopened, root), session_id, "late", refresh=True),
                            build=_facts)["status"] == "started"


def test_p3_07_no_valid_version_does_not_block_training_or_allow_after_the_fact_issue(workspace):
    repo, _ = workspace
    svc, session_id, _, row = _plan(repo)
    snapshot = issue_review(repo, _capture(workspace, session_id, "old"), build=_facts)["review"]
    row = svc.update_set_target(row["set_uuid"], {"reps_min": 7, "reps_max": 7}, base_revision=row["revision"])
    assert _read(workspace, session_id)["status"] == "stale"
    done = _complete(svc, row)
    locked = _read(workspace, session_id)
    assert locked["status"] == "locked_without_review" and locked["review"] is None
    assert locked["boundary"]["kind"] == "first_recorded_completed_work_set"
    assert locked["boundary"]["event_id"] == done["event_id"]
    assert locked["previous_review_id"] == snapshot["review_id"]
    assert load_review(repo, session_id, snapshot["review_id"]) == snapshot
    assert issue_review(repo, _capture(workspace, session_id, "late", refresh=True),
                        build=_facts)["status"] == "started"
    other, other_id, _, other_row = _plan(repo)
    _complete(other, other_row)
    no_version = _read(workspace, other_id)
    assert no_version["status"] == "locked_without_review" and no_version["previous_review_id"] is None


@pytest.mark.parametrize(("time_offsets", "expected_status"), [
    ({"started_at": -31, "ended_at": -30}, "locked_without_review"),
    ({"started_at": -30}, "locked_without_review"),
    ({"ended_at": -30}, "locked_without_review"),
    ({"ended_at": None}, "locked_without_review"),
    ({}, "locked"),
], ids=["backdated-completion", "backdated-start", "backdated-end-only", "unknown-time", "normal-completion"])
def test_p3_07_first_work_cannot_link_a_review_published_after_known_actual_time(workspace, time_offsets, expected_status):
    repo, _ = workspace
    svc, session_id, _, row = _plan(repo)
    review = issue_review(repo, _capture(workspace, session_id, "before-recording"), build=_facts)["review"]
    generated = instant(review["generated_at"])
    times = {field: (generated + timedelta(minutes=offset)).isoformat() if offset is not None else None
             for field, offset in time_offsets.items()}
    saved = svc.edit_set(row["set_uuid"], {"completion_state": "completed", "reps": 8, **times},
                         base_revision=row["revision"])
    assert saved["status"] == "saved"
    state = _read(workspace, session_id)
    assert state["status"] == expected_status
    assert state["review"] == (review if expected_status == "locked" else None)
    boundary = state["boundary"]
    assert boundary["event_id"] == saved["event_id"]
    assert {field: boundary[field] for field in ("started_at", "ended_at")} == {
        field: saved[field] for field in ("started_at", "ended_at")}
    assert instant(boundary["recorded_at"]) >= generated
    assert state["previous_review_id"] == review["review_id"]
    assert load_review(repo, session_id, review["review_id"]) == review


def test_p3_09_before_work_cutoff_can_still_publish_too_late_to_bind(workspace, monkeypatch):
    repo, _ = workspace
    svc, session_id, _, row = _plan(repo)
    request = _capture(workspace, session_id, "slow-review")
    actual_start = instant(request["cutoff_time"]) + timedelta(minutes=1)
    publication = actual_start + timedelta(minutes=2)
    monkeypatch.setattr(training_service, "timestamp",
                        lambda value=None: timestamp(value) if value is not None else publication.isoformat())
    monkeypatch.setattr(session_review, "timestamp", lambda: publication.isoformat())
    review = issue_review(repo, request, build=_facts)["review"]
    assert instant(review["cutoff_time"]) < actual_start < instant(review["generated_at"])
    recorded = svc.edit_set(row["set_uuid"], {"completion_state": "in_progress", "started_at": actual_start.isoformat()},
                            base_revision=row["revision"])
    assert recorded["status"] == "saved"
    state = _read(workspace, session_id)
    assert state["status"] == "locked_without_review" and state["review"] is None
    assert state["boundary"]["kind"] == "recorded_work_set_start"
    assert state["previous_review_id"] == review["review_id"]
    assert load_review(repo, session_id, review["review_id"]) == review


def _phase3_receipt(repo, review_id, *, drop_session_end=False):
    """Restore the baseline's actual JSON shape on this synthetic fixture."""
    row = repo.one("SELECT event_id,result_json FROM training_event WHERE action='close_session_pretraining_review' "
                   "ORDER BY rowid DESC LIMIT 1")
    current = json.loads(row["result_json"])
    boundary = {key: current["boundary"].get(key) for key in (
        "kind", "recorded_at", "event_id", "set_uuid", "started_at", "ended_at")}
    boundary["review_id"] = review_id
    if drop_session_end:
        boundary["ended_at"] = None
    legacy = json.dumps({"status": "saved", "boundary": boundary, "event_id": row["event_id"]})
    repo.conn.execute("UPDATE training_event SET after_json=?,result_json=? WHERE event_id=?",
                      (legacy, legacy, row["event_id"]))
    repo.conn.commit()
    return legacy


@pytest.mark.parametrize("backdated", [False, True], ids=["valid", "late"])
def test_p3_09_legacy_bound_review_uses_saved_time_and_corrections_do_not_change_link(workspace, backdated):
    repo, root = workspace
    svc, session_id, _, row = _plan(repo)
    review = issue_review(repo, _capture(workspace, session_id, "legacy"), build=_facts)["review"]
    early = (instant(review["generated_at"]) - timedelta(minutes=30)).isoformat()
    saved = svc.edit_set(row["set_uuid"], {"completion_state": "completed", "reps": 8,
                         **({"ended_at": early} if backdated else {})}, base_revision=row["revision"])
    sql = "SELECT result_json FROM training_event WHERE action='close_session_pretraining_review'"
    raw = _phase3_receipt(repo, review["review_id"])
    assert json.loads(raw)["boundary"]["review_id"] == review["review_id"]
    state = _read(workspace, session_id)
    assert state["status"] == ("locked_without_review" if backdated else "locked")
    assert state["boundary"]["review_id"] == (None if backdated else review["review_id"])
    assert svc.edit_set(row["set_uuid"], {"ended_at": timestamp() if backdated else early},
                        base_revision=saved["revision"])["status"] == "saved"
    with closing(Repository(repo.path)) as reopened:
        assert _read((reopened, root), session_id) == state
        assert load_review(reopened, session_id, review["review_id"]) == review
        late = issue_review(reopened, _capture((reopened, root), session_id, "refresh", refresh=True), build=_facts)
        assert late["status"] == "started" and late["review"] == state["review"]
        assert reopened.one(sql)[0] == raw


def test_p3_08_idempotent_requests_and_explicit_refresh_keep_both_versions(workspace):
    repo, _ = workspace
    _, session_id, _, _ = _plan(repo)
    request = _capture(workspace, session_id, "one")
    first = issue_review(repo, request, build=_facts)["review"]
    replay = _capture(workspace, session_id, "one")
    assert replay["cutoff_time"] == request["cutoff_time"]
    assert issue_review(repo, replay, build=lambda *_a, **_kw: pytest.fail("replayed computation"))["review"] == first
    reused = issue_review(repo, _capture(workspace, session_id, "two"), build=_facts)
    assert reused["review"] == first
    fresh = issue_review(repo, _capture(workspace, session_id, "three", refresh=True), build=_facts)["review"]
    assert fresh["review_id"] != first["review_id"] and fresh["cutoff_time"] > first["cutoff_time"]
    assert load_review(repo, session_id, first["review_id"]) == first
    with pytest.raises(TrainingError, match="相同请求内容"):
        _capture(workspace, session_id, "one", refresh=True)


@pytest.mark.parametrize("competing", ["plan", "work", "equipment"])
def test_p3_08_competing_edit_start_or_authority_change_rejects_late_worker(workspace, competing):
    repo, _ = workspace
    svc, session_id, action_id, row = _plan(repo)
    svc.update_condition(action_id, {"load_basis": "external_total_kg", "load_basis_confirmed": True},
                         base_revision=svc.get_session_exercise(action_id)["revision"])
    row = svc.get_set(row["set_uuid"])
    request = _capture(workspace, session_id, "competing")

    def competing_build(repo, session, **kwargs):
        with closing(Repository(repo.path)) as other:
            second = TrainingService(other)
            if competing == "plan":
                second.update_set_target(row["set_uuid"], {"reps_min": 9, "reps_max": 9}, base_revision=row["revision"])
            elif competing == "work":
                _complete(second, row)
            else:
                save_equipment_loads(other, action_id, [20, 40, 60], load_unit="kg")
        return _facts(repo, session, **kwargs)

    result = issue_review(repo, request, build=competing_build)
    assert result["status"] == {"plan": "plan_changed", "work": "started", "equipment": "dependencies_changed"}[competing]
    assert result["review"] is None
    assert issue_review(repo, request, build=lambda *_a, **_kw: pytest.fail("replayed computation"))["replayed"]
    assert repo.one("SELECT COUNT(*) FROM current_training_advice")[0] == 0


def test_p3_08_two_new_requests_publishing_same_plan_select_one_version(workspace):
    repo, _ = workspace
    _, session_id, _, _ = _plan(repo)
    requests = [_capture(workspace, session_id, f"parallel-{i}", refresh=True) for i in range(2)]
    barrier = Barrier(2)

    def paused_build(repo, session, **kwargs):
        barrier.wait(timeout=8)
        return _facts(repo, session, **kwargs)

    def worker(request):
        with closing(Repository(repo.path)) as connection:
            return issue_review(connection, request, build=paused_build)

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(worker, requests))
    assert results[0]["status"] == results[1]["status"] == "ready"
    assert results[0]["review"]["review_id"] == results[1]["review"]["review_id"]
    assert repo.one("SELECT COUNT(*) FROM training_event WHERE json_type(result_json,'$.review')='object'")[0] == 1


def test_p3_08_cached_receipt_becomes_stale_before_the_write_boundary(workspace, monkeypatch):
    repo, _ = workspace
    _, session_id, _, _ = _plan(repo)
    first = issue_review(repo, _capture(workspace, session_id, "first"), build=_facts)["review"]
    request = _capture(workspace, session_id, "reuse")
    real_decision = session_review._decision

    def interleave(svc, session, captured, at):
        decision = real_decision(svc, session, captured, at)
        if decision and decision.get("status") == "ready":
            with closing(Repository(repo.path)) as other:
                service, _, _, row = _plan(other)
                _complete(service, row)
        return decision

    with monkeypatch.context() as patch:
        patch.setattr(session_review, "_decision", interleave)
        stale = issue_review(repo, request, build=lambda *_args, **_kwargs: pytest.fail("cached path"))
    assert stale["status"] == "stale" and stale["review"] is None
    assert stale["previous_review_id"] == first["review_id"]
    assert issue_review(repo, request) == {**stale, "replayed": True}
    assert _read(workspace, session_id)["status"] == "stale"
    assert load_review(repo, session_id, first["review_id"]) == first
    assert issue_review(repo, _capture(workspace, session_id, "refresh", refresh=True), build=_facts)["status"] == "ready"


def test_p3_08_failed_build_or_insert_leaves_no_partial_advice_and_can_retry(workspace):
    repo, _ = workspace
    _, session_id, _, _ = _plan(repo)
    request = _capture(workspace, session_id, "retry")

    def fail(*_args, **_kwargs):
        raise RuntimeError("synthetic action failed")

    with pytest.raises(RuntimeError, match="synthetic action failed"):
        issue_review(repo, request, build=fail)
    assert _read(workspace, session_id)["status"] == "not_generated"
    repo.conn.execute("CREATE TRIGGER block_synthetic_issue BEFORE INSERT ON training_event "
                      "WHEN NEW.action='issue_session_pretraining_review' "
                      "BEGIN SELECT RAISE(ABORT,'synthetic write failed'); END")
    with pytest.raises(sqlite3.IntegrityError, match="synthetic write failed"):
        issue_review(repo, request, build=_facts)
    assert _read(workspace, session_id)["status"] == "not_generated"
    assert repo.one("SELECT COUNT(*) FROM current_training_advice")[0] == 0
    repo.conn.execute("DROP TRIGGER block_synthetic_issue")
    result = issue_review(repo, request, build=_facts)
    assert result["status"] == "ready"
    assert result["review"]["cutoff_time"] == request["cutoff_time"]


def test_p3_09_authority_change_expires_issued_review_but_the_old_object_is_frozen(workspace):
    repo, _ = workspace
    svc, session_id, action_id, _ = _plan(repo)
    svc.update_condition(action_id, {"load_basis": "external_total_kg", "load_basis_confirmed": True},
                         base_revision=svc.get_session_exercise(action_id)["revision"])
    original = issue_review(repo, _capture(workspace, session_id, "before"), build=_facts)["review"]
    save_equipment_loads(repo, action_id, [20, 40, 60], load_unit="kg")
    stale = _read(workspace, session_id)
    assert stale["status"] == "stale" and stale["previous_review_id"] == original["review_id"]
    newer = issue_review(repo, _capture(workspace, session_id, "after", refresh=True), build=_facts)["review"]
    assert newer["cutoff_time"] > original["cutoff_time"]
    assert newer["dependencies"]["authority"] != original["dependencies"]["authority"]
    assert load_review(repo, session_id, original["review_id"]) == original


def test_p3_09_late_historical_work_stays_out_of_frozen_values_and_expires_its_use(workspace):
    repo, _ = workspace
    historical, _, _, past_row = _plan(repo)
    _, session_id, _, _ = _plan(repo)
    request = _capture(workspace, session_id, "before-late-input")

    def insert_then_read(repo, session, *, cutoff_time, **_):
        actual = historical.edit_set(past_row["set_uuid"], {"completion_state": "completed", "reps": 7,
            "ended_at": (instant(cutoff_time) - timedelta(seconds=1)).isoformat()},
            base_revision=past_row["revision"])
        visible = historical.history_as_of(cutoff_time=cutoff_time)
        assert actual["set_uuid"] not in {row["set_uuid"] for row in visible}
        return {"actions": [], "historical_count": len(visible), "cutoff_time": cutoff_time}

    result = issue_review(repo, request, build=insert_then_read)
    assert result["status"] == "stale" and result["review"]["historical_count"] == 0
    assert result["review"]["cutoff_time"] == request["cutoff_time"]
    stale = _read(workspace, session_id)
    assert stale["status"] == "stale" and stale["review"] is None
    assert load_review(repo, session_id, stale["previous_review_id"]) == result["review"]


def test_p3_09_expiring_goal_changes_eligibility_without_rewriting_prior_review(workspace, monkeypatch):
    repo, _ = workspace
    svc = TrainingService(repo)
    now = instant(timestamp())
    end = (now + timedelta(days=1)).isoformat()
    session = svc.start_session(session_goals={"outcome_selection": {"domain_id": "maximal_strength",
        "target_source": "user_explicit", "revision": "synthetic", "effective_from": now.isoformat(),
        "effective_to": end}})
    svc.add_exercise(session["id"], EXERCISE, {})
    first = issue_review(repo, _capture(workspace, session["id"], "before-expiration"), build=_facts)["review"]
    monkeypatch.setattr(session_review, "timestamp", lambda: (now + timedelta(days=2)).isoformat())
    assert _read(workspace, session["id"])["status"] == "stale"
    assert load_review(repo, session["id"], first["review_id"]) == first
