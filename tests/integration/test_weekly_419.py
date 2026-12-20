"""Read what an actual signed weekly issue and download tell the next trainee."""
from contextlib import closing

import pytest

from healthzip.db.repository import Repository
from healthzip.training.service import TrainingService
from healthzip.workflows.period_report import load_report
from healthzip.workflows.report_objects import read_multi_period, read_muscle_judgment
from healthzip.workflows.report_reading import build_observation_summary
from tests.monthly_report_v3_fixture import (
    BENCH,
    EQUIPMENT,
    INCLINE,
    _actual_session,
    _import_rhr,
    seed_monthly_v3,
    training_clock,
)
from tests.muscle_judgment_fixture import report_clock
from tests.weekly_419_fixture import SEQUENCES, seed_week_419
from tests.weekly_fixture import seed_week
from tools.weekly_replay import issue


def _read(repo, case):
    if case in SEQUENCES or "plan" in case:
        inputs = seed_week_419(repo, case)
    else:
        inputs = seed_week(repo, case)
    signed = issue(repo, inputs, **({"week_start": "2026-11-23"} if "plan" in case else {}))
    saved = load_report(repo, signed["report_id"])
    assert saved["markdown"] == signed["markdown"]
    summary = read_multi_period(repo, saved, fields=("observation_summary",))["observation_summary"]
    assert all(line in saved["markdown"] for line in summary["brief"].values())
    return summary


@pytest.mark.parametrize("case,delta", [("W01", 4), ("W02", 3)])
def test_lone_session_has_two_distinct_comparisons(tmp_path, case, delta):
    with closing(Repository(tmp_path / "sample.db")) as repo:
        summary = _read(repo, case)
        text = summary["brief"]["finding"]
        assert "1 场" in text and "无周内走势" in text
        assert "比上次各少 2 次" in text and "21 日" in text and "25 日" in text
        assert "跨周连续 2 次回落" in text and "上周 16 日" in text and "高点" in text
        assert "中位数" not in text
        details = summary["targets"][0]["findings"]
        assert sum(f"中位数较上周同期低 {delta} 次" in line and
                   f"{1 if case == 'W01' else 2} 场可比，中位数 {8+delta} 次" in line for line in details) == 2
        assert "夹胸" in text and "持平" in text
        assert summary["coverage"]["distinct_main_sleep_nights"] == 1
        assert summary["brief"]["body"].count("7 小时 30 分钟") == 1


def test_recently_identical_pairs_require_different_decisions(tmp_path):
    reports = {}
    for case in ("drop", "turn", "short", "interrupted", "rebound", "within", "split"):
        with closing(Repository(tmp_path / (case + ".db"))) as repo:
            reports[case] = _read(repo, case)["brief"]
    for case in ("drop", "turn", "short", "interrupted"):
        assert "比上次各少 2 次" in reports[case]["finding"]
    assert "跨周连续 2 次回落" in reports["drop"]["finding"]
    assert "做到上斜哑铃卧推前，已完成 1 个工作组" in reports["drop"]["action"]
    turn = reports["turn"]
    assert "回到" in turn["finding"] and "16 日" in turn["finding"] and "一次下降" in turn["finding"]
    assert "是否重复" in turn["action"] and "原水平" in turn["update"]
    for case in ("turn", "short", "interrupted"):
        assert "连续" not in reports[case]["finding"]
    assert "回到" not in reports["interrupted"]["finding"]
    assert "回升" in reports["rebound"]["finding"] and "未回到" in reports["rebound"]["finding"]
    assert "周内先升后" in reports["within"]["finding"]
    assert "跨周" not in reports["within"]["finding"] and "无周内走势" not in reports["within"]["finding"]
    split = reports["split"]["finding"]
    assert "分化" in split and "连续 2 次回落" in split and "一次下降" in split and "多 2 次" in split


