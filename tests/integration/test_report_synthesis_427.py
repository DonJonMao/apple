"""Recompute the signed conclusions from independent set values."""

from contextlib import closing

import pytest

from artifacts.decision_425.periods import build as f


@pytest.fixture
def repo(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    with closing(f.Repository(tmp_path / "training.db")) as repo:
        yield repo


def single(repo, values, reserves, loads=None):
    f.make(
        repo,
        [
            dict(day=day, hour=17, entries=[(f.B, [n])], rir=r, load=load)
            for day, n, r, load in zip(
                [1, 5, 10, 16, 21, 25], values, reserves, loads or [60] * 6, strict=True
            )
        ],
    )
    doc, summary = f.issue(repo, f.MONTH_CUTOFF)
    return doc["markdown"], summary["brief"], summary["graph"]["scopes"][0]


@pytest.mark.parametrize(
    "rir, expected",
    [
        ([0, 1, 1, 2, 3, 3], "更轻松"),
        ([3, 2, 2, 1, 0, 0], "更吃力"),
        ([2] * 6, "未见变化"),
        ([0, 1, 2, 1, 0, 0], "先升后回落"),
        ([3, 2, 0, 1, 2, 2], "仍低于起点"),
        ([0, 1, None, 2, 3, 3], "5/6"),
    ],
)
def test_monthly_reserve(repo, rir, expected):
    md, brief, scope = single(repo, [10] * 6, rir)
    assert (
        expected in md
        and expected in brief["finding"]
        and expected in str(scope["titles"]) + str(scope["notes"])
    )
    if None in rir:
        assert "更轻松" not in brief["finding"]
    else:
        assert "→".join(map(str, rir)) in md


@pytest.mark.parametrize(
    "tail, action", [([8, 9, 10], "保持"), ([10, 10, 10], "余力"), ([12, 11, 10], "实际休息")]
)
def test_new_run(repo, tail, action):
    md, brief, scope = single(repo, [10, 11, 12] + tail, [2] * 6, [60] * 3 + [65] * 3)
    assert action in brief["action"] and brief["action"] in md
    assert (
        "65 kg" in scope["titles"]["month"] and "→".join(map(str, tail)) in scope["titles"]["month"]
    )
    assert len(scope["action_refs"]) == 2


def test_break_keeps_both_originals_without_creating_a_delta(repo):
    f.make(
        repo,
        [
            dict(day=day, hour=17, entries=[(f.B, [n])], load=w)
            for day, w, n in [(21, 60, 11), (26, 65, 8)]
        ],
    )
    doc, s = f.issue(repo, f.WEEK_CUTOFF)
    row = s["graph"]["scopes"][0]["rows"][0]
    pair = row["last"]
    assert pair["before"] is pair["delta"] is None
    assert pair["display_before"] == 11 and pair["after"] == 8
    assert "60 kg" in pair["previous_load"] and "60 kg × 11 次" in doc["markdown"]
    assert [s["graph"]["marks"][ref]["value"] for ref in pair["refs"]] == [11, 8]


def test_distribution_and_action(repo):
    data = [[7, 8, 8, 9], [8, 8, 8, 8], [9, 8, 8, 7]]
    f.make(
        repo,
        [
            dict(day=day, hour=17, entries=[(f.B, v), (f.I, [8, 8]), (f.F, [10, 10])])
            for day, v in zip([10, 20, 26], data, strict=True)
        ],
    )
    for cut in (f.WEEK_CUTOFF, f.MONTH_CUTOFF):
        doc, s = f.issue(repo, cut)
        graph = s["graph"]
        scope = graph["scopes"][0]
        assert [graph["marks"][ref]["set_position"] for ref in scope["action_refs"]] == [4, 4]
        assert "32 次" in s["brief"]["finding"] and "32 次" in doc["markdown"]
        if cut == f.WEEK_CUTOFF:
            assert sum(row["fold"]["last"] for row in scope["rows"]) == 6
            assert "其余 6 组持平" in scope["titles"]["last"]
        else:
            t = next(t for t in scope["tables"] if t["exercise_id"] == f.B)
            assert [row["total"] for row in t["rows"]] == [32] * 3
            assert [row["values"] for row in t["rows"]] == data
            assert "23" in t["note"] and "25" in t["note"]


def test_total_never_bridges_missing_position(repo):
    f.make(
        repo,
        [
            dict(day=d, hour=16, entries=[(f.B, v)])
            for d, v in [(12, [9, 8]), (19, [9]), (27, [10, 7])]
        ],
    )
    _, s = f.issue(repo, f.MONTH_CUTOFF)
    t = s["graph"]["scopes"][0]["tables"][0]
    assert all(row["reason"] for row in t["rows"][1:])
    assert "每场" not in t["note"]


def test_old_reading_routes_survive():
    from healthzip.workflows.report_objects import reading_view

    for n in [11, 12]:
        view = reading_view(
            {"multi_period": {"a": 1}, "current": {}},
            multi_preview={"observation_summary": {"version": f"observation-reading-{n}"}},
        )
        assert view["version"] == f"report-reading-view-{n + 2}"


def test_prioritize_comparable_fall_over_other_load_change(repo):
    f.make(
        repo,
        [
            dict(
                day=day,
                hour=18,
                load=weight,
                sleep=sleep,
                entries=[(f.B, [flat]), (f.I, [incline]), (f.F, [12])],
            )
            for day, weight, flat, incline, sleep in [(20, 60, 11, 10, 425), (26, 65, 8, 9, 450)]
        ],
    )
    _, s = f.issue(repo, f.WEEK_CUTOFF)
    g = s["graph"]
    scope = g["scopes"][0]
    assert scope["titles"]["last"].startswith("上斜")
    assert "换重" in scope["titles"]["last"]
    assert [g["marks"][r]["value"] for r in scope["action_refs"]] == [10, 9]
    assert "上斜" in s["brief"]["body"] and "平板" not in s["brief"]["body"]


def test_same_importance_means_both_actions_are_traceable(repo):
    f.make(
        repo,
        [
            dict(day=day, hour=18, entries=[(f.B, [n, 9]), (f.I, [11, n]), (f.F, [12, 12])])
            for day, n in [(3, 9), (12, 14), (18, 12), (23, 10), (27, 8)]
        ],
    )
    _, s = f.issue(repo, f.MONTH_CUTOFF)
    g = s["graph"]
    scope = g["scopes"][0]
    assert "highlight" not in scope
    assert {
        (g["marks"][i]["exercise_id"], g["marks"][i]["set_position"]) for i in scope["action_refs"]
    } == {(f.B, 1), (f.I, 2)}


def test_two_sets_compare_first_and_last_and_name_the_exercise(repo):
    f.make(
        repo,
        [dict(day=d, hour=18, entries=[(f.B, [8, n])]) for d, n in [(15, 10), (21, 9), (26, 9)]],
    )
    _, week = f.issue(repo, f.WEEK_CUTOFF)
    summary = week["graph"]["scopes"][0]
    assert "平板" in summary["titles"]["last"] and "与上次持平" in summary["titles"]["last"]
    _, month = f.issue(repo, f.MONTH_CUTOFF)
    note = month["graph"]["scopes"][0]["tables"][0]["note"]
    assert "首组 8→8 次" in note and "末组 10→9 次" in note and "前 1 组合计" not in note


def test_absent_matched_week_does_not_repeat_each_set(repo):
    f.make(
        repo,
        [dict(day=d, hour=18, entries=[(f.B, v)]) for d, v in [(17, [10, 9, 8]), (23, [11, 9, 7])]],
    )
    _, s = f.issue(repo, "2026-11-23T22:00:00+08:00")
    scope = s["graph"]["scopes"][0]
    assert all(
        r["aligned"]["sizes"] == [0, 1] and r["aligned"]["delta"] is None for r in scope["rows"]
    )
    assert "3 个工作组暂无同期对照" in scope["titles"]["aligned"]
    assert len(scope["finding_refs"]["aligned"]) == 3
