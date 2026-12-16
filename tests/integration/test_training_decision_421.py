"""Independent assertions against original work rows, not a regenerated projection."""

from contextlib import closing
from functools import lru_cache

import pytest

from healthzip.db.repository import Repository
from tests.decision_fixture_421 import PLANS, build


@pytest.fixture(scope="module")
def train(tmp_path_factory):
    @lru_cache
    def load(case):
        folder = tmp_path_factory.mktemp("local")
        with (
            pytest.MonkeyPatch.context() as patch,
            closing(Repository(folder / "synthetic.db")) as repo,
        ):
            patch.chdir(folder)
            return build(repo, case)

    return load


def visible(card):
    return "".join(
        card.get(k, "")
        for k in ("action", "current_plan", "group_changes", "other_evidence", "reassess")
    )


@pytest.mark.parametrize("variant", ["week", "plain", "month", "both"])
@pytest.mark.parametrize("name", ["base", "first", "third", "two", "gap"])
def test_positions_keep_revision_and_review_scope(train, name, variant):
    d = train(name + "-" + variant)
    card = d["review"]["today_reading"]
    rows = d["session"]["exercises"][0]["sets"]
    days = tuple(d["records"])
    groups = card.get("groups", [])
    assert [g["set_uuid"] for g in groups] == [r["set_uuid"] for r in rows]
    assert [g["revision"] for g in groups] == [r["revision"] for r in rows]
    assert [g["set_position"] for g in groups if g["change"]] == [
        i for i, x in enumerate(PLANS[name], 1) if x != 60
    ]
    for i, g in enumerate(groups):
        assert str(PLANS[name][i]) + " kg" in g["plan"]
        assert [(p["id"], p["revision"]) for p in g["points"]] == [
            (d["records"][day][i]["set_uuid"], d["records"][day][i]["revision"]) for day in days
        ]
        assert all(p["rest_recorded_s"] is None for p in g["points"])
    text = visible(card)
    assert "第 1 组" in text and "前序完成量" not in text
    for i, load in enumerate(PLANS[name], 1):
        if load != 60:
            assert f"第 {i} 组" in text and f"{load} kg" in text
    if name == "gap":
        assert "11–13" in text and "多 1 次" in text and "核对今天的安排" in text
        assert "有意进阶" not in text
    if name in ("base", "gap", "third"):
        assert all(v in text for v in ["第 2 组", "回升", "实际休息"])
        assert [p["value"] for p in groups[1]["points"]] == [10, 9, 8]
        if name != "base":
            assert card["later_observation"]["set_uuid"] == rows[1]["set_uuid"]
    if name == "third":
        assert "第 1、2 组" in text and "只有第 3 组" in text
    elif name == "first":
        assert "第 2、3 组" in text and "实际" in text and "再判断" in text
    elif name == "two":
        assert not card["later_observation"] and not groups[1]["comparison"]


@pytest.mark.parametrize(
    "name", ["third_pain-week", "third_tired-week", "third_pain-plain", "third_tired-plain"]
)
def test_restriction_wins(train, name):
    card = train(name)["review"]["today_reading"]
    assert "先处理当天状态" in card["action"]
    assert not card["later_observation"] and not card["plan_comparison"]
    assert not any(v in visible(card) for v in ["轮到", "有意进阶", "看能否回升"])
    assert "第 3 组" in visible(card)


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("single", [(0, [0, 2, 3])]),
        ("opposed", [(0, [0, 2, 3]), (1, [3, 2, 0])]),
        ("swapped", [(0, [3, 2, 0]), (1, [0, 2, 3])]),
        ("last_two", [(1, [0, 2, 3]), (2, [3, 2, 0])]),
        ("reverse-order", [(1, [3, 2, 0]), (2, [0, 2, 3])]),
        ("dip", [(0, [3, 0, 2])]),
        ("peak", [(0, [1, 4, 2])]),
        ("tail", [(0, [2, 0])]),
    ],
)
def test_direct_reserve_keeps_opposing_groups_and_turns(train, name, expected):
    d = train(name)
    card = d["review"]["today_reading"]
    text = visible(card)
    actual = {e["instance_id"]: e for e in card["effort_observations"]}
    assert len(actual) == len(expected)
    for i, values in expected:
        row = d["session"]["exercises"][i]
        effort = actual[row["id"]]
        assert effort["values"] == values and effort["set_uuid"] == row["sets"][0]["set_uuid"]
        assert [r["id"] for r in effort["records"]] == [
            sets[i]["set_uuid"] for sets in list(d["records"].values())[-len(values) :]
        ]
        assert row["exercise"]["name"] in text and "→".join(map(str, values)) in text
    if name == "dip":
        assert "先降后回升" in text and "仍低于起点" in text
    if name == "peak":
        assert "先升后回落" in text and "仍高于起点" in text
    if name == "tail":
        assert "回升" in card["reassess"] and "偏低" in card["reassess"]
    assert "能力提升" not in text


