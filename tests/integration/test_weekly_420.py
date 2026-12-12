"""Read and trace comparable weeks in the signed local report, not in a prompt."""
from contextlib import closing
from unittest.mock import patch

import pytest

from healthzip.db.repository import Repository
from healthzip.training.service import TrainingService
from healthzip.workflows.period_report import load_report
from healthzip.workflows.report_catalog import report_finding_links, trajectory_detail
from healthzip.workflows.report_objects import read_multi_period, read_muscle_judgment
from healthzip.workflows.report_reading import build_observation_summary
from tests.integration.test_monthly_followup_handoff import _clock
from tests.integration.test_weekly_counterexamples import _bench
from tests.muscle_judgment_fixture import BENCH, FLY, INCLINE, seed_judgment_user, training_clock
from tests.pretraining_fixture_419 import DAYS, _history
from tests.weekly_fixture import END, ZONE
from tools.weekly_replay import issue


def _issue(repo):
    with patch("healthzip.workflows.period_report.datetime", _clock(END)):
        report = issue(repo, dict(cutoff_time=END, timezone=ZONE, selection_context={}))
    saved = load_report(repo, report["report_id"])
    assert saved["markdown"] == report["markdown"]
    summary = read_multi_period(repo, saved, fields=("observation_summary",))["observation_summary"]
    assert all(line in saved["markdown"] for line in summary["brief"].values())
    return saved, summary


def _seed(repo, reps=(8, 8, 8), *, effort=None, incline=None, fly=None, **changes):
    days = ("2026-11-10", *DAYS)[-len(reps):]
    rows = seed_judgment_user(repo, publication_dates=days, bench=reps, incline=incline or reps,
                              fly=fly or reps, **changes)["records"]
    service = TrainingService(repo)
    for index, day in enumerate(days):
        for movement, series in (effort or {}).items():
            row = rows[day][movement]
            with training_clock(day + "T20:00:00+08:00"):
                service.edit_set(row["set_uuid"], {"rir": series[index]}, base_revision=row["revision"])
            rows[day][movement] = service.get_set(row["set_uuid"])
    return rows


def _verify_refs(repo, report, summary, rows, *, position=1):
    """Check the raw version behind every cited date of the changed work set."""
    links = [link for link in report_finding_links(repo, report) if link.get("observation_role")]
    points = {p["id"]: p for p in summary["records"]}
    expected = {row["set_uuid"] for row in rows}
    for role in ("finding", "action"):
        assert any(expected <= set(summary["evidence"][i]["refs"]) for i in summary["brief_links"][role])
    for row in rows:
        uid = row["set_uuid"]
        point = points[uid]
        assert point["set_position"] == position and point["revision"] == row["revision"]
        assert point["session_exercise_id"] == row["session_exercise_id"] and point["rir"] == row["rir"]
        assert point["record_group"] in {"current", "comparison"}
        assert any(location["record_ref"] == uid and location["revision"] == row["revision"]
                   for i in summary["brief_links"]["finding"] for location in links[i]["observations"])
        item, = trajectory_detail(repo, report["report_id"], point["series_id"], date=point["date"],
                                  session_id=point["session_id"], record_ref=uid)["items"]
        assert item["row"]["revision"] == row["revision"] and item["row"]["rir"] == row["rir"]


@pytest.mark.parametrize("values,description,task", [
    ((12, 6, 6), "低于", "回升"),
    ((6, 12, 12), "高于", "保持"),
    ((12, 11, 8, 8), "低于", "回升"),
])
def test_level_keeps_the_change_into_the_last_equal_run(tmp_path, values, description, task):
    with closing(Repository(tmp_path / "level.db")) as repo:
        rows = _seed(repo, values)
        report, summary = _issue(repo)
        card = summary["brief"]
        finding = card["finding"]
        assert "最近 2 场" in finding and f"{values[-1]} 次" in finding
        assert description in finding and "16 日" in finding and f"{values[-3]} 次" in finding
        assert task in card["action"] and "休息" in card["action"]
        assert "连续" not in finding and "常规记录" not in card["action"] and "进阶" not in card["update"]
        for movement in (BENCH, INCLINE, FLY):
            _verify_refs(repo, report, summary, [rows[day][movement] for day in DAYS])


@pytest.mark.parametrize("reps", [(6, 6), (6, 6, 6)])
def test_equal_records_do_not_invent_a_preceding_slope(tmp_path, reps):
    with closing(Repository(tmp_path / "steady.db")) as repo:
        rows = _seed(repo, reps)
        report, summary = _issue(repo)
        brief = summary["brief"]
        assert f"{len(reps)} 场" in brief["finding"] and "6 次" in brief["finding"]
        assert "常规记录" in brief["action"] and "回升" not in str(brief) and "低于" not in str(brief)
        _verify_refs(repo, report, summary, [day[BENCH] for day in rows.values()])


