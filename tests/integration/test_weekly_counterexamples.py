"""Change one input at a time while exercising the real writer and permanent links."""
from contextlib import closing

import pytest

from healthzip.db.repository import Repository
from healthzip.training.service import TrainingService
from healthzip.workflows.period_report import load_report
from healthzip.workflows.report_catalog import report_finding_links, trajectory_detail
from healthzip.workflows.report_objects import read_multi_period, read_muscle_judgment
from tests.integration.test_monthly_multibody_scope import SCENARIOS, _seed
from tests.monthly_report_v3_fixture import (
    BENCH,
    EQUIPMENT,
    INCLINE,
    _actual_session,
    seed_monthly_v3,
    training_clock,
)
from tests.synthetic_arrival import fixture_sql
from tests.weekly_fixture import END, ZONE, seed_week
from tools.weekly_replay import issue


def _full(repo, r):
    return read_multi_period(repo, r, fields=("observation_summary",))["observation_summary"]


def _fact(repo, report, exercise=BENCH):
    entry = read_muscle_judgment(repo, report, report["muscle_judgments"][0]["target_id"])
    return next(f for f in entry["descriptive_facts"] if f["exercise_id"] == exercise
                and (f.get("week") or {}).get("latest_variant"))


@pytest.mark.parametrize("case,expected", [
    ("W03", "比上次各少 2 次"), ("W04", "分化"), ("W05", "移到绳索夹胸之后"), ("W06", "背阔肌"),
    ("W07", "历史"), ("W08", "历史"), ("W09", "尚无工作组实绩"), ("W10", "先作起点"),
    ("W11", "68→70 bpm"), ("W12", "先记一项"), ("flat", "60→60 bpm"), ("body", "睡眠"),
    ("load", "65 kg→合计外重60 kg")])
def test_public_weekly_writer(tmp_path, case, expected):
    with closing(Repository(tmp_path / "report.db")) as repo:
        r = issue(repo, seed_week(repo, case))
        s = _full(repo, r)
        brief = s["brief"]
        assert expected in "".join(brief.values())
        if case == "W03":
            assert "中位数" not in brief["finding"]
            assert sum("较上周同期高 1 次" in line for line in s["targets"][0]["findings"]) == 2
        assert all(line in r["markdown"] for line in brief.values())
        assert not any(word in str(brief) for word in ("本月", "月初", "返回月报"))
        if case in ("W07", "W08", "W09", "body"):
            assert s["coverage"]["recorded_work_sets"] == 0 and "下降" not in str(brief)
            assert "上次关注" not in brief["finding"]
            if case in {"W07", "W08"}:
                assert all(word in brief["finding"] for word in ("历史", "平板", "上斜", "夹胸"))
                assert any("上斜" in p["exercise"] for p in s["records"])
                assert any(e["refs"] for e in s["evidence"])
        if case in ("W04", "W05"):
            assert "上斜" in brief["action"]
            assert s["actions"][0]["exercise_id"] == INCLINE
            assert "平板" in brief["finding"]
            if case == "W05":
                assert "9→8" in brief["finding"] and "顺序" in brief["action"]
                assert _fact(repo, r, INCLINE)["week"]["delta"] is None
        if case in ("W11", "W12", "flat"):
            assert "10→8" in brief["finding"]
            assert ("近期安排" in brief["action"]) == (case == "W11")
            assert ("先核对实际休息" in brief["action"]) == (case == "flat")
        if case == "W06":
            assert "胸大肌" in brief["body"]
            assert not any(p["sleep"] for p in s["records"] if "下拉" in p["exercise"])
        if case == "load":
            assert not _fact(repo, r)["week"]["pair"]
            assert s["actions"][0]["exercise_id"] == BENCH


@pytest.mark.parametrize("scenario", SCENARIOS)
def test_independent_shared_and_contrary_tasks(tmp_path, scenario):
    with closing(Repository(tmp_path / "multi.db")) as repo:
        _seed(repo, scenario)
        report = issue(repo, {"cutoff_time": END, "timezone": ZONE})
        s = _full(repo, report)
        assert bool(s["overall_review"]["pairs"]) == (scenario in {"joint", "third_target_counterexample"})
        if scenario == "third_target_counterexample":
            assert "坐姿哑铃推举 11→12" in s["brief"]["finding"] and "整体安排" in s["brief"]["action"]
            assert len(s["overall_review"]["pairs"][0]["supports"]) == 2
        if scenario == "duplicate_compound":
            assert len(s["targets"]) == 2 and len(s["actions"]) == 1
            assert s["brief"]["finding"].count("平板") == 1
            assert len(s["records"]) == len({p["id"] for p in s["records"]})


def _bench(repo, rows):
    with training_clock("2026-07-01T00:00:00+08:00"):
        name, kind, *_ = EQUIPMENT[BENCH]
        TrainingService(repo).create_equipment(name, kind, equipment_id=name)
    return [_actual_session(repo, at[:10], {BENCH: n}, (BENCH,), started_at=at + ":00+08:00",
                            event_suffix=str(i))["records"][BENCH] for i, (at, n) in enumerate(rows)]


@pytest.mark.parametrize("clock,words", [
    ("2026-11-25T08:00", ["08:03", "18:03", "9→8"]),
    ("2026-11-25T18:00", ["先后不明"]),
    ("2026-07-25T18:00", ["07-25", "11-25", "9→8"])])
