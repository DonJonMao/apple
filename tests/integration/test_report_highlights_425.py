"""Signed first-screen values must be the connected run, never an inferred trend."""

from contextlib import closing

import pytest

from healthzip.db.repository import Repository
from healthzip.training.service import TrainingService
from healthzip.workflows.period_report import load_report
from tests.decision_fixture_421 import history_session
from tests.monthly_report_v3_fixture import BENCH, CHEST, EQUIPMENT, FLY, INCLINE, training_clock
from tests.muscle_judgment_fixture import MONTH_CUTOFF
from tests.report_fixture_421 import issue
from tests.weekly_fixture import seed_week


@pytest.fixture
def repo(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    with closing(Repository(tmp_path / "synthetic.db")) as repo:
        yield repo


@pytest.mark.parametrize("key,index", [(BENCH, 0), (INCLINE, 1), (None, 0)])
def test_one_persistent_decline_or_keep_each_set_separate(repo, key, index):
    svc = TrainingService(repo)
    with training_clock("2026-10-01T12:00:00+08:00"):
        for exercise in (BENCH, INCLINE, FLY):
            equip, kind, *_ = EQUIPMENT[exercise]
            svc.create_equipment(equip, kind, equipment_id=equip)
    for i, top in enumerate([9, 15, 12, 10, 9, 8]):
        sets = {}
        for ex in (BENCH, INCLINE, FLY):
            values = [12, 10, 8]
            if ex == key or key is None:
                values[2] = 7 if i == 5 else 8
                values[index] = top
            sets[ex] = [dict(reps=v, rir=2) for v in values]
        history_session(svc, dict(day=f"2026-11-{i + 1:02}", sets=sets), CHEST, "180s")
    doc, summary = issue(repo, MONTH_CUTOFF)
    assert load_report(repo, doc["report_id"])["markdown"] == doc["markdown"]
    (scope,) = summary["graph"]["scopes"]
    if key is None:
        assert "highlight" not in scope
        return
    marks = summary["graph"]["marks"]
    actual = [marks[ref] for ref in scope["highlight"]["refs"]]
    assert [m["value"] for m in actual] == [15, 12, 10, 9, 8]
    assert all(
        m["exercise"] == actual[0]["exercise"] and m["set_position"] == index + 1 for m in actual
    )
    headline = scope["titles"]["month"]
    assert f"第 {index + 1} 组连续 4 次回落，15→8 次" in headline
    assert "第 3 组末次下降" in headline
    assert headline in doc["markdown"]


def test_moved_exercise_has_both_positions_and_three_source_sets(repo):
    seed_week(repo, "W05")
    doc, summary = issue(repo, MONTH_CUTOFF)
    (scope,) = summary["graph"]["scopes"]
    order = scope["order"]
    assert "上斜哑铃卧推原在绳索夹胸前，11/21 起移到其后" in order["title"]
    assert "新位置 9→8 次" in order["title"] and "原位置 12 次" in order["title"]
    assert order["title"] in doc["markdown"]
    assert "计划允许" in summary["brief"]["action"]
    points = [summary["graph"]["marks"][i] for i in order["refs"]]
    assert [(p["exercise_position"], p["value"]) for p in points] == [(1, 12), (2, 9), (2, 8)]
    assert "highlight" not in scope


def test_large_report_plain_text_includes_every_tied_endpoint():
    import base64
    import re

    from healthzip.ui.report_graph import graph_html

    refs = ["one", "two", "three"]
    row = dict(name="上斜", position=1, load="20 kg", refs=refs, last={"tied_refs": refs})
    marks = {
        r: dict(date="2026-11-25", value=v, unit="次")
        for r, v in zip(refs, (6, 9, 12), strict=True)
    }
    graph = dict(version="working-set-graph-4", marks=marks, scopes=[{"rows": [row]}])
    summary = dict(
        version="observation-reading-11",
        period="month",
        coverage={},
        last_training_date="2026-11-25",
        window=dict(start="2026-11-01", observed_end="2026-12-01"),
        brief={"finding": "记录" * 150000},
        graph=graph,
    )
    page = graph_html({"report_id": "frozen"}, summary)
    text = base64.b64decode(re.search('data-hz-summary="([^"]+)"', page)[1]).decode()
    assert "同刻，先后不明" in text
    assert all(f"11-25 {v} 次" in text for v in (6, 9, 12))
