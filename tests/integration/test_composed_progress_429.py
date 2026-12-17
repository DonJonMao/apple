"""A co-recorded action must not undo the signed reading of an unchanged task."""

from contextlib import closing
from datetime import datetime, timedelta

import pytest

from healthzip.db.repository import Repository
from healthzip.training.service import TrainingService
from healthzip.workflows.period_report import load_report
from tests.muscle_judgment_fixture import (
    BACK,
    BENCH,
    CHEST,
    EQUIPMENT,
    FLY,
    MONTH_CUTOFF,
    PULLDOWN,
    ROW,
    _condition,
    _selection,
    training_clock,
)
from tests.report_fixture_421 import issue


@pytest.fixture
def reports(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)

    def generate(
        name,
        *,
        extra=None,
        repeat=False,
        change="load",
        ordinary=False,
        weights=None,
        shape=None,
        no_start=False,
        other_flags=False,
    ):
        original = {}
        with closing(Repository(tmp_path / (name + ".db"))) as repo:
            svc = TrainingService(repo)
            with training_clock("2026-10-25T09:33:00+08:00"):
                for ex in (BENCH, FLY, PULLDOWN, ROW):
                    key, kind, *_ = EQUIPMENT[ex]
                    svc.create_equipment(key, kind, equipment_id=key)
            for i, day in enumerate((2, 8, 16, 27)):
                start = datetime.fromisoformat(f"2026-11-{day:02}T17:29:00+08:00")
                with training_clock(start) as now:
                    sid = svc.start_session("合成轮换", started_at=start.isoformat())["id"]
                    tasks = [(BENCH, CHEST)]
                    if extra and (i == 3 or repeat):
                        tasks.append((extra, BACK if extra == PULLDOWN else CHEST))
                    if ordinary:
                        tasks.append((ROW, None))
                    for exercise, target in tasks:
                        main = exercise == BENCH
                        _, _, basis, unit, load = EQUIPMENT[exercise]
                        if main:
                            load = weights[i] if weights else 53 + 2 * i if change == "load" else 53
                        count = 3 if main else 2 if repeat else 1
                        plan = _selection(target, None) if target else {}
                        plan["sets"] = [
                            dict(
                                load_basis=basis,
                                load_unit=unit,
                                load_value=load,
                                reps_min=6,
                                reps_max=13,
                            )
                        ] * count
                        inst = svc.add_exercise(
                            sid, exercise, _condition(exercise), plan, populate_sets=False
                        )
                        for j in range(count):
                            n = (shape[j] if shape else 9) if main else 12
                            rir = 2
                            rest = 135 if j else None
                            if main and change != "load":
                                n = 11 - i if change == "fall" else 6 + i
                                if change == "effort" or change == "fall" and j == 1:
                                    rir = 3 - i
                                if change == "partial":
                                    rir = None if i == 1 and j == 2 else 3 - i
                                if change == "unknown":
                                    rir = rest = None
                                if change == "slot_rir":
                                    n = 9
                                    rir = 3 - j
                                if change == "plateau":
                                    n = 7 if i == 0 else 10
                                if j and change in {"rest", "partial", "method"}:
                                    rest = (
                                        None
                                        if change == "partial" and i == 1 and j == 1
                                        else 135 + 27 * i
                                    )
                            method = (
                                "timer" if main and change == "method" and i == j == 1 else "manual"
                            )
                            pain = other_flags and exercise == extra and i in (0, 2) and j == 1
                            now[0] += timedelta(seconds=rest or 135)
                            onset = now[0].isoformat()
                            now[0] += timedelta(seconds=33)
                            row = svc.add_set(
                                inst["id"],
                                actual=dict(
                                    set_type="work",
                                    completion_state="completed",
                                    **({} if no_start else dict(started_at=onset)),
                                    ended_at=now[0].isoformat(),
                                    reps=n,
                                    load_value=load,
                                    load_unit=unit,
                                    rir=rir,
                                    quality_status="acceptable",
                                    pain_flag=pain,
                                    **(
                                        dict(rest_recorded_s=rest, rest_recorded_method=method)
                                        if rest is not None
                                        else {}
                                    ),
                                ),
                                event_id=f"actual-{day}-{exercise}-{j}",
                            )
                            original[row["set_uuid"]] = row
                    svc.end_session(sid, ended_at=now[0].isoformat())
            doc, summary = issue(repo, MONTH_CUTOFF)
            assert load_report(repo, doc["report_id"])["markdown"] == doc["markdown"]
        assert summary["brief"]["finding"] in doc["markdown"]
        graph = summary["graph"]
        assert set(graph["marks"]) == original.keys()
        for uid, mark in graph["marks"].items():
            assert (mark["revision"], mark["value"]) == (
                original[uid]["revision"],
                original[uid]["reps"],
            )
        scope = next(s for s in graph["scopes"] if s["target_id"] == CHEST)
        task = next(p for p in scope["progress"] if p["exercise_id"] == BENCH)
        return summary, scope, task, doc["markdown"]

    return generate


