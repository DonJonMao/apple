"""Verify signed user-visible operands against original sets and subsequent sessions."""

from contextlib import closing

import pytest

from healthzip.db.repository import Repository
from healthzip.training.service import TrainingService
from tests.decision_fixture_421 import build, sign, training_clock
from tests.integration.test_monthly_followup_handoff import _save_state
from tests.report_fixture_421 import CHEST, NEXT, replay


@pytest.fixture
def repo(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    with closing(Repository(tmp_path / "synthetic.db")) as repo:
        yield repo


@pytest.mark.parametrize("name", ["A", "B", "C"])
def test_signed_operands_do_not_upgrade_unverified_protocols(repo, name):
    data = build(repo, name)
    card = data["review"]["today_reading"]
    original = data["records"]["2026-11-25"]
    first, later, *_ = card["groups"]
    for index, g in enumerate((first, later)):
        old = original[index]
        row = data["session"]["exercises"][index]["sets"][0]
        panel = g["panel"]
        p = panel["previous"]
        assert (g["set_uuid"], g["revision"]) == (row["set_uuid"], row["revision"])
        assert (p["id"], p["revision"], p["value"], p["rir"]) == (
            old["set_uuid"],
            old["revision"],
            8,
            2,
        )
        assert (panel["target"]["reps_min"], panel["target"]["reps_max"]) == (8, 12)
        assert panel["load"] == ("每只 20 kg" if index else "合计外重 60 kg")
        assert panel["relation"] == ("floor" if name == "A" else None)
        assert bool(panel["caption"]) == (name == "A")
    point = later["points"][-1]
    assert point["rest_recorded_s"] is None
    assert (
        point["rest_actual_s"] == 200
        and point["rest_derivation"]["previous_set_uuid"] == original[0]["set_uuid"]
    )
    assert point["rest_protocol"] == (None if name == "B" else "180s")
    body = card["sleep"]
    assert (
        body["value"] == 425 and body["baseline_median"] == 450 and len(body["baseline_dates"]) == 4
    )
    assert card["state"] == "conditional" and "热身" in card["action"]
    if name == "A":
        assert [v["set_uuid"] for v in card["checks"]] == [g["set_uuid"] for g in (first, later)]
        assert [v["sequence"] for v in card["checks"]] == ["12→10→8 次"] * 2
        assert card["later_observation"]["records"][-1]["id"] == original[1]["set_uuid"]
    else:
        assert not card["checks"]


@pytest.mark.parametrize(
    ("name", "positions"),
    [
        ("third-week", [2]),
        ("gap-both", [2]),
        ("two-week", []),
        ("third_pain-week", []),
        ("third_tired-plain", []),
    ],
)
def test_preserve_only_eligible_later_sets(repo, name, positions):
    result = build(repo, name)
    signed = result["review"]["today_reading"]
    assert [task["set_position"] for task in signed["checks"]] == positions
    if positions:
        task = signed["checks"][0]
        assert task["kind"] == "fall" and task["sequence"] == "10→9→8 次"
        assert task["set_uuid"] == result["session"]["exercises"][0]["sets"][1]["set_uuid"]
        assert task["records"][-1]["id"] == result["records"]["2026-11-25"][1]["set_uuid"]
    for group in signed["groups"]:
        if group["change"] or name.startswith(("third_pain", "third_tired")):
            assert group["panel"]["relation"] is None
    if not positions and name.startswith("third_"):
        assert "先处理当天状态" in signed["alert"] and not signed["later_observation"]


@pytest.mark.parametrize("name", ["rise", "rest_changed"])
def test_which_question_survives_a_later_signed_week(repo, name):
    data, docs = replay(repo, name)
    seed = data["result"]
    svc = TrainingService(repo)
    with training_clock("2026-12-08T17:00:00+08:00"):
        session = svc.start_session(template_id=seed["templates"][CHEST])
    _save_state(repo, "2026-12-08T17:05:00+08:00", fatigue=0, pain="denied", muscle="chest")
    card = sign(repo, session, "2026-12-08T17:10:00+08:00")["today_reading"]
    assert card["source_question_ids"] == [docs[NEXT][0]["report_id"]]
    task = card["later_observation"]
    assert task["set_uuid"] == session["exercises"][1]["sets"][0]["set_uuid"]
    assert task["records"][-1]["id"] == seed["saved"]["exercises"][1]["sets"][0]["set_uuid"]
    assert "上斜" in card["action"]
    if name == "rise":
        assert task["kind"] == "rebound" and task["sequence"] == "8→10 次"
        assert "保持" in task["prompt"] and "实际休息" in task["prompt"]
    else:
        assert task["kind"] == "execution"
        assert "185 秒" in task["prompt"] and "不更新原判断" in task["prompt"]
