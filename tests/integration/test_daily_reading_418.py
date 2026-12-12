"""Synthetic, production-ledger regressions for the 4.18 pretraining entry."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timedelta
from threading import Event
from unittest.mock import patch

import pytest

from healthzip.ai.consent import NetworkConsent
from healthzip.db.repository import Repository
from healthzip.training import session_review as review
from healthzip.training.service import TrainingService
from tests.f1f4_target_fixture import SECOND, issue_target_review, seed_target_history
from tests.integration.test_monthly_followup_handoff import CHECK, _ready, _ready_third, _save_state
from tests.integration.test_muscle_judgment_issuance import _checked, _new_review, _runtime
from tests.integration.test_muscle_judgment_issuance import seeded as seeded
from tests.monthly_report_v3_fixture import seed_monthly_v3
from tests.muscle_judgment_fixture import (
    BENCH,
    CHEST,
    INCLINE,
    SESSION_CUTOFF,
    seed_judgment_user,
    training_clock,
)

DAYS = ("2026-11-09", "2026-11-16", "2026-11-23")


def _issue(repo, sid, at, name):
    with training_clock(at), patch.object(review, "timestamp", return_value=at):
        req = review.capture_request(repo, sid, request_id=name, refresh=True)
        result = review.issue_review(repo, req)
        assert result["status"] == "ready"
        assert review.load_review(repo, sid, result["review_id"]) == result["review"]
        assert review.issue_review(repo, req)["review"] == result["review"]
        return result["review"]


def _all_three(repo, trajectory, *, incline=None, fly=None):
    seed = seed_judgment_user(repo, publication_dates=DAYS, bench=trajectory, incline=incline or trajectory,
                              fly=fly or trajectory, incline_last_after=4)
    with training_clock(CHECK):
        session = TrainingService(repo).start_session(template_id=seed["templates"][CHEST])
    return seed, _issue(repo, session["id"], CHECK, "three")


@pytest.mark.parametrize(("trajectory", "direction", "word"), [
    ((10, 11, 12), "higher", "3 项动作都提高"),
    ((9, 8, 7), "lower", "3 项动作都回落"),
    ((9, 9, 9), "stable", "3 项动作都持平"),
    ((8, 12, 10), "mixed", "先升后回落"),
    ((9, 7, 7), "lower", "末两次持平"),
])
def test_signed_direction_and_all_original_revisions_without_prior_report(tmp_path, monkeypatch, trajectory, direction, word):
    monkeypatch.chdir(tmp_path)
    with closing(Repository(tmp_path / "daily.db")) as repo:
        seed, signed = _all_three(repo, trajectory)
        target, = signed["target_performance"]["targets"]
        assert all(exercise["direction"] == direction for exercise in target["exercises"])
        assert target["comparable_exercise_count"] == 3
        assert target["direction"] == direction
        assert word in signed["today_reading"]["headline"]
        assert "→".join(map(str, trajectory)) in signed["today_reading"]["brief"]
        assert "本月" not in str(signed["today_reading"])
        for action in signed["actions"]:
            records = action["recent_reading"]["records"]
            assert [p["value"] for p in records] == list(trajectory)
            for day, record in zip(DAYS, records, strict=True):
                original = seed["records"][day][action["exercise_id"]]
                assert record["record_refs"] == [original["set_uuid"]]
                assert record["revision"] == original["revision"] and record["position"] == 1
                assert record["session_exercise_id"] == original["session_exercise_id"]


def test_opposing_actuals_change_focus_and_only_partial_coverage_is_named(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    with closing(Repository(tmp_path / "mixed.db")) as repo:
        _, mixed = _all_three(repo, (10, 11, 12), incline=(9, 8, 7))
        assert mixed["target_performance"]["targets"][0]["status"] == "mixed"
        assert "分化" in mixed["today_reading"]["headline"]
        assert mixed["today_reading"]["instance_id"] == mixed["actions"][1]["instance_id"]
        assert "上斜" in mixed["today_reading"]["action"]
    with closing(Repository(tmp_path / "partial.db")) as repo:
        _, partial = _all_three(repo, (10, 11, 12), incline=(None, None, 7))
        target, = partial["target_performance"]["targets"]
        # Restoring incline moves the fly from second to third place. Neither
        # can support an uninterrupted comparison with the last workout.
        assert target["comparable_exercise_count"] == 1
        assert "3 项中 1 项" in target["headline"] and "平板" in target["headline"]
        assert "顺序" in target["brief"] and "上斜" in target["brief"]
    with closing(Repository(tmp_path / "last-partial.db")) as repo:
        _, partial = _all_three(repo, (10, 11, 12), fly=(None, None, 7))
        target, = partial["target_performance"]["targets"]
        assert target["comparable_exercise_count"] == 2
        assert "3 项中" in target["headline"] and "2 项" in target["headline"]
        assert "上斜" in target["brief"] and "都提高" not in target["headline"]


@pytest.mark.parametrize(("histories", "expected"), [
    ([(-5, 18, BENCH, 60, (8, 10)), (-2, 18, BENCH, 60, (10, 8))], "组位分化"),
    ([(-5, 9, BENCH, 60, (8,)), (-5, 18, BENCH, 60, (10,))], "同日"),
    ([(-5, 9, BENCH, 60, (8,)), (-5, 9, BENCH, 60, (10,)), (-2, 9, BENCH, 60, (9,))], "同时"),
])
def test_different_positions_and_same_day_do_not_manufacture_votes(tmp_path, histories, expected):
    database = tmp_path / "positions.db"
    cutoff = datetime.fromisoformat(CHECK)
    template, _ = seed_target_history(database, cutoff, histories, plan=(BENCH, BENCH, SECOND))
    signed = issue_target_review(database, template, cutoff)
    target, = signed["target_performance"]["targets"]
    assert target["declared_exercise_count"] == 2
    assert expected in target["headline"] + target["brief"]
    assert target["comparable_exercise_count"] == int(expected == "组位分化")


def test_protocol_missing_retains_raw_m01_even_without_period_report(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    with closing(Repository(tmp_path / "daily.db")) as repo:
        seed = seed_monthly_v3(repo)
        signed = _issue(repo, seed["plan_session_id"], CHECK, "unqualified")
        assert not repo.one("SELECT count(*) FROM joint_period_report")[0]
        target, = signed["target_performance"]["targets"]
        assert target["status"] == "insufficient"
        assert "12、10、8 次" in signed["today_reading"]["brief"]
        assert "未记录休息约定，本场先核对" in signed["today_reading"]["brief"]
        assert "都回落" not in signed["today_reading"]["headline"]


def _observation(signed, catalog=BENCH):
    return next(a for entry in signed["muscle_judgments"] for a in entry["observation_actions"]
                if a["exercise_id"] == catalog)


@pytest.mark.parametrize("change", ["refresh", "state", "plan", "corrected", "omitted"])
def test_refresh_rechecks_original_question_instead_of_replacing_the_baseline(tmp_path, monkeypatch, change):
    monkeypatch.chdir(tmp_path)
    with closing(Repository(tmp_path / "same-session.db")) as repo:
        old, current = _ready(repo, variant="omit" if change == "omitted" else None)
        first = _issue(repo, current["id"], CHECK, "initial")
        before = _observation(first)
        assert before["status"] == "observed_rise" and before["followup"]["before"] == 8
        assert before["followup"]["after"] == 10
        assert _observation(first, INCLINE)["status"] == "awaiting_observation"
        at = "2026-12-05T17:11:00+08:00"
        with training_clock(at):
            svc = TrainingService(repo)
            if change == "state":
                _save_state(repo, at, fatigue=3, pain="reported", muscle="chest")
            if change == "plan":
                row = current["exercises"][0]["sets"][0]
                svc.update_set_target(row["set_uuid"], {**row["planned"], "load_value": 65}, base_revision=row["revision"])
            if change == "corrected":
                baseline = before["followup"]["from_ref"]
                svc.edit_set(baseline["id"], {"reps": 6, "pain_flag": True, "quality_status": "technique_limited"},
                             base_revision=baseline["revision"])
        fresh = _issue(repo, current["id"], "2026-12-05T17:12:00+08:00", "refreshed")
        assert fresh["review_id"] != first["review_id"]
        assert review.load_review(repo, current["id"], first["review_id"]) == first
        now = _observation(fresh)
        assert now["prior_observation"]["source_id"] == old["report_id"]
        if change == "corrected":
            assert now["status"] == "baseline_ineligible" and "followup" not in now
            assert "6→10" not in str(fresh["today_reading"])
            return
        assert now["followup"] == before["followup"]
        assert _observation(fresh, INCLINE)["status"] == "awaiting_observation"
        today = fresh["today_reading"]
        assert "8→10" in today["followup"] and "上斜" in today["followup"]
        if change == "state":
            assert "不适" in today["action"]
        elif change == "plan":
            assert "65 kg" in today["action"] and "60 kg" in today["followup"]
        elif change == "omitted":
            assert "不加练" in today["followup"]


@pytest.mark.parametrize("mode", ["complete", "first_work", "revoked", "plan", "revision", "superseded", "offline"])
def test_local_facts_readable_before_controlled_transport_and_late_answer_never_activates(seeded, monkeypatch, mode):
    database, root, seed = seeded
    entered, release, owner = Event(), Event(), NetworkConsent(True)

    def reply(_endpoint, _config, request, _timeout):
        entered.set()
        assert release.wait(10)
        if mode == "offline":
            raise TimeoutError
        return _checked(request)

    runtime = _runtime(reply, consent=owner)
    current, request = _new_review(seeded, monkeypatch, runtime)

    def explain(pending):
        with closing(Repository(database)) as connection:
            return review.explain_live_review(connection, pending)

    with closing(Repository(database)) as repo, training_clock(SESSION_CUTOFF) as clock, ThreadPoolExecutor(max_workers=1) as pool:
        receipt, pending = review.issue_live_review(repo, request, judgment_request=runtime)
        assert pending and receipt["status"] == "ready" and not entered.is_set()
        signed = receipt["review"]
        future = pool.submit(explain, pending)
        try:
            assert entered.wait(10)
            assert review.review_state(repo, current["id"], knowledge_root=root)["review"] == signed
            assert signed["today_reading"]["action"]
            svc = TrainingService(repo)
            row = current["exercises"][0]["sets"][0]
            clock[0] += timedelta(minutes=1)
            monkeypatch.setattr(review, "timestamp", lambda: clock[0].isoformat())
            if mode == "first_work":
                svc.edit_set(row["set_uuid"], {"completion_state": "in_progress", "started_at": clock[0].isoformat()},
                             base_revision=row["revision"])
                assert review.review_state(repo, current["id"], knowledge_root=root)["status"] == "locked"
            elif mode == "revoked":
                owner.set_allowed(False)
                owner.set_allowed(True)
            elif mode == "plan":
                svc.update_set_target(row["set_uuid"], {**row["planned"], "load_value": 65}, base_revision=row["revision"])
            elif mode == "superseded":
                newer = review.capture_request(repo, current["id"], request_id="newer", refresh=True, knowledge_root=root)
                assert newer["status"] == "queued"
            elif mode == "revision":
                old = seed["records"]["2026-11-23"][BENCH]
                svc.edit_set(old["set_uuid"], {"reps": 13}, base_revision=old["revision"])
        finally:
            release.set()
        attachment = future.result(timeout=25)
        assert review.load_review(repo, current["id"], signed["review_id"]) == signed
        if mode in {"first_work", "revoked", "plan", "revision", "superseded"}:
            assert not attachment
        else:
            explanation = review.live_explanation(signed, attachment)
            assert explanation[0]["status"] == ("completed" if mode == "complete" else "unavailable")
            assert not (explanation[0].get("next_step") or {}).get("candidate")
            assert not review.live_explanation({**signed, "review_id": "unrelated"}, attachment)
            owner.set_allowed(False)
            assert not review.live_explanation(signed, attachment)


def test_locked_training_supplies_the_next_sessions_new_actual_not_a_rewrite(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    with closing(Repository(tmp_path / "next.db")) as repo:
        _, current = _ready(repo)
        _issue(repo, current["id"], CHECK, "initial")
        latest = _issue(repo, current["id"], "2026-12-05T17:12:00+08:00", "reread")
        old = _observation(latest)
        assert old["followup"]["before"] == 8 and old["followup"]["after"] == 10
        svc = TrainingService(repo)
        first = current["exercises"][0]["sets"][0]
        with training_clock("2026-12-05T17:17:00+08:00"):
            actual = svc.edit_set(first["set_uuid"], {"completion_state": "completed", "load_value": 60,
                "load_unit": "kg", "reps": 11, "rir": 2, "quality_status": "acceptable", "pain_flag": False,
                "started_at": "2026-12-05T17:16:00+08:00", "ended_at": "2026-12-05T17:16:40+08:00"},
                base_revision=first["revision"])
            svc.end_session(current["id"])
        at = "2026-12-07T17:00:00+08:00"
        with training_clock(at), patch.object(review, "timestamp", return_value=at):
            locked = review.review_state(repo, current["id"])
            assert locked["status"] == "locked" and locked["review"] == latest
            new = svc.start_session(template_id=current["template_id"])
        next_review = _issue(repo, new["id"], at, "next")
        observed = _observation(next_review)
        assert observed["prior_observation"]["source_id"] == latest["review_id"]
        assert observed["followup"]["from_ref"]["id"] == old["followup"]["points"][0]["id"]
        assert observed["followup"]["record_ids"] == [actual["set_uuid"]]
        assert observed["followup"]["before"] == 10 and observed["followup"]["after"] == 11
        assert review.load_review(repo, current["id"], latest["review_id"]) == latest


def test_corrected_target_cannot_retain_the_same_headline_as_three_eligible_exercises(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    with closing(Repository(tmp_path / "corrected-attribution.db")) as repo:
        seed, old = _all_three(repo, (9, 8, 7))
        record = seed["records"][DAYS[-1]][BENCH]
        with training_clock("2026-12-05T17:12:00+08:00"):
            TrainingService(repo).correct_set_target_attribution(record["set_uuid"], CHEST, "muscle.deltoid",
                base_revision=record["revision"], attribution_revision=0, event_id="moved")
        new = _issue(repo, old["session_id"], "2026-12-05T17:13:00+08:00", "corrected")
        assert "3 项动作都回落" in old["today_reading"]["headline"]
        assert "3 项动作都回落" not in new["today_reading"]["headline"]
        assert record["set_uuid"] not in {p["id"] for t in new["target_performance"]["targets"][0]["exercises"][0]["tracks"]
                                         for p in t["points"] if p["comparison_eligible"]}
        assert review.load_review(repo, old["session_id"], old["review_id"]) == old


def test_side_specific_proof_cannot_fill_the_other_side(tmp_path, monkeypatch):
    from tests.muscle_judgment_fixture import _items

    monkeypatch.chdir(tmp_path)
    with closing(Repository(tmp_path / "sides.db")) as repo:
        seed_judgment_user(repo, through="2026-10-01")
        svc = TrainingService(repo)
        plans = []
        for side in ("right", "left"):
            item, = _items((INCLINE,), CHEST)
            item["condition"]["side"] = side
            plans.append(item)
        for day, reps in zip(DAYS, (10, 9, 8), strict=True):
            with training_clock(day + "T18:00:00+08:00") as clock:
                session = svc.start_session()
                right = svc.add_exercise(session["id"], INCLINE, plans[0]["condition"], plans[0]["targets"],
                                         populate_sets=False)
                clock[0] += timedelta(minutes=5)
                svc.add_set(right["id"], {"completion_state": "completed", "load_value": 20, "load_unit": "kg",
                    "reps": reps, "rir": 2, "quality_status": "acceptable", "pain_flag": False,
                    "started_at": day + "T18:03:00+08:00", "ended_at": clock[0].isoformat()})
                svc.end_session(session["id"])
        with training_clock(CHECK):
            template = svc.create_template("左右分开", plans)
            draft = svc.start_session(template_id=template["id"])
        signed = _issue(repo, draft["id"], CHECK, "sides")
        right, left = signed["actions"]
        assert len(right["recent_reading"]["records"]) == 3
        assert not left["recent_reading"]["records"]
        assert "右侧" in signed["today_reading"]["headline"] and "左侧未测" in signed["today_reading"]["headline"]


def test_live_worker_exposes_current_signed_facts_while_optional_reply_waits(seeded, monkeypatch):
    from healthzip.ui import training_workbench as workbench

    database, root, _ = seeded
    entered, release = Event(), Event()

    def transport(_endpoint, _config, body, _timeout):
        entered.set()
        assert release.wait(10)
        return _checked(body)

    runtime = _runtime(transport)
    current, request = _new_review(seeded, monkeypatch, runtime)
    with training_clock(SESSION_CUTOFF), closing(Repository(database)) as repo:
        assert workbench._REVIEW_SLOTS.acquire(blocking=False)
        future = workbench._REVIEW_EXECUTOR.submit(workbench._review_worker, str(database), request, runtime)
        state = {"session_review_job": {"session_id": current["id"], "future": future}}
        try:
            receipt = future.result(timeout=10)
            assert receipt["status"] == "ready"
            assert entered.wait(10)
            workbench._collect_session_review(state)
            assert "session_review_job" not in state and state["session_review_job_public"]["phase"] == "explanation"
            assert review.review_state(repo, current["id"], knowledge_root=root)["review"] == receipt["review"]
        finally:
            release.set()
        assert receipt["explanation_future"].result(timeout=20)
        workbench._collect_session_review(state)
        assert state["session_review_job_public"]["status"] == "ready"
        assert review.live_explanation(receipt["review"], state["session_explanation"])[0]["status"] == "completed"


@pytest.mark.parametrize("no_plan", [True, False])
def test_today_distinguishes_positions_without_suggesting_an_unscheduled_retest(tmp_path, monkeypatch, no_plan):
    monkeypatch.chdir(tmp_path)
    with closing(Repository(tmp_path / "groups.db")) as repo:
        _, current = _ready_third(repo, no_plan)
        signed = _issue(repo, current["id"], CHECK, "third")
        today = signed["today_reading"]
        assert "第 1 个工作组" in today["followup"] and "第 3 个工作组" in today["followup"]
        assert "不为复测加组" in today["followup"] + today["action"]
        assert "仍回落" not in today["action"]  # only the absent third group fell
        if no_plan:
            assert "按计划" not in today["action"] and "尚未选定" in today["action"]
        else:
            assert "本场未安排" in today["followup"] and today["set_position"] == 1


def test_prior_actual_does_not_choose_between_repeated_plan_instances(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    with closing(Repository(tmp_path / "repeat.db")) as repo:
        _, current = _ready(repo, variant="repeat")
        signed = _issue(repo, current["id"], CHECK, "repeat")
        assert _observation(signed)["plan_status"] == "ambiguous_instances"
        assert "8→10" in signed["today_reading"]["followup"]
        assert "本场有多个" in signed["today_reading"]["followup"]


@pytest.mark.parametrize("repeat", [False, True])
def test_different_load_interrupts_adjacency_then_allows_a_new_pair(tmp_path, repeat):
    database = tmp_path / "weights.db"
    cutoff = datetime.fromisoformat(CHECK)
    histories = [(-9, 18, BENCH, 60, (8,)), (-6, 18, BENCH, 65, (10,)), (-3, 18, BENCH, 60, (11,))]
    if repeat:
        histories.append((-1, 18, BENCH, 60, (9,)))
    template, _ = seed_target_history(database, cutoff, histories, plan=(BENCH,))
    signed = issue_target_review(database, template, cutoff)
    target, = signed["target_performance"]["targets"]
    assert target["direction"] == ("lower" if repeat else "insufficient")
    assert "65 kg" in target["brief"] and "60 kg" in target["brief"]
    assert "较上次多" not in target["headline"] and "先升后" not in target["headline"]
    assert [p["value"] for p in signed["actions"][0]["recent_reading"]["records"]] == ([8, 10, 11, 9] if repeat else [8, 10, 11])


@pytest.mark.parametrize("surface", ["pretraining", "month"])
def test_retest_never_jumps_over_a_different_load(tmp_path, monkeypatch, surface):
    from tests.integration.test_monthly_followup_handoff import _report
    from tests.muscle_judgment_fixture import _session

    monkeypatch.chdir(tmp_path)
    with closing(Repository(tmp_path / "changed.db")) as repo:
        old, current = _ready(repo)
        mid = _session(repo, "2026-12-03", {BENCH: 5}, order=[BENCH], target=CHEST)[BENCH]
        with training_clock("2026-12-03T19:00:00+08:00"):
            TrainingService(repo).edit_set(mid["set_uuid"], {"load_value": 65}, base_revision=mid["revision"])
        final = _session(repo, "2026-12-04", {BENCH: 11}, order=[BENCH], target=CHEST)[BENCH]
        if surface == "month":
            signed = _report(repo, cutoff=CHECK, month="2026-12")
            actions = signed["multi_period"]["observation_summary"]["actions"]
        else:
            signed = _issue(repo, current["id"], CHECK, "changed")
            actions = [a for e in signed["muscle_judgments"] for a in e["observation_actions"]]
        observed = next(a for a in actions if a["exercise_id"] == BENCH and a.get("prior_observation"))
        assert observed["prior_observation"]["source_id"] == old["report_id"]
        assert observed["status"] == "incompatible_conditions"
        assert "followup" not in observed
        assert [p["value"] for p in observed["new_actuals"]] == [10, 5, 11]
        assert observed["new_actuals"][1]["id"] == mid["set_uuid"]
        assert observed["restart"]["id"] == final["set_uuid"]
        if surface == "pretraining":
            assert "中途" in signed["today_reading"]["followup"]


def test_already_signed_different_load_remains_a_separate_trace_not_a_last_session_claim(tmp_path, monkeypatch):
    from tests.integration.test_monthly_followup_handoff import _report
    from tests.monthly_report_v3_fixture import append_monthly_v3_followup

    monkeypatch.chdir(tmp_path)
    with closing(Repository(tmp_path / "known-change.db")) as repo:
        seed_monthly_v3(repo, "M07", with_plan=False)
        _report(repo)
        row = append_monthly_v3_followup(repo, bench=7)["records"][BENCH]
        with training_clock("2026-12-02T20:00:00+08:00"):
            TrainingService(repo).edit_set(row["set_uuid"], {"load_value": 65}, base_revision=row["revision"])
        _report(repo, cutoff="2026-12-03T00:00:00+08:00", month="2026-12")
        actual = append_monthly_v3_followup(repo, day="2026-12-04", bench=10)["records"][BENCH]
        new = _report(repo, cutoff=CHECK, month="2026-12")
        observed = next(a for a in new["multi_period"]["observation_summary"]["actions"]
                        if a["exercise_id"] == BENCH and a["recorded_load"] == 60)
        assert observed["status"] == "descriptive_difference"
        assert observed["followup"]["record_ids"] == [actual["set_uuid"]]
        assert observed["followup"]["intervening_actuals"][0]["id"] == row["set_uuid"]
        assert "中途" in new["markdown"] and "不跨段判升降" in new["markdown"]