@pytest.mark.parametrize(
    ("extra", "repeat", "ordinary"),
    [
        (FLY, False, False),
        (PULLDOWN, False, False),
        (FLY, True, False),
        (PULLDOWN, True, False),
        (FLY, True, True),
    ],
)
def test_load_summary_keeps_its_originals_and_one_limitation(reports, extra, repeat, ordinary):
    _, _, alone, _ = reports("alone")
    summary, chest, task, md = reports("combined", extra=extra, repeat=repeat, ordinary=ordinary)
    for field in ("title", "note", "refs"):
        assert task[field] == alone[field]
    title = chest["titles"]["month"]
    finding = summary["brief"]["finding"]
    assert "53→59 kg" in task["title"] and "3×9" in task["title"]
    assert task["title"] in title and task["title"] in finding
    assert finding.count("59 kg 在所列场次中仅 1 场") == 1
    assert md.count("59 kg 在所列场次中仅 1 场") == 1
    assert all(line.count("杠铃平板卧推") <= 1 for line in summary["body"])
    assert "6 kg" in finding and "余力" in finding
    assert finding.count("跨场记录不足") <= 1 and md.count("跨场记录不足") <= 1
    extra_name = "绳索夹胸" if extra == FLY else "高位下拉"
    assert extra_name in finding and (extra_name in title) == (extra == FLY)
    assert ("2×12" if repeat else "仅 1 场") in finding
    assert ("坐姿绳索划船" in finding) == ordinary
    assert "坐姿绳索划船" not in title
    claims = [
        c for c in summary["brief_claims"] if c["role"] == "finding" and task["title"] in c["text"]
    ]
    assert len(claims) == 1
    proof = {ref for index in claims[0]["evidence"] for ref in summary["evidence"][index]["refs"]}
    assert proof == set(task["refs"])
    assert all(row["text"] in md for row in task["rows"])


@pytest.mark.parametrize(
    ("change", "execution"),
    [
        ("effort", "3→0"),
        ("rest", "第 2、3 组实休 135→216 秒"),
        ("fall", "第 2 组自报余力"),
    ],
)
@pytest.mark.parametrize("ordinary", [False, True])
def test_changes_carry_their_execution_context(reports, change, execution, ordinary):
    summary, scope, task, md = reports(
        "context", extra=FLY, repeat=True, ordinary=ordinary, change=change
    )
    finding = summary["brief"]["finding"]
    assert task["title"] in finding
    assert execution in finding and execution in md
    assert execution in scope["titles"]["month"] + scope["notes"]["month"]
    assert not ("第 1 组实休" in finding or "第 1、2、3 组实休" in finding)
    overview = next(
        i for i in summary["overview"]["highlights"] if set(i["refs"]) == set(task["refs"])
    )
    assert execution in overview["text"]
    if change == "fall":
        assert "3→0" in finding and "11→8" in finding


def test_partial_execution_facts_are_scoped_to_the_original_slots(reports):
    summary, _, task, _ = reports("partial", change="partial", extra=PULLDOWN, repeat=True)
    finding = summary["brief"]["finding"]
    assert "6→9" in finding and "第 3 组实休 135→216 秒" in finding
    assert "第 2 组实休" in finding and "3/4" in finding
    assert "第 3 组" in finding and "余力" in finding and "3/4" in task["note"]
    assert "第 2、3 组实休 135→216" not in finding
    assert "第 1、2 组自报余力" in finding and "3→0" in finding

    for detail in task["execution"]:
        source = [
            p
            for p in summary["records"]
            if p["exercise_id"] == BENCH and p["set_position"] in detail["slots"]
        ]
        assert detail["refs"] == [p["id"] for p in source]
        assert detail["covered"] == (3 if detail["state"] == "partial" else 4)
        assert detail["visits"] == 4


@pytest.mark.parametrize(
    ("weights", "trace", "limit"),
    [
        ([51, 53, 55, 57], "51→57 kg", "6 kg"),
        ([51, 53, 51, 53], "51→53→51→53 kg", "不连续"),
        ([51, 53, 53, 53], "51→53 kg", "连续 3 场"),
    ],
)
def test_identical_unequal_sets_preserve_shape_and_complete_weight_changes(
    reports, weights, trace, limit
):
    summary, scope, task, md = reports("shape", extra=FLY, weights=weights, shape=[10, 8, 7])
    finding = summary["brief"]["finding"]
    for text in (scope["titles"]["month"], task["title"], finding, md):
        assert trace in text and "10/8/7 次" in text and "3×10" not in text
    assert limit in finding and "跨负荷" in finding
    assert ("在所列场次中仅 1 场" in finding) == (len(set(weights)) == len(weights))
    assert all(row["text"] in md for row in task["rows"])


