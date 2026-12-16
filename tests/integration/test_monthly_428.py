"""A changing training mix must not reclassify an unchanged sequence of original sets."""

from contextlib import closing

import pytest

from artifacts.decision_428.month.replay import REPS, B, F, X, Y, Z, f, seed
from healthzip.workflows.report_synthesis import _reserve


@pytest.fixture
def report(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)

    def issue(name):
        db = tmp_path / (name + ".db")
        with closing(f.Repository(db)) as repo:
            seed(repo, name)
            original = f.independently(db)
            document, summary = f.issue(repo, f.MONTH_CUTOFF)
            md = document["markdown"]
            assert f.load_report(repo, document["report_id"])["markdown"] == md
            assert original == f.independently(db)
        graph = summary["graph"]
        for uid, mark in graph["marks"].items():
            source = original[uid]
            assert (source["revision"], source["reps"], source["session_exercise_id"]) == (
                mark["revision"],
                mark["value"],
                mark["session_exercise_id"],
            )
        assert summary["brief"]["finding"] in md
        scope = next(s for s in graph["scopes"] if s["target_id"] == f.CHEST)
        tables = {table["exercise_id"]: table for table in scope["tables"]}
        return summary, scope, tables, md

    return issue


@pytest.mark.parametrize("case", [*"ABCDEFGHIJ", "complex"])
def test_distribution_survives_changes_to_other_tasks(report, case):
    summary, scope, tables, md = report(case)
    principal = tables[B]
    assert [r["total"] for r in principal["rows"]] == [32] * 5
    assert principal["delta"] == [3, 0, -1, -2]
    ids = [k for r in principal["rows"] for k in r["refs"]]
    assert len(set(ids)) == 20 and set(ids) <= set(scope["finding_refs"]["month"])
    primary = scope["titles"]["month"] + scope["notes"]["month"]
    finding = summary["brief"]["finding"]
    for part in ["杠铃平板卧推", "32 次", "24→26", "8→6"]:
        assert part in primary and part in finding
    if case in {"B", "complex"}:
        assert len(tables[Z]["rows"]) == 1
        assert "新动作卧推" in primary and "仅 1 场" in primary
        assert "新动作卧推提高" not in primary
    if case in {"D", "complex"}:
        assert tables[X]["delta"] == [-4, 4]
        assert "窄握卧推" in primary and "11→7" in primary and "6→10" in primary
    if case == "E":
        assert "新动作卧推" not in primary and Z not in tables
    if case == "F":
        assert len(summary["graph"]["scopes"]) == 2
        assert "背阔肌" in finding and "高位下拉" in finding
        assert "11/26" in finding and "11/27" in finding
    if case in {"G", "C"}:
        changed = tables[f.I if case == "G" else Z]
        assert "delta" not in changed and any("器械" in row["reason"] for row in changed["rows"])
        assert "器械" in primary and "上斜哑铃卧推首组 9→10" not in primary
    if case == "H":
        assert tables[F]["rows"][-1]["date"] == "2026-11-20"
        assert "11/20" in primary and "4 场" in primary
    if case in {"J", "complex"}:
        affected = tables[F if case == "J" else Y]
        assert "delta" not in affected and affected["rows"][2]["total"] is None
        assert "缺组" in primary and "11/14" in primary
    if case == "complex":
        assert "11→7 次（连续 4 次回落）" in primary
        assert "8→6 次（最近 7→6）" in primary
        graph = summary["graph"]
        proof = set(scope["proofs"]["month"])
        assert {r["refs"][0] for r in tables[X]["rows"]} <= proof
        assert set(principal["rows"][0]["refs"] + principal["rows"][-1]["refs"]) <= proof
        assert {
            (graph["marks"][k]["exercise_id"], graph["marks"][k]["set_position"])
            for k in scope["action_refs"]
        } == {(B, 4), (X, 1)}
        assert all(
            token in summary["brief"]["action"]
            for token in ("平板卧推", "第 4 组", "窄握卧推", "第 1 组")
        )


