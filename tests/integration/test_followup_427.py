"""Signed cross-period questions keep their actual identity and qualification."""

from contextlib import closing
from itertools import product

import pytest

from healthzip.db.repository import Repository
from healthzip.workflows.period_report import load_report
from healthzip.workflows.report_objects import read_muscle_judgment
from tests.followup_fixture_427 import BENCH, prepare, save
from tests.report_fixture_421 import CHEST


@pytest.fixture
def repo(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    with closing(Repository(tmp_path / "test.db")) as repo:
        yield repo


@pytest.mark.parametrize("past,current,n", tuple(product((False, True), (False, True), (6, 9))))
def test_start_evidence_is_independent_from_recorded_values(repo, past, current, n):
    pack = prepare(repo, past_start=past)
    result = save(repo, pack, current_start=current, last=n, rest=165)
    action = result["action"]
    case = read_muscle_judgment(repo, result["doc"], CHEST)
    fact = next(
        f for f in case["descriptive_facts"] if f["exercise_id"] == BENCH and f["set_position"] == 3
    )
    pair = action["followup"]
    assert [pair["before"], pair["after"]] == [7, n]
    assert pair["from_ref"]["id"] == result["original"]["set_uuid"]
    assert pair["record_ids"] == [result["rows"][2]["set_uuid"]]
    assert action["status"] == "observed_under_changed_conditions"
    assert "rest_seconds" in action["followup_condition_changes"]
    if current and past:
        assert fact["week"]["pair"]["delta"] == n - 7
        assert not pair.get("missing_start")
    else:
        assert (
            pair["missing_start"]
            and "prior_completed_work_sets" in action["followup_condition_changes"]
        )
        assert fact["week"]["pair"] is None and fact["week"]["delta"] is None
        assert fact["week"]["prior_work_unknown"] and not fact["order_changed"]
        assert pair["recent"][-1]["id"] == result["rows"][2]["set_uuid"]
        assert len(pair["recent"]) == 1
        md = result["doc"]["markdown"]
        assert "开始时刻" in md and "顺序有变" not in md and f"7→{n}" not in md
        assert "165 秒" in md
    assert action["prior_observation"]["was_focus"]
    focus = result["summary"]["graph"]["scopes"][0]["followup_focus"]
    assert focus["position"] == 3 and [focus["before"], focus["after"]] == [7, n]
    assert focus["refs"] == [result["original"]["set_uuid"], result["rows"][2]["set_uuid"]]
    if current and past:
        assert ("实记比上次少 1 次" if n == 6 else "实记比上次多 2 次") in focus["reason"]
    else:
        assert "实记比上次" not in focus["reason"]
    for doc in pack["reports"].values():
        assert load_report(repo, doc["report_id"])["markdown"] == doc["markdown"]


@pytest.mark.parametrize(
    "publications", [(), ("week",), ("month",), ("month", "week"), ("week", "month")]
)
def test_question_is_one_signed_focus_across_report_orders(repo, publications):
    pack = prepare(repo, publications)
    result = save(repo, pack, current_start=True, last=9)
    action = result["action"]
    if not publications:
        assert "prior_observation" not in action
        assert "上次关注" not in result["doc"]["markdown"]
        return
    assert action["status"] == "observed_rise"
    prior = action["prior_observation"]
    assert prior["was_focus"]
    assert {s["kind"]: s["source_id"] for s in prior["sources"]} == {
        k: d["report_id"] for k, d in pack["reports"].items()
    }
    assert len(prior["sources"]) == len(publications)
    assert action["followup"]["record_ids"] == [result["rows"][2]["set_uuid"]]


def test_partial_session_does_not_answer_the_final_question(repo):
    pack = prepare(repo)
    result = save(repo, pack, last=None)
    assert result["action"]["status"] == "awaiting_observation"
    assert result["action"]["prior_observation"]["was_focus"]
    assert "followup" not in result["action"]
    assert result["action"]["baseline"]["id"] == result["original"]["set_uuid"]


@pytest.mark.parametrize("edit", [{"reps": 8}, {"load_value": 65}, {"started_at": None}])
def test_correction_keeps_original_revision_separate(repo, edit):
    pack = prepare(repo)
    result = save(repo, pack, current_start=True, last=9, edit=edit)
    action = result["action"]
    prior = action["prior_observation"]["baseline"]
    assert prior["value"] == 7 and prior["revision"] == result["original"]["revision"]
    if "reps" in edit:
        assert action["status"] == "observed_rise"
        assert action["followup"]["before"] == 8 and action["followup"]["after"] == 9
        assert action["baseline_revision_change"]["current"]["revision"] > prior["revision"]
        assert "订正" in result["doc"]["markdown"]
    else:
        assert "followup" not in action
        assert action["status"] in {"baseline_not_in_current_evidence", "baseline_ineligible"}
        if "load_value" in edit:
            change = action["baseline_revision_change"]
            assert change["previous"]["load"] == 60 and change["current"]["load"] == 65
            assert change["previous"]["id"] == change["current"]["id"] == prior["id"]
            assert "原组负荷从合计外重60 kg订正为合计外重65 kg" in result["doc"]["markdown"]
    for doc in pack["reports"].values():
        assert load_report(repo, doc["report_id"])["markdown"] == doc["markdown"]


def test_empty_week_relays_the_original_focus_without_inventing_a_zero(repo):
    from tests.report_fixture_421 import issue

    pack = prepare(repo, ("week",), day="2026-12-12")
    week = pack["reports"]["week"]
    empty, s = issue(repo, "2026-12-06T14:00:00+08:00")
    assert "尚无工作组实绩" in s["brief"]["finding"]
    result = save(repo, pack, last=8)
    a = result["action"]
    assert a["prior_observation"]["was_focus"]
    assert {s["source_id"] for s in a["prior_observation"]["sources"]} == {
        week["report_id"],
        empty["report_id"],
    }
    assert [a["followup"]["from_date"], a["followup"]["to_date"]] == ["2026-11-27", "2026-12-12"]
    assert [p["value"] for p in a["followup"]["history"]] == [8]
    focus = result["summary"]["graph"]["scopes"][0]["followup_focus"]
    assert focus["before"] == 7 and focus["after"] == 8
    for doc in week, empty:
        assert load_report(repo, doc["report_id"])["markdown"] == doc["markdown"]


def test_quick_entry_remains_a_receipt_in_the_next_pretraining(repo):
    from tests import pretraining_fixture_419 as pre

    pack = prepare(repo)
    result = save(repo, pack, last=6, rest=165)
    template = pack["session"]
    with pre.training_clock("2026-12-08T17:00:00+08:00"):
        session = pre.TrainingService(repo).start_session(
            template_id=template["template_id"], template_version=template["template_version"]
        )
    pre._save_state(repo, "2026-12-08T17:05:00+08:00", fatigue=0, pain="denied", muscle="chest")
    review = pre.sign(repo, session, "2026-12-08T17:10:00+08:00", "next-open")
    action = next(
        a
        for m in review["muscle_judgments"]
        for a in m["observation_actions"]
        if a["exercise_id"] == BENCH and a["set_position"] == 3
    )
    prior = action["prior_observation"]
    assert action["status"] == "awaiting_observation" and "followup" not in action
    assert prior["was_focus"] and prior["missing_start"]
    assert prior["source_id"] == result["doc"]["report_id"]
    assert prior["from_ref"]["value"] == 7 and prior["separate_actual"]["value"] == 6
    assert prior["separate_actual"]["id"] == result["rows"][-1]["set_uuid"]
    assert prior["separate_actual"]["exercise_position"] is None
    assert "prior_completed_work_sets" in prior["execution_differences"]
    assert len(prior["recent"]) == 1


def test_receipt_requires_exact_revision_and_unchanged_known_conditions():
    from healthzip.workflows.observation_followup import _same_receipt

    frozen = dict(
        id="one",
        revision=2,
        exercise_position=0,
        value=7,
        load=40,
        prior_completed_work_sets=None,
        occurred_at="2026-12-05T17:26:00+08:00",
    )
    same = dict(frozen, exercise_position=None)
    assert _same_receipt(frozen, same)
    for change in (
        {"revision": 3},
        {"load": 41},
        {"exercise_position": 2},
        {"value": 8},
        {"set_started_at": "2026-12-05T17:25:00+08:00"},
    ):
        assert not _same_receipt(frozen, {**same, **change})


def test_two_missing_counts_need_independent_evidence_of_single_work_sets():
    from healthzip.analytics.report_observations import prior_work_unknown

    missing = {"prior_completed_work_sets": None}
    single = {**missing, "only_work_set": True}
    assert prior_work_unknown(missing, missing)
    assert prior_work_unknown(single, missing)
    assert prior_work_unknown(single, {"prior_completed_work_sets": 0})
    assert not prior_work_unknown(single, single)
