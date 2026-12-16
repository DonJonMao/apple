"""Read the actual signed decision after editing one planned working set."""

from contextlib import closing
from copy import deepcopy
from unittest.mock import patch

import pytest

from healthzip.db.repository import Repository
from healthzip.training import session_review
from healthzip.training.session_review_reading import today_reading
from tests import pretraining_fixture_419 as pre


def _make(repo):
    spec = pre.inputs("fall")
    spec["sessions"] = {
        day: {pre.BENCH: list(row)}
        for day, row in zip(pre.DAYS, ((10, 11, 9, 9), (11, 10, 8, 8), (12, 8, 8, 6)), strict=True)
    }
    plan = spec["plan"][0]["targets"]["sets"]
    plan.append(dict(plan[0]))
    with patch.object(pre, "inputs", return_value=spec):
        return pre.scenario(repo, "fall")


@pytest.mark.parametrize(
    ("low", "high", "relation"),
    [
        (4, 7, "above"),
        (None, 5, "above"),
        (5, 8, "ceiling"),
        (8, 8, "exact"),
        (None, 8, "ceiling"),
        (10, None, "below"),
        (9, 12, "below"),
        (7, 11, "inside"),
        (None, None, None),
    ],
)
def test_later_slot_and_reassessment_share_the_edited_plan(
    tmp_path, monkeypatch, low, high, relation
):
    monkeypatch.chdir(tmp_path)
    with closing(Repository(tmp_path / "slots.db")) as repo:
        data = _make(repo)
        old = data["review"]
        session = data["session"]
        first, second = session["exercises"][0]["sets"][:2]
        target = {k: v for k, v in second["planned"].items() if k not in ("reps_min", "reps_max")}
        if low is not None:
            target["reps_min"] = low
        if high is not None:
            target["reps_max"] = high
        with pre.training_clock("2026-12-05T17:11:00+08:00"):
            pre.TrainingService(repo).update_set_target(
                second["set_uuid"], dict(target, rir=3), base_revision=second["revision"]
            )
        new = pre.sign(repo, session, "2026-12-05T17:12:00+08:00", "edited")
        assert session_review.load_review(repo, session["id"], old["review_id"]) == old
        assert new["plan_revision"] != old["plan_revision"]
        today = new["today_reading"]
        assert today["groups"][0]["set_uuid"] == first["set_uuid"]
        assert today["groups"][0]["panel"]["target"]["reps_max"] == 12
        task = today["later_observation"]
        assert task["set_uuid"] == second["set_uuid"] and task["revision"] == second["revision"] + 1
        assert [p["id"] for p in task["records"]] == [
            rows[1]["set_uuid"] for rows in data["records"].values()
        ]
        assert (task["lower"], task["upper"], task["planned_rir"], task["relation"]) == (
            low,
            high,
            3,
            relation,
        )
        text = "".join(
            [
                task["prompt"],
                today["action"],
                today["reassess"],
                today["groups"][1]["panel"]["caption"],
            ]
        )
        assert "有意进阶" not in text
        if relation in {"above", "ceiling", "exact"}:
            assert not any(
                s in text
                for s in ("看能否回升", "回升会削弱", "哪组回升", "是否重复", "追此前高点")
            )
            assert "上次 8 次" in text and "按今天" in task["prompt"]
            assert "仅作参考" in task["prompt"] if relation == "above" else "保持" in task["prompt"]
        elif relation is None:
            assert "未设次数目标" in text and "看能否回升" not in task["prompt"]
        else:
            assert "看能否回升" in task["prompt"] and "削弱" in today["reassess"]
            if relation == "below":
                assert "核对" in task["prompt"]
        later = today["checks"][-1]
        assert "看能否回升" in later["prompt"] and later["set_position"] != 2