def test_same_last_pair_does_not_merge_different_histories(tmp_path):
    with closing(Repository(tmp_path / "distinct.db")) as repo:
        _seed(repo, (6, 6, 6), incline=(12, 6, 6), fly=(4, 6, 6))
        _, summary = _issue(repo)
        claims = [c for c in summary["brief_claims"] if c["role"] == "finding"]
        for condition, name in (("低于", "上斜"), ("高于", "夹胸")):
            matching, = [c for c in claims if condition in c["text"]]
            assert name in matching["text"] and len(matching["evidence"]) == 1
        action = summary["brief"]["action"]
        assert "上斜" in action and "回升" in action and "平板" not in action


@pytest.mark.parametrize("values", [(3, 2, 0), (0, 2, 3), (3, 2, 3)])
def test_same_counts_show_self_reported_reserve_and_its_signed_rows(tmp_path, values):
    with closing(Repository(tmp_path / "reserve.db")) as repo:
        rows = _seed(repo, effort={movement: values for movement in (BENCH, INCLINE, FLY)})
        report, summary = _issue(repo)
        card = summary["brief"]
        series = "→".join(map(str, values))
        assert "3 场" in card["finding"] and "8 次" in card["finding"]
        assert "自报余力" in card["finding"] and series in card["finding"]
        assert "余力" in card["action"] and "实际休息" in card["action"]
        assert "重复" in card["update"] and "进阶" not in str(card) and "能力提高" not in str(card)
        direction = "减少" if values[0] > values[-1] else "增加" if values[0] < values[-1] else "变化"
        assert "余力" + direction in card["update"]
        assert card["finding"].count(series) == 1
        for key in (BENCH, INCLINE, FLY):
            _verify_refs(repo, report, summary, [rows[day][key] for day in DAYS])


def test_only_the_changing_lift_gets_the_rir_question(tmp_path):
    with closing(Repository(tmp_path / "lift.db")) as repo:
        rows = _seed(repo, effort={INCLINE: (3, 2, 0)})
        report, summary = _issue(repo)
        _verify_refs(repo, report, summary, [rows[day][INCLINE] for day in DAYS])
        claim, = [c for c in summary["brief_claims"] if "3→2→0" in c["text"]]
        assert "上斜" in claim["text"] and "平板" not in claim["text"] and len(claim["evidence"]) == 1
        task = summary["brief"]["action"]
        assert "上斜" in task and "余力" in task and "平板" not in task
        original = read_muscle_judgment(repo, report, report["muscle_judgments"][0]["target_id"])
        original["descriptive_facts"].reverse()
        original["observation_actions"].reverse()
        again = build_observation_summary([original], summary["window"], period="week")
        assert again["brief_claims"] == summary["brief_claims"] and again["brief"] == summary["brief"]


def test_reserve_changes_are_bound_to_one_work_position(tmp_path):
    with closing(Repository(tmp_path / "groups.db")) as repo:
        service = TrainingService(repo)
        _seed(repo, (None, None, None))
        rows = []
        for day, value in zip(DAYS, (3, 2, 0), strict=True):
            _, row = _history(service, day, {BENCH: [8, 8]}, {"rir": 2, "reference_first": False})
            with training_clock(day + "T21:00:00+08:00"):
                service.edit_set(row["set_uuid"], {"rir": value}, base_revision=row["revision"])
            rows.append(service.get_set(row["set_uuid"]))
        report, summary = _issue(repo)
        _verify_refs(repo, report, summary, rows, position=2)
        claim, = [c for c in summary["brief_claims"] if "3→2→0" in c["text"]]
        assert "第 2 组" in claim["text"] and "第 1 组" not in claim["text"]
        assert "第 2 组" in summary["brief"]["action"] and "第 1 组" not in summary["brief"]["action"]


@pytest.mark.parametrize("rir", [(3, None, 0), (3, 2, None), (None, None, None), (3, 3, 3)])
def test_no_invented_effort_change(tmp_path, rir):
    with closing(Repository(tmp_path / "missing.db")) as repo:
        _seed(repo, effort={key: rir for key in (BENCH, INCLINE, FLY)})
        _, s = _issue(repo)
        card = s["brief"]
        assert "→" not in card["finding"] and "回升" not in card["action"]
        assert "常规记录" in card["action"] and "努力相同" not in str(card)


@pytest.mark.parametrize("limit", ["weight", "pain", "unknown", "order", "late"])
def test_a_disqualified_or_late_first_set_cannot_be_the_earlier_comparison(tmp_path, limit):
    with closing(Repository(tmp_path / "barrier.db")) as repo:
        rows = _seed(repo, (6, 6, 6), incline=(12, 6, 6), effort={INCLINE: (3, 2, 2)},
                     incline_last_after=1 if limit == "order" else 4)
        row = rows[DAYS[0]][INCLINE]
        if limit != "order":
            fields = {"weight": {"load_value": 25}, "pain": {"pain_flag": True},
                      "unknown": {"quality_status": "technique_limited"}, "late": {"reps": 30}}
            at = "2026-12-01" if limit == "late" else "2026-11-16"
            with training_clock(at + "T21:00:00+08:00"):
                TrainingService(repo).edit_set(row["set_uuid"], fields[limit], base_revision=row["revision"])
        _, s = _issue(repo)
        card = s["brief"]
        if limit == "late":
            assert "12 次" in card["finding"] and "30 次" not in card["finding"]
        else:
            assert "低于" not in card["finding"] and "3→2" not in card["finding"]
            assert "回升" not in card["action"]


