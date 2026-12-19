"""Execution evidence belongs to a particular set position and a particular span."""

from contextlib import closing
from datetime import datetime, timedelta
from unittest.mock import patch

import pytest

from healthzip.db.repository import Repository
from healthzip.training.service import TrainingService
from healthzip.workflows.period_report import create_report, load_report
from healthzip.workflows.report_objects import read_multi_period
from tests.muscle_judgment_fixture import (
    BENCH,
    CHEST,
    EQUIPMENT,
    FLY,
    ZONE,
    _condition,
    _selection,
    training_clock,
)
from tests.report_fixture_421 import _clock

DAYS = (3, 10, 17, 24)
CUTOFF = "2026-12-02T12:00:00+08:00"
FLAT = ((8, 8, 8, 8), (9, 8, 8, 7), (10, 8, 8, 6), (11, 8, 7, 6))
UNEVEN = ((8, 8, 7, 5), (9, 8, 7, 5), (10, 8, 7, 6), (11, 8, 7, 6))
EVEN = tuple((n,) * 4 for n in (8, 9, 10, 11))
RIR = (3, 2, 1, 0)
REST = (180, 240, 300, 360)


@pytest.fixture
def reports(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)

    def issue(name, *, reps=FLAT, rir=RIR, rest=REST, fly=False, change=None):
        originals = {}
        with closing(Repository(tmp_path / (name + ".db"))) as repo:
            svc = TrainingService(repo)
            with training_clock("2026-10-02T10:00:00+08:00"):
                for exercise in (BENCH, FLY):
                    key, kind, *_ = EQUIPMENT[exercise]
                    svc.create_equipment(key, kind, equipment_id=key)
            for i, day in enumerate(DAYS):
                t = datetime.fromisoformat(f"2026-11-{day:02}T18:00:00+08:00")
                with training_clock(t) as clock:
                    sid = svc.start_session(
                        "合成分布",
                        started_at=t.isoformat(),
                        session_goals={"muscle_target_ids": [CHEST]},
                    )["id"]
                    actions = [(BENCH, reps[i])]
                    if fly and i == 3:
                        actions.append((FLY, (12,)))
                    for ex, values in actions:
                        main = ex == BENCH
                        _, _, basis, unit, load = EQUIPMENT[ex]
                        goal = _selection(CHEST, 1 if main else None)
                        goal["sets"] = [
                            dict(
                                load_value=load,
                                load_unit=unit,
                                load_basis=basis,
                                reps_min=8,
                                reps_max=12,
                            )
                        ] * len(values)
                        inst = svc.add_exercise(sid, ex, _condition(ex), goal, populate_sets=False)
                        for slot, n in enumerate(values, 1):
                            cost = rir[i] if main else 2
                            duration = rest[i] if slot > 1 else None
                            if change == "gap" and i == 1 and slot == 4:
                                continue
                            if change == "partial" and i == 1 and slot == 2:
                                duration = None
                            limited = change == "limited" and slot == 4 and i == 3
                            method = (
                                "timer" if change == "method" and i == 1 and slot == 3 else "manual"
                            )
                            clock[0] += timedelta(seconds=duration or 180)
                            start = clock[0].isoformat()
                            clock[0] += timedelta(seconds=40)
                            receipt = svc.add_set(
                                inst["id"],
                                actual=dict(
                                    set_type="work",
                                    completion_state="completed",
                                    started_at=start,
                                    ended_at=clock[0].isoformat(),
                                    reps=n,
                                    load_value=load,
                                    load_unit=unit,
                                    rir=cost,
                                    quality_status="technique_limited" if limited else "acceptable",
                                    pain_flag=limited,
                                    **(
                                        dict(rest_recorded_s=duration, rest_recorded_method=method)
                                        if duration is not None
                                        else {}
                                    ),
                                ),
                            )
                            originals[receipt["set_uuid"]] = (
                                receipt["revision"],
                                t.date().isoformat(),
                                ex,
                                slot,
                                n,
                                cost,
                                duration,
                            )
                    svc.end_session(sid, ended_at=clock[0].isoformat())
            with patch("healthzip.workflows.period_report.datetime", _clock(CUTOFF)):
                doc = create_report(
                    repo,
                    dict(cutoff_time=CUTOFF, timezone=ZONE, selection_context={}),
                    period="month",
                    report_month="2026-11",
                    knowledge_root=tmp_path / "empty",
                )
            signed = read_multi_period(repo, doc, fields=("observation_summary",))[
                "observation_summary"
            ]
            md = doc["markdown"]
            assert load_report(repo, doc["report_id"])["markdown"].encode() == md.encode()
        graph = signed["graph"]
        (scope,) = graph["scopes"]
        task = next(t for t in scope["progress"] if t["exercise_id"] == BENCH)
        ids = {uid for uid, (_, _, ex, *_) in originals.items() if ex == BENCH}
        assert set(task["refs"]) == ids
        assert graph["marks"].keys() == originals.keys()
        for row in signed["records"]:
            uid = row["id"]
            assert originals[uid] == tuple(
                row[k]
                for k in (
                    "revision",
                    "date",
                    "exercise_id",
                    "set_position",
                    "value",
                    "rir",
                    "rest_seconds",
                )
            )
            assert graph["marks"][uid]["revision"] == originals[uid][0]
        for detail in task["execution"]:
            expected = {uid for uid in ids if originals[uid][3] in detail["slots"]}
            assert set(detail["refs"]) == expected
            assert detail["visits"] == len(DAYS)
        assert all(r["text"] in md for r in task["rows"])
        opening = md.split("## 本月判断", 1)[1].split("## 下一步", 1)[0]
        assert signed["brief"]["finding"] in opening
        return signed, scope, task, opening

    return issue