def test_load_barrier_is_local_to_the_lift(tmp_path):
    with closing(Repository(tmp_path / "sample.db")) as repo:
        s = _read(repo, "load")
    brief = s["brief"]
    assert "65 kg" in brief["finding"] and "60 kg" in brief["finding"]
    assert "上斜" in brief["finding"] and "每只20 kg" in brief["finding"]
    assert "连续 2 次回落" in brief["finding"]
    assert "上斜" in brief["body"] and "7 小时 30 分钟" in brief["body"]
    assert "缺少" not in brief["body"] and "没有睡得更短" in brief["body"]
    assert all(word in brief["action"] for word in ("平板", "上斜", "休息", "执行"))
    first = next(e for e in s["evidence"] if e["role"] == "body")
    points = {p["id"]: p for p in s["records"]}
    assert all("上斜" in points[k]["exercise"] for k in first["refs"])
    assert [points[k]["date"] for k in first["refs"]] == ["2026-11-21", "2026-11-25"]
    assert "450→450 分钟" in first["text"]


@pytest.mark.parametrize("case", ["plan1", "plan12", "order_plan"])
def test_plan_means_the_local_date_attached_to_its_selected_session(tmp_path, case):
    with closing(Repository(tmp_path / "sample.db")) as repo:
        s = _read(repo, case)
    brief = s["brief"]
    assert "签发时所选" in brief["action"] and "11 月 30 日" in brief["action"]
    assert "今天" not in str(brief) and s["coverage"]["sessions"] == 1
    if case == "order_plan":
        finding = brief["finding"]
        assert "移到绳索夹胸之后" in finding and finding.index("9→8") < finding.index("16 日")
        assert "原位置" in finding and "12 次" in finding
        assert "原顺序" in brief["action"] and "后置" in brief["action"]
        assert "不能确定原因" in brief["update"]


def test_steady_improving_and_first_actual_do_not_imply_the_same_task(tmp_path):
    reports = {}
    for case in ("rise", "steady", "W10"):
        with closing(Repository(tmp_path / (case + ".db"))) as repo:
            reports[case] = _read(repo, case)["brief"]
    assert len({x["action"] for x in reports.values()}) == 3
    assert "能否保持" in reports["rise"]["action"] and "进阶" in reports["rise"]["update"]
    assert "常规记录" in reports["steady"]["action"] and "努力" in reports["steady"]["update"]
    assert "平台" not in str(reports["steady"])
    assert "起点" in reports["W10"]["finding"] and "同条件" in reports["W10"]["update"]
    assert "第 1 组" in reports["W10"]["finding"] and "60 kg" in reports["W10"]["finding"]


def test_history_needs_a_signed_unresolved_question_to_be_called_a_followup(tmp_path):
    with closing(Repository(tmp_path / "sample.db")) as repo:
        inputs = seed_week(repo, "W08")
        before = issue(repo, inputs)["multi_period"]["observation_summary"]
        assert "上次关注" not in before["brief"]["finding"]
        assert "历史" in before["brief"]["finding"] and "上斜" in before["brief"]["finding"]
        assert "不等于" in before["brief"]["finding"]
        with report_clock("2026-12-07T10:00:00+08:00"):
            source = issue(repo, dict(inputs, cutoff_time="2026-11-29T20:00:00+08:00"))
        strict = issue(repo, inputs)["multi_period"]["observation_summary"]
        assert "上次关注" not in strict["brief"]["finding"]
        assert all("prior_observation" not in action for action in strict["actions"])
        after = issue(repo, inputs, mode="retrospective")["multi_period"]["observation_summary"]
        assert "上次关注" in after["brief"]["finding"] and "上斜" in after["brief"]["finding"]
        assert all(action["prior_observation"]["source_id"] == source["report_id"]
                   and action["status"] == "awaiting_observation" for action in after["actions"])
        assert after["actions"]


def test_unknown_date_and_retired_questions_use_conservative_language():
    from healthzip.workflows.weekly_reading import week_brief

    actions = [{"exercise": "划船", "series_id": "rowing", "status": "baseline_ineligible",
                "prior_observation": {"source_id": "former", "id": "retired"}}]
    _, brief = week_brief([], actions, {}, {}, {}, ["划船"], "")
    assert "历史" in brief["finding"] and "上次关注" not in brief["finding"]


