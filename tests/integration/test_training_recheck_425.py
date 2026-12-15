"""Adversarial 4.25 training checks against the public write path and a second connection."""

from contextlib import closing
from datetime import datetime, timedelta, timezone

import pytest

from healthzip.db.repository import Repository
from healthzip.training.current import current_advice, save_equipment_loads
from healthzip.training.service import TrainingService
from healthzip.training.session_review import load_review, review_state
from tests.integration.test_exercise_progress_425 import progress
from tests.integration.test_nonwork_limits_425 import nonwork
from tests.integration.test_option_scope_422 import PLAN, command, issue, seed, send
from tests.integration.test_training_guard_424 import change, choices, read, record
from tests.integration.test_training_guard_424 import service as service
from tests.muscle_judgment_fixture import BENCH, training_clock


def prior_day():
    return datetime.now(timezone.utc) - timedelta(days=2)


def check_barrier(service, target, ref):
    signed = issue(service, target)
    (action,) = signed["actions"]
    assert not choices(signed) and not action["local_applicability"]["candidate_permitted"]
    assert ref in action["local_applicability"]["record_refs"]
    assert not current_advice(service.repo, target["session_exercise_id"])["local_applicability"][
        "candidate_permitted"
    ]
    assert send(service, command(signed))["status"] == "error"
    read(service, target, PLAN)
    return action["history"]


@pytest.mark.parametrize("mode", ["untimed", "zero", "pain", "normal"])
def test_active_attempt_rechecks_the_row_and_the_frozen_option(service, mode):
    _, (target,) = seed(service)
    first = issue(service, target)
    assert choices(first)
    with closing(Repository(service.repo.path)) as repo:
        recorder = TrainingService(repo)
        row = recorder.add_set(
            target["session_exercise_id"],
            dict(
                set_type="warmup",
                completion_state="completed" if mode == "normal" else "aborted",
                reps=6 if mode == "normal" else 0,
                load_value=25,
                load_unit="kg",
                quality_status="acceptable",
                pain_flag=mode == "pain",
                stop_reason="pain" if mode == "pain" else "target_rir",
                ended_at=datetime.now(timezone.utc).isoformat(),
            ),
        )
        if mode == "untimed":
            row = recorder.edit_set(
                row["set_uuid"], dict(started_at=None, ended_at=None), base_revision=row["revision"]
            )
    state = review_state(service.repo, target["session_id"])
    if mode == "normal":
        assert state["status"] == "ready"
        assert send(service, command(first))["status"] == "saved"
        read(service, target, {**PLAN, "load_value": 65, "reps_max": 8})
    else:
        assert state["status"] == "stale"
        assert send(service, command(first))["status"] == "error"
        result = check_barrier(service, target, row["set_uuid"])
        (attempt,) = result["restriction_records"]
        assert attempt["set_type"] == "warmup" and attempt["reps"] == 0
        assert attempt["revision"] == row["revision"]
    assert load_review(service.repo, target["session_id"], first["review_id"]) == first


@pytest.mark.parametrize("source", ["work", "warmup"])
def test_history_conflict_in_other_connection_invalidates_confirmation_until_resolution(
    service, source
):
    (row,), (target,) = seed(service)
    if source == "warmup":
        row = record(service, target, "warm", prior_day())
    early = issue(service, target)
    assert choices(early)
    with closing(Repository(service.repo.path)) as repo:
        alt = TrainingService(repo)
        result = alt.edit_set(
            row["set_uuid"], {"pain_flag": True}, base_revision=row["revision"] - 1
        )
        assert result["status"] == "conflicted"
    assert send(service, command(early))["status"] == "error"
    history = check_barrier(service, target, row["set_uuid"])
    assert history["restriction_records"][0]["conflicted"]
    service.resolve_conflict(result["conflict_id"], choice="keep_current")
    assert review_state(service.repo, target["session_id"])["status"] == "stale"
    assert send(service, command(early))["status"] == "error"
    current = issue(service, target)
    assert choices(current)
    assert send(service, command(current))["status"] == "saved"
    read(service, target, {**PLAN, "load_value": 65, "reps_max": 8})


