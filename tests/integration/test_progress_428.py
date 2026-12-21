"""Recompute comparisons and revisions from independently saved original sets."""

from contextlib import closing
from copy import deepcopy
from itertools import product
from unittest.mock import patch

import pytest

from artifacts.decision_427.input import replay
from healthzip.db.repository import Repository
from healthzip.training.service import TrainingService
from healthzip.workflows.period_report import load_report
from tests.report_fixture_421 import BENCH, issue, training_clock


@pytest.fixture
def repo(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    with closing(Repository(tmp_path / "isolated.db")) as r:
        yield r


def record(repo, full, last):
    spec = deepcopy(replay.CASES["main"]["baseline"])
    if full:
        for entry in spec["history"]:
            for point in entry["sets"].get(BENCH, [])[1:]:
                point.update(rest_recorded_s=180, rest_recorded_method="manual")
    with patch.dict(replay.CASES["main"], baseline=spec):
        replay.follow(repo, True, full, last)
    return issue(repo, "2026-12-06T14:00:00+08:00")


def fourth(summary):
    return next(
        a
        for a in summary["actions"]
        if a["exercise_id"] == BENCH and a["set_position"] == 4 and a.get("prior_observation")
    )


@pytest.mark.parametrize("full,last", tuple(product((False, True), (8, 5, 6))))
def test_signed_difference_has_separate_authority(repo, full, last):
    doc, summary = record(repo, full, last)
    action = fourth(summary)
    pair = action["followup"]
    assert (pair["before"], pair["after"]) == (6, last)
    assert action["status"] == (
        {8: "observed_rise", 5: "observed_fall", 6: "observed_level"}[last]
        if full
        else "observed_under_changed_conditions"
    )
    focus = summary["graph"]["scopes"][0]["followup_focus"]
    assert focus["refs"] == [pair["from_ref"]["id"], pair["points"][0]["id"]]
    text = {8: "记录值增加 2 次", 5: "记录值减少 1 次", 6: "记录值持平"}[last]
    assert text in summary["brief"]["finding"] and text in doc["markdown"]
    assert ("不更新原判断" in focus["reason"]) is not full
    if not full:
        assert "180 秒" in focus["reason"] and "开始时刻" in focus["reason"]
        assert "1 场可比，中位数" not in doc["markdown"]
    prior = action["prior_observation"]
    assert {s["kind"] for s in prior["sources"]} == {"week", "month"}
    assert prior["origin"]["baseline"]["value"] == 6
    assert prior["origin"]["preceding_record"]["value"] > 6
    assert load_report(repo, doc["report_id"])["markdown"].encode() == doc["markdown"].encode()


@pytest.mark.parametrize("edit", [{"reps": 9}, {"load_value": 65}, {"rir": 0}])
def test_unconfirmed_retest_is_still_a_versioned_receipt(repo, edit):
    doc, first = record(repo, False, 8)
    old = fourth(first)["followup"]["points"][0]
    with training_clock("2026-12-06T15:00:00+08:00"):
        TrainingService(repo).edit_set(old["id"], edit, base_revision=old["revision"])
    changed, summary = issue(repo, "2026-12-06T15:10:00+08:00")
    action = fourth(summary)
    assert not action.get("followup") and not action.get("new_actuals")
    change = action["receipt_revisions"][0]
    assert change["previous"]["id"] == old["id"] == change["current"]["id"]
    assert change["previous"]["revision"] == old["revision"] < change["current"]["revision"]
    assert "订正" in summary["brief"]["finding"]
    if "reps" in edit:
        assert action["prior_observation"]["separate_actual"]["value"] == 9
        assert "8 次订正为 9 次" in changed["markdown"]
    else:
        assert "separate_actual" not in action["prior_observation"]
        assert "不能沿用" in changed["markdown"]
    assert load_report(repo, doc["report_id"])["markdown"] == doc["markdown"]


def test_partial_month_carries_the_specific_weekly_question(repo):
    from unittest.mock import patch

    from healthzip.workflows.period_report import create_report
    from healthzip.workflows.report_objects import read_multi_period
    from tests.report_fixture_421 import _clock

    doc, first = record(repo, False, None)
    pending = fourth(first)["prior_observation"]["baseline"]
    when = "2026-12-06T14:10:00+08:00"
    with patch("healthzip.workflows.period_report.datetime", _clock(when)):
        month = create_report(
            repo,
            dict(cutoff_time=when, timezone="Asia/Shanghai", selection_context={}),
            period="month",
            report_month="2026-12",
        )
    summary = read_multi_period(repo, month, fields=("observation_summary",))["observation_summary"]
    action = fourth(summary)
    assert action["status"] == "awaiting_observation" and not action.get("followup")
    assert "第 4 组仍待新的实际记录" in summary["brief"]["finding"]
    (item,) = [i for i in summary["graph"]["scopes"][0]["pending"] if i.get("prominent")]
    assert item["refs"] == [pending["id"]] and "11/26" in item["note"]
    assert summary["coverage"]["recorded_work_sets"] == 1
    assert month["markdown"].count("上次实际签发") == 1
    assert load_report(repo, doc["report_id"])["markdown"] == doc["markdown"]


def test_month_single_session_positions_stay_together(repo):
    from healthzip.workflows.period_report import create_report
    from healthzip.workflows.report_objects import read_multi_period
    from tests.report_fixture_421 import _clock

    record(repo, False, 5)
    when = "2026-12-06T14:10:00+08:00"
    with patch("healthzip.workflows.period_report.datetime", _clock(when)):
        month = create_report(
            repo,
            dict(cutoff_time=when, timezone="Asia/Shanghai", selection_context={}),
            period="month",
            report_month="2026-12",
        )
    summary = read_multi_period(repo, month, fields=("observation_summary",))["observation_summary"]
    finding = summary["brief"]["finding"]
    assert "12/05 杠铃平板卧推（合计外重60 kg）第 1 至 4 组依次为 11、8、7、5 次" in finding
    assert finding.count("跨场记录不足") == 1
    assert "记录值减少 1 次" in finding and "不更新原判断" in finding
    group = next(c for c in summary["brief_claims"] if "依次" in c["text"])
    assert len(set(group["series_ids"])) == 4 and group["evidence"]
    assert summary["coverage"]["recorded_work_sets"] == 4


def test_late_partial_reissue_cannot_hide_earlier_scheduled_retests(tmp_path):
    from tests.reliability.body_book import Book, at, key
    from tests.reliability.body_publication import november, october
    from tests.reliability.body_trial import Clock, controlled, reopen_reports, sign

    with controlled(tmp_path) as reopen:
        book = Book()
        original = october(reopen, book)
        november(reopen, book)
        Clock.advance(at(11, 25))
        with reopen() as repo:
            # Covers the first visit only, published after all four visits.
            partial = sign(repo, "partial", at(11, 5))
        Clock.advance(at(11, 29))
        with reopen() as repo:
            current = sign(repo, "current", at(11, 28))
        actions = current["multi_period"]["observation_summary"]["actions"]
        assert len(actions) == 3
        for action in actions:
            assert action["prior_observation"]["source_id"] == original["report_id"]
            assert action["status"] == "observed_rise"
            actuals = {p["id"] for p in action["followup"]["points"]}
            assert {key(at(11, d), action["set_position"]) for d in (2, 9, 16, 23)} <= actuals
        reopen_reports(reopen, [original, partial, current])


def test_same_closed_month_revision_is_not_another_retest_of_the_previous_month(tmp_path):
    from tests.reliability.body_book import Book, at, key
    from tests.reliability.body_publication import november, october
    from tests.reliability.body_trial import Clock, controlled, reopen_reports, sign

    with controlled(tmp_path) as reopen:
        book = Book()
        original = october(reopen, book)
        november(reopen, book)
        Clock.advance(at(12, 1, 2))
        with reopen() as repo:
            first = sign(repo, "first", at(12, 1, 1))
        edited = key(at(11, 23), 2)
        Clock.advance(at(12, 2))
        with reopen() as repo:
            TrainingService(repo).edit_set(edited, {"reps": 9}, base_revision=1)
        Clock.advance(at(12, 3))
        with reopen() as repo:
            assert sign(repo, "reopen", at(12, 3, 1)) == first
            revised = sign(repo, "revision", at(12, 3, 1), display_count=5)
        actions = revised["multi_period"]["observation_summary"]["actions"]
        assert len(actions) == 3
        for action in actions:
            assert action["prior_observation"]["source_id"] == first["report_id"]
            assert not action.get("new_actuals") and not action.get("followup")
        change = next(a["baseline_revision_change"] for a in actions if a["set_position"] == 2)
        assert change["previous"]["id"] == change["current"]["id"] == edited
        assert (change["previous"]["value"], change["current"]["value"]) == (15, 9)
        reopen_reports(reopen, [original, first, revised], {"revision": {"display_count": 5}})
