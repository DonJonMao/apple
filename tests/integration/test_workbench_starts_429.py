"""An optional start is an event. A recorded subtotal never proves work before a set."""

from contextlib import closing
from datetime import timedelta
from uuid import uuid4

import pytest

from healthzip.db.repository import Repository
from healthzip.training import session_review
from healthzip.training.service import TrainingService
from healthzip.ui.training_bridge import handle_command
from tests import pretraining_fixture_419 as pre
from tests.muscle_judgment_fixture import BENCH, CHEST, EQUIPMENT, FLY, _items, training_clock


def _command(row, action, **payload):
    return dict(
        id=str(uuid4()),
        action=action,
        payload=dict(
            set_id=row["set_uuid"],
            base_revision=row["revision"],
            instance_id=row["session_exercise_id"],
            **payload,
        ),
    )


def test_start_and_finish_capture_click_time_across_reconnect_midnight_and_corrections(
    tmp_path, monkeypatch
):
    monkeypatch.chdir(tmp_path)
    with (
        closing(Repository(tmp_path / "clock.db")) as repo,
        training_clock("2026-11-30T23:50:00+08:00") as clock,
    ):
        svc = TrainingService(repo)
        session = svc.start_session()
        a = svc.add_exercise(session["id"], BENCH, {})
        b = svc.add_exercise(session["id"], FLY, {})
        group = dict(relation_kind="superset", relation_group_id="first")
        first, second = (svc.add_set(x["id"], group) for x in (a, b))
        second = svc.get_set(second["set_uuid"])
        assert handle_command(repo, _command(first, "start_set"), {})["status"] == "error"
        start = "2026-11-30T23:59:40+08:00"
        end = "2026-12-01T00:00:30+08:00"
        cmd = _command(first, "start_set", started_at=start)
        clock[0] += timedelta(minutes=30)
        wrong = {**cmd["payload"], "instance_id": b["id"]}
        assert handle_command(repo, dict(cmd, payload=wrong), {})["status"] == "error"
        ack = handle_command(repo, cmd, {})
        assert ack["status"] == "saved", ack
        started = svc.get_set(first["set_uuid"])
        assert started["completion_state"] == "in_progress"
        assert started["started_at"] == start and started["ended_at"] is None
        assert started["revision"] == first["revision"] + 1
        assert session_review.review_state(repo, session["id"])["status"] == "locked_without_review"
        assert handle_command(repo, cmd, {})["replayed"]
        assert handle_command(repo, dict(cmd, id=str(uuid4())), {})["status"] == "saved"
        assert svc.get_set(first["set_uuid"]) == started
        assert svc.get_set(second["set_uuid"]) == second
        saved = handle_command(repo, _command(started, "save_set", changes={"reps": 9}), {})
        assert saved["data"]["completion_state"] == "in_progress"
        row = svc.get_set(first["set_uuid"])
        finish = _command(row, "save_set", complete=True, ended_at=end, changes={"rir": 0})
        assert handle_command(repo, finish, {})["status"] == "saved"
        assert handle_command(repo, finish, {})["replayed"]
        done = svc.get_set(row["set_uuid"])
        assert (done["started_at"], done["ended_at"], done["reps"], done["rir"]) == (
            start,
            end,
            9,
            0,
        )
        assert done["relation_group_id"] == group["relation_group_id"]
        assert handle_command(repo, _command(done, "cancel_set_start"), {})["status"] == "error"
        corrected = handle_command(
            repo, _command(done, "save_set", correction=True, changes={"reps": 8}), {}
        )
        assert corrected["data"]["started_at"] == start and corrected["data"]["ended_at"] == end
        assert svc.get_session(session["id"])["completed_sets"] == 1
        assert svc.get_set(second["set_uuid"]) == second