def _feedback_week():
    """A typed set may have an end time without a recorded start."""
    from healthzip.analytics.report_observations import describe_case
    from healthzip.workflows.weekly_reading import target_week

    common = dict(exercise_id="pulldown", exercise="下拉", set_position=1, series_id="work1",
                  load=45, load_unit="kg", load_basis="external_total_kg", exercise_position=0,
                  condition={}, unit="repetitions", comparison_eligible=True, limitations=[], revision=2)
    before = dict(common, id="1", occurred_at="2026-11-25T15:00:00+08:00", date="2026-11-25",
                  phase="reference", session_id="a", session_exercise_id="a1",
                  value=8, prior_completed_work_sets=0)
    after = dict(common, id="2", occurred_at="2026-12-05T15:00:00+08:00", date="2026-12-05",
                 phase="in_period", session_id="b", session_exercise_id="b1", previous_actual_ref="1",
                 value=10, prior_completed_work_sets=None)
    scope = dict(kind="week", period_start="2026-11-30T00:00:00+08:00", observed_end="2026-12-07T00:00:00+08:00",
                 previous_progress={"start": "2026-11-23T00:00:00+08:00", "end": "2026-11-30T00:00:00+08:00"})
    facts, actions = describe_case([before, after], [], scope)
    text, issue = target_week(facts, {"1": before, "2": after})
    return facts, actions, text, issue


def test_unrecorded_prior_count_does_not_prove_that_the_count_changed():
    from healthzip.workflows.weekly_reading import week_brief

    facts, actions, text, issue = _feedback_week()
    assert facts[0]["week"]["pair"] is None and facts[0]["week"]["delta"] is None
    assert "8→10" not in text and "此前完成的工作组数" in text and "待确认" in text and "已变" not in text
    assert "改变" not in text and "第 1 组" in text
    actions[0]["plan_status"] = "selected"
    targets = [{"series_ids": ["work1"], "headline": text, "priority": issue}]
    _, brief = week_brief(targets, actions, {}, {"work1": facts[0]}, {}, [], "")
    assert "当时选中的计划" in brief["action"] and "今天" not in brief["action"]
    assert "恢复原顺序" not in brief["update"]


def test_revised_plan_uses_the_selected_set_version_only_after_it_was_visible(tmp_path):
    with closing(Repository(tmp_path / "plan.db")) as repo:
        seed = seed_monthly_v3(repo)
        service = TrainingService(repo)
        selected = service.get_session(seed["plan_session_id"])["exercises"][0]
        row = selected["sets"][0]
        before = service.current_targets(selected["id"])
        with training_clock("2026-11-30T17:30:00+08:00"):
            revised = service.update_set_target(row["set_uuid"], {**row["planned"], "load_value": 65},
                                                base_revision=row["revision"])
        assert revised["status"] == "saved"
        revised_row = service.get_set(row["set_uuid"])
        after = service.current_targets(selected["id"])
        assert before["revision"] != after["revision"]
        earlier = dict(seed["analysis"], cutoff_time="2026-11-30T17:15:00+08:00")
        signed = issue(repo, earlier, week_start="2026-11-23")
        latest = issue(repo, seed["analysis"], week_start="2026-11-23")
        for report, snapshot, weight, expected in (
                (signed, before, 60, "selected"), (latest, after, 65, "conditions_changed")):
            summary = read_multi_period(repo, report, fields=("observation_summary",))["observation_summary"]
            bench, = [a for a in summary["actions"] if a["exercise_id"] == BENCH]
            plan = bench["plan"]
            assert plan["targets"]["sets"][0]["load_value"] == weight
            assert bench["plan_status"] == expected and plan["target_version"] == snapshot["revision"]
            assert plan["work_sets"][0]["set_uuid"] == row["set_uuid"]
            assert plan["work_sets"][0]["revision"] == snapshot["sets"][0]["revision"]
            assert all(a["plan_status"] == "selected" for a in summary["actions"] if a["exercise_id"] == INCLINE)
            if report is latest:
                changed, = [c for c in summary["brief_claims"] if c["role"] == "action" and "负荷" in c["text"]]
                assert "平板" in changed["text"] and "上斜" not in changed["text"]
                assert changed["series_ids"] == [bench["series_id"]]
        assert service.get_set(row["set_uuid"]) == revised_row
        assert load_report(repo, signed["report_id"])["markdown"] == signed["markdown"]