@pytest.mark.parametrize(
    "case", ["light", "other_slot", "equal_time", "same_session", "missing_time"]
)
def test_reassessment_needs_separate_qualified_work_for_the_planned_task(service, case):
    _, (target,) = seed(service)
    at = prior_day()
    if case == "same_session":
        with training_clock(at):
            session = service.start_session("热身后继续")
            item = service.add_exercise(session["id"], BENCH, target["condition"])
            stop = service.add_set(
                item["id"],
                dict(
                    set_type="warmup",
                    completion_state="aborted",
                    load_value=25,
                    load_unit="kg",
                    reps=0,
                    pain_flag=True,
                    stop_reason="pain",
                    ended_at=at.isoformat(),
                ),
            )
    else:
        stop = nonwork(service, target, at)
    if case == "missing_time":
        stop = service.edit_set(
            stop["set_uuid"], {"started_at": None, "ended_at": None}, base_revision=stop["revision"]
        )
    later = at + timedelta(hours=2)
    if case in ("same_session", "other_slot"):
        with training_clock(later):
            item = stop["session_exercise_id"]
            if case == "other_slot":
                session = service.start_session("仅做第二组")
                item = service.add_exercise(session["id"], BENCH, target["condition"])["id"]
                service.add_set(item, {"set_type": "work", "completion_state": "skipped"})
            service.add_set(
                item,
                dict(
                    set_type="work",
                    completion_state="completed",
                    reps=12,
                    load_value=60,
                    load_unit="kg",
                    rir=2,
                    pain_flag=False,
                    quality_status="acceptable",
                    stop_reason="target_rir",
                    ended_at=later.isoformat(),
                ),
            )
            service.end_session(session["id"])
    else:
        record(service, target, "light" if case == "light" else "complete", later)
        if case == "equal_time":
            record(service, target, "complete", later)
    history = check_barrier(service, target, stop["set_uuid"])
    assert not history["resolved_restrictions"]
    if case == "missing_time":
        stop = service.edit_set(
            stop["set_uuid"], {"ended_at": at.isoformat()}, base_revision=stop["revision"]
        )
    last = record(service, target, "complete", later + timedelta(hours=2))
    update = issue(service, target)
    assert choices(update)
    (resolved,) = update["actions"][0]["history"]["resolved_restrictions"]
    assert (resolved["set_uuid"], resolved["later_set_uuid"]) == (
        stop["set_uuid"],
        last["set_uuid"],
    )


def test_other_load_does_not_reactivate_a_resolved_restriction(service):
    _, (target,) = seed(service)
    at = prior_day()
    stop = nonwork(service, target, at)
    later = record(service, target, "complete", at + timedelta(hours=1))
    record(service, target, "light", at + timedelta(hours=2))
    result = issue(service, target)
    (action,) = result["actions"]
    assert not action["history"]["restriction_records"]
    (resolution,) = action["history"]["resolved_restrictions"]
    assert resolution["set_uuid"] == stop["set_uuid"]
    assert resolution["later_set_uuid"] == later["set_uuid"]


def test_late_correction_and_deletion_preserve_the_issued_evidence(service):
    _, (target,) = seed(service)
    row = record(service, target, "warm", prior_day())
    original = issue(service, target)
    assert choices(original)
    with closing(Repository(service.repo.path)) as repo:
        alt = TrainingService(repo)
        barrier = alt.edit_set(
            row["set_uuid"],
            {"completion_state": "aborted", "pain_flag": None, "stop_reason": None, "reps": 0},
            base_revision=row["revision"],
        )
    assert send(service, command(original))["status"] == "error"
    history = check_barrier(service, target, row["set_uuid"])
    assert history["restriction_records"][0]["revision"] == barrier["revision"]
    signed = issue(service, target)
    assert "原因未记录" in signed["today_reading"]["action"]
    service.delete_set(barrier["set_uuid"], base_revision=barrier["revision"])
    assert choices(issue(service, target))
    for frozen in [original, signed]:
        assert load_review(service.repo, target["session_id"], frozen["review_id"]) == frozen