def test_instant_ambiguity_or_long_gap_and_original_routes(tmp_path, clock, words):
    with closing(Repository(tmp_path / "clock.db")) as repo:
        _bench(repo, [(clock, 9), ("2026-11-25T18:00", 8)])
        inputs = {"cutoff_time": END, "timezone": ZONE}
        r = issue(repo, inputs, display_count=2)
        s = _full(repo, r)
        assert all(word in s["brief"]["finding"] for word in words)
        if "先后不明" in words:
            assert not s["actions"] and not _fact(repo, r)["week"]["pair"]
        else:
            assert _fact(repo, r)["week"]["pair"]["delta"] == -1
        visited = set()
        for link in report_finding_links(repo, r):
            if link.get("observation_role") != "finding":
                continue
            for o in link["observations"]:
                item, = trajectory_detail(repo, r["report_id"], o["series_id"], date=o["date"],
                                          session_id=o["session_id"], record_ref=o["record_ref"])["items"]
                assert item["row"]["revision"] == o["revision"]
                visited.add(o["record_ref"])
        assert len(visited) == 2
        longer = issue(repo, inputs, display_count=52)
        assert s["brief"] == _full(repo, longer)["brief"]


def test_preceding_group_restricted_and_late_observation_are_not_skipped(tmp_path):
    with closing(Repository(tmp_path / "late.db")) as repo:
        data = seed_monthly_v3(repo, with_plan=False)
        b = data["sessions"]["2026-11-21"]["records"][BENCH]
        with training_clock("2026-11-22T11:00:00+08:00"):
            TrainingService(repo).edit_set(b["set_uuid"], {"quality_status": "technique_limited", "pain_flag": True},
                                           base_revision=b["revision"])
        fixture_sql(repo.conn, "UPDATE source_revision SET available_at='2026-11-26T20:00:00+08:00' WHERE revision_id=8")
        repo.conn.commit()
        r = issue(repo, {"cutoff_time": END, "timezone": ZONE})
        assert _fact(repo, r)["week"]["pair"] is None
        assert _fact(repo, r)["week"]["stopped_ref"] == b["set_uuid"]
        assert not _fact(repo, r, INCLINE)["week"]["body"]["sleep"]["pairs"]
        assert "7 小时 30 分钟" not in _full(repo, r)["brief"]["body"]


def test_historical_week_and_month_end_plan_do_not_move_cutoff_or_original(tmp_path):
    with closing(Repository(tmp_path / "earlier.db")) as repo:
        data = seed_monthly_v3(repo)
        opts = {"week_start": "2026-11-16", "request_id": "historical-week"}
        r = issue(repo, data["analysis"], **opts)
        assert r["report_window"]["end"] == r["report_window"]["observed_end"] == "2026-11-23T00:00:00+08:00"
        assert r["cutoff_time"] == data["analysis"]["cutoff_time"] or r["cutoff_time"].startswith("2026-11-30")
        s = _full(repo, r)
        assert all(p["date"] <= "2026-11-22" for p in s["records"])
        assert s["coverage"]["recorded_work_sets"] == 6
        assert "11 月 30 日" in s["brief"]["action"] and "12→10" in s["brief"]["finding"]
        assert "今天" not in s["brief"]["action"]
        assert issue(repo, data["analysis"], **opts)["report_id"] == r["report_id"]
        with pytest.raises(ValueError):
            issue(repo, data["analysis"], **dict(opts, week_start="2026-11-23"))
        assert load_report(repo, r["report_id"])["markdown"] == r["markdown"]


def test_latest_body_link_keeps_its_own_revision_and_protocol(tmp_path):
    with closing(Repository(tmp_path / "link.db")) as repo:
        r = issue(repo, seed_week(repo))
        s = _full(repo, r)
        link = next(e for e in report_finding_links(repo, r) if e.get("observation_role") == "body")
        first, earlier = link["observations"]
        assert [first["date"], earlier["date"]] == ["2026-11-25", "2026-11-21"]
        raw = next(e for e in s["evidence"] if e["role"] == "body")
        assert [earlier["body_refs"], first["body_refs"]] == raw["body_refs"]


def test_counterexample_to_increased_pulse_is_not_a_fall():
    from healthzip.workflows.weekly_reading import _body

    pair = {"from_date": "2026-12-31", "to_date": "2027-01-01", "body_before": 60,
            "body_after": 70, "outcome_before": 9, "outcome_after": 10}
    physiology = [{"metric": "resting_heart_rate_bpm", "pairs": [pair], "support": [], "counterexamples": [pair]}]
    focus, text = _body([{"week": {"body": {"sleep": {"pairs": []}, "physiology": physiology}}}])
    assert focus == "execution" and "60→70" in text and "未升高" not in text and "没有减少" in text
    assert "2026-12-31" in text and "2027-01-01" in text


def test_different_conditions_at_identical_instant_cannot_anchor_action(tmp_path):
    with closing(Repository(tmp_path / "ambiguous.db")) as repo:
        first, second = _bench(repo, [("2026-11-25T18:00", 9), ("2026-11-25T18:00", 8)])
        with training_clock(END):
            TrainingService(repo).edit_set(first["set_uuid"], {"load_value": 65}, base_revision=first["revision"])
        s = _full(repo, issue(repo, {"cutoff_time": END, "timezone": ZONE}))
        assert {p["id"] for p in s["records"]} == {first["set_uuid"], second["set_uuid"]}
        assert "先后不明" in s["brief"]["finding"] and not s["actions"]
