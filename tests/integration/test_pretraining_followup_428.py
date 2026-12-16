"""Compare only the signed work position, retaining other movements' actual dates."""

from contextlib import closing

import pytest

from healthzip.db.repository import Repository
from healthzip.training.session_review import load_review
from tests import pretraining_fixture_419 as pre
from tests.followup_fixture_427 import prepare, save


def _next_reading(repo, pack):
    with pre.training_clock("2026-12-08T17:00:00+08:00"):
        session = pre.TrainingService(repo).start_session(
            template_id=pack["session"]["template_id"]
        )
    pre._save_state(repo, "2026-12-08T17:05:00+08:00", fatigue=0, pain="denied", muscle="chest")
    signed = pre.sign(repo, session, "2026-12-08T17:10:00+08:00", "observe")
    assert load_review(repo, session["id"], signed["review_id"]) == signed
    return signed


@pytest.mark.parametrize(
    "last,change,check",
    [
        (9, "记录值增加 2 次", "能否保持"),
        (6, "记录值减少 1 次", "是否仍少"),
        (7, "记录值持平", "能否重复"),
        (None, "", "尚无新记录"),
    ],
)
def test_signed_receipt_preserves_raw_delta_dates_and_sources(
    tmp_path, monkeypatch, last, change, check
):
    monkeypatch.chdir(tmp_path)
    with closing(Repository(tmp_path / "review.db")) as repo:
        pack = prepare(repo)
        result = save(repo, pack, last=last, rest=165)
        signed = _next_reading(repo, pack)
        today = signed["today_reading"]
        task = today["later_observation"]
        assert task["set_position"] == 3
        assert today["groups"][0]["panel"]["previous"]["id"] == result["rows"][0]["set_uuid"]
        assert "11/27" in today["activity"] and "12/05" in today["activity"]
        assert all(word in today["activity"] for word in ("上斜", "夹胸", "暂无新增"))
        assert check in task["prompt"]
        if last is None:
            assert task["records"][-1]["id"] == result["original"]["set_uuid"]
            assert "11/27" in task["prompt"] and "尚无新记录" in today["headline"]
            assert "12/05" not in task["sequence"]
            return
        assert change in task["prompt"] and change in today["action"]
        assert "第 3 组" in today["headline"] and change in today["headline"]
        assert "原判断未更新" in task["prompt"]
        assert "再前一次实际休息未填" in task["prompt"] and "手记 165 秒" in task["prompt"]
        assert task["recent_direction"] is None and task["relation"] is None
        assert {source["kind"] for source in task["sources"]} == {"week", "month"}
        assert [(r["id"], r["revision"]) for r in task["records"]] == [
            (r["set_uuid"], r["revision"]) for r in (result["original"], result["rows"][-1])
        ]
        assert "11/27 7 次" in task["sequence"] and f"12/05 {last} 次" in task["sequence"]
        assert all(
            s not in today["headline"] + today["action"] for s in ("能力提高", "已恢复", "可比")
        )


@pytest.mark.parametrize("last,expected", [(9, "增加 2 次"), (6, "减少 1 次")])
def test_changed_rest_does_not_promote_an_unrelated_middle_set(
    tmp_path, monkeypatch, last, expected
):
    """All starts are known. Only actual rest differs on sets two and three."""
    monkeypatch.chdir(tmp_path)
    with closing(Repository(tmp_path / "rest.db")) as repo:
        pack = prepare(repo)
        result = save(repo, pack, last=last, rest=165, current_start=True)
        assert result["action"]["status"] == "observed_under_changed_conditions"
        signed = _next_reading(repo, pack)
        today = signed["today_reading"]
        task = today["later_observation"]
        assert task["set_position"] == 3 and task["kind"] == "execution"
        assert "缺组开始时刻" not in task["prompt"]
        assert expected in task["prompt"] and expected in today["action"]
        assert all(
            s in task["prompt"] for s in ("再前一次实际休息未填", "手记 165 秒", "不更新原判断")
        )
        assert [p["id"] for p in task["records"]] == [
            result["original"]["set_uuid"],
            result["rows"][-1]["set_uuid"],
        ]
        assert task["recent_direction"] is None
        assert all(s not in task["prompt"] for s in ("回升", "能力", "退步"))
        assert [t["set_position"] for t in today["checks"]] == [3, 2]


@pytest.mark.parametrize("last,verdict", [(9, "削弱"), (6, "支持"), (7, "未再减少")])
def test_qualified_drop_context_survives_a_new_report(tmp_path, monkeypatch, last, verdict):
    monkeypatch.chdir(tmp_path)
    with closing(Repository(tmp_path / "history.db")) as repo:
        pack = prepare(repo)
        result = save(repo, pack, last=last, current_start=True)
        today = _next_reading(repo, pack)["today_reading"]
        task = today["later_observation"]
        assert task["set_position"] == 3
        assert task["records"][-1]["id"] == result["rows"][-1]["set_uuid"]
        assert task["origin"]["baseline"]["id"] == result["original"]["set_uuid"]
        assert (
            task["origin"]["preceding_record"]["id"] == pack["records"]["2026-11-21"][2]["set_uuid"]
        )
        assert verdict in task["prompt"] and "已恢复" not in task["prompt"]
        assert "11/27" in task["prompt"] and "12/05" in task["prompt"]
        assert task["recent_direction"] == {9: "rise", 6: "fall", 7: "level"}[last]


@pytest.mark.parametrize(
    "edit,expected", [({"reps": 10}, "不算新训练"), ({"load_value": 68}, "不能沿用")]
)
def test_corrected_receipt_does_not_answer_the_question_again(
    tmp_path, monkeypatch, edit, expected
):
    monkeypatch.chdir(tmp_path)
    with closing(Repository(tmp_path / "revised.db")) as repo:
        pack = prepare(repo)
        result = save(repo, pack, last=9, rest=165)
        original = result["rows"][-1]
        with pre.training_clock("2026-12-07T11:00:00+08:00"):
            pre.TrainingService(repo).edit_set(
                original["set_uuid"], edit, base_revision=original["revision"]
            )
        today = _next_reading(repo, pack)["today_reading"]
        assert expected in today["followup"] and "订正" in today["followup"]
        assert expected in today["history_notice"]
        if "load_value" in edit:
            assert not any(t["set_position"] == 3 for t in today["checks"])
        else:
            task = today["later_observation"]
            assert task["records"][-1]["revision"] == original["revision"] + 1
            assert "9 次订正为 10 次" in task["prompt"] and task["recent_direction"] is None
