"""The expectations come from the input set IDs and clocks, never the chosen UI links."""
from contextlib import closing

import pytest

from healthzip.db.repository import Repository
from healthzip.training.semantics import TrainingError
from healthzip.training.service import TrainingService
from healthzip.workflows.period_report import load_report
from healthzip.workflows.report_catalog import report_finding_links, trajectory_detail
from healthzip.workflows.report_objects import read_multi_period
from tests.decision_fixture_419 import seed_ordinary
from tests.muscle_judgment_fixture import BENCH, CHEST, INCLINE
from tests.weekly_fixture import seed_week
from tools.weekly_replay import issue


def summary(repo, report):
    return read_multi_period(repo, report, fields=("observation_summary",))["observation_summary"]


@pytest.mark.parametrize("kind", ["ordinary", "category", "no_protocol", "free", "single", "mixed",
                                  "session", "exercise", "history"])
def test_ordinary_has_its_own_originals_without_inventing_an_attribution(tmp_path, kind):
    with closing(Repository(tmp_path / "test.db")) as repo:
        options, rows = seed_ordinary(repo, kind)
        report = issue(repo, options)
        saved = load_report(repo, report["report_id"])
        assert saved["markdown"] == report["markdown"]
        s = summary(repo, saved)
        assert s and s["brief"]["action"] and all(v in saved["markdown"] for v in s["brief"].values())
        expected = {r["id"]: r for r in rows}
        assigned = kind in {"mixed", "session", "exercise"}
        assert bool(saved.get("muscle_judgments")) == bool(s["targets"]) == assigned
        assert ("胸大肌" in s["brief"]["finding"]) == assigned
        assert "平板" in s["brief"]["finding"]
        assert s["coverage"]["recorded_work_sets"] == sum(r["day"] == "2026-11-25" for r in rows)
        if kind == "history":
            assert "历史" in s["brief"]["finding"] and "上次关注" not in str(s["brief"])
            assert s["last_training_date"] is None
        elif kind == "free":
            assert "8 次" in s["brief"]["finding"] and "器械" in s["brief"]["finding"]
            assert "10→8" not in str(s["brief"])
        elif kind == "single":
            assert "8 次" in s["brief"]["finding"] and "起点" in str(s["brief"])
        else:
            assert "10→8" in s["brief"]["finding"] and "60 kg" in s["brief"]["finding"]
            assert "少 2 次" in s["brief"]["finding"] and "第 1" in s["brief"]["finding"]
        if kind == "mixed":
            assert "上斜" in s["brief"]["finding"]
            assert {p["exercise_id"] for p in s["records"]} == {BENCH, INCLINE}
        assert s["records"] and len(s["records"]) == len({p["id"] for p in s["records"]})
        if kind == "no_protocol":
            assert all(not p["condition"].get("protocol") for p in s["records"])
        visited = set()
        for link in report_finding_links(repo, saved):
            if link.get("observation_role") != "finding":
                continue
            for item in link["observations"]:
                row = expected[item["record_ref"]]
                assert item["revision"] == row["revision"]
                assert item["occurred_at"] == row["occurred_at"]
                assert item["exercise_id"] == row["exercise"]
                assert item["session_exercise_id"] == row["instance"]
                detail = trajectory_detail(repo, saved["report_id"], item["series_id"], date=item["date"],
                                           session_id=item["session_id"], record_ref=row["id"])["items"]
                assert len(detail) == 1 and detail[0]["row"]["reps"] == row["reps"]
                visited.add(row["id"])
        assert {r["id"] for r in rows if r["day"] == rows[-1]["day"]} <= visited


