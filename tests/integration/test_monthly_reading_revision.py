"""Signed readings and counterexamples for the shared timeline, actions and snapshots."""
from contextlib import closing

import pytest

from healthzip.analytics.report_observations import describe_case, fact_reading, segment
from healthzip.db.repository import Repository
from healthzip.workflows.period_report import create_report, load_report
from healthzip.workflows.report_objects import read_multi_period
from tests.monthly_report_v3_fixture import BENCH, CASES, seed_monthly_v3
from tests.muscle_judgment_fixture import report_clock
from tests.unit.test_report_observations import rows


@pytest.mark.parametrize(("values", "direction", "length", "phrases"), [
    ([8, 9, 10, 12, 10, 8], "fall", 2, ["回到月初", "连续"]),
    ([8, 9, 12, 10, 8, 8], "level", 1, ["未再降", "仍低于"]),
    ([8, 9, 12, 10, 8, 9], "rise", 1, ["回升", "仍低于"]),
    ([8, 9, 10, 11, 12, 10], "fall", 1, ["末次", "回落"]),
    ([8, 8, 9, 10, 10, 12], "rise", 1, ["增加", "9.5"]),
    ([12, 10, 10, 9, 8, 8], "level", 1, ["减少", "未再降", "9.5"]),
    ([12, 10, 8, 9, 10, 11], "rise", 3, ["回升", "仍低于"]),
    ([8, 12, 12, 10, 10, 9], "fall", 1, ["并列", "末次"]),
])
def test_ordered_segments_keep_previous_and_recent_runs(values, direction, length, phrases):
    facts, _ = describe_case(rows(values)[::-1], [], {"kind": "month"})
    series = facts[0]["in_period"]
    assert series["recent_direction"] == direction
    assert len(series["recent"]) == length
    assert series["recent"][-1]["to_ref"] == series["latest_ref"]
    reading = fact_reading(facts[0])
    assert all(word in reading for word in phrases)
    if length == 1:
        assert "连续 1 次" not in reading


def test_time_tie_has_no_invented_order_and_invalid_end_is_not_skipped():
    data = rows([8, 9, 10, 7])
    data[-1].update(date=data[-2]["date"], occurred_at="2026-11-03T10:00:00Z")
    for points in (data, data[::-1]):
        facts, actions = describe_case(points, [], {"kind": "month"})
        result = facts[0]["in_period"]
        assert result["last"] is None and result["latest_ref"] is None
        assert result["recent"] == [] and not actions
        assert len(result["transitions"]) == 1
        assert "先后" in fact_reading(facts[0])
    data[-1].update(occurred_at="2026-11-03T19:00:00+08:00", comparison_eligible=False)
    result = segment(data)
    assert result["last"] == 7 and result["recent_direction"] is None
    assert result["last_eligible_ref"] == data[-2]["id"]
    assert result["latest_ref"] == data[-1]["id"]


def issue(repo, analysis, **options):
    return create_report(repo, analysis, period="month", report_month="2026-11",
                         knowledge_root=repo.path.parent / "missing", **options)


@pytest.mark.parametrize(("case", "focus", "words"), [
    ("M01", "execution", ["12", "10", "8", "回落", "夹胸", "睡眠", "实际休息", "疲劳"]),
    ("M04", "divergent", ["平板", "上斜", "增加", "回落", "上次做到上斜哑铃卧推前，已完成 1 个工作组"]),
    ("M06", "order", ["上斜", "夹胸", "之后", "原顺序"]),
    ("M07", "missing", ["回落", "夹胸", "练前疲劳"]),
    ("M08", "heart_rate", ["静息心率", "热身", "安排", "平常"]),
    ("M09", "execution", ["静息心率", "反而", "执行"]),
])
def test_signed_brief_explains_scope_and_updates_the_observation(tmp_path, case, focus, words):
    with closing(Repository(tmp_path / "brief.db")) as repo:
        seeded = seed_monthly_v3(repo, case)
        report = issue(repo, seeded["analysis"])
        summary = report["multi_period"]["observation_summary"]
        brief = summary["brief"]
        assert summary["review_focus"] == focus
        assert all(word in "".join(brief.values()) for word in words)
        assert all(value in report["markdown"] for value in brief.values())
        assert "不适" in brief["safety"]
        actual = read_multi_period(repo, report, fields=("observation_summary",))["observation_summary"]
        assert brief == actual["brief"]
        assert all(term not in report["markdown"].split("<details>")[0]
                   for term in ("4 level", "未完成计划会话", "合法数值候选", "回升增加回升事实"))
        records = {p["id"]: p for p in actual["records"]}
        assert all(p["revision"] and p["local_time"] for p in records.values())
        referenced = {ref for item in summary["evidence"] for ref in item["refs"]}
        assert referenced == set(records)
        if case == "M01":
            dates = {records[ref]["date"] for item in summary["evidence"]
                     if item["role"] == "body" for ref in item["refs"] if records[ref]["exercise_id"] == BENCH}
            assert {"2026-11-05", "2026-11-10", "2026-11-16", "2026-11-21", "2026-11-25"} <= dates
            assert "7 小时 30 分" in brief["body"] and "6 小时 45 分" in brief["body"]
            assert "削弱" in brief["update"]


