"""The signed entry for a claim and the unfiltered audit stay distinct."""

import base64
import json
import re
from contextlib import closing

import pytest

from artifacts.decision_425.periods import build as f
from healthzip.ui.report_graph import graph_html
from tests import decision_fixture_421 as history
from tests import followup_fixture_427 as follow


@pytest.fixture
def repo(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    with closing(f.Repository(tmp_path / "training.db")) as repo:
        yield repo


@pytest.mark.parametrize("last,direction", [(9, "增加 2 次"), (6, "减少 1 次"), (7, "持平")])
def test_adjacent_raw_counts_do_not_unlock_either_chart_comparison(repo, last, direction):
    pack = follow.prepare(repo)
    receipt = follow.save(repo, pack, last=last, rest=158)
    graph = receipt["summary"]["graph"]
    (scope,) = graph["scopes"]
    (target,) = [row for row in scope["rows"] if row["position"] == 3]
    prior, current = receipt["original"], receipt["rows"][-1]
    refs = [prior["set_uuid"], current["set_uuid"]]
    assert scope["proofs"]["last"] == target["last"]["refs"] == refs
    assert [graph["marks"][ref]["revision"] for ref in refs] == [
        prior["revision"],
        current["revision"],
    ]
    assert graph["marks"][refs[-1]]["rest_seconds"] == 158
    assert [graph["marks"][ref]["value"] for ref in refs] == [7, last]
    assert target["last"]["record_change"] == "记录值" + direction
    assert target["last"]["display_before"] == 7
    assert target["last"]["recorded_delta"] == last - 7
    assert scope["parallel_medians"] and "两期各有 1 场记录" in scope["titles"]["aligned"]
    assert "不比较中位数" in scope["notes"]["aligned"]
    assert target["last"]["delta"] is target["aligned"]["delta"] is None
    assert target["aligned"]["sizes"] == [1, 1]
    assert scope["week_table"] == [
        r["series_id"] for r in sorted(scope["rows"], key=lambda r: r["position"])
    ]
    assert "记录值" + direction + "，不判同条件变化" in receipt["doc"]["markdown"]


@pytest.mark.parametrize("switch", [dict(load=65), dict(alternate=True)])
def test_neighbouring_tasks_retain_both_values_without_a_difference(repo, switch):
    f.make(
        repo,
        [
            dict(day=21, hour=17, entries=[(f.B, [9, 7])]),
            dict(day=26, hour=17, entries=[(f.B, [10, 9])], **switch),
        ],
    )
    _, summary = f.issue(repo, f.WEEK_CUTOFF)
    graph = summary["graph"]
    (scope,) = graph["scopes"]
    assert not scope["week_table"]
    for row in scope["rows"]:
        latest = row["last"]
        assert latest["delta"] is None and not latest.get("record_change")
        assert [graph["marks"][i]["value"] for i in latest["refs"]] == (
            [9, 10] if row["position"] == 1 else [7, 9]
        )


def test_month_finding_prioritises_both_vectors_and_retains_all_originals(repo):
    actual = [[7, 8, 8, 9], [8, 8, 8, 8], [9, 8, 8, 7]]
    f.make(
        repo,
        [
            dict(day=day, hour=17, entries=[(f.B, v), (f.I, [8, 9]), (f.F, [10, 11])])
            for day, v in zip([10, 20, 26], actual, strict=True)
        ],
    )
    _, summary = f.issue(repo, f.MONTH_CUTOFF)
    graph = summary["graph"]
    (scope,) = graph["scopes"]
    selected = [graph["marks"][k] for k in scope["proofs"]["month"]]
    assert {p["exercise_id"] for p in selected} == {f.B}
    assert [p["value"] for p in selected[:3]] == [9, 8, 7]
    for day, expected in (("2026-11-10", actual[0]), ("2026-11-26", actual[-1])):
        vector = sorted((p for p in selected if p["date"] == day), key=lambda p: p["set_position"])
        assert [p["value"] for p in vector] == expected
        assert [p["set_position"] for p in vector] == [1, 2, 3, 4]
    assert len(set(scope["finding_refs"]["month"])) == 24


def test_month_focus_has_full_decline_and_exact_sleep_counterexample(repo):
    history.build(repo, "A", issue=False)
    _, summary = f.issue(repo, f.MONTH_CUTOFF)
    graph = summary["graph"]
    (scope,) = graph["scopes"]
    marks = graph["marks"]
    primary = [marks[k] for k in scope["proofs"]["month"] if marks[k]["exercise_id"] == f.B]
    assert [p["value"] for p in primary] == [12, 10, 8]
    pairs = [summary["evidence"][i] for i in summary["brief_links"]["body"]]
    assert pairs and scope["body_pairs"] == [
        {key: pair[key] for key in ("series_id", "metric", "refs", "text")} for pair in pairs
    ]
    visible = scope["proofs"]["body"]
    assert visible == list(dict.fromkeys(ref for pair in pairs for ref in pair["refs"]))
    # The full body paragraph counts both trajectories. Only the focused
    # counterexamples exclude the 11/01→05 pair and the later joint rise.
    expected = []
    for action in (f.B, f.I):
        rows = repo.rows("SELECT set_uuid FROM strength_set WHERE exercise_id=? "
                         "AND set_date LIKE '2026-11-%' ORDER BY ended_at", (action,))
        assert len(rows) == 6
        expected.extend([[rows[i]["set_uuid"], rows[i+1]["set_uuid"]] for i in (4, 3, 2, 1, 0)])
    assert [p["refs"] for p in pairs] == expected
    doc = summary["month_document"]
    focus = doc["facts"][doc["body_groups"]["counterexamples"]]
    selected = [doc["facts"][key]["refs"] for key in focus["sources"]]
    assert selected == [expected[i] for i in (0, 1, 3, 5, 6, 8)]
    assert all(marks[k]["date"] != "2026-11-01" for edge in selected for k in edge)
    counter = next(pair for pair in pairs if pair["refs"] in selected
                   and marks[pair["refs"][1]]["date"] == "2026-11-10")
    older, newer = [marks[k] for k in counter["refs"]]
    assert older["exercise_id"] == newer["exercise_id"]
    assert [older["value"], newer["value"]] == [9, 10]
    assert [graph["sleep"][p["night"]]["minutes"] for p in [older, newer]] == [450, 405]
    # Force the independent, uncompressed route with the same issued records.
    summary["brief"]["finding"] *= 150000
    html = graph_html({"report_id": "test-only"}, summary)
    payload = re.search('data-hz-origins="([^"]+)"', html)[1]
    entries = json.loads(base64.b64decode(payload))
    assert {k: rev for k, rev, _ in entries} == {k: p["revision"] for k, p in marks.items()}
    assert any("练前主睡眠 405 分钟" in label for _, _, label in entries)


@pytest.mark.parametrize("edit", [None, {"reps": 11}, {"load_value": 70}])
def test_original_decline_needs_two_current_matching_revisions(repo, edit):
    from healthzip.training.service import TrainingService
    from tests.report_fixture_421 import training_clock

    pack = follow.prepare(repo)
    start = pack["records"]["2026-11-21"][2]
    end = pack["records"]["2026-11-27"][2]
    if edit:
        with training_clock("2026-12-05T17:10:00+08:00"):
            TrainingService(repo).edit_set(start["set_uuid"], edit, base_revision=start["revision"])
    receipt = follow.save(repo, pack, last=9, rest=158)
    graph = receipt["summary"]["graph"]
    (scope,) = graph["scopes"]
    focus = scope["followup_focus"]
    assert (
        scope["action_refs"] == focus["refs"] == [end["set_uuid"], receipt["rows"][-1]["set_uuid"]]
    )
    if edit:
        assert not focus["origin_refs"] and "11/21" not in focus["reason"]
    else:
        assert focus["origin_refs"] == [start["set_uuid"], end["set_uuid"]]
        points = [graph["marks"][ref] for ref in focus["origin_refs"]]
        assert [p["value"] for p in points] == [8, 7]
        assert [p["revision"] for p in points] == [start["revision"], end["revision"]]
        assert all(p["set_position"] == 3 for p in points)
