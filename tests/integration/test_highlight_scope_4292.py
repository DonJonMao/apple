"""A local consecutive decline must not replace a different movement's signed evidence."""

from contextlib import closing
from datetime import datetime, timedelta
from unittest.mock import patch

import pytest

from healthzip.db.repository import Repository
from healthzip.training.service import TrainingService
from healthzip.workflows import work_inventory
from healthzip.workflows.period_report import create_report, load_report
from healthzip.workflows.report_objects import read_multi_period
from tests.muscle_judgment_fixture import (
    BACK,
    BENCH,
    CHEST,
    FLY,
    INCLINE,
    PULLDOWN,
    ROW,
    _selection,
    training_clock,
)
from tests.report_fixture_421 import _clock, issue

SQUAT = "psa.ex.barbell_back_squat"
RDL = "psa.ex.barbell_romanian_deadlift"
CURL = "psa.ex.lying_leg_curl"
PRESS = "psa.ex.barbell_overhead_press"
LATERAL = "psa.ex.dumbbell_lateral_raise"
TARGETS = {
    BENCH: CHEST,
    INCLINE: CHEST,
    FLY: CHEST,
    ROW: BACK,
    PULLDOWN: BACK,
    PRESS: "muscle.deltoid.anterior",
    LATERAL: "muscle.deltoid.lateral",
}


def _days(split, decline, cost=False):
    for week, day in enumerate((3, 10, 17, 24)):
        # One and only one input changes between A and B.
        bench = (
            BENCH,
            60 + 2.5 * week,
            [8] * 4,
            3 - week if cost else 2,
            180 + 60 * week if cost else 180,
        )
        last = 9 if decline and day == 17 else 8 if day == 24 else 10
        pull = (PULLDOWN, 6, [10, 10, last])
        if split:
            yield day - 1, [bench, (INCLINE, 20, [10, 9, 8]), (FLY, 4, [12] * 3)]
            yield day, [pull, (ROW, 5, [10] * 3)]
            yield (
                day + 2,
                [(SQUAT, 90, [6 + week] * 3), (RDL, 85, [9 - week] * 3), (CURL, 6, [12] * 3)],
            )
            yield day + 4, [(PRESS, 35, [8] * 3), (LATERAL, 8, [12 + week] * 5)]
        else:
            yield day, [bench, pull]


def _planned(service, exercise, load, count, primary):
    definition = service.get_exercise(exercise)
    basis = definition["default_load_basis"]
    unit = "level" if basis == "machine_setting" else "kg"
    condition = dict(
        equipment_type=definition["equipment_type"],
        equipment_instance_id="sim-" + exercise,
        load_basis=basis,
        load_basis_confirmed=True,
        side="both",
        repetition_semantics="simultaneous",
        rom_protocol="full",
        settings={"description": "固定握距"},
        settings_confirmed=True,
        reference_protocol=dict(
            protocol_id="standard",
            version="1",
            reference_policy_id="first_work_set",
            effort_protocol="self_reported_RIR",
            tempo="controlled",
            rest_protocol="180s",
        ),
    )
    plan = _selection(TARGETS[exercise], 1 if primary else None) if exercise in TARGETS else {}
    plan["sets"] = [
        dict(reps_min=8, reps_max=12, load_unit=unit, load_basis=basis, load_value=load)
    ] * count
    return condition, plan


def _write(
    service, sid, clock, exercise, load, reps, rir=2, rest=180, *, primary, limited, shared, targets
):
    condition, plan = _planned(service, exercise, load, len(reps), primary)
    if shared:
        plan["muscle_target_ids"].append("muscle.deltoid")
    if targets:
        plan["muscle_target_ids"] = targets
    unit = plan["sets"][0]["load_unit"]
    instance = service.add_exercise(sid, exercise, condition, plan, populate_sets=False)
    for index, n in enumerate(reps):
        draft = service.add_set(instance["id"], dict(set_type="work", completion_state="draft"))
        clock[0] += timedelta(seconds=rest if index else 180)
        start = clock[0].isoformat()
        clock[0] += timedelta(seconds=40)
        flag = limited and index == len(reps) - 1
        values = dict(
            completion_state="completed",
            started_at=start,
            ended_at=clock[0].isoformat(),
            load_value=load,
            load_unit=unit,
            reps=n,
            rir=rir,
            quality_status="technique_limited" if flag else "acceptable",
            pain_flag=flag,
        )
        if index:
            values.update(rest_recorded_s=rest, rest_recorded_method="manual")
        key = draft["set_uuid"]
        row = service.edit_set(key, values, base_revision=draft["revision"])
        yield key, (exercise, index + 1, clock[0].date().isoformat(), row["revision"], n, load)


