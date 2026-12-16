"""Control the plan, history, order, issue time and direct RIR independently."""

from contextlib import closing
from copy import deepcopy

import pytest

from healthzip.db.repository import Repository
from healthzip.training.service import TrainingService
from healthzip.training.session_review_reading import today_reading
from tests.integration.test_monthly_followup_handoff import START, _save_state
from tests.muscle_judgment_fixture import (
    BENCH,
    CHEST,
    FLY,
    INCLINE,
    MONTH_CUTOFF,
    WEEK_CUTOFF,
    _items,
    seed_judgment_user,
    training_clock,
)
from tests.pretraining_fixture_419 import DAYS, _report, scenario, sign


@pytest.fixture
def build(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    with closing(Repository(tmp_path / "synthetic.db")) as repo:

        def run(
            values=(8, 8, 8),
            *,
            reports=(),
            bounds=(8, 12),
            order=(BENCH, INCLINE, FLY),
            new_load=None,
            second=None,
            efforts=None,
            pain="denied",
            incline=None,
            fly=None,
        ):
            days = DAYS[-len(values) :] if len(values) <= 3 else ("2026-11-10", *DAYS)
            svc = TrainingService(repo)
            seed = seed_judgment_user(
                repo,
                publication_dates=days,
                bench=values,
                incline=incline or values,
                fly=fly or values,
                incline_last_after=10,
            )
            if efforts:
                for day, rir in zip(days, efforts, strict=True):
                    row = seed["records"][day][INCLINE]
                    with training_clock(day + "T20:00:00+08:00"):
                        seed["records"][day][INCLINE] = svc.edit_set(
                            row["set_uuid"], {"rir": rir}, base_revision=row["revision"]
                        )
            for period in reports:
                _report(repo, period, WEEK_CUTOFF if period == "week" else MONTH_CUTOFF)
            items = _items(order, CHEST)
            with training_clock(START):
                template = svc.create_template(
                    "训练", items, template_goals={"muscle_target_ids": [CHEST]}
                )
                session = svc.start_session(template_id=template["id"])
            with training_clock("2026-12-05T17:01:00+08:00"):
                for item in session["exercises"]:
                    row = item["sets"][0]
                    changes = {}
                    if item["catalog_id"] == BENCH:
                        changes.update(reps_min=bounds[0], reps_max=bounds[1])
                        if new_load:
                            changes["load_value"] = new_load
                    elif item["catalog_id"] == INCLINE and second:
                        changes["load_value"] = second
                    if changes:
                        svc.update_set_target(
                            row["set_uuid"],
                            {**row["planned"], **changes},
                            base_revision=row["revision"],
                        )
            _save_state(repo, "2026-12-05T17:05:00+08:00", fatigue=0, pain=pain, muscle="chest")
            before = svc.get_session(session["id"])
            result = sign(repo, session)
            assert svc.get_session(session["id"]) == before
            return result, seed["records"], before

        yield run


def visible(reading):
    return "".join(
        reading.get(k, "") for k in ("headline", "brief", "action", "followup", "reassess")
    )


@pytest.mark.parametrize(
    ("bounds", "relation", "terms"),
    [
        ((7, 9), "inside", ("7–9 次", "范围内")),
        ((10, 12), "below", ("10–12 次", "下限", "多 2 次", "核对今天的安排")),
        ((4, 6), "above", ("4–6 次", "上限", "超出上限 2 次")),
        ((8, 12), "floor", ("8–12 次", "下限")),
        ((6, 8), "ceiling", ("6–8 次", "上限")),
        ((10, None), "below", ("下限 10 次", "多 2 次")),
        ((None, 7), "above", ("上限 7 次", "超出上限 1 次")),
        ((8, 8), "exact", ("今天计划 合计外重 60 kg × 8 次", "相同")),
    ],
)
def test_current_target_is_bound_to_the_working_set(build, bounds, relation, terms):
    review, records, session = build((9, 8, 8, 8), bounds=bounds, incline=(11,) * 4, fly=(11,) * 4)
    today = review["today_reading"]
    line = visible(today)
    assert all(t in line for t in ("60 kg", "第 1 组", "今天", "8 次", *terms)), line
    assert "有意进阶" not in line and "未达标" not in line and "自动加" not in line
    comparison = today["plan_comparison"]
    first = session["exercises"][0]
    current = first["sets"][0]
    assert comparison["relation"] == relation
    assert (
        comparison["instance_id"] == first["id"] and comparison["set_uuid"] == current["set_uuid"]
    )
    assert comparison["revision"] == current["revision"] and comparison["set_position"] == 1
    refs = comparison["records"]
    assert [r["id"] for r in refs] == [records[day][BENCH]["set_uuid"] for day in DAYS]
    assert all(r["revision"] == records[r["date"]][BENCH]["revision"] for r in refs)


@pytest.mark.parametrize(
    "case",
    [
        "no_bounds",
        "unit",
        "basis",
        "device",
        "ambiguous",
        "position",
        "mode",
        "quality",
        "empty",
        "no_plan",
    ],
)
def test_no_gap_for_uncertain_plan_or_original(build, case):
    review, _, _ = build(bounds=(10, 12))
    assert review["today_reading"]["plan_comparison"]["relation"] == "below"
    action = review["actions"][0]
    plan = action["original_plan"][0]["target"]
    track = action["comparison_trajectories"][0]
    if case == "no_bounds":
        plan.update(reps_min=None, reps_max=None)
    elif case == "unit":
        plan["load_unit"] = None
    elif case == "basis":
        plan["load_basis"] = "unknown"
    elif case == "device":
        track["equipment_instance_id"] = "different"
    elif case == "ambiguous":
        review["actions"].append(dict(deepcopy(action), instance_id="different", position=3))
    elif case == "position":
        track["points"][-1]["exercise_position"] = 2
    elif case == "mode":
        track["measurement_mode"] = "duration"
    elif case == "quality":
        track["points"][-1]["comparison_eligible"] = False
    elif case == "empty":
        action["original_plan"][0]["target"] = {}
    else:
        review["actions"] = [action]
        action["plan_work_set_ids"] = []
    new = today_reading(review, 30)
    assert not new.get("plan_comparison") and "多 2 次" not in visible(new)


@pytest.mark.parametrize("published", [(), ("week",), ("month",), ("week", "month")])
@pytest.mark.parametrize(
    "values,phrase",
    [
        ((12, 6, 6), "低于"),
        ((6, 6, 6), "持平"),
        ((6, 12, 12), "高于"),
        ((12, 6, 7), "回升"),
        ((8, 10, 8), "回落"),
        ((12, 10, 8), "回落"),
        ((6, 6), "持平"),
    ],
)
def test_signed_history_retains_qualified_evidence(build, published, values, phrase):
    review, rows, _ = build(values, reports=published)
    today = review["today_reading"]
    line = visible(today)
    assert "→".join(map(str, values)) in line and phrase in line, line
    assert bool(today["source_question_ids"]) == bool(published)
    if values == (12, 6, 6):
        assert all(x in line for x in ("11 月 16 日", "回升", "休息", "执行"))
        assert "连续下降" not in line and "追到" not in line
    refs = today["plan_comparison"]["records"]
    assert [r["id"] for r in refs] == [r[BENCH]["set_uuid"] for r in rows.values()]
    assert [r["value"] for r in refs] == list(values)


@pytest.mark.parametrize("new_load", [None, 65])
def test_two_independent_subjects(build, new_load):
    review, rows, session = build(
        (8, 9, 10, 11), incline=(13, 12, 10, 8), fly=(10,) * 4, reports=("week",), new_load=new_load
    )
    today = review["today_reading"]
    line = visible(today)
    assert all(
        s in line
        for s in ("上斜", "每只 20 kg", "第 1 组", "10→8", "上次做到这里前，已完成 1 个工作组", "实际休息", "回升")
    ), line
    if new_load:
        assert (
            "65 kg" in today["action"] and today["plan_check"] and not today.get("plan_comparison")
        )
        assert today["instance_id"] == session["exercises"][0]["id"]
        other = today["later_observation"]
        assert other["instance_id"] == session["exercises"][1]["id"] and other["set_position"] == 1
        assert other["records"][-1]["id"] == rows[DAYS[-1]][INCLINE]["set_uuid"]
        assert other["source_question_ids"] == today["source_question_ids"]


@pytest.mark.parametrize("variant", ["both", "omitted", "pain"])
def test_invalid_secondary_task_does_not_leak_a_retest(build, variant):
    review, _, _ = build(
        (8, 9, 10, 11),
        incline=(13, 12, 10, 8),
        fly=(10,) * 4,
        reports=("week",),
        new_load=65,
        second=22 if variant == "both" else None,
        order=(BENCH, FLY) if variant == "omitted" else (BENCH, INCLINE, FLY),
        pain="reported" if variant == "pain" else "denied",
    )
    today = review["today_reading"]
    assert not today.get("later_observation")
    assert "轮到上斜" not in today["action"]
    assert {"both": "22 kg", "omitted": "不加练", "pain": "不适"}[variant] in visible(today)


@pytest.mark.parametrize(
    "rir,word",
    [
        ((3, 2, 0), "减少"),
        ((0, 2, 3), "增加"),
        ((3, 3, 3), ""),
        ((3, None, 0), ""),
        ((3, 2, None), ""),
        ((None, None, None), ""),
    ],
)
def test_self_report_uses_one_exercise_and_its_revision(build, rir, word):
    review, rows, _ = build(efforts=rir, reports=("week",))
    today = review["today_reading"]
    line = visible(today)
    assert "持平" in line and "8→8" in line
    if word:
        assert all(
            s in line for s in ("上斜", "自报余力", word, "实际休息", "→".join(map(str, rir)))
        ), line
        (effort,) = today["effort_observations"]
        assert [p["rir"] for p in effort["records"]] == list(rir)
        for p in effort["records"]:
            assert p["revision"] == rows[p["date"]][INCLINE]["revision"]
            assert p["id"] == rows[p["date"]][INCLINE]["set_uuid"]
    else:
        assert not today.get("effort_observations")
    assert not any(s in line for s in ("恢复充分", "能力提升", "必须加重"))


def test_order_change_and_partial_group_followup_remain_distinct(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    with closing(Repository(tmp_path / "test.db")) as repo:
        review = scenario(repo, "only_first")["review"]
        text = visible(review["today_reading"])
        assert text.count("8→10") == 1 and "9→7" in text and "8→6" in text
        altered = deepcopy(review)
        for action in altered["actions"]:
            action["position"] += 1
        assert not today_reading(altered, 30).get("plan_comparison")


@pytest.mark.parametrize("case", ["pain", "load", "order", "mixed", "effort"])
def test_qualified_effort_tail_is_local_to_the_task(build, case):
    review, _, session = build(
        (12, 6, 6) if case == "mixed" else (8, 8, 8),
        reports=("week",),
        efforts=(3, 2, 0),
        pain="reported" if case == "pain" else "denied",
        second=22 if case == "load" else None,
        order=(BENCH, FLY, INCLINE) if case == "order" else (BENCH, INCLINE, FLY),
    )
    today = review["today_reading"]
    if case in ("pain", "load", "order"):
        assert not today["effort_observations"]
        assert "自报余力" not in today["action"]
        return
    (effort,) = today["effort_observations"]
    assert effort["instance_id"] == session["exercises"][1]["id"]
    if case == "mixed":
        assert "回升" in today["action"]
        assert effort["values"] == [2, 0]
        assert [p["date"] for p in effort["records"]] == list(DAYS[-2:])
    else:
        assert today["instance_id"] == effort["instance_id"]
        assert effort["values"] == [3, 2, 0]


def test_one_changed_reserve_position_does_not_relabel_other_groups(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    with closing(Repository(tmp_path / "three.db")) as repo:
        review = scenario(repo, "level")["review"]
        subject = next(
            track
            for track in review["actions"][0]["comparison_trajectories"]
            if track["position"] == 3
        )
        for point, rir in zip(subject["points"], (3, 2, 0), strict=True):
            point["rir"] = rir
        today = today_reading(review, 30)
        (effort,) = today["effort_observations"]
        assert today["set_position"] == effort["set_position"] == 3
        assert "第 3 组次数没变" in today["action"] and "3→2→0" in today["action"]
        subject["points"][1]["rir_interval"] = [1, 3]
        assert not today_reading(review, 30)["effort_observations"]


@pytest.mark.parametrize("report", [(), ("week",)])
def test_earlier_load_is_not_a_reference_for_the_flat_tail(tmp_path, monkeypatch, report):
    monkeypatch.chdir(tmp_path)
    with closing(Repository(tmp_path / "history.db")) as repo:
        seed = seed_judgment_user(
            repo, publication_dates=DAYS, bench=(12, 6, 6), incline=(8, 8, 8), fly=(8, 8, 8)
        )
        svc = TrainingService(repo)
        old = seed["records"][DAYS[0]][BENCH]
        with training_clock(DAYS[0] + "T21:00:00+08:00"):
            svc.edit_set(old["set_uuid"], {"load_value": 55}, base_revision=old["revision"])
        if report:
            _report(repo, "week", WEEK_CUTOFF)
        with training_clock(START):
            session = svc.start_session(template_id=seed["templates"][CHEST])
        _save_state(repo, "2026-12-05T17:05:00+08:00", fatigue=0, pain="denied", muscle="chest")
        today = sign(repo, session)["today_reading"]
        assert "12→6" not in visible(today) and "11 月 16 日" not in today["action"]
        assert "6→6" in visible(today)
        assert all(p["id"] != old["set_uuid"] for p in today["plan_comparison"]["records"])


def test_later_plan_gap_does_not_hide_first_exercise_inside_range(build):
    review, _, session = build((7, 6, 6, 6), bounds=(5, 7))
    card = review["today_reading"]
    assert all(
        x in card["action"] for x in ("平板", "5–7 次", "范围内", "上斜", "8–12 次", "多 2 次")
    )
    assert card["plan_check"]
    assert card["opening_comparison"]["set_uuid"] == session["exercises"][0]["sets"][0]["set_uuid"]
    assert card["plan_comparison"]["set_uuid"] == session["exercises"][1]["sets"][0]["set_uuid"]
    assert card["instance_id"] == session["exercises"][1]["id"]


def test_unconfirmed_state_does_not_suggest_progression(build):
    review, _, _ = build(bounds=(10, 12))
    for item in review["actions"]:
        item["local_applicability"] = None
    updated = today_reading(review, 30)
    assert "先核对疲劳" in updated["action"]
    assert not updated.get("plan_comparison")
    assert "有意进阶" not in updated["action"]
