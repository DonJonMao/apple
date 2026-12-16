"""Compare the signed first screen, trace and download, using real training events."""

from contextlib import closing
from datetime import datetime, timedelta

import pytest

from healthzip.db.repository import Repository
from healthzip.training.service import TrainingService
from healthzip.workflows.period_report import load_report
from tests.decision_fixture_421 import history_session
from tests.muscle_judgment_fixture import (
    BENCH,
    CHEST,
    EQUIPMENT,
    FLY,
    INCLINE,
    MONTH_CUTOFF,
    WEEK_CUTOFF,
    _condition,
    _selection,
    training_clock,
)
from tests.report_fixture_421 import MID, issue


@pytest.fixture
def repo(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    with closing(Repository(tmp_path / "work.db")) as repo:
        with training_clock("2026-10-01T12:00:00+08:00"):
            for exercise in (BENCH, INCLINE, FLY):
                equip, kind, *_ = EQUIPMENT[exercise]
                TrainingService(repo).create_equipment(equip, kind, equipment_id=equip)
        yield repo


def record_sets(repo, rows, targeted):
    svc = TrainingService(repo)
    for day, values in zip((23, 25, 28), rows, strict=True):
        at = datetime.fromisoformat(f"2026-11-{day}T17:00:00+08:00")
        with training_clock(at) as clock:
            goals = {"muscle_target_ids": [CHEST]} if targeted else {}
            session = svc.start_session("自由记录", started_at=at.isoformat(), session_goals=goals)
            exercise = svc.add_exercise(
                session["id"],
                BENCH,
                _condition(BENCH),
                _selection(CHEST, 1) if targeted else None,
                populate_sets=False,
            )
            for index, value in enumerate(values):
                clock[0] = at + timedelta(minutes=4 + 3 * index)
                svc.add_set(
                    exercise["id"],
                    actual=dict(
                        set_type="work",
                        completion_state="completed",
                        reps=value,
                        rir=2,
                        load_value=60,
                        load_unit="kg",
                        ended_at=clock[0].isoformat(),
                    ),
                )
            clock[0] += timedelta(minutes=1)
            svc.end_session(session["id"], ended_at=clock[0].isoformat())


@pytest.mark.parametrize("targeted", [True, False])
@pytest.mark.parametrize(
    ("rows", "expect"),
    [
        (
            [(7,), (8, 6), (9, 7)],
            ("最近各多做 1 次", "第 1 组已连续 2 次增加", "第 2 组只记录了 2 场"),
        ),
        ([(7, 5), (8, 6), (9, 7)], ("最近各多做 1 次", "1 项提高")),
        ([(9,), (8, 7), (7, 6)], ("最近各少做 1 次", "第 1 组已连续 2 次减少")),
        ([(7,), (8, 8), (9, 5)], ("组位分化",)),
        ([(8,), (8, 6), (8, 6)], ("持平",)),
        ([(7,), (8,), (9, 4)], ("仅",)),
        ([(7, 10), (8, 6), (9, 7)], ("回升", "10 次")),
        ([(7,), (8, 6), (10, 7)], ("1 项提高",)),
    ],
)
def test_direction_and_coverage(repo, rows, targeted, expect):
    record_sets(repo, rows, targeted)
    week, _ = issue(repo, WEEK_CUTOFF)
    month, summary = issue(repo, MONTH_CUTOFF)
    finding = summary["brief"]["finding"]
    assert ("组位分化" in month["markdown"]) == ("组位分化" in expect)
    for part in expect:
        assert part in finding and part in month["markdown"]
    if "最近各" in expect[0]:
        assert expect[0] in summary["graph"]["scopes"][0]["titles"]["month"]
    for signed in (week, month):
        assert load_report(repo, signed["report_id"])["markdown"] == signed["markdown"]


def train(repo, day, ordered):
    data = {ex: [dict(reps=n, rir=2) for n in values] for ex, values in ordered}
    history_session(
        TrainingService(repo), {"day": f"2026-11-{day:02}", "sets": data}, CHEST, "180s"
    )


@pytest.mark.parametrize(
    ("values", "title", "action"),
    [
        ([12, 9, 12, 11, 10, 9], "从 12 次连续 3 次降至 9 次", "下降是否持续"),
        ([12, 9, 7, 6, 8, 9], "从 6 次连续 2 次回升至 9 次", "回升能否保持"),
        ([10, 8, 12, 8], "12→8 次", "下降是否持续"),
        ([10, 8, 11, 11], "11→11 次", "持平"),
    ],
)
def test_latest_run_at_new_position(repo, values, title, action):
    for i, (day, n) in enumerate(zip((2, 7, 13, 18, 21, 25), values)):
        train(repo, day, [(INCLINE, [n]), (FLY, [12])][:: -1 if i else 1])
    doc, summary = issue(repo, MONTH_CUTOFF)
    (scope,) = summary["graph"]["scopes"]
    movement = scope["order"]
    assert title in movement["title"] and "11/07" in movement["title"]
    assert movement["title"] in doc["markdown"]
    assert action in summary["brief"]["action"] and action in doc["markdown"]
    proof = [summary["graph"]["marks"][k] for k in movement["refs"]]
    assert [p["value"] for p in proof if p["exercise_id"] == INCLINE] == values
    # When both moved tasks finish level, both need a trace, including the unchanged fly.
    expected_fly = [12] * len(values) if values[-1] == values[-2] else []
    assert [p["value"] for p in proof if p["exercise_id"] == FLY] == expected_fly
    assert "原位置" in movement["title"] and "计划允许" in summary["brief"]["action"]


@pytest.mark.parametrize("kind", ["single", "both", "recovered"])
def test_prior_week_does_not_select_monthly_primary(repo, kind):
    for day, n in zip((2, 13, 17, 19, 21, 23, 25), (10, 13, 15, 12, 10, 9, 8), strict=True):
        train(
            repo,
            day,
            [
                (BENCH, [n if kind == "both" else 10, 9 if day == 25 else 12]),
                (
                    INCLINE,
                    [11 if day == 25 else 10, 14 if kind == "recovered" and day == 25 else n],
                ),
                (FLY, [12, 12]),
            ],
        )
    prior, _ = issue(repo, MID)
    month, s = issue(repo, MONTH_CUTOFF)
    (scope,) = s["graph"]["scopes"]
    assert any(r.get("followup") for r in scope["rows"])
    assert load_report(repo, prior["report_id"])["markdown"] == prior["markdown"]
    if kind != "single":
        assert "highlight" not in scope
        return
    title = "上斜哑铃卧推第 2 组连续 4 次回落，15→8 次"
    highlight = scope["highlight"]
    assert title in highlight["title"] and title in month["markdown"]
    assert [s["graph"]["marks"][k]["value"] for k in highlight["refs"]] == [15, 12, 10, 9, 8]
    assert "上斜哑铃卧推第 2 组" in s["brief"]["action"]
    next_steps = month["markdown"].split("## 下一步", 1)[1].split("## 任务表现", 1)[0]
    assert next_steps.count("未选择适用的当前计划") == 1
    items = [line for line in next_steps.splitlines() if line.startswith("- ")]
    assert len(items) == len(s["actions"])
    assert items[0].startswith("- 上斜哑铃卧推第 2 个工作组")
    assert "10→9→8 次" in items[0]
    assert "周报" in s["brief"]["finding"] and "上斜哑铃卧推" in scope["guide"]["next"]
    assert {s["evidence"][i]["series_id"] for i in s["brief_links"]["action"]} == {
        highlight["series_id"]
    }


def test_a_later_stop_must_remain_visible_above_a_monthly_highlight(repo):
    for day, n in ((17, 15), (19, 12), (21, 10), (23, 9), (25, 8)):
        train(repo, day, [(BENCH, [n])])
    svc = TrainingService(repo)
    at = datetime.fromisoformat("2026-11-26T18:00:00+08:00")
    with training_clock(at) as clock:
        session = svc.start_session(
            "中止", started_at=at.isoformat(), session_goals={"muscle_target_ids": [CHEST]}
        )
        item = svc.add_exercise(
            session["id"], BENCH, _condition(BENCH), _selection(CHEST, 1), populate_sets=False
        )
        clock[0] += timedelta(minutes=4)
        stop = svc.add_set(
            item["id"],
            actual=dict(
                set_type="work",
                completion_state="aborted",
                reps=0,
                load_value=60,
                load_unit="kg",
                stop_reason="pain",
                ended_at=clock[0].isoformat(),
            ),
        )
        clock[0] += timedelta(minutes=1)
        svc.end_session(session["id"], ended_at=clock[0].isoformat())
    doc, summary = issue(repo, MONTH_CUTOFF)
    (scope,) = summary["graph"]["scopes"]
    assert "最近尝试受限" in scope["titles"]["month"] and "highlight" not in scope
    assert scope["attempts"][0]["active"] and scope["attempts"][0]["refs"][0] == stop["set_uuid"]
    assert "暂不" in summary["brief"]["action"]
    assert stop["set_uuid"] in doc["markdown"]