@pytest.fixture
def sign(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)

    def generate(
        days,
        *,
        limited=None,
        shared=None,
        prior=False,
        current_plan=False,
        reverse=False,
        targets=None,
    ):
        days = list(days)
        with closing(Repository(tmp_path / "cases.db")) as repo:
            service = TrainingService(repo)
            with training_clock("2026-10-01T12:00:00+08:00"):
                for ex in sorted({task[0] for _, tasks in days for task in tasks}):
                    key = "sim-" + ex
                    service.create_equipment(
                        key, service.get_exercise(ex)["equipment_type"], equipment_id=key
                    )
            raw = {}
            for day, tasks in days:
                t = datetime.fromisoformat(f"2026-11-{day:02}T18:00:00+08:00")
                goals = list(dict.fromkeys(TARGETS[a[0]] for a in tasks if a[0] in TARGETS))
                with training_clock(t) as clock:
                    sid = service.start_session(
                        "模拟训练",
                        started_at=t.isoformat(),
                        session_goals={"muscle_target_ids": goals} if goals else {},
                    )["id"]
                    for i, task in enumerate(tasks):
                        raw.update(
                            _write(
                                service,
                                sid,
                                clock,
                                *task,
                                primary=i == 0,
                                limited=(day, task[0]) == limited,
                                shared=task[0] == shared,
                                targets=(targets or {}).get((day, task[0])),
                            )
                        )
                    clock[0] += timedelta(minutes=2)
                    service.end_session(sid, ended_at=clock[0].isoformat())
            if prior:
                previous, _ = issue(repo, "2026-11-29T23:59:59+08:00")
            selection = {}
            if current_plan:
                with training_clock("2026-12-02T11:30:00+08:00"):
                    condition, plan = _planned(service, PULLDOWN, 6, 3, True)
                    template = service.create_template(
                        "当期下拉计划",
                        [dict(exercise_id=PULLDOWN, condition=condition, targets=plan)],
                        template_goals={"muscle_target_ids": [BACK]},
                    )
                    active = service.start_session(template_id=template["id"])
                    selection["report_plan_session_id"] = active["id"]
            if reverse:
                original = work_inventory.summarize_tasks

                def reversed_scopes(scopes, *args, **kwargs):
                    return original(list(reversed(scopes)), *args, **kwargs)

                monkeypatch.setattr(work_inventory, "summarize_tasks", reversed_scopes)
            cutoff = "2026-12-02T12:00:00+08:00"
            with patch("healthzip.workflows.period_report.datetime", _clock(cutoff)):
                report = create_report(
                    repo,
                    dict(cutoff_time=cutoff, timezone="Asia/Shanghai", selection_context=selection),
                    period="month",
                    report_month="2026-11",
                    knowledge_root=".local/knowledge",
                )
            if prior:
                assert load_report(repo, previous["report_id"])["markdown"] == previous["markdown"]
            md = report["markdown"]
            assert load_report(repo, report["report_id"])["markdown"] == md
            summary = read_multi_period(repo, report, fields=("observation_summary",))[
                "observation_summary"
            ]
        graph = summary["graph"]
        assert (
            set(graph["marks"])
            == {i for s in graph["scopes"] for r in s["rows"] for i in r["refs"]}
            == raw.keys()
        )
        for ref, data in raw.items():
            mark = graph["marks"][ref]
            assert data == tuple(
                mark[k]
                for k in ("exercise_id", "set_position", "date", "revision", "value", "load_value")
            )
        opening = md.split("## 本月判断", 1)[1].split("## 下一步", 1)[0]
        assert summary["brief"]["finding"] in opening
        return summary, raw, opening

    return generate


def _proof(summary, text):
    claims = [c for c in summary["brief_claims"] if c["role"] == "finding" and text in c["text"]]
    assert len(claims) == 1
    assert set(claims[0]["evidence"]) <= set(summary["brief_links"]["finding"])
    receipts = [i for idx in claims[0]["evidence"] for i in summary["evidence"][idx]["refs"]]
    assert len(receipts) == len(set(receipts))
    return set(receipts)