@pytest.mark.parametrize(
    "case,labels",
    [
        ("offset", ("第 2 组 8→10", "第 3 组 8→6")),
        ("fronts", ("第 2 组 7→8", "第 3 组 7→8")),
        ("cancel", ("24→26", "8→6")),
        ("middle", ("第 2 组", "连续 2 次回落", "9→7")),
        ("peak", ("第 2 组", "11/11", "11→7", "连续 2 次回落")),
    ],
)
def test_distribution_names_the_actual_changing_positions(report, case, labels):
    summary, scope, tables, _ = report(case)
    assert [row["values"] for row in tables[B]["rows"]] == REPS[case]
    for text in labels:
        assert text in summary["brief"]["finding"]
        assert text in scope["titles"]["month"] + scope["notes"]["month"]
    if tables[B].get("constant"):
        assert "32 次" in summary["brief"]["finding"]
        assert "各组持平" not in tables[B]["note"]


@pytest.mark.parametrize("case", ["planned", "actual"])
def test_two_and_three_sets_keep_distinct_denominators(report, case):
    _, scope, tables, _ = report(case)
    table = tables[B]
    assert "delta" not in table
    assert [r["total"] for r in table["rows"]] == [24, 16 if case == "planned" else None, 24]
    assert all(r["reason"] for r in table["rows"][1:])
    assert ("缺组" if case == "actual" else "组位") in scope["notes"]["month"]


@pytest.mark.parametrize(
    "case,paired",
    [("shared", 2), ("late", 1), ("source", 1), ("protocol", 1), ("sparse", 1), ("tired", 2)],
)
def test_sleep_denominator_and_source_boundaries(report, case, paired):
    s, scope, _, md = report(case)
    g = s["graph"]
    for row in scope["rows"]:
        assert row["coverage"]["falls"] == 2 and row["coverage"]["paired_falls"] == paired
    if case == "shared":
        assert len(g["sleep"]) == 3 and len(g["marks"]) == 9
        assert len({p["night"] for p in g["marks"].values()}) == 3
    if case in {"source", "protocol"}:
        protocols = [
            p["protocol"] for p in sorted(g["sleep"].values(), key=lambda p: p["ended_at"])
        ]
        assert len(protocols) == 3 and protocols[0] == protocols[1] != protocols[2]
        if case == "protocol":
            assert protocols[1][:2] == protocols[2][:2] and protocols[2][2].endswith("-v2")
        assert "来源、协议或单位不同" in scope["rows"][0]["evidence"][-1]["note"]
    if case == "late":
        assert "记录晚到" in scope["rows"][0]["evidence"][-1]["note"]
    if case == "tired":
        assert sorted(
            o["value"]
            for p in g["marks"].values()
            for o in p["observations"]
            if o["metric"] == "STATE-FATIGUE"
        ) == [0, 1, 2]
        assert "11/23 练前自报疲劳为 2" in s["brief"]["body"]
        assert "量表未确认" in s["brief"]["body"] and s["brief"]["body"] in md
        assert scope["rows"][0]["refs"][-1] in scope["proofs"]["body"]
    if paired == 1:
        assert "只有 1 次有睡眠对照" in s["brief"]["body"]
    assert "整体恢复正常" not in s["brief"]["body"]


@pytest.mark.parametrize(
    "reserve",
    [
        {"rir_interval": {"lower": 1, "upper": 3}},
        {"rir": 2, "rir_qualifier": "at_least"},
        {"rir": None},
        {"rpe": 8},
        {"rir": 2, "rir_qualifier": "approximate"},
    ],
)
def test_only_exact_rir_can_establish_the_effort_direction(reserve):
    values = [
        dict(value=10, unit="repetitions", **row) for row in ({"rir": 0}, reserve, {"rir": 3})
    ]
    message = _reserve(values)
    assert "2/3" in message and "更轻松" not in message and "更吃力" not in message