def test_load_change_is_not_a_reason_to_open_the_stable_exercise(tmp_path):
    with closing(Repository(tmp_path / "load.db")) as repo:
        report = issue(repo, seed_week(repo, "load"))
        s = summary(repo, report)
        body = next(e for e in s["evidence"] if e["role"] == "body")
        assert "上斜" in body["text"] and "450→450 分钟" in body["text"]
        assert s["brief_links"]["body"]
        by_ref = {p["id"]: p for p in s["records"]}
        assert [by_ref[k]["date"] for k in body["refs"]] == ["2026-11-21", "2026-11-25"]
        assert all(by_ref[k]["exercise_id"] == INCLINE for k in body["refs"])
        assert s["coverage"]["distinct_main_sleep_nights"] == 1
        assert s["comparison_sleep_nights"] == 2
        assert [p["date"] for p in s["records"][:3]] == ["2026-11-25"] * 3
        assert "上斜" in s["brief"]["action"] and "上斜" in str(s["brief"])
        assert "缺少可比的练前身体配对" not in s["brief"]["body"]


@pytest.mark.parametrize("case", ["W07", "W08"])
def test_history_is_not_a_signed_followup(tmp_path, case):
    with closing(Repository(tmp_path / "history.db")) as repo:
        report = issue(repo, seed_week(repo, case))
        s = summary(repo, report)
        assert "上次关注" not in s["brief"]["finding"]
        assert "平板" in s["brief"]["finding"] and s["brief_links"]["finding"]
        assert all(p["phase"] != "in_period" for p in s["records"])


def test_first_assignment_is_explicit_versioned_and_does_not_modify_frozen_sets(tmp_path):
    with closing(Repository(tmp_path / "user.db")) as repo:
        inputs, rows = seed_ordinary(repo)
        old = issue(repo, inputs)
        svc = TrainingService(repo)
        row = rows[-1]
        original = svc.get_set(row["id"])
        kwargs = {"base_revision": row["revision"], "attribution_revision": 0}
        receipt = svc.confirm_set_target_attribution(row["id"], CHEST, event_id="confirm", **kwargs)
        assert receipt["status"] == "saved"
        assert svc.confirm_set_target_attribution(row["id"], CHEST, event_id="confirm", **kwargs)["status"] == "saved"
        with pytest.raises(TrainingError):
            svc.confirm_set_target_attribution(row["id"], CHEST, event_id="duplicate", **kwargs)
        assert svc.get_set(row["id"]) == original
        assert load_report(repo, old["report_id"])["markdown"] == old["markdown"]
        assert not issue(repo, inputs).get("muscle_judgments")
        later = issue(repo, dict(inputs, cutoff_time="2027-01-01T12:00:00+08:00"), week_start="2026-11-23")
        assert [case["target_id"] for case in later["muscle_judgments"]] == [CHEST]


def test_same_work_position_after_a_warmup_is_not_the_second_work_set(tmp_path):
    with closing(Repository(tmp_path / "warm.db")) as repo:
        options, rows = seed_ordinary(repo, "warmup")
        for period in ("month", "week"):
            report = issue(repo, options, period)
            s = summary(repo, report)
            actuals = {r["id"] for r in rows}
            assert {p["id"] for p in s["records"]} == actuals
            assert {p["set_position"] for p in s["records"]} == {1}
            assert s["records"] and all(p["value"] != 5 for p in s["records"])
            assert "第 2 组" not in s["brief"]["finding"]


def test_skipped_work_slots_and_missing_ordinals_do_not_collapse():
    from healthzip.workflows.longitudinal import with_work_positions

    rows = [dict(session_exercise_id=key, set_number=n, set_type=kind, completion_state=state)
            for key, n, kind, state in (("a", 4, "work", "completed"), ("a", 2, "work", "skipped"),
                                        ("a", 1, "warmup", "completed"), ("b", 2, "work", "completed"))]
    mapped = with_work_positions(rows)
    assert [r.get("set_position", r["set_number"]) for r in mapped] == [3, 1, 1, 2]
    assert [r["set_number"] for r in mapped] == [4, 2, 1, 2]
    assert all("set_position" not in raw for raw in rows)


