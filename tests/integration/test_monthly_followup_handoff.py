"""Signed report → new evidence → actual next plan and offline workbench projection."""
from __future__ import annotations

import json
import re
import sqlite3
from contextlib import closing
from copy import deepcopy
from datetime import datetime
from unittest.mock import patch

import pytest

from healthzip.ai.muscle_judgment import _case_packet
from healthzip.db.repository import Repository
from healthzip.state_log import save_state
from healthzip.training.service import TrainingService
from healthzip.training.session_review import capture_request, issue_review
from healthzip.training.session_review_facts import build_session_review
from healthzip.ui.training_bridge import _session_review_reading
from healthzip.workflows.period_report import create_report, load_report
from tests.integration.test_muscle_judgment_issuance import _new_review, _runtime
from tests.integration.test_muscle_judgment_issuance import seeded as seeded
from tests.monthly_report_v3_fixture import (
    CUTOFF,
    append_monthly_v3_followup,
    plan_items,
    seed_monthly_v3,
)
from tests.muscle_judgment_fixture import (
    BENCH,
    CHEST,
    FLY,
    INCLINE,
    _items,
    _session,
    seed_judgment_user,
    training_clock,
)

START = "2026-12-05T17:00:00+08:00"
CHECK = "2026-12-05T17:10:00+08:00"


def _clock(at):
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime.fromisoformat(at).astimezone(tz)
    return Clock


def _report(repo, *, cutoff=CUTOFF, month="2026-11", mode="strict"):
    analysis = {"cutoff_time": cutoff, "timezone": "Asia/Shanghai", "selection_context": {}}
    with patch("healthzip.workflows.period_report.datetime", _clock(cutoff)):
        return create_report(repo, analysis, period="month", report_month=month, mode=mode, knowledge_root=".local/knowledge")


def _action(report, exercise=BENCH):
    return next(a for a in report["multi_period"]["observation_summary"]["actions"]
                if a["exercise_id"] == exercise)


@pytest.mark.parametrize("revision,expected", [
    ("value", "observed_rise"),
    ("restricted", "baseline_ineligible"),
    ("quality_only", "baseline_ineligible"),
    ("deleted", "baseline_not_in_current_evidence"),
    ("moved", "baseline_not_in_current_evidence"),
    ("new_restricted", "new_record_ineligible"),
])
def test_signed_anchor_must_still_belong_and_be_comparable(tmp_path, monkeypatch, revision, expected):
    monkeypatch.chdir(tmp_path)
    with closing(Repository(tmp_path / "revised.db")) as repo:
        seed = seed_monthly_v3(repo, "M07", with_plan=False)
        original = _report(repo)
        old = seed["sessions"]["2026-11-25"]["records"][BENCH]
        service = TrainingService(repo)
        uid = old["set_uuid"]
        with training_clock("2026-12-01T12:00:00+08:00"):
            if revision == "deleted":
                service.delete_set(uid, base_revision=old["revision"])
            elif revision == "moved":
                service.correct_set_target_attribution(uid, CHEST, "muscle.deltoid",
                    base_revision=old["revision"], attribution_revision=0, event_id="transfer")
            elif revision != "new_restricted":
                change = {"reps": 6} if revision != "quality_only" else {}
                if revision != "value":
                    change.update(pain_flag=True, quality_status="technique_limited")
                service.edit_set(uid, change, base_revision=old["revision"], event_id="correction")
        actual = append_monthly_v3_followup(repo, bench=10)["records"][BENCH]
        if revision == "new_restricted":
            with training_clock("2026-12-02T23:00:00+08:00"):
                service.edit_set(actual["set_uuid"], {"pain_flag": True}, base_revision=actual["revision"])
        report = _report(repo, cutoff="2026-12-03T00:00:00+08:00", month="2026-12")
        action = _action(report)
        assert action["status"] == expected
        assert action["prior_observation"]["baseline"]["value"] == 8
        assert action["prior_observation"]["baseline"]["id"] == uid
        if revision == "value":
            assert action["followup"]["before"] == 6 and action["followup"]["after"] == 10
        else:
            assert "followup" not in action
            assert action["latest_actual"]["id"] == actual["set_uuid"]
            assert action["latest_actual"]["value"] == 10
            assert "6→10" not in report["markdown"]
        if revision in {"restricted", "quality_only"}:
            assert action["baseline_revision_change"]["current"]["comparison_eligible"] is False
            assert "不能直接" in report["markdown"] and "订正" in report["markdown"]
        assert load_report(repo, original["report_id"])["markdown"] == original["markdown"]
        assert load_report(repo, report["report_id"])["markdown"] == report["markdown"]