@pytest.mark.parametrize(
    "case,key,avoid",
    [
        ("up", "最近各多做 1 次", "回落"),
        ("down", "最近各少做 1 次", "提高"),
        ("flat", "持平", "回落"),
        ("once", "末次从 9 次回落至 7 次", "连续 2 次回落"),
        ("twice", "连续 2 次回落", "回升"),
        ("rise", "7 次回升至 9 次", "未回高点"),
        ("partial", "仍低于此前的 9 次", "已恢复"),
    ],
)
def test_change_pattern_uses_each_session(report, case, key, avoid):
    summary, _, tables, _ = report(case)
    assert [r["values"] for r in tables[B]["rows"]] == REPS[case]
    finding = summary["brief"]["finding"]
    assert key in finding and avoid not in finding


@pytest.mark.parametrize(
    "case,sign",
    [
        ("ease", "更轻松"),
        ("hard", "更吃力"),
        ("mixed", "3/6"),
    ],
)
def test_six_equal_task_totals_preserve_qualified_reserve(report, case, sign):
    summary, _, tables, md = report(case)
    finding = summary["brief"]["finding"]
    rows = tables[B]["rows"]
    assert sign in finding and all(row["values"] == [10] for row in rows)
    assert "最大力量" not in finding and "自动调重" not in finding
    if case == "mixed":
        assert [r["rir"][0] for r in rows] == ["0", "未填", "≥2", "RPE 8", "3", "3"]
        assert "更轻松" not in finding and "≥2" in md and "RPE 8" in md
    else:
        assert "可能" in finding and "自报余力" in finding


@pytest.mark.parametrize(
    "case,minutes,relation,allowed",
    [
        ("shorter", [470, 420, 390], "共同变化", "共同出现"),
        ("equal", [450, 450, 450], "反例", "不能判断整体恢复"),
        ("contrary", [450, 405, 450], "反例", "反而从 9 增至 10 次"),
        ("unrelated", [450, 450, 450], "反例", "不能判断整体恢复"),
    ],
)
def test_sleep_contrasts_use_the_right_nights(report, case, minutes, relation, allowed):
    summary, scope, _, _ = report(case)
    graph = summary["graph"]
    (row,) = scope["rows"]
    assert row["pairs"] == [row["refs"][:2], row["refs"][1:]]
    assert [graph["sleep"][graph["marks"][i]["night"]]["minutes"] for i in row["refs"]] == minutes
    assert len(graph["sleep"]) == 3
    assert any(
        note["refs"] == row["refs"][:2] and relation in note["note"]
        for note in row["evidence"]
        if note["metric"] == "main_sleep_minutes"
    )
    body = summary["brief"]["body"]
    assert allowed in body and "恢复正常" not in body and "导致" not in body


def test_shared_sleep_night_is_not_three_independent_samples(report):
    summary, scope, tables, _ = report("shared_actions")
    graph = summary["graph"]
    assert set(tables) == {B, f.I, F}
    assert len(graph["marks"]) == 9 and len(graph["sleep"]) == 3
    assert summary["coverage"]["distinct_main_sleep_nights"] == 3
    nights = {tuple(graph["marks"][uid]["night"] for uid in row["refs"]) for row in scope["rows"]}
    assert len(nights) == 1 and len(set(nights.pop())) == 3
    assert "2 次回落" in summary["brief"]["body"] and "6 次回落" not in summary["brief"]["body"]


def test_same_name_same_load_two_equipment_runs(report):
    summary, scope, tables, _ = report("long")
    graph = summary["graph"]
    title = summary["brief"]["finding"]
    assert "器械 1" in title and "器械 2" in title and "不能跨条件判升降" in title
    rows = [r for r in scope["rows"] if r["exercise_id"] == X]
    assert len(rows) == 2 and "delta" not in tables[X]
    assert len({graph["marks"][r["refs"][0]]["equipment_instance_id"] for r in rows}) == 2
    assert sorted([graph["marks"][i]["value"] for i in r["refs"]] for r in rows) == [[8, 7], [8, 9]]