@pytest.mark.parametrize("shape", ["pair", "split", "split_cost"])
@pytest.mark.parametrize("decline", [False, True], ids=["a", "b"])
def test_unrelated_highlight_preserves_the_full_weight_task(sign, shape, decline):
    split, cost = shape != "pair", shape == "split_cost"
    summary, raw, opening = sign(_days(split, decline, cost))
    scopes = {s["target_id"]: s for s in summary["graph"]["scopes"]}
    chest, back = scopes[CHEST], scopes[BACK]
    bench = next(p for p in chest["progress"] if p["exercise_id"] == BENCH)
    refs = [i for i, r in raw.items() if r[0] == BENCH]
    assert len(raw) == (132 if split else 28)
    assert len(refs) == 16 and bench["refs"] == refs
    assert bench["title"] in chest["titles"]["month"]
    assert "4×8" in bench["title"] and "60→67.5 kg" in bench["title"]
    overview = next(h for h in summary["overview"]["highlights"] if bench["title"] in h["text"])
    assert set(overview["refs"]) == set(refs)
    if split:
        assert summary["overview"]["exercises"] == 10
        assert {p["exercise_id"] for p in scopes[None]["progress"]} == {SQUAT, RDL, CURL}
    finding = summary["brief"]["finding"]
    assert finding.count("跨场记录不足") == 0
    for text in (
        bench["title"],
        "4 场均完成 4×8",
        "67.5 kg 在所列场次中仅 1 场",
        "跨负荷不判同重升降",
    ):
        assert finding.count(text) == opening.count(text) == 1
    assert _proof(summary, bench["title"]) == set(refs)
    if split:
        assert finding.count("坐姿绳索划船") == 1
        assert _proof(summary, "坐姿绳索划船") == {i for i, r in raw.items() if r[0] == ROW}
    if cost:
        assert {d["field"] for d in bench["execution"]} == {"rir", "rest_seconds"}
        for detail in bench["execution"]:
            assert detail["text"] in finding and detail["text"] in overview["text"]
            slots = [1, 2, 3, 4] if detail["field"] == "rir" else [2, 3, 4]
            assert set(detail["refs"]) == {i for i in refs if raw[i][1] in slots}
        assert "3→0" in finding and "180→360" in finding
    if decline:
        h = back["highlight"]
        assert "第 3 组连续 2 次回落" in h["title"] and "10→8 次" in h["title"]
        assert opening.count(h["title"]) == finding.count(h["title"]) == 1
        tail = [i for i, r in raw.items() if r[:2] == (PULLDOWN, 3)][-3:]
        assert h["refs"] == tail
        assert _proof(summary, h["title"]) == set(tail)
        assert _proof(summary, "第 1、2 组持平") == {
            i for i, r in raw.items() if r[0] == PULLDOWN and r[1] != 3
        }
        (card,) = [h2 for h2 in summary["overview"]["highlights"] if h["title"] in h2["text"]]
        assert card["refs"] == tail
    else:
        assert "highlight" not in back and "高位下拉" in finding


def _unchanged_bench(summary, raw):
    refs = {i for i, r in raw.items() if r[0] == BENCH}
    finding = summary["brief"]["finding"]
    assert finding.count("60→67.5 kg") == 1 and "4×8" in finding
    assert "跨负荷不判同重升降" in finding and "跨场记录不足" not in finding
    assert _proof(summary, "60→67.5 kg") == refs and len(refs) == 16


@pytest.mark.parametrize("shared", [BENCH, PULLDOWN])
@pytest.mark.parametrize("reverse", [True, False])
def test_two_targets_share_exactly_the_same_receipts_once_in_either_order(sign, shared, reverse):
    summary, raw, opening = sign(_days(False, True), shared=shared, reverse=reverse)
    scopes = summary["graph"]["scopes"]
    expected = {i for i, r in raw.items() if r[0] == shared}
    copies = [p for s in scopes for p in s["progress"] if p["exercise_id"] == shared]
    assert len(copies) == 2 and all(set(p["refs"]) == expected for p in copies)
    assert (
        summary["coverage"]["recorded_work_sets"] == summary["overview"]["plotted_work_sets"] == 28
    )
    _unchanged_bench(summary, raw)
    h = next(s["highlight"] for s in scopes if s["target_id"] == BACK)
    assert opening.count(h["title"]) == 1
    tail = [i for i, r in raw.items() if r[:2] == (PULLDOWN, 3)][-3:]
    assert _proof(summary, h["title"]) == set(tail)
    assert opening.count("第 1、2 组持平") == 1
    assert _proof(summary, "第 1、2 组持平") == {
        i for i, r in raw.items() if r[0] == PULLDOWN and r[1] in (1, 2)
    }