def test_earlier_total_needs_one_ordered_qualified_session(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    with closing(Repository(tmp_path / "prior.db")) as repo:
        data = _make(repo)
        review = data["review"]

        def fourth(facts):
            return next(t for t in today_reading(facts, 30)["checks"] if t["set_position"] == 4)

        task = fourth(review)
        assert "前 3 组合计 28 次" in task["previous"] and "实际休息未填" in task["previous"]
        assert [p["id"] for p in task["preceding_sets"]] == [
            r["set_uuid"] for r in data["records"][pre.DAYS[-1]][:3]
        ]
        for key, value in (
            ("set_started_at", None),
            ("session_exercise_id", "other"),
            ("prior_completed_work_sets", None),
        ):
            changed = deepcopy(review)
            end = next(
                t for t in changed["actions"][0]["comparison_trajectories"] if t["position"] == 4
            )["points"][-1]
            end[key] = value
            assert (
                not fourth(changed)["preceding_sets"] and "合计" not in fourth(changed)["previous"]
            )


@pytest.mark.parametrize(
    ("case", "words"),
    [
        ("sleep225", ("3 小时 45 分", "同源 3 晚中位数", "7 小时 30 分", "核对记录是否完整")),
        ("sleep480", ("8 小时", "同源 3 晚中位数")),
        ("sleep_other", ("3 小时 45 分", "同来源")),
        ("sleep_missing", ("暂无", "主睡眠")),
        ("sleep_unknown", ("暂无", "主睡眠")),
        ("sleep_late", ("暂无", "主睡眠")),
        ("missing_state", ("未自评", "热身")),
        ("fatigue", ("明显疲劳",)),
    ],
)
def test_signed_body_context_distinguishes_missing_and_not_applicable(
    tmp_path, monkeypatch, case, words
):
    monkeypatch.chdir(tmp_path)
    with closing(Repository(tmp_path / "state.db")) as repo:
        review = pre.scenario(repo, case)["review"]
        row = review["today_reading"]
        text = " ".join(row["body_summary"].values())
        assert all(word in text for word in words)
        assert not any(word in text for word in ("恢复充分", "自动加重", "睡了 0", "许可"))
        if case not in ("sleep225", "sleep480"):
            assert "中位数" not in text
        if case in ("missing_state", "fatigue"):
            assert not row["checks"] and "先" in row["action"]
            assert "回升" not in row["reassess"]


@pytest.mark.parametrize("publish", [True, False])
@pytest.mark.parametrize("last", [7, 10])
def test_quick_receipt_is_readable_but_never_a_comparable_pair(
    tmp_path, monkeypatch, publish, last
):
    from tests.decision_fixture_421 import build
    from tests.report_fixture_421 import NEXT, issue

    monkeypatch.chdir(tmp_path)
    with closing(Repository(tmp_path / "receipt.db")) as repo:
        data = build(repo, "base-week")
        original = data["review"]
        session = data["session"]
        svc = pre.TrainingService(repo)
        first, second, *_ = session["exercises"][0]["sets"]
        for index, row in enumerate((first, second)):
            when = f"2026-12-05T17:{14 + 4 * index:02d}:00+08:00"
            fields = dict(
                completion_state="completed",
                load_unit="kg",
                load_value=60,
                reps=last if index else 10,
                rir=2,
                ended_at=when,
            )
            if index:
                fields.update(rest_recorded_s=174, rest_recorded_method="manual")
            with pre.training_clock(when):
                svc.edit_set(row["set_uuid"], fields, base_revision=row["revision"])
        with pre.training_clock("2026-12-05T17:25:00+08:00"):
            svc.end_session(session["id"])
        if publish:
            issue(repo, NEXT)
        with pre.training_clock("2026-12-08T17:00:00+08:00"):
            new = svc.start_session(template_id=session["template_id"])
        pre._save_state(repo, "2026-12-08T17:05:00+08:00", fatigue=0, pain="denied", muscle="chest")
        reviewed = pre.sign(repo, new, "2026-12-08T17:10:00+08:00", "new")
        today = reviewed["today_reading"]
        task = today.get("later_observation")
        assert task and task["set_position"] == 2 and task["missing_start"], today["action"]
        assert (
            not task["relation"] and not task["recent_direction"] and not today["plan_comparison"]
        )
        assert task["records"][-1]["id"] == second["set_uuid"]
        assert task["records"][-1]["revision"] == svc.get_set(second["set_uuid"])["revision"]
        assert task["records"][0]["id"] == data["records"][pre.DAYS[-1]][1]["set_uuid"]
        assert task["set_uuid"] == new["exercises"][0]["sets"][1]["set_uuid"]
        assert all(
            x in today["action"]
            for x in ("11/25 8 次", f"12/05 {last} 次", "缺组开始时刻", "手记 174 秒")
        )
        assert all(
            x not in today["action"] + today["followup"]
            for x in (f"8→{last}", "顺序有变", "换序", "已恢复")
        )
        assert session_review.load_review(repo, session["id"], original["review_id"]) == original
