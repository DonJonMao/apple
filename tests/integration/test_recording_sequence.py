"""Seeded action prefixes checked against explicit raw-row expectations after each rule."""

from contextlib import closing
from copy import deepcopy
from datetime import timedelta
from random import Random
from unittest.mock import patch

import pytest

from healthzip.db.repository import Repository
from healthzip.training.service import TrainingService
from healthzip.ui.training_bridge import handle_command
from healthzip.workflows.period_report import create_report, load_report
from healthzip.workflows.report_objects import read_multi_period
from tests.integration.test_monthly_followup_handoff import _clock
from tests.muscle_judgment_fixture import BENCH, training_clock


def _exercise_sequence(repo, clock, seed, trace):
    rng = Random(seed)
    svc = TrainingService(repo)
    session = svc.start_session("同名动作跨日训练")
    model = {}
    for _ in range(2):
        instance = svc.add_exercise(session["id"], BENCH, {})
        row = svc.add_set(instance["id"])
        model[row["set_uuid"]] = dict(
            session_exercise_id=instance["id"],
            revision=1,
            completion_state="draft",
            reps=None,
            started_at=None,
            ended_at=None,
        )
    ids = list(model)
    rng.shuffle(ids)
    prefix = f"seed-{seed}"
    session_revision = 1
    changed = "in_progress"

    def verify():
        rows = repo.rows("SELECT * FROM strength_set ORDER BY rowid")
        assert len(rows) == len(model)
        for actual in rows:
            expected = model[actual["set_uuid"]]
            assert {k: actual[k] for k in expected} == expected
            writes = repo.one(
                "SELECT COUNT(*) FROM training_event WHERE entity_id=? AND "
                "entity_type='set' AND status='applied' AND action='edit_set'",
                (actual["set_uuid"],),
            )[0]
            assert writes == expected["revision"] - 1
        saved = repo.one("SELECT session_date,session_status,revision FROM strength_session")
        assert tuple(saved) == ("2026-11-29", changed, session_revision)

    def request(uid, action="save_set", **payload):
        return dict(
            id=f"{prefix}-{len(trace)}",
            action=action,
            payload={
                "set_id": uid,
                "instance_id": model[uid]["session_exercise_id"],
                "base_revision": model[uid]["revision"],
                **payload,
            },
        )

    def submit(cmd, status="saved", *, replay=False, **changes):
        trace.append((cmd["action"], status, "retry" if replay else "send", changes))
        # A lost response and a refresh have no shared controller memory.
        receipt = handle_command(repo, cmd, {})
        assert receipt["status"] == status, receipt
        assert bool(receipt.get("replayed")) is replay
        if changes:
            item = model[cmd["payload"]["set_id"]]
            item.update(changes, revision=item["revision"] + 1)
        verify()
        return receipt

    verify()
    for index, uid in enumerate(ids):
        clock[0] += timedelta(minutes=2)
        if index == 0:
            stamp = clock[0].isoformat()
            start = request(uid, "start_set", started_at=stamp)
            submit(start, completion_state="in_progress", started_at=stamp)
            submit(start, replay=True)
            if seed % 2:
                submit(request(uid, "cancel_set_start"), completion_state="draft", started_at=None)
        reps = rng.randint(6, 13)
        draft = request(uid, changes={"reps": reps})
        submit(draft, reps=reps)
        submit(draft, replay=True)
        submit({**draft, "payload": {**draft["payload"], "changes": {"reps": reps + 3}}}, "error")
        clock[0] += timedelta(minutes=6)
        stamp = clock[0].isoformat()
        done = request(uid, complete=True, ended_at=stamp, changes={"reps": reps})
        submit(done, ended_at=stamp, completion_state="completed")
        submit(done, replay=True)
        submit({**done, "id": done["id"] + "-second-click"})
        # The same request ID cannot mean another value. A separate stale
        # correction has a real conflict and needs an explicit decision.
        competing = request(uid, correction=True, changes={"reps": reps + 3})
        accepted = request(uid, correction=True, changes={"reps": reps + 1})
        competing["id"] += "-second-tab"
        submit(accepted, reps=reps + 1)
        conflict = submit(competing, "conflicted")
        submit(competing, "conflicted", replay=True)
        submit(request(uid, "keep_current_set", conflict_id=conflict["data"]["conflict_id"]))
        submit(done, replay=True)
        assert not svc.list_conflicts()

    changed = "completed"
    session_revision = 2
    finish = dict(
        id=f"{prefix}-end",
        action="end_session",
        payload=dict(session_id=session["id"], base_revision=1),
    )
    submit(finish)
    submit(finish, replay=True)
    original = deepcopy(model)

    def issue(key, *, progress=None):
        at = "2026-11-30T10:00:00+08:00"
        with patch("healthzip.workflows.period_report.datetime", _clock(at)):
            return create_report(
                repo,
                {"cutoff_time": at, "timezone": "Asia/Shanghai", "selection_context": {}},
                period="month",
                report_month="2026-11",
                display_count=2,
                request_id=prefix + key,
                progress=progress,
            )

    def check_report(doc, expected):
        assert doc["record_coverage"]["training_dates"] == ["2026-11-29", "2026-11-30"]
        rows = read_multi_period(repo, doc, fields=("raw_training_records",))[
            "raw_training_records"
        ]
        assert len(rows) == 2
        for row in rows:
            wanted = expected[row["set_uuid"]]
            assert {k: row[k] for k in wanted} == wanted
            assert not row["conflicted"]
        verify()

    trace.append("issue")
    first = issue("first")
    check_report(first, original)
    assert issue("first")["report_id"] == first["report_id"]
    trace.append("reuse")
    cached = issue("copy")
    check_report(cached, original)
    assert first["report_id"] != cached["report_id"]
    assert first["markdown"].encode() == cached["markdown"].encode()
    old_bytes = repo.one(
        "SELECT CAST(markdown AS BLOB) FROM joint_period_report WHERE report_id=?",
        (first["report_id"],),
    )[0]
    assert old_bytes == first["markdown"].encode()
    clock[0] += timedelta(hours=1)
    uid = ids[rng.randrange(2)]
    corrected = model[uid]["reps"] + 4
    correction = request(uid, correction=True, changes={"reps": corrected})
    submit(correction, reps=corrected)
    submit(correction, replay=True)
    trace.append("reopen")
    with closing(Repository(repo.path)) as reopened:
        old = load_report(reopened, first["report_id"])
        assert old["markdown"].encode() == old_bytes
        check_report(old, original)
    trace.append("concurrent edit")
    replacement = corrected + 1
    edited = False

    def alter_at_publication(stage):
        nonlocal edited
        if stage == "保存冻结版本" and not edited:
            edited = True
            with closing(Repository(repo.path)) as db:
                reply = handle_command(
                    db, request(uid, correction=True, changes={"reps": replacement}), {}
                )
                assert reply["status"] == "saved"
            model[uid].update(reps=replacement, revision=model[uid]["revision"] + 1)

    with pytest.raises(ValueError, match="concurrent_joint_report_inputs_changed"):
        issue("new", progress=alter_at_publication)
    assert edited
    assert repo.one("SELECT count(*) FROM joint_period_report")[0] == 2
    verify()
    trace.append("reissue")
    latest = issue("new")
    check_report(latest, model)
    trace.append("download")
    assert latest["report_id"] != first["report_id"]
    assert load_report(repo, first["report_id"])["markdown"].encode() == old_bytes
    assert load_report(repo, latest["report_id"])["markdown"].encode() != old_bytes
    assert repo.one("SELECT count(*) FROM joint_period_report")[0] == 3


@pytest.mark.parametrize("seed", [235, 1638, 4292])
def test_ledger_to_frozen_reports_after_each_operation(tmp_path, monkeypatch, seed):
    monkeypatch.chdir(tmp_path)
    trace = []
    with (
        closing(Repository("state.db")) as repo,
        training_clock("2026-11-29T23:48:00+08:00") as clock,
    ):
        try:
            _exercise_sequence(repo, clock, seed, trace)
        except Exception as error:
            # Every prefix is checked. pytest shows the seed and first failing prefix.
            error.add_note(f"{seed=} first failing prefix {trace!r}")
            raise