def _readings(result):
    signed, scope, task, opening = result
    finding = signed["brief"]["finding"]
    overview = next(
        h for h in signed["overview"]["highlights"] if set(h["refs"]) == set(task["refs"])
    )
    return [
        finding,
        opening,
        scope["titles"]["month"] + "。" + scope["notes"].get("month", ""),
        task["title"] + "。" + task["note"],
        overview["text"],
    ]


def _check_evidence(result):
    signed, scope, task, _ = result
    claims = [
        c for c in signed["brief_claims"] if c["role"] == "finding" and task["name"] in c["text"]
    ]
    assert len(claims) == 1
    claim = claims[0]
    assert claim["text"] in signed["brief"]["finding"]
    assert set(claim["evidence"]) <= set(signed["brief_links"]["finding"])
    assert {ref for index in claim["evidence"] for ref in signed["evidence"][index]["refs"]} == set(
        task["refs"]
    )
    assert set(task["refs"]) <= set(scope["finding_refs"]["month"])
    assert set(task["refs"]) <= set(scope["proofs"]["month"])


@pytest.mark.parametrize(
    ("rir", "rest"),
    [
        ((2,) * 4, (180,) * 4),
        (RIR, (180,) * 4),
        ((2,) * 4, REST),
        (RIR, REST),
        ((3, None, 1, 0), REST),
    ],
    ids=["fixed", "effort", "rest", "both", "missing"],
)
def test_each_distribution_is_qualified_by_its_own_recorded_conditions(reports, rir, rest):
    result = reports("distribution", rir=rir, rest=rest)
    _, scope, task, _ = result
    totals = [sum(values) for values in FLAT]
    assert [r["total"] for r in scope["tables"][0]["rows"]] == totals
    assert len(set(totals)) == 1
    for text in _readings(result):
        assert "32 次" in text and "24→26" in text
        for change in ("首组 8→11 次", "第 3 组 8→7 次", "末组 8→6 次"):
            assert text.count(change) == 1
        assert "末组 8→6 次（最近两场持平）" in text
        assert text.count("3→0 次") == int(rir == RIR)
        assert text.count("第 2、3、4 组实休 180→360 秒") == int(rest == REST)
        assert "第 1 组实休" not in text and "第 1、2、3、4 组实休" not in text
        if None in rir:
            assert "余力" in text and "3/4" in text
        assert "力量提升" not in text and "建议加重" not in text
    if None in rir:
        detail = next(d for d in task["execution"] if d["field"] == "rir")
        assert detail["state"] == "partial" and detail["covered"] == 3
    _check_evidence(result)


@pytest.mark.parametrize("reps", [FLAT, UNEVEN, EVEN], ids=["distribution", "uneven", "even"])
def test_one_extra_action_never_changes_the_conditions_in_the_issued_reading(reports, reps):
    solo = reports("solo", reps=reps)
    combined = reports("two", reps=reps, fly=True)
    assert solo[2]["title"] == combined[2]["title"]
    assert solo[2]["note"] == combined[2]["note"]
    for result in (solo, combined):
        for text in _readings(result):
            assert text.count("3→0 次") == 1 and "自报余力" in text
            assert text.count("第 2、3、4 组实休 180→360 秒") == 1
            if reps == EVEN:
                assert "4 组各 8→11 次" in text
            else:
                assert "首组 8→11 次" in text
                assert ("末组 5→6 次" if reps == UNEVEN else "末组 8→6 次") in text
                assert "最近两场持平" in text
        _check_evidence(result)
    assert "夹胸" in combined[0]["brief"]["finding"]


@pytest.mark.parametrize("change", ["method", "partial"])
def test_an_uncertain_rest_position_does_not_suppress_the_other_recorded_slots(reports, change):
    result = reports("uncertain", change=change)
    for text in _readings(result):
        assert "第 2、3、4 组实休 180→360" not in text
        if change == "method":
            assert "第 3 组实休记录方法不同" in text and "第 2、4 组实休 180→360 秒" in text
        else:
            assert "第 2 组实休记录覆盖 3/4" in text and "第 3、4 组实休 180→360 秒" in text
        assert "3→0 次" in text
    _check_evidence(result)