def test_order_change_keeps_the_original_position_and_only_the_new_segment(sign):
    days = list(_days(False, True))
    for day, tasks in days:
        tasks.append((ROW, 5, [10]))
        if day >= 17:
            tasks[1], tasks[2] = tasks[2], tasks[1]
    summary, raw, opening = sign(days)
    back = next(s for s in summary["graph"]["scopes"] if s["target_id"] == BACK)
    order = back["order"]
    assert "highlight" not in back
    refs = [i for i, r in raw.items() if r[:2] == (PULLDOWN, 3)][-3:]
    assert order["refs"] == refs
    assert (
        "11/17" in order["title"]
        and "新位置 9→8" in order["title"]
        and "原位置 10 次" in order["title"]
    )
    assert "原顺序" in summary["brief"]["action"] and "新位置" in summary["brief"]["action"]
    assert opening.count(order["title"]) == 1
    assert _proof(summary, order["title"]) == set(refs)
    _unchanged_bench(summary, raw)


def test_ambiguous_latest_preserves_both_candidates_and_no_comparison(sign):
    days = list(_days(False, True))
    days.extend((26, [(PULLDOWN, 6, [n])]) for n in (6, 12))
    summary, raw, opening = sign(days)
    back = next(s for s in summary["graph"]["scopes"] if s["target_id"] == BACK)
    refs = {i for i, r in raw.items() if r[2] == "2026-11-26"}
    assert set(back["latest_tied_refs"]) == refs and len(refs) == 2
    row = next(r for r in back["rows"] if r["position"] == 1)
    assert set(row["last"]["tied_refs"]) == refs
    assert row["last"]["after"] is row["last"]["delta"] is None
    assert all(not summary["graph"]["marks"][i]["comparison_eligible"] for i in refs)
    assert "先后不明" in opening and "先后不明" in back["titles"]["month"]
    assert "6→12" not in opening and "12→6" not in opening
    _unchanged_bench(summary, raw)


@pytest.mark.parametrize("kind", ["selected", "conditions_changed", "waiting"])
def test_selected_plan_or_pending_receipt_cannot_be_replaced_by_a_highlight(sign, kind):
    days = list(_days(False, True))
    if kind == "selected":
        for _, tasks in days:
            tasks.reverse()  # Same first movement in the current plan.
    waiting = kind == "waiting"
    summary, raw, opening = sign(days, prior=waiting, current_plan=not waiting)
    back = next(s for s in summary["graph"]["scopes"] if s["target_id"] == BACK)
    action = next(
        a for a in summary["actions"] if a["exercise_id"] == PULLDOWN and a["set_position"] == 3
    )
    assert action["status"] == "awaiting_observation" and "followup" not in action
    if waiting:
        previous = action["prior_observation"]
        assert previous["kind"] == "week" and previous["baseline"]["id"] in raw
        assert any(
            previous["source_id"] == item["source"] and previous["baseline"]["id"] in item["refs"]
            for item in back["pending"]
        )
        assert "2026-11-29" in opening and "仍待" in opening
    else:
        assert action["plan_status"] == kind
        plan = action["plan"]
        assert plan["exercise_id"] == PULLDOWN and len(plan["work_sets"]) == 3
        assert all(
            r["completion_state"] == "draft" and r["set_uuid"] not in raw for r in plan["work_sets"]
        )
        if kind == "conditions_changed":
            assert "计划条件已改" in summary["brief"]["action"]
    assert set(back["highlight"]["refs"]) == {
        i for i, r in raw.items() if r[:2] == (PULLDOWN, 3) and r[2] != "2026-11-03"
    }
    _unchanged_bench(summary, raw)


def test_latest_restriction_blocks_an_apparent_second_decline(sign):
    summary, raw, opening = sign(_days(False, True), limited=(24, PULLDOWN))
    back = next(s for s in summary["graph"]["scopes"] if s["target_id"] == BACK)
    assert "highlight" not in back and "连续 2 次回落" not in opening
    (event,) = back["restrictions"]
    assert raw[event["ref"]][:3] == (PULLDOWN, 3, "2026-11-24")
    assert event["note"] in opening and "暂不" in summary["brief"]["action"]
    row = next(r for r in back["rows"] if r["position"] == 3)
    assert row["break_details"][event["ref"]]["restricted_refs"] == [event["ref"]]
    assert not row["recent_refs"]
    _unchanged_bench(summary, raw)