def test_an_ambiguous_first_set_is_not_an_earlier_explanation(tmp_path):
    with closing(Repository(tmp_path / "clock.db")) as repo:
        _bench(repo, [("2026-11-16T17:00", 12), ("2026-11-16T17:00", 11),
                      ("2026-11-21T17:00", 6), ("2026-11-25T17:00", 6)])
        _, s = _issue(repo)
        assert "低于" not in s["brief"]["finding"] and "回升" not in s["brief"]["action"]


def test_only_exact_self_reported_rir_can_be_compared():
    from healthzip.analytics.report_observations import direct_rir_series

    first = {"value": 8, "unit": "repetitions", "rir": 3}
    last = {**first, "rir": 0}
    assert direct_rir_series([first, last]) == (3, 0)
    assert direct_rir_series([first, first]) == (3, 3)
    assert direct_rir_series([first]) == ()
    for change in ({"value": 9}, {"value": None}, {"rir": None, "rpe": 9}, {"rir_qualifier": "at_least"},
                   {"rir_interval": {"lower": 0, "upper": 1}}, {"rir": float("nan")}, {"rir": False}):
        assert direct_rir_series([first, dict(last, **change)]) == ()


def test_opposite_rir_changes_do_not_become_a_shared_score(tmp_path):
    with closing(Repository(tmp_path / "opposite.db")) as repo:
        _seed(repo, effort={BENCH: (3, 2, 0), INCLINE: (0, 2, 3)})
        _, summary = _issue(repo)
        for key, value in (("平板", "3→2→0"), ("上斜", "0→2→3")):
            claim, = [c for c in summary["brief_claims"] if value in c["text"]]
            assert key in claim["text"] and len(claim["evidence"]) == 1
        assert "余力变化" in summary["brief"]["update"]


def test_reserve_comparison_uses_only_the_equal_part_of_the_run(tmp_path):
    with closing(Repository(tmp_path / "change.db")) as repo:
        _seed(repo, (12, 6, 6), effort={key: (3, 2, 0) for key in (BENCH, INCLINE, FLY)})
        _, summary = _issue(repo)
        card = summary["brief"]
        assert "低于" in card["finding"] and "自报余力 2→0 次" in card["finding"]
        assert "3→2" not in card["finding"] and "回升" in card["action"]


def test_rir_does_not_override_equipment_change_on_another_lift(tmp_path):
    with closing(Repository(tmp_path / "equipment.db")) as repo:
        _seed(repo, effort={INCLINE: (3, 2, 0)}, alternate_bench_after=2)
        _, summary = _issue(repo)
        task, = [c for c in summary["brief_claims"] if c["role"] == "action" and "余力" in c["text"]]
        assert "上斜" in task["text"] and "平板" not in task["text"]
        check, = [c for c in summary["brief_claims"] if c["role"] == "action" and "器械" in c["text"]]
        assert "平板" in check["text"] and "上斜" not in check["text"]
        finding = summary["brief"]["finding"]
        assert finding.index("器械") < finding.index("余力")
        for role in ("finding", "body", "action"):
            first = summary["evidence"][summary["brief_links"][role][0]]
            assert "上斜" in first["text"]


def test_rir_after_position_change_keeps_order_priority(tmp_path):
    with closing(Repository(tmp_path / "order.db")) as repo:
        _seed(repo, effort={INCLINE: (3, 2, 0)}, incline_last_after=1)
        _, summary = _issue(repo)
        card = summary["brief"]
        assert "自报余力 2→0 次" in card["finding"] and "3→2" not in card["finding"]
        assert "先核对顺序" in card["action"] and "回升" not in card["update"]
        assert "，（" not in card["finding"] and "，，" not in card["finding"]


def test_at_least_rir_is_not_an_exact_self_report(tmp_path):
    with closing(Repository(tmp_path / "qualifier.db")) as repo:
        rows = _seed(repo, effort={INCLINE: (3, 2, 0)})
        row = rows[DAYS[1]][INCLINE]
        with training_clock(DAYS[1] + "T21:00:00+08:00"):
            TrainingService(repo).edit_set(row["set_uuid"], {"rir_qualifier": "at_least"},
                                           base_revision=row["revision"])
        _, summary = _issue(repo)
        middle, = [p for p in summary["records"] if p["id"] == row["set_uuid"]]
        assert middle["rir_interval"]["lower"] == 2 and middle["revision"] == row["revision"] + 1
        assert "3→2" not in summary["brief"]["finding"] and "余力" not in summary["brief"]["action"]