def test_start_cancellation_replay_and_concurrent_edit_never_replace_facts(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    with (
        closing(Repository(tmp_path / "conflict.db")) as repo,
        training_clock("2026-11-30T15:00:00+08:00") as clock,
    ):
        svc = TrainingService(repo)
        session = svc.start_session()
        item = svc.add_exercise(session["id"], BENCH, {})
        row = svc.add_set(item["id"], {"reps": 9, "rest_recorded_s": 142})
        for at in ("2026-11-30T14:00:00+08:00", "2026-11-30T15:10:00+08:00", "2026-11-30T15:01"):
            assert (
                handle_command(repo, _command(row, "start_set", started_at=at), {})["status"]
                == "error"
            )
        clock[0] += timedelta(minutes=3)
        stamp = clock[0].isoformat()
        stale = _command(row, "start_set", started_at=stamp)
        edited = svc.edit_set(row["set_uuid"], {"reps": 7}, base_revision=row["revision"])
        assert handle_command(repo, stale, {})["status"] == "conflicted"
        assert handle_command(repo, stale, {})["replayed"]
        assert svc.get_set(row["set_uuid"])["started_at"] is None
        start = _command(edited, "start_set", started_at=stamp)
        assert handle_command(repo, start, {})["status"] == "saved"
        current = svc.get_set(row["set_uuid"])
        cancel = _command(current, "cancel_set_start")
        assert handle_command(repo, cancel, {})["status"] == "saved"
        assert handle_command(repo, cancel, {})["replayed"]
        assert handle_command(repo, start, {})["replayed"]
        reverted = svc.get_set(row["set_uuid"])
        assert reverted["started_at"] is None and reverted["completion_state"] == "draft"
        assert reverted["reps"] == 7 and reverted["rest_recorded_s"] == 142
        assert reverted["revision"] == current["revision"] + 1
        # The first recorded work boundary remains closed even after explicit withdrawal.
        assert session_review.review_state(repo, session["id"])["status"] == "locked_without_review"
        quick = handle_command(repo, _command(reverted, "save_set", complete=True), {})
        assert quick["data"]["started_at"] is None and quick["data"]["ended_at"]


def _recent_plan(repo, *, pain="denied", load=60):
    svc = TrainingService(repo)
    equipment, kind, *_ = EQUIPMENT[BENCH]
    plan = _items((BENCH,), CHEST)
    target = plan[0]["targets"]
    target["sets"] *= 4
    records = []
    with training_clock("2026-11-01T10:00:00+08:00"):
        svc.create_equipment(equipment, kind, equipment_id=equipment)
    for day, counts in enumerate(((8, 8, 8, 8), (9, 8, 8, 7), (10, 8, 7, 7), (11, 8, 7, 6))):
        with training_clock(f"2026-11-{3 + day * 7:02d}T18:00:00+08:00") as clock:
            session = svc.start_session()
            item = svc.add_exercise(
                session["id"], BENCH, plan[0]["condition"], target, populate_sets=False
            )
            records = []
            for n in counts:
                draft = svc.add_set(item["id"])
                clock[0] += timedelta(minutes=4)
                changes = dict(load_value=60, load_unit="kg", reps=n, rir=2)
                if records:
                    changes["rest_recorded_s"] = 180
                saved = handle_command(
                    repo, _command(draft, "save_set", complete=True, changes=changes), {}
                )
                assert saved["status"] == "saved"
                records.append(saved["data"])
            clock[0] += timedelta(minutes=1)
            svc.end_session(session["id"])
    report = pre._report(repo, "month", pre.MONTH_CUTOFF)
    target["sets"] = [dict(s, load_value=load) for s in target["sets"]]
    with training_clock(pre.START):
        template = svc.create_template("测试", plan, template_goals={"muscle_target_ids": [CHEST]})
        session = svc.start_session(template_id=template["id"])
    pre._save_state(repo, "2026-12-05T17:05:00+08:00", fatigue=0, pain=pain, muscle="chest")
    review = pre.sign(repo, session)
    assert pre.load_report(repo, report["report_id"])["markdown"] == report["markdown"]
    return review["today_reading"], records, session


def test_later_group_is_readable_without_promoting_missing_starts(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    with closing(Repository(tmp_path / "entry.db")) as repo:
        today, records, session = _recent_plan(repo)
        later = today["later_observation"]
        assert later and later["set_position"] == today["set_position"] == 4
        assert later["set_uuid"] == session["sets"][3]["set_uuid"]
        assert later["revision"] == session["sets"][3]["revision"]
        assert today["groups"][0]["set_uuid"] == session["sets"][0]["set_uuid"]
        assert today["plan_comparison"] is None
        assert later["relation"] is later["recent_direction"] is None
        assert not later["preceding_sets"] and later["missing_start"]
        assert [(p["id"], p["revision"]) for p in later["recorded_sets"]] == [
            (r["set_uuid"], r["revision"]) for r in records[:3]
        ]
        assert later["records"][-1]["id"] == records[-1]["set_uuid"]
        assert later["source_question_ids"]
        for word in ("第 4 组", "6 次", "8–12 次", "2 次", "记录合计 26 次", "180 秒", "开始本组"):
            assert word in today["action"], today["action"]
        assert "已完成" not in today["action"] and "新条件" not in today["action"]


@pytest.mark.parametrize("pain,load", [("reported", 60), ("denied", 70)])
def test_actual_limits_or_new_weight_take_priority_over_a_recorded_shortfall(
    tmp_path, monkeypatch, pain, load
):
    monkeypatch.chdir(tmp_path)
    with closing(Repository(tmp_path / "limits.db")) as repo:
        today, _, _ = _recent_plan(repo, pain=pain, load=load)
        assert not today["later_observation"] and not today["checks"]
        assert ("不适" if pain == "reported" else "70 kg") in today["action"]
        assert "下限" not in today["action"]


def test_free_target_keeps_condition_controls_and_source_facts_separate(tmp_path, monkeypatch):
    from healthzip.ui.training_bridge import build_snapshot
    from tests.integration.test_training_bridge import send

    monkeypatch.chdir(tmp_path)
    with closing(Repository(tmp_path / "reuse.db")) as repo:
        svc = TrainingService(repo)
        state = {}
        bench = (repo, svc, state)
        choice = {"exercise_id": "psa.ex.barbell_back_squat", "defer_conditions": True}
        target = "group.quadriceps"

        def add():
            session = send(bench, "start_session")["data"]
            result = send(
                bench,
                "add_exercises",
                session_id=session["id"],
                base_revision=session["revision"],
                exercises=[dict(choice, target_id=target)],
            )
            assert result["status"] == "saved"
            return build_snapshot(repo, state)["session"]["exercises"][0]

        def confirm(item, mode, **payload):
            result = send(
                bench,
                "record_conditions",
                mode=mode,
                instance_id=item["id"],
                base_revision=item["revision"],
                set_revisions={r["set_uuid"]: r["revision"] for r in item["sets"]},
                **payload,
            )
            assert result["status"] == "saved", result
            snapshot = build_snapshot(repo, state)["session"]["exercises"][0]
            assert snapshot["planned"]["muscle_target_ids"] == [target]
            return svc.get_set(item["sets"][0]["set_uuid"])

        first = add()
        assert first.get("free_recording") and not first["free_recording"]["already_recorded"]
        draft = confirm(
            first,
            "edit",
            changes={
                "new_equipment": "合成深蹲架",
                "load_basis": "external_total_kg",
                "side": "both",
                "repetition_semantics": "simultaneous",
                "rom_protocol": "自定幅度",
                "description": "高杠",
            },
        )
        row = svc.edit_set(
            draft["set_uuid"],
            dict(
                completion_state="completed",
                load_value=68,
                load_unit="kg",
                reps=9,
                rir=0,
                pain_flag=True,
                quality_status="technique_limited",
                rest_recorded_s=125,
                rest_recorded_method="manual",
            ),
            base_revision=draft["revision"],
        )
        svc.end_session(row["session_id"])
        second = add()
        assert second["free_recording"]["sources"][0]["reusable"]
        assert not second["condition"].get("load_basis_confirmed")
        next_row = confirm(second, "reuse", source=row["set_uuid"], source_revision=row["revision"])
        assert next_row["set_uuid"] != row["set_uuid"]
        assert (
            next_row["condition"]["equipment_instance_id"]
            == row["condition"]["equipment_instance_id"]
        )
        assert next_row["completion_state"] == "draft"
        for key in (
            "pain_flag",
            "quality_status",
            "reps",
            "load_value",
            "rest_recorded_s",
            "started_at",
            "ended_at",
            "rir",
        ):
            assert next_row.get(key) is None