def test_recent_pull_qualifiers_and_overview_use_three_sets_even_with_a_four_visit_bench(sign):
    days = list(_days(False, True))
    for (_, tasks), rir, rest in zip(days, [5, 3, 1, 1], [150, 240, 330, 330], strict=True):
        tasks[1] += (rir, rest)
    summary, raw, opening = sign(days)
    back = next(s for s in summary["graph"]["scopes"] if s["target_id"] == BACK)
    refs = [i for i, r in raw.items() if r[:2] == (PULLDOWN, 3)]
    assert [raw[i][4] for i in refs] == [10, 10, 9, 8]
    (task,) = back["progress"]
    assert set(task["refs"]) == {i for i, r in raw.items() if r[0] == PULLDOWN}
    assert "5→1" in task["note"] and "150→330" in task["note"]
    h = back["highlight"]
    assert h["refs"] == refs[1:]
    assert {d["field"] for d in h["execution"]} == {"rir", "rest_seconds"}
    for detail in h["execution"]:
        assert detail["refs"] == refs[1:] and detail["slots"] == [3]
        assert detail["covered"] == detail["visits"] == 3
    title = "高位下拉第 3 组连续 2 次回落，10→8 次"
    assert title in h["title"]
    assert _proof(summary, title) == set(refs[1:])
    (card,) = [c for c in summary["overview"]["highlights"] if title in c["text"]]
    assert card["refs"] == refs[1:]
    (claim,) = [c for c in summary["brief_claims"] if c["role"] == "finding" and title in c["text"]]
    for phrase in [claim["text"], card["text"], h["title"], back["titles"]["month"], opening]:
        assert "3→1" in phrase and "240→330" in phrase
        assert "5→1" not in phrase and "150→330" not in phrase
    _unchanged_bench(summary, raw)


@pytest.mark.parametrize("overlap", [False, True], ids=["disjoint", "subset"])
def test_partial_row_attribution_cannot_remove_other_exercises_findings(sign, overlap):
    days = list(_days(False, True))
    for _, tasks in days:
        tasks.append((ROW, 5, [10]))
    shoulder = "muscle.deltoid"
    early = [BACK, shoulder] if overlap else [shoulder]
    summary, raw, opening = sign(days, targets={(day, ROW): early for day in (3, 10)})
    rows = [i for i, r in raw.items() if r[0] == ROW]
    scoped = {
        s["target_id"]: set(p["refs"])
        for s in summary["graph"]["scopes"]
        for p in s["progress"]
        if p["exercise_id"] == ROW
    }
    assert scoped == {shoulder: set(rows[:2]), BACK: set(rows if overlap else rows[2:])}
    assert len(raw) == summary["overview"]["plotted_work_sets"] == 32
    _unchanged_bench(summary, raw)
    h = next(s["highlight"] for s in summary["graph"]["scopes"] if s["target_id"] == BACK)
    assert opening.count(h["title"]) == 1
    assert _proof(summary, h["title"]) == set(
        [i for i, r in raw.items() if r[:2] == (PULLDOWN, 3)][-3:]
    )
    covered = []
    for claim in summary["brief_claims"]:
        if claim["role"] != "finding" or "坐姿绳索划船" not in claim["text"]:
            continue
        refs = [i for idx in claim["evidence"] for i in summary["evidence"][idx]["refs"]]
        assert len(refs) == len(set(refs)) and set(refs) <= set(rows)
        covered.append(set(refs))
    assert set().union(*covered) == set(rows)


def test_decline_on_one_task_keeps_the_other_tasks_changed_effort_in_same_target(sign):
    days = list(_days(False, True))
    for i, (_, tasks) in enumerate(days):
        tasks.append((ROW, 5, [8 + i] * 3, 3 - i, 180 + 60 * i))
    summary, raw, opening = sign(days)
    back = next(s for s in summary["graph"]["scopes"] if s["target_id"] == BACK)
    _unchanged_bench(summary, raw)
    assert _proof(summary, back["highlight"]["title"]) == set(
        [i for i, r in raw.items() if r[:2] == (PULLDOWN, 3)][-3:]
    )
    for text in (opening, back["titles"]["month"]):
        assert "坐姿绳索划船" in text and "3 组各 8→11 次" in text
        assert text.count("各组自报余力减少 3→0 次") == 1
        assert text.count("第 2、3 组实休 180→360 秒") == 1
    assert _proof(summary, "3 组各 8→11 次") == {i for i, r in raw.items() if r[0] == ROW}