def test_uncertain_side_never_reuses_signed_arm(service):
    _, (target,) = seed(service, other_side=True)
    change(service, target, side="left")
    save_equipment_loads(service.repo, target["session_exercise_id"], [60, 65], load_unit="kg")
    first = issue(service, target)
    assert choices(first)
    with closing(Repository(service.repo.path)) as repo:
        change(TrainingService(repo), target, side="unknown")
    assert send(service, command(first))["status"] == "error"
    signed = issue(service, target)
    assert not choices(signed)
    assert signed["actions"][0]["condition"]["side"] == "unknown"
    read(service, target, PLAN)


def visit(path, day, reps, *, stopped=False, warmup=False):
    with (
        closing(Repository(path)) as repo,
        training_clock(f"2026-11-{day}T14:00:00+08:00") as clock,
    ):
        svc = TrainingService(repo)
        if not svc.list_equipment():
            svc.create_equipment("一号杠铃", "barbell", equipment_id="bar")
        entry = svc.start_session("训练")
        item = svc.add_exercise(
            entry["id"],
            BENCH,
            dict(
                equipment_instance_id="bar",
                side="both",
                load_basis="external_total_kg",
                load_basis_confirmed=True,
                settings_confirmed=True,
                settings={"bench": "flat"},
                rom_protocol="full",
                repetition_semantics="simultaneous",
            ),
        )
        clock[0] += timedelta(minutes=1)
        if warmup:
            svc.add_set(
                item["id"],
                dict(
                    set_type="warmup",
                    completion_state="completed",
                    load_value=20,
                    load_unit="kg",
                    reps=5,
                    ended_at=clock[0].isoformat(),
                ),
            )
        clock[0] += timedelta(minutes=2)
        svc.add_set(
            item["id"],
            dict(
                set_type="work",
                completion_state="aborted" if stopped else "completed",
                load_value=60,
                load_unit="kg",
                reps=reps,
                ended_at=clock[0].isoformat(),
            ),
        )
        svc.end_session(entry["id"])
        return item["id"]


def test_progress_matches_work_positions_and_keeps_raw_ordinals(tmp_path):
    path = tmp_path / "positions.sqlite"
    visit(path, 26, 10, warmup=True)
    visit(path, 28, 11)
    app = progress(path)
    assert any("第 1 组同口径负荷，10 → 11 次" in v.value for v in app.markdown)
    assert any("原第 2 组" in v.value for v in app.text)


@pytest.mark.parametrize("tied", ["current", "previous"])
def test_return_remains_available_after_manual_earlier_pair_with_ties(tmp_path, tied):
    path = tmp_path / "progress.sqlite"
    first, manual, prior, latest = [
        visit(path, d, n) for d, n in [(21, 7), (25, 9), (26, 10), (28, 11)]
    ]
    tie = visit(path, 28 if tied == "current" else 26, 14)
    visit(path, 30, 0, stopped=True)
    app = progress(path)
    if tied == "current":
        app.selectbox[0].set_value(manual).run()
        assert [w.value for w in app.selectbox] == [manual, first]
    else:
        app.selectbox[1].set_value(first).run()
        assert [w.value for w in app.selectbox] == [latest, first]
    next(b for b in app.button if b.label == "返回最近完成记录").click().run()
    assert not app.exception
    assert [w.value for w in app.selectbox] == ([None] if tied == "current" else [latest, None])
    app.selectbox[0 if tied == "current" else 1].set_value(tie).run()
    expected = [tie, prior] if tied == "current" else [latest, tie]
    assert [w.value for w in app.selectbox] == expected
    assert any(("10 → 14" if tied == "current" else "14 → 11") in w.value for w in app.markdown)
    with closing(Repository(path)) as repo:
        readback = TrainingService(repo)
        for instance in expected:
            (item,) = readback.get_session_exercise(instance)["sets"]
            assert any(item["set_uuid"] in w.value and "修订 1" in w.value for w in app.text)