def test_same_training_with_short_sleep_changes_what_to_verify(tmp_path, monkeypatch):
    from datetime import datetime

    from tests.monthly_report_v3_fixture import DAYS, import_sleep

    monkeypatch.setitem(CASES, "exposure", {**CASES["M01"], "sleep": False})
    with closing(Repository(tmp_path / "exposure.db")) as repo:
        seeded = seed_monthly_v3(repo, "exposure")
        for day, minutes in zip(DAYS, [450] * 6 + [405, 375], strict=True):
            import_sleep(repo, datetime.fromisoformat(day + "T18:00:00+08:00"), minutes)
        summary = issue(repo, seeded["analysis"])["multi_period"]["observation_summary"]
        assert summary["review_focus"] == "sleep"
        assert "缩短" in summary["brief"]["body"]
        assert "睡眠" in summary["brief"]["action"]
        assert "削弱" in summary["brief"]["update"]


def test_explanation_cannot_attach_to_different_selection_or_revised_inputs(tmp_path):
    from tests.monthly_report_v3_fixture import append_monthly_v3_followup

    with closing(Repository(tmp_path / "scope.db")) as repo:
        analysis = seed_monthly_v3(repo)["analysis"]
        original = issue(repo, analysis, request_id="original")
        for change in ({"selection_context": {}}, {"timezone": "Asia/Tokyo"}):
            with pytest.raises(ValueError, match="preceding_fact_report_"):
                issue(repo, {**analysis, **change}, preceding_fact_report_id=original["report_id"])
        append_monthly_v3_followup(repo, day="2026-11-28", bench=8)
        with pytest.raises(ValueError, match="preceding_fact_report_"):
            issue(repo, analysis, preceding_fact_report_id=original["report_id"])
        assert load_report(repo, original["report_id"]) == original
        assert repo.one("SELECT COUNT(*) FROM joint_period_report")[0] == 1


def test_signed_prior_question_invalidates_future_month_cache_and_explanation(tmp_path):
    from tests.monthly_report_v3_fixture import append_monthly_v3_followup

    with closing(Repository(tmp_path / "history.db")) as repo:
        analysis = seed_monthly_v3(repo, with_plan=False)["analysis"]
        append_monthly_v3_followup(repo, bench=10)
        next_month = {**analysis, "cutoff_time": "2026-12-03T00:00:00+08:00"}

        def december(**options):
            return create_report(repo, next_month, period="month", report_month="2026-12",
                                 knowledge_root=repo.path.parent / "missing", **options)

        historic = december()
        first = december(mode="retrospective")
        with report_clock("2026-12-04T00:00:00+08:00"):
            previous = issue(repo, analysis)
        strict = december()
        assert strict["input_snapshot"] == historic["input_snapshot"]
        assert previous["report_id"] not in strict["history_basis"]["issues"]
        assert all("prior_observation" not in a for a in strict["multi_period"]["observation_summary"]["actions"])
        with pytest.raises(ValueError, match="preceding_fact_report_"):
            december(mode="retrospective", preceding_fact_report_id=first["report_id"])
        updated = december(mode="retrospective")
        actions = updated["multi_period"]["observation_summary"]["actions"]
        action = next(a for a in actions if a["exercise_id"] == BENCH)
        assert action["prior_observation"]["source_id"] == previous["report_id"]
        assert previous["report_id"] in updated["markdown"]
        assert action["prior_observation"]["baseline"]["id"] in updated["markdown"]
        assert load_report(repo, first["report_id"])["markdown"] == first["markdown"]


@pytest.mark.parametrize("case", ["M01", "M04", "M06", "M08", "M09"])
def test_first_action_and_body_link_land_on_the_primary_task_and_current_evidence(tmp_path, case):
    from healthzip.workflows.report_catalog import report_finding_links
    from tests.monthly_report_v3_fixture import INCLINE

    with closing(Repository(tmp_path / "first-links.db")) as repo:
        seeded = seed_monthly_v3(repo, case)
        saved = issue(repo, seeded["analysis"])
        links = report_finding_links(repo, saved)
        expected = INCLINE if case in {"M04", "M06"} else BENCH
        ref = seeded["sessions"]["2026-11-25"]["records"][expected]["set_uuid"]
        first = next(link for link in links if link.get("observation_role") == "action")
        assert first["observations"][0]["record_ref"] == ref
        assert len(first["observations"]) == 6
        pair = next(link for link in links if link.get("observation_role") == "body")
        assert pair["observations"][-1]["record_ref"] == ref
        assert [o["date"] for o in pair["observations"]] == ["2026-11-21", "2026-11-25"]