@pytest.mark.parametrize("change", ["limited", "gap"])
def test_ineligible_sets_cannot_support_a_combined_distribution_or_continuous_cost(reports, change):
    summary, scope, task, opening = reports("ineligible", change=change)
    assert task["kind"] == ("restricted" if change == "limited" else "separate")
    assert not task["execution"] and "delta" not in scope["tables"][0]
    finding = summary["brief"]["finding"]
    if change == "limited":
        assert scope["restrictions"][0]["note"] in finding
    else:
        assert "缺组" in finding
    assert "3→0 次" not in opening and "180→360 秒" not in opening


def test_recent_qualifiers_use_only_the_selected_visits_and_original_positions(reports):
    summary, _, item, _ = reports("recent", rir=(None, 3, 1, 0), change="method")
    from healthzip.workflows.recorded_progress import execution_for_refs, execution_note

    rows = item["rows"]
    inventory = {p["id"]: p for p in summary["records"]}
    refs = [v["refs"][2] for v in rows[-2:]]
    details = execution_for_refs(item, refs, inventory)
    assert len(details) == 2
    for d in details:
        assert d["refs"] == refs and d["slots"] == [3]
        assert d["covered"] == d["visits"] == 2
    line = execution_note({"execution": details})
    assert "第 3 组自报余力减少 1→0 次" in line and "第 3 组实休 300→360 秒" in line
    assert "各组" not in line and "3/4" not in line and "180→" not in line
    assert execution_for_refs(item, [rows[0]["refs"][2], refs[-1]], inventory) == []
    assert execution_for_refs(item, [rows[-2]["refs"][1], refs[-1]], inventory) == []
    assert execution_for_refs(item, [refs[-1]], inventory) == []


def test_uneven_totals_keep_unchanged_positions_and_their_units(reports):
    result = reports("asymmetric", reps=UNEVEN)
    sums = "→".join(str(sum(row)) for row in UNEVEN)
    for text in _readings(result):
        assert f"{sums} 次" in text
        assert "第 2 组均为 8 次" in text and "第 3 组均为 7 次" in text
    _check_evidence(result)


def test_a_recent_decline_uses_only_the_cost_of_the_cited_run(reports):
    reps = tuple((10, 10, 10, n) for n in (10, 10, 9, 8))
    summary, scope, task, opening = reports(
        "run", reps=reps, rir=(3, 2, 0, 0), rest=(180, 240, 360, 360)
    )
    refs = [row["refs"][3] for row in task["rows"][1:]]
    assert scope["highlight"]["refs"] == refs
    overview = next(h for h in summary["overview"]["highlights"] if h["refs"] == refs)
    for text in (
        summary["brief"]["finding"],
        opening,
        scope["titles"]["month"] + "。" + scope["notes"].get("month", ""),
        overview["text"],
    ):
        assert "第 4 组连续 2 次回落" in text and "10→8 次" in text
        assert "第 4 组自报余力减少 2→0 次" in text
        assert "第 4 组实休 240→360 秒" in text
        assert "3→0 次" not in text and "180→360 秒" not in text
    assert "3→0 次" in task["note"] and "180→360 秒" in task["note"]
    claims = [
        c
        for c in summary["brief_claims"]
        if c["role"] == "finding" and "连续 2 次回落" in c["text"]
    ]
    assert len(claims) == 1
    claim = claims[0]
    assert "第 4 组实休 240→360 秒" in claim["text"]
    assert set(claim["evidence"]) <= set(summary["brief_links"]["finding"])
    assert [ref for idx in claim["evidence"] for ref in summary["evidence"][idx]["refs"]] == refs


@pytest.mark.parametrize("reps", [FLAT, UNEVEN, EVEN])
def test_table_note_names_each_shared_condition_once(reports, reps):
    _, scope, task, _ = reports("table", reps=reps)
    (table,) = scope["tables"]
    assert [row["refs"] for row in table["rows"]] == [row["refs"] for row in task["rows"]]
    assert table["note"].count("各组自报余力减少 3→0 次") == 1
    assert table["note"].count("第 2、3、4 组实休 180→360 秒") == 1
    assert "3→2→1→0" not in table["note"]
    if reps == UNEVEN:
        assert "末组 5→6 次（最近两场持平）" in table["note"]


@pytest.mark.parametrize(
    ("history", "added", "lost"),
    [
        (FLAT, "首组多 3 次", "后 2 组合计少 3 次"),
        (tuple(reversed(FLAT)), "后 2 组合计多 3 次", "首组少 3 次"),
        (
            ((7, 6, 8, 8), (8, 6, 8, 7), (8, 5, 9, 7), (9, 5, 9, 6)),
            "第 1、3 组合计多 3 次",
            "第 2、4 组合计少 3 次",
        ),
    ],
)
def test_equal_totals_keep_both_sides_of_redistribution(reports, history, added, lost):
    result = reports("redistribution", reps=history)
    for text in _readings(result):
        assert "总次数不变" in text and added in text and lost in text
        assert "3→0" in text and "180→360" in text
    _check_evidence(result)


@pytest.mark.parametrize("history", [EVEN, UNEVEN, ((8, 8, 8, 8),) * 4])
def test_uniform_or_changing_totals_do_not_manufacture_redistribution(reports, history):
    result = reports("other", reps=history)
    assert "总次数不变" not in result[0]["brief"]["finding"]