def test_combined_metrics_use_only_their_own_originals_and_order_is_immaterial(tmp_path):
    with closing(Repository(tmp_path / "body.db")) as repo:
        inputs = seed_week(repo, "load")
        _import_rhr(repo, "joint")
        signed = issue(repo, inputs)
        summary = read_multi_period(repo, signed, fields=("observation_summary",))["observation_summary"]
        case = read_muscle_judgment(repo, signed, signed["muscle_judgments"][0]["target_id"])
    claims = [c for c in summary["brief_claims"] if c["role"] == "body"]
    points = {p["id"]: p for p in summary["records"]}
    assert [c["metric"] for c in claims] == ["main_sleep_minutes", "resting_heart_rate_bpm"]
    for claim in claims:
        assert claim["text"] in summary["brief"]["body"]
        index, = claim["evidence"]
        evidence = summary["evidence"][index]
        assert evidence["metric"] == claim["metric"]
        assert len(evidence["body_refs"]) == len(evidence["body_revisions"]) == 2
        assert all(points[r]["exercise_id"] == INCLINE for r in evidence["refs"])
        assert [points[r]["date"] for r in evidence["refs"]] == ["2026-11-21", "2026-11-25"]
    assert summary["comparison_sleep_nights"] == 2
    case["descriptive_facts"].reverse()
    case["observation_actions"].reverse()
    permuted = build_observation_summary([case], summary["window"], period="week")
    assert permuted["brief"] == summary["brief"] and permuted["brief_claims"] == summary["brief_claims"]


def test_unrelated_stable_pair_cannot_become_the_opening_body_link(tmp_path):
    with closing(Repository(tmp_path / "scope.db")) as repo:
        s = _read(repo, "unrelated")
    assert any(e["role"] == "body" for e in s["evidence"])
    assert not s["brief_links"]["body"] and "平板" in s["brief"]["body"]
    assert "缺少" in s["brief"]["body"] and "上斜" not in s["brief"]["body"]


def test_week_crosses_new_year_without_making_a_second_session_this_week(tmp_path):
    with closing(Repository(tmp_path / "year.db")) as repo:
        with training_clock("2026-12-01T00:00:00+08:00"):
            name, kind, *_ = EQUIPMENT[BENCH]
            TrainingService(repo).create_equipment(name, kind, equipment_id=name)
        for day, n in (("2026-12-21", 10), ("2026-12-26", 9), ("2027-01-01", 8)):
            _actual_session(repo, day, {BENCH: n}, (BENCH,))
        cutoff = "2027-01-03T22:00:00+08:00"
        with report_clock(cutoff):
            s = issue(repo, {"cutoff_time": cutoff, "timezone": "Asia/Shanghai"})["multi_period"]["observation_summary"]
        assert s["coverage"]["sessions"] == 1
        assert "2026-12-26" in s["brief"]["finding"] and "2027-01-01" in s["brief"]["finding"]
        assert "上周 2026-12-21" in s["brief"]["finding"] and "跨周连续 2 次" in s["brief"]["finding"]


def test_multiple_work_positions_keep_their_own_signed_references(tmp_path, monkeypatch):
    from tests.pretraining_fixture_419 import scenario

    monkeypatch.chdir(tmp_path)
    with closing(Repository(tmp_path / "work.db")) as repo:
        case = scenario(repo, "diverge", issue=False)
        signed, = case["reports"]
        s = read_multi_period(repo, signed, fields=("observation_summary",))["observation_summary"]
    text = s["brief"]["finding"]
    assert text.count("杠铃平板卧推") == 1 and text.count("60 kg") == 1
    assert "不同组位方向分化" in text
    for position, pair in enumerate(("10→12", "7→6", "7→5"), 1):
        fact, = [c for c in s["brief_claims"] if c["role"] == "finding" and pair in c["text"]]
        assert f"第 {position} 组" in fact["text"]
        i, = fact["evidence"]
        used = s["evidence"][i]["refs"]
        assert case["records"]["2026-11-25"][position - 1]["set_uuid"] in used
        assert case["records"]["2026-11-21"][position - 1]["set_uuid"] in used
    action = s["brief"]["action"]
    assert "第 2 组" in action and "第 3 组" in action and "第 1 组" not in action