def test_one_task_with_two_declarations_in_the_same_week_does_not_merge_evidence(tmp_path):
    from tests.muscle_judgment_fixture import training_clock

    with closing(Repository(tmp_path / "partial.db")) as repo:
        options, rows = seed_ordinary(repo)
        svc = TrainingService(repo)
        with training_clock("2026-11-28T10:00:00+08:00"):
            last = rows[-1]
            svc.confirm_set_target_attribution(last["id"], CHEST, base_revision=last["revision"],
                                               attribution_revision=0, event_id="assign-one")
        report = issue(repo, options, "week", week_start="2026-11-23")
        signed = summary(repo, report)
        assert signed["coverage"]["recorded_work_sets"] == 1
        assert not signed["action_groups"]
        assert "10→8" not in signed["brief"]["finding"]
        assert [p["id"] for p in signed["records"] if p["phase"] == "in_period"] == [last["id"]]
    with closing(Repository(tmp_path / "partial2.db")) as repo:
        options, rows = seed_ordinary(repo, "partial")
        signed = summary(repo, issue(repo, options))
        assert signed["coverage"]["recorded_work_sets"] == 2
        assert signed["targets"] and signed["action_groups"]
        assert "按动作看" in signed["brief"]["finding"] and "胸大肌" in signed["brief"]["finding"]
        by_id = {r["id"]: r for r in rows}
        for item in signed["evidence"]:
            for ref in item["refs"]:
                assert bool(item["target_id"]) == bool(by_id[ref]["declared"]), item
        for claim in signed["brief_claims"]:
            if claim["role"] == "finding" and "平板" in claim["text"]:
                assert len(claim["evidence"]) == 1


def test_signing_a_week_does_not_replace_the_monthly_trajectory_with_repeated_waits(tmp_path):
    from tests.pretraining_fixture_419 import MONTH_CUTOFF, WEEK_CUTOFF, _report, scenario

    with closing(Repository(tmp_path / "series.db")) as repo:
        scenario(repo, "diverge-plain", issue=False)
        week = _report(repo, "week", WEEK_CUTOFF)
        month = _report(repo, "month", MONTH_CUTOFF)
        s = summary(repo, month)
        assert {a["prior_observation"]["source_id"] for a in s["actions"]} == {week["report_id"]}
        brief = s["brief"]
        assert "第 2 组" in brief["finding"] and "第 3 组" in brief["finding"]
        assert "12 次" in brief["finding"] and "5 次" in brief["finding"]
        assert "第 2 组" in brief["action"] and "第 3 组" in brief["action"]
        assert brief["finding"].count("待观察") <= 1


def test_opposite_positions_of_one_lift_with_another_stable_lift(tmp_path):
    from tests.transfer_fixture_419 import populate

    with closing(Repository(tmp_path / "mix.db")) as repo:
        (week, month), *_ = populate(repo)
        s = summary(repo, week)
        assert "动作方向分化" not in s["brief"]["finding"]
        assert "不同组位方向分化" in s["brief"]["finding"]
        assert "9→7" in s["brief"]["finding"]
        follow = summary(repo, month)["brief"]
        assert "第 2 组" in follow["action"] and "7 次" in follow["finding"]


def test_first_signed_original_and_shared_loads_are_clear(tmp_path):
    with closing(Repository(tmp_path / "couple.db")) as repo:
        load = summary(repo, issue(repo, seed_week(repo, "load")))
        for role in ("finding", "body", "action"):
            first = load["evidence"][load["brief_links"][role][0]]
            assert "上斜" in first["text"]
    with closing(Repository(tmp_path / "two.db")) as repo:
        text = summary(repo, issue(repo, seed_week(repo, "W02")))["brief"]["finding"]
        assert "60 kg" in text and "每只20 kg" in text and "第 1 组" in text