@pytest.mark.parametrize("name", ["A", "B", "C"])
def test_rest_is_not_an_actual_or_an_inferred_interval(train, name):
    d = train(name)
    card = d["review"]["today_reading"]
    text = visible(card)
    assert all(k in text for k in ("第 1 组", "60 kg", "8–12 次", "8 次", "11 月 25 日"))
    assert "25 分钟" in card["body"] and "4 晚" in card["body"]
    assert all(p["rest_recorded_s"] is None for g in card["groups"] for p in g["points"])
    if name == "A":
        assert card["plan_comparison"]["relation"] == "floor"
        assert "上斜" in text and "热身" in text and "不追" in text
    else:
        assert not card.get("plan_comparison") and "恰到下限" not in text
        if name == "B":
            assert "未约定组间休息" in text and "是否一致" in text
        else:
            assert "180 秒" in text and "120 秒" in text and "另记" in text


def test_non_chest_dates_and_irrelevant_session(train):
    results = []
    for name, values in (
        ("back", [11, 9, 8]),
        ("back-extra", [11, 9, 8]),
        ("back-reversed", [8, 9, 11]),
    ):
        d = train(name)
        card = d["review"]["today_reading"]
        for i, expected in enumerate((values, [8, 8, 8])):
            group = card["groups"][i]
            refs = [d["records"][day][i] for day in ("2026-11-16", "2026-11-21", "2026-11-25")]
            assert [p["value"] for p in group["points"]] == expected
            assert [(p["id"], p["revision"]) for p in group["points"]] == [
                (r["set_uuid"], r["revision"]) for r in refs
            ]
            assert group["instance_id"] == d["session"]["exercises"][i]["id"]
            assert group["set_position"] == 1
        results.append((card["action"], card["reassess"], card["current_plan"]))
    assert results[0] == results[1] and "回升" in results[0][1]
    assert results[2] != results[0] and "保持" in results[2][0]


def test_saved_actual_is_visible_when_the_prior_baseline_still_applies(tmp_path, monkeypatch):
    from tests.decision_fixture_421 import TrainingService, sign, training_clock
    from tests.integration.test_monthly_followup_handoff import _save_state
    from tests.report_fixture_421 import CHEST, NEXT, replay

    monkeypatch.chdir(tmp_path)
    with closing(Repository(tmp_path / "reopen.db")) as repo:
        data, docs = replay(repo, "rest_changed")
        seed = data["result"]
        saved = seed["saved"]["exercises"][1]["sets"][0]
        service = TrainingService(repo)
        with training_clock("2026-12-08T17:00:00+08:00"):
            session = service.start_session(template_id=seed["templates"][CHEST])
        _save_state(repo, "2026-12-08T17:05:00+08:00", fatigue=0, pain="denied", muscle="chest")
        review = sign(repo, session, "2026-12-08T17:10:00+08:00")
        card = review["today_reading"]
        assert card["source_question_ids"] == [docs[NEXT][0]["report_id"]]
        assert "11-25 的 8 次，12-05 已记录 10 次，休息待确认，原判断未更新" in card["followup"]
        (action,) = [
            o
            for item in review["muscle_judgments"]
            for o in item["observation_actions"]
            if o["exercise_id"] == session["exercises"][1]["catalog_id"]
        ]
        assert action["status"] == "awaiting_observation" and action["baseline"]["value"] == 8
        retained = action["prior_observation"]["separate_actual"]
        assert (retained["id"], retained["revision"], retained["rest_seconds"]) == (
            saved["set_uuid"],
            saved["revision"],
            185,
        )
        assert (
            review["actions"][1]["comparison_trajectories"][0]["points"][-1]["rest_recorded_s"]
            == 185
        )