def test_signed_followup_retains_intermediate_points_and_previous_observation(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    with closing(Repository(tmp_path / "timeline.db")) as repo:
        seed_monthly_v3(repo, with_plan=False)
        first = _report(repo)
        append_monthly_v3_followup(repo, bench=10)
        append_monthly_v3_followup(repo, day="2026-12-04", bench=7)
        report = _report(repo, cutoff=CHECK, month="2026-12")
        action = _action(report)
        assert action["prior_observation"]["source_id"] == first["report_id"]
        assert action["status"] == "observed_fall"
        assert [p["value"] for p in action["followup"]["points"]] == [10, 7]
        assert "8→10→7" in report["markdown"]
        append_monthly_v3_followup(repo, day="2026-12-06", bench=9)
        next_report = _report(repo, cutoff="2026-12-07T12:00:00+08:00", month="2026-12")
        updated = _action(next_report)
        assert updated["prior_observation"]["source_id"] == report["report_id"]
        assert updated["followup"]["before"] == 7 and updated["followup"]["after"] == 9
        assert load_report(repo, report["report_id"])["markdown"] == report["markdown"]


def _save_state(repo, at, **values):
    with closing(sqlite3.connect(":memory:")) as clock:
        def stamp(fmt, value):
            return clock.execute("SELECT strftime(?,?)", (fmt, at if value == "now" else value)).fetchone()[0]

        repo.conn.create_function("strftime", 2, stamp)
        try:
            from healthzip.training.history_candidates import _instant_microseconds

            with patch("healthzip.state_log.datetime", _clock(at)), patch(
                "healthzip.db.publication._publication_time", return_value=(at, _instant_microseconds(at))
            ):
                save_state(repo, **values)
        finally:
            repo.conn.create_function("strftime", 2, None)


def _ready(repo, *, strict=True, load=60, variant=None):
    if strict:
        seed_judgment_user(repo, bench=(8, 8, 8, 9, 12, 8), incline=(8, 8, 8, 9, 12, 8), incline_last_after=10)
        items = _items((BENCH, INCLINE, FLY), CHEST)
    else:
        seed_monthly_v3(repo, with_plan=False)
        items = plan_items()
    old = _report(repo)
    if strict:
        _session(repo, "2026-12-02", {BENCH: 10}, order=[BENCH], target=CHEST)
    else:
        append_monthly_v3_followup(repo, bench=10)
    items[0]["targets"]["sets"][0].update(load_value=load, rir=2)
    if variant == "repeat":
        items.append(deepcopy(items[0]))
    elif variant == "omit":
        items.pop(1)
    service = TrainingService(repo)
    with training_clock(START):
        template = service.create_template("合成计划", items, template_goals={"muscle_target_ids": [CHEST]})
        new = service.start_session("练前核对", template_id=template["id"], template_version=template["version"],
                                    started_at=START)
    return old, new


def _read(repo, new):
    with training_clock(CHECK), patch("healthzip.training.session_review.timestamp", return_value=CHECK):
        req = capture_request(repo, new["id"], request_id="test")
        visible = TrainingService(repo).session_as_of(new["id"], cutoff_time=req["cutoff_time"])
        data = build_session_review(repo, visible, cutoff_time=CHECK, dependencies=req["dependencies"],
                                    knowledge_root=req["knowledge_root"], with_judgment=True)
        result = issue_review(repo, req)
        assert result["status"] == "ready"
        ui = _session_review_reading(repo, new, {})
        assert issue_review(repo, req)["review"] == result["review"]
    entry = next(e for e in result["review"]["muscle_judgments"] if e["target_id"] == CHEST)
    return data, entry["observation_actions"], ui["review"]["muscle_judgment_reading"][0]


@pytest.mark.parametrize("strict,load", [(True, 65), (True, 60), (False, 60)])
def test_local_pain_and_real_plan_reach_ready_workbench(tmp_path, monkeypatch, strict, load):
    monkeypatch.chdir(tmp_path)
    with closing(Repository(tmp_path / "review.db")) as repo:
        old, new = _ready(repo, strict=strict, load=load)
        _save_state(repo, "2026-12-05T17:05:00+08:00", pain="reported", fatigue=3, muscle="chest")
        data, actions, ui = _read(repo, new)
        case, = data["_muscle_judgment_cases"]
        assert {o["metric"] for o in case["body"]} >= {"STATE-PAIN", "STATE-FATIGUE"}
        for allow_sensitive in (False, True):
            outgoing = json.dumps(_case_packet(case, allow_sensitive)[0])
            assert "STATE-PAIN" not in outgoing and "STATE-FATIGUE" not in outgoing
        bench = next(a for a in actions if a["exercise_id"] == BENCH)
        assert bench["prior_observation"]["source_id"] == old["report_id"]
        plan = bench["plan"]
        assert plan["instance_id"] == new["exercises"][0]["id"]
        assert plan["template_version"] == new["template_version"]
        assert plan["targets"]["sets"] == [{"load_value": load, "load_unit": "kg",
            "load_basis": "external_total_kg", "reps_min": 8, "reps_max": 12, "rir": 2}]
        assert bench["plan_status"] == ("conditions_changed" if load != 60 else "selected")
        assert bench["status"] == ("observed_rise" if strict else "descriptive_difference")
        assert (bench["followup"]["before"], bench["followup"]["after"]) == (8, 10)
        assert bench["local_applicability"]["status"] == "restricted"
        assert all(opt["load"] is None for group in data["actions"][0]["groups"] for opt in group["options"])
        text = json.dumps(ui["observation_actions"], ensure_ascii=False)
        assert "8→10" in text and "上斜" in text and "待观察" in text
        assert "不适" in text and "不为复测" in text
        assert ("条件已改" in text) == (load != 60)
        assert strict or "休息" in text


@pytest.mark.parametrize("state,status", [
    ("denied", "conditional"), ("unknown", "verify"), ("none", "verify"), ("fatigue", "fatigue"),
    ("expired", "verify"), ("superseded", "conditional"), ("other", "verify"),
])
def test_local_state_is_timed_and_scoped(tmp_path, monkeypatch, state, status):
    monkeypatch.chdir(tmp_path)
    with closing(Repository(tmp_path / "state.db")) as repo:
        _, new = _ready(repo)
        if state in {"expired", "superseded", "other"}:
            at = ("2026-12-04" if state == "expired" else "2026-12-05") + "T16:00:00+08:00"
            _save_state(repo, at, pain="reported", muscle="other" if state == "other" else "chest")
        if state in {"denied", "superseded", "unknown", "fatigue"}:
            _save_state(repo, "2026-12-05T17:01:00+08:00", pain=state if state == "unknown" else "denied",
                        fatigue=3 if state == "fatigue" else 0, muscle="chest")
        data, actions, ui = _read(repo, new)
        bench = next(a for a in actions if a["exercise_id"] == BENCH)
        assert bench["local_applicability"]["status"] == status
        assert status in {a["local_applicability"]["status"] for a in ui["observation_actions"]}
        if state == "fatigue":
            assert all("fatigue_requires_current_review" in opt["metric"]["candidate_applicability"]["reason_codes"]
                       for group in data["actions"][0]["groups"] for opt in group["options"])


@pytest.mark.parametrize("variant,exercise,status", [("repeat", BENCH, "ambiguous_instances"), ("omit", INCLINE, "not_scheduled")])
def test_duplicate_and_omitted_plan_instances(tmp_path, monkeypatch, variant, exercise, status):
    monkeypatch.chdir(tmp_path)
    with closing(Repository(tmp_path / "instances.db")) as repo:
        _, new = _ready(repo, variant=variant)
        data, actions, ui = _read(repo, new)
        plan = data["_muscle_judgment_cases"][0]["plan"]
        assert {p["instance_id"] for p in plan} == {e["id"] for e in new["exercises"]}
        selected = next(a for a in actions if a["exercise_id"] == exercise)
        assert selected["plan_status"] == status and selected["plan"] is None
        text = json.dumps(ui["observation_actions"], ensure_ascii=False)
        assert ("多个" if variant == "repeat" else "本场不安排") in text


def test_blocked_baseline_cannot_reappear_after_another_report(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    with closing(Repository(tmp_path / "blocked.db")) as repo:
        seed = seed_monthly_v3(repo, "M07", with_plan=False)
        original = _report(repo)
        old = seed["sessions"]["2026-11-25"]["records"][BENCH]
        with training_clock("2026-12-01T12:00:00+08:00"):
            TrainingService(repo).edit_set(old["set_uuid"], {"reps": 6, "pain_flag": True,
                "quality_status": "technique_limited"}, base_revision=old["revision"])
        added = append_monthly_v3_followup(repo, bench=10)["records"][BENCH]
        first = _report(repo, cutoff="2026-12-03T00:00:00+08:00", month="2026-12")
        assert _action(first)["status"] == "baseline_ineligible"
        assert _action(first)["restart"]["id"] == added["set_uuid"]
        append_monthly_v3_followup(repo, day="2026-12-04", bench=9)
        later = _report(repo, cutoff=CHECK, month="2026-12")
        update = _action(later)
        assert update["prior_observation"]["source_id"] == first["report_id"]
        assert update["prior_observation"]["retired_baseline"]["id"] == old["set_uuid"]
        assert update["followup"]["from_ref"]["id"] == added["set_uuid"]
        assert update["followup"]["before"] == 10 and update["followup"]["after"] == 9
        # Dates such as 2026-11-16→2026-11-21 are unrelated to the invalid six repetitions.
        assert not re.search(r"(?<![0-9-])6→", later["markdown"])
        assert "旧记录不参与" in later["markdown"]
        assert load_report(repo, original["report_id"])["markdown"] == original["markdown"]
        assert load_report(repo, first["report_id"])["markdown"] == first["markdown"]


def test_previous_session_answers_expire_without_changing_signed_review(tmp_path, monkeypatch):
    from healthzip.training.session_review import load_review, review_state

    monkeypatch.chdir(tmp_path)
    with closing(Repository(tmp_path / "expired.db")) as repo:
        _, new = _ready(repo)
        _save_state(repo, "2026-12-05T17:05:00+08:00", pain="denied", fatigue=0, muscle="chest")
        _read(repo, new)
        with patch("healthzip.training.session_review.timestamp", return_value=CHECK):
            previous = review_state(repo, new["id"])["review"]
        with patch("healthzip.training.session_review.timestamp", return_value="2026-12-06T00:00:00+08:00"):
            status = review_state(repo, new["id"])
            assert status["status"] == "stale"
            assert load_review(repo, new["id"], previous["review_id"]) == previous


def _more_sets(repo, day, reps):
    from datetime import timedelta

    from tests.muscle_judgment_fixture import _condition, _selection

    service = TrainingService(repo)
    started = datetime.fromisoformat(day + "T18:00:00+08:00")
    with training_clock(started) as clock:
        session = service.start_session("多组记录", started_at=started.isoformat(),
                                        session_goals={"muscle_target_ids": [CHEST]})
        instance = service.add_exercise(session["id"], BENCH, _condition(BENCH), targets=_selection(CHEST, 1),
                                        populate_sets=False)
        for n, value in enumerate((8, 8, reps), 1):
            start = started + timedelta(minutes=n * 3)
            clock[0] = start - timedelta(seconds=30)
            draft = service.add_set(instance["id"], {"completion_state": "draft", "set_type": "work"})
            clock[0] = start + timedelta(seconds=30)
            service.edit_set(draft["set_uuid"], {"completion_state": "completed", "set_type": "work",
                "load_value": 60, "load_unit": "kg", "reps": value, "rir": 2, "quality_status": "acceptable",
                "pain_flag": False, "started_at": start.isoformat(), "ended_at": clock[0].isoformat()},
                base_revision=draft["revision"])
        service.end_session(session["id"], ended_at=clock[0].isoformat())


def _ready_third(repo, no_plan):
    from tests.muscle_judgment_fixture import _condition, _selection

    seed_judgment_user(repo)
    _more_sets(repo, "2026-11-26", 8)
    _more_sets(repo, "2026-11-28", 7)
    signed = _report(repo)
    assert any(a["set_position"] == 3 for a in signed["multi_period"]["observation_summary"]["actions"])
    service = TrainingService(repo)
    with training_clock(START):
        if no_plan:
            draft = service.start_session("自由记录", started_at=START, session_goals={"muscle_target_ids": [CHEST]})
            service.add_exercise(draft["id"], BENCH, _condition(BENCH), targets=_selection(CHEST, 1),
                                 populate_sets=False)
            new = service.get_session(draft["id"])
        else:
            items = _items((BENCH,), CHEST)
            work = items[0]["targets"]["sets"][0]
            items[0]["targets"]["sets"] = [{**work, "set_type": "warmup"}, work, work]
            template = service.create_template("计划", items, template_goals={"muscle_target_ids": [CHEST]})
            new = service.start_session(template_id=template["id"], started_at=START)
    return signed, new


@pytest.mark.parametrize("no_plan", [True, False])
def test_signed_third_work_set_cannot_claim_a_slot_in_two_set_plan(tmp_path, monkeypatch, no_plan):
    monkeypatch.chdir(tmp_path)
    with closing(Repository(tmp_path / "position.db")) as repo:
        signed, new = _ready_third(repo, no_plan)
        data, actions, ui = _read(repo, new)
        third = next(a for a in actions if a["set_position"] == 3 and a["exercise_id"] == BENCH)
        assert third["prior_observation"]["source_id"] == signed["report_id"]
        assert third["plan"] is None
        assert third["plan_status"] == ("not_selected" if no_plan else "group_not_scheduled")
        sets = data["_muscle_judgment_cases"][0]["plan"][0]["targets"]["sets"]
        assert len(sets) == (0 if no_plan else 2)
        assert ("尚未选定" if no_plan else "不为复测加组") in json.dumps(ui, ensure_ascii=False)


def test_state_reading_requires_original_time_source_scope_and_scale():
    from healthzip.training.daily_decisions import session_applicability, session_state_observations

    row = {"id": "subjective_log:1", "observed_at": START, "available_at": START,
           "value": 3, "muscle": "chest", "scale_version": "custom"}
    metric = {"value": {"observations": [row]}, "source_record_ids": [row["id"]]}
    readings = session_state_observations({"metrics": {"STATE-FATIGUE": metric, "STATE-RHR": metric}},
                                          CHECK, "Asia/Shanghai")
    assert len(readings) == 1 and readings[0]["response_label"] is None
    assert session_applicability(readings, [], ["chest"])["status"] == "verify"
    for missing in ({"available_at": None}, {"observed_at": None}, {"id": "unbound"}, {"observed_at": "malformed"},
                    {"available_at": "2026-12-06T00:00:00+08:00"}):
        m = {**metric, "value": {"observations": [{**row, **missing}]}}
        assert not session_state_observations({"metrics": {"STATE-FATIGUE": m}}, CHECK, "Asia/Shanghai")


def test_permissions_withdrawn_still_show_followup_without_candidates(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    with closing(Repository(tmp_path / "permissions.db")) as repo:
        _, new = _ready(repo)
        _save_state(repo, "2026-12-05T17:05:00+08:00", pain="reported", muscle="chest")
        _read(repo, new)
        with patch("healthzip.training.session_review.timestamp", return_value=CHECK), patch(
            "healthzip.training.session_review.review_reading_status", return_value="rule_revoked"
        ):
            ui = _session_review_reading(repo, new, {})["review"]
        assert all(not a["groups"] for a in ui["actions"])
        assert "8→10" in json.dumps(ui["muscle_judgment_reading"], ensure_ascii=False)
        assert "不为复测" in json.dumps(ui["muscle_judgment_reading"], ensure_ascii=False)


@pytest.mark.parametrize("pain,fatigue", [("reported", 0), ("denied", 3)])
def test_local_state_stops_inapplicable_judgment_before_transport(seeded, monkeypatch, pain, fatigue):
    calls = []

    def transport(*args, **kwargs):
        calls.append(args)
        pytest.fail("A current local restriction must prevent any network request.")

    runtime = _runtime(transport)
    database, _, _ = seeded
    with closing(Repository(database)) as repo:
        _save_state(repo, "2026-12-05T17:05:00+08:00", pain=pain, fatigue=fatigue, muscle="chest")
    _, request = _new_review(seeded, monkeypatch, runtime, at=CHECK)
    with closing(Repository(database)) as repo:
        result = issue_review(repo, request, judgment_request=runtime)
    assert result["status"] == "ready"
    judgment, = result["review"]["muscle_judgments"]
    assert judgment["status"] == "unavailable"
    assert judgment["reason_code"] == "pretraining_action_not_applicable"
    assert not calls


def test_new_load_has_its_own_track_and_does_not_replace_pending_observation(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    with closing(Repository(tmp_path / "tracks.db")) as repo:
        seed_monthly_v3(repo, "M07", with_plan=False)
        original = _report(repo)
        old = _action(original)
        changed = append_monthly_v3_followup(repo, bench=7)["records"][BENCH]
        with training_clock("2026-12-02T20:00:00+08:00"):
            TrainingService(repo).edit_set(changed["set_uuid"], {"load_value": 65},
                                           base_revision=changed["revision"])
        other = _report(repo, cutoff="2026-12-03T00:00:00+08:00", month="2026-12")
        by_load = {a["recorded_load"]: a for a in other["multi_period"]["observation_summary"]["actions"]
                   if a["exercise_id"] == BENCH}
        assert by_load[65]["baseline"]["id"] == changed["set_uuid"]
        assert by_load[60]["baseline"]["id"] == old["baseline"]["id"]
        assert by_load[60]["status"] == "incompatible_conditions" and "followup" not in by_load[60]
        assert "原条件仍待观察" in other["markdown"]
        actual = append_monthly_v3_followup(repo, day="2026-12-04", bench=10)["records"][BENCH]
        new = _report(repo, cutoff=CHECK, month="2026-12")
        by_load = {a["recorded_load"]: a for a in new["multi_period"]["observation_summary"]["actions"]
                   if a["exercise_id"] == BENCH}
        assert by_load[60]["followup"]["record_ids"] == [actual["set_uuid"]]
        assert by_load[60]["followup"]["from_ref"]["id"] == old["baseline"]["id"]
        assert by_load[65]["baseline"]["id"] == changed["set_uuid"] and "followup" not in by_load[65]


def test_earlier_training_discovered_later_is_not_a_retest(tmp_path, monkeypatch):
    from tests.integration.test_observation_business_horizon import (
        _complete_late_november_bench,
        _november_bench_draft,
    )

    monkeypatch.chdir(tmp_path)
    with closing(Repository(tmp_path / "late.db")) as repo:
        seed_monthly_v3(repo, "M07", with_plan=False)
        session, draft = _november_bench_draft(repo)
        actual = append_monthly_v3_followup(repo, day="2026-11-30", bench=7)["records"][BENCH]
        original = _report(repo)
        assert _action(original)["baseline"]["id"] == actual["set_uuid"]
        late = _complete_late_november_bench(repo, session, draft)
        assert _report(repo, cutoff="2026-12-03T00:00:00+08:00") == original
        revised = _report(repo, cutoff="2026-12-03T00:00:00+08:00", mode="retrospective")
        action = _action(revised)
        assert action["status"] == "awaiting_observation" and "followup" not in action
        assert action["baseline"]["id"] == actual["set_uuid"]
        assert late["set_uuid"] in action["finding_refs"]
        assert load_report(repo, original["report_id"])["markdown"] == original["markdown"]