@pytest.mark.parametrize("action", ["stale", "deleted", "declared", "unknown"])
def test_optional_declaration_rejects_unavailable_sets(tmp_path, action):
    from tests.muscle_judgment_fixture import BACK, training_clock

    with closing(Repository(tmp_path / "a.db")) as repo:
        _, rows = seed_ordinary(repo, "exercise" if action == "declared" else "ordinary")
        raw = rows[-1]
        service = TrainingService(repo)
        revision = raw["revision"]
        with training_clock("2026-11-30T12:00:00+08:00"):
            if action == "stale":
                service.edit_set(raw["id"], {"reps": 9}, base_revision=revision)
            if action == "deleted":
                service.delete_set(raw["id"], base_revision=revision)
                revision = service.get_set(raw["id"])["revision"]
            with pytest.raises(TrainingError):
                service.confirm_set_target_attribution(raw["id"], None if action == "unknown" else BACK,
                                                       base_revision=revision, attribution_revision=0)
            assert not repo.rows("SELECT 1 FROM training_event WHERE action='confirm_set_target_attribution' AND status='applied'")


def test_previous_visit_before_an_empty_week_and_maintaining_multiple_increases(tmp_path):
    from tests.transfer_fixture_419 import populate

    with closing(Repository(tmp_path / "gap.db")) as repo:
        (week, month), *_ = populate(repo, curl=True)
        w, m = summary(repo, week)["brief"], summary(repo, month)["brief"]
        assert "15 日到 27 日" in w["finding"] and "上周无同组记录" in w["finding"]
        assert "3 场" in w["finding"] and "2 次增加" in w["finding"]
        assert "能否保持" in w["action"] and "能否保持" in m["action"]
        assert "一次增加" not in m["update"]


def test_ordinary_month_cannot_hide_a_declining_second_group_behind_a_flat_first(tmp_path):
    from tests.muscle_judgment_fixture import training_clock
    from tests.pretraining_fixture_419 import MONTH_CUTOFF

    with closing(Repository(tmp_path / "month.db")) as repo:
        inputs, rows = seed_ordinary(repo, "two_positions")
        issue(repo, inputs)
        with training_clock(MONTH_CUTOFF):
            month = issue(repo, dict(inputs, cutoff_time=MONTH_CUTOFF), "month")
        assert not month.get("muscle_judgments")
        s = summary(repo, month)
        assert not s["targets"] and len(s["action_groups"]) == 1
        assert "第 2 组" in s["brief"]["finding"] and "回落" in s["brief"]["finding"]
        assert "第 1 组" in s["brief"]["finding"] and "11 次" in s["brief"]["finding"]
        assert "第 2 组" in s["brief"]["action"]
        assert {p["id"] for p in s["records"]} == {r["id"] for r in rows}
        assert {p["set_position"] for p in s["records"]} == {1, 2}
        assert all(line in month["markdown"] for line in s["brief"].values())
        assert load_report(repo, month["report_id"])["markdown"] == month["markdown"]


def test_monthly_order_change_separates_the_same_position_run_from_the_old_value(tmp_path):
    with closing(Repository(tmp_path / "ordered.db")) as repo:
        report = issue(repo, seed_week(repo, "W05"), "month")
        brief = summary(repo, report)["brief"]
        assert "移到绳索夹胸之后" in brief["finding"]
        assert "9→8 次" in brief["finding"] and "16 日" in brief["finding"] and "12 次" in brief["finding"]
        assert "原顺序" in brief["action"] and "新位置" in brief["action"]
        details = report["markdown"].split("## 任务表现与训练负担")[1]
        assert "最近连续 2 次减少" not in details and "9→8 次" in details
        assert "2026-11-16" in details and "2026-11-21" in details and "2026-11-25" in details


@pytest.mark.parametrize("case,code,label", [("free", "unknown", "负荷口径未知"), ("load", "per_dumbbell_kg", "每只")])
def test_download_labels_the_load_without_losing_original_basis(tmp_path, case, code, label):
    with closing(Repository(tmp_path / "load.db")) as repo:
        options = seed_ordinary(repo, case)[0] if case == "free" else seed_week(repo, case)
        report = issue(repo, options)
        assert any(row["load_basis"] == code for row in summary(repo, report)["records"])
        assert code not in report["markdown"] and label in report["markdown"]