def test_unknown_starts_do_not_create_a_decline_or_repeat_the_latest_weight_warning(reports):
    summary, _, _, md = reports("no_start", extra=FLY, no_start=True)
    assert "缺组开始时刻" in summary["brief"]["finding"]
    assert "回落组" not in summary["brief"]["action"]
    assert md.count("59 kg 在所列场次中仅 1 场") == 1


def test_methods_and_missing_effort_stay_with_their_own_positions(reports):
    summary, _, task, _ = reports("method", extra=FLY, repeat=True, change="method")
    finding = summary["brief"]["finding"]
    assert "第 2 组实休记录方法不同" in finding and "第 3 组实休 135→216 秒" in finding
    assert "第 2、3 组实休 135→216" not in finding
    assert [d["slots"] for d in task["execution"] if d["state"] == "method"] == [[2]]
    unknown, _, task, _ = reports("unknown", extra=FLY, repeat=True, change="unknown")
    finding = unknown["brief"]["finding"]
    assert "余力" in finding and "实休" in finding and "缺少" in finding
    assert all(d["state"] == "unknown" and d["covered"] == 0 for d in task["execution"])


def test_another_exercises_restrictions_remain_individually_attributed(reports):
    summary, scope, task, md = reports("limited", extra=FLY, repeat=True, other_flags=True)
    finding = summary["brief"]["finding"]
    assert task["title"] in finding and len(scope["restrictions"]) == 2
    for event in scope["restrictions"]:
        assert event["note"] in finding and event["note"] in md
        assert event["exercise_id"] == FLY and event["ref"] not in task["refs"]
    assert "11/27 第 2 组不适" not in finding


def test_prior_single_weight_is_not_repeated_for_every_set_in_the_download(reports):
    summary, _, task, md = reports("persisted", weights=[53, 57, 57, 57])
    assert "连续 3 场" in summary["brief"]["finding"]
    assert md.count("跨场记录不足") <= 1
    assert all(row["text"] in md for row in task["rows"])


def test_common_limitations_have_one_readable_scope_and_do_not_count_first_set_rest(reports):
    summary, _, task, md = reports("shared", extra=PULLDOWN, repeat=True, ordinary=True)
    assert "第 2、3 组手记实休" in task["rows"][0]["text"]
    assert "缺少实际休息记录" not in md
    assert md.count("不能据此判断肌肉增长、流失或局部恢复。") == 1
    assert all(scope["label"] in md for scope in summary["graph"]["scopes"])


def test_current_comparison_break_has_not_been_removed_by_the_combined_summary(reports):
    summary, scope, _, md = reports("break", extra=FLY, repeat=True, other_flags=True)
    table = next(t for t in scope["tables"] if t["exercise_id"] == FLY)
    for entry in table["rows"]:
        if entry["restriction_refs"]:
            continue
        assert "上次" in entry["reason"]
        assert entry["reason"] in scope["notes"]["month"]
        assert entry["reason"] in summary["brief"]["finding"] and entry["reason"] in md


@pytest.mark.parametrize("extra", [None, FLY, PULLDOWN])
def test_progress_page_uses_only_the_bench_pair_and_each_issued_original(reports, tmp_path, extra):
    from tests.integration.test_exercise_progress_425 import progress

    summary, _, task, _ = reports("drilldown", extra=extra, repeat=True)
    app = progress(tmp_path / "drilldown.db")
    visible = " ".join(w.value for w in (*app.markdown, *app.caption))
    assert "最近两场" in visible and "3×9" in visible and "57→59 kg" in visible
    assert "53→59 kg" not in visible
    assert "余力均为 2 次" in visible and visible.count("59 kg 在所列场次中仅 1 场") == 1
    originals = " ".join(w.value for w in app.text)
    cited = {ref for ref in summary["graph"]["marks"] if ref in originals}
    assert cited == {ref for row in task["rows"][-2:] for ref in row["refs"]}


def test_each_position_keeps_its_own_stable_reserve_when_the_weight_changes(reports):
    summary, _, task, _ = reports(
        "varied_rir", extra=FLY, change="slot_rir", weights=[51, 53, 55, 57]
    )
    finding = summary["brief"]["finding"]
    assert "3×9" in finding and "51→57 kg" in finding
    assert all(f"第 {j} 组自报余力均为 {4 - j} 次" in finding for j in (1, 2, 3))
    assert [d["slots"] for d in task["execution"] if d["field"] == "rir"] == [[1], [2], [3]]


def test_mixed_progress_retains_recent_plateau_after_an_earlier_rise(reports):
    summary, _, task, _ = reports("plateau", change="plateau", extra=FLY)
    assert "7→10 次" in task["title"]
    assert "最后 3 场" in task["title"]
    assert task["title"] in summary["overview"]["highlights"][0]["text"]
