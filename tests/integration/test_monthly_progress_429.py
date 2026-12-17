"""Reconcile signed session vectors with independent, original set receipts."""

from contextlib import closing
from datetime import datetime, timedelta

import pytest

from healthzip.db.repository import Repository
from healthzip.training.service import TrainingService
from healthzip.workflows.period_report import load_report
from tests.muscle_judgment_fixture import (
    BENCH,
    EQUIPMENT,
    MONTH_CUTOFF,
    PULLDOWN,
    WEEK_CUTOFF,
    _condition,
    training_clock,
)
from tests.report_fixture_421 import issue


@pytest.fixture
def history(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    with closing(Repository(tmp_path / "vectors.db")) as repo:
        svc = TrainingService(repo)
        with training_clock("2026-10-28T09:10:00+08:00"):
            for ex in (BENCH, PULLDOWN):
                _, kind, *_ = EQUIPMENT[ex]
                for other in (False, True):
                    key = _condition(ex, other)["equipment_instance_id"]
                    svc.create_equipment(EQUIPMENT[ex][0], kind, equipment_id=key)
        original = {}

        def record(
            day,
            loads,
            reps,
            *,
            ex=BENCH,
            reserve=2,
            no_start=False,
            twins=False,
            limit=False,
            planned=None,
            rest=174,
            unknown=False,
        ):
            t = datetime.fromisoformat(f"2026-11-{day:02}T16:10:00+08:00")
            with training_clock(t) as now:
                sid = svc.start_session("实绩验证", started_at=t.isoformat())["id"]
                for alternate in range(1 + twins):
                    unit = EQUIPMENT[ex][3]
                    targets = {"sets": [dict(reps_min=7, reps_max=11)] * planned} if planned else {}
                    inst = svc.add_exercise(
                        sid,
                        ex,
                        {} if unknown else _condition(ex, alternate),
                        targets,
                        populate_sets=False,
                    )
                    for slot, count in enumerate(reps):
                        now[0] += timedelta(seconds=rest)
                        onset = now[0].isoformat()
                        now[0] += timedelta(seconds=37)
                        weight = loads[slot] if isinstance(loads, list) else loads
                        flags = limit and slot == len(reps) - 1
                        receipt = svc.add_set(
                            inst["id"],
                            actual=dict(
                                set_type="work",
                                completion_state="completed",
                                load_unit=unit,
                                load_value=weight,
                                reps=count,
                                rir=reserve,
                                ended_at=now[0].isoformat(),
                                **({} if no_start else dict(started_at=onset)),
                                **(
                                    dict(rest_recorded_s=rest, rest_recorded_method="manual")
                                    if slot
                                    else {}
                                ),
                                quality_status="technique_limited" if flags else "acceptable",
                                pain_flag=flags,
                            ),
                        )
                        original[receipt["set_uuid"]] = (
                            receipt["revision"],
                            inst["id"],
                            weight,
                            unit,
                            count,
                        )
                now[0] += timedelta(minutes=1)
                svc.end_session(sid, ended_at=now[0].isoformat())

        def read(cutoff=MONTH_CUTOFF):
            document, summary = issue(repo, cutoff)
            graph = summary["graph"]
            (scope,) = graph["scopes"]
            assert load_report(repo, document["report_id"])["markdown"] == document["markdown"]
            assert summary["brief"]["finding"] in document["markdown"]
            if cutoff == MONTH_CUTOFF:
                assert set(original) == set(graph["marks"])
                for key, raw in original.items():
                    m = graph["marks"][key]
                    assert raw == (
                        m["revision"],
                        m["session_exercise_id"],
                        m["load_value"],
                        m["load_unit"],
                        m["value"],
                    )
            return scope, summary["brief"]["finding"], document["markdown"]

        yield record, read


def test_preserved_task_despite_increasing_weight(history):
    record, read = history
    for day, weight in [(2, 52), (9, 54.5), (15, 57), (26, 59.5)]:
        record(day, weight, [9] * 4)
    scope, finding, md = read()
    title = scope["titles"]["month"]
    assert "4×9" in title and "52→59.5 kg" in title
    assert all(item in finding for item in ("7.5 kg", "仅 1 场", "余力", "2"))
    assert finding.count("跨场记录不足") <= 1
    (item,) = scope["progress"]
    assert item["sets"] == len(set(item["refs"])) == 16 and item["sessions"] == 4
    assert item["kind"] == "load" and item["title"] in md
    assert all("174 秒" in row["text"] and len(row["refs"]) == 4 for row in item["rows"])
    weekly = read(WEEK_CUTOFF)[0]["progress"][0]
    assert weekly["sets"] == 4 and weekly["rows"][0]["refs"] == item["rows"][-1]["refs"]


@pytest.mark.parametrize("count", [1, 3])
@pytest.mark.parametrize("no_start", [True, False])
def test_separate_runs_of_new_load(history, count, no_start):
    record, read = history
    for day, load, n in [(1, 51, 10), (8, 51, 11), (18, 56, 7), (25, 56, 9)]:
        record(day, load, [n] * count, no_start=no_start)
    scope, finding, _ = read()
    assert "7→9" in scope["titles"]["month"]
    assert all(item in finding for item in ("10→11", "51 kg", "56 kg", "7→9"))
    assert "11→7" not in finding
    if no_start and count > 1:
        assert "开始" in finding and "待核" in finding
        assert not any(row["pairs"] for row in scope["rows"])


@pytest.mark.parametrize("unknown", [True, False])
def test_recorded_distribution_never_proves_what_preceded_a_set(history, unknown):
    record, read = history
    for day, reps in [(2, [8] * 4), (8, [9, 8, 8, 7]), (19, [10, 8, 7, 7]), (24, [11, 8, 7, 6])]:
        record(day, 61, reps, no_start=True, unknown=unknown, planned=None if unknown else 4)
    scope, finding, _ = read()
    assert all(token in finding for token in ("32 次", "24→26", "8→11", "8→6"))
    assert "开始" in finding and "开始前已完成" not in finding
    assert "delta" not in scope["tables"][0]
    assert all(not row["pairs"] for row in scope["rows"])
    assert all("174 秒" in row["text"] for row in scope["progress"][0]["rows"])
    if unknown:
        assert finding.count("暂不比较同条件表现") == 1


def test_only_last_slot_changed_load(history):
    record, read = history
    record(5, 42, [9, 9, 9])
    record(26, [42, 42, 46], [9, 9, 9])
    scope, finding, _ = read()
    assert "第 3 组" in finding and "42→46 kg" in finding
    assert "3×9，42→46" not in finding
    assert len(scope["progress"][0]["rows"]) == 2


def test_return_to_earlier_weight_is_an_interruption(history):
    record, read = history
    for d, load, n in [(5, 46, 7), (13, 49, 5), (25, 46, 9)]:
        record(d, load, [n] * 2)
    scope, finding, _ = read()
    assert "7→9" not in finding and "49 kg" in finding
    assert "回到" in finding and "跨" in finding
    assert all(not r["pairs"] for r in scope["rows"])


def test_missing_rir_inside_a_multi_set_task(history):
    record, read = history
    for d, reserve in [(5, 1), (13, None), (25, 3)]:
        record(d, 47, [10] * 2, reserve=reserve)
    scope, finding, _ = read()
    assert "未填" in scope["progress"][0]["rows"][1]["text"]
    assert "1→3" not in finding and "更轻松" not in finding


def test_two_identically_labelled_machines_in_one_session(history):
    record, read = history
    record(7, 8, [11, 10], ex=PULLDOWN, twins=True)
    scope, _, _ = read()
    (item,) = scope["progress"]
    assert item["kind"] == "separate"
    assert item["sessions"] == 1 and item["sets"] == 4
    assert len({r["session_exercise_id"] for r in item["rows"]}) == 2
    assert all(len(r["refs"]) == 2 for r in item["rows"])
    assert len({r["text"] for r in item["rows"]}) == 2
    assert "→" not in item["title"]


def test_gap_breaks_the_old_slot_once_training_resumes(history):
    record, read = history
    for d, n, planned in [(4, 10, 3), (12, 9, 2), (25, 7, 3)]:
        record(d, 48 if planned == 3 else 42, [n] * planned, planned=planned)
    scope, finding, _ = read()
    (third,) = [r for r in scope["rows"] if r["position"] == 3]
    assert third["refs"][1] in third["breaks"]
    assert "10→7" not in finding and "计划减量" not in finding
    assert "42 kg" in finding


def test_distinct_slot_roles_and_effort_are_not_averaged(history):
    record, read = history
    for d, n, reserve in [(6, 7, 3), (12, 8, 2), (24, 10, 0)]:
        record(d, [81, 68, 68], [5, n, n], reserve=reserve)
    scope, finding, _ = read()
    assert "81 kg" in finding and "68 kg" in finding and "7→10" in finding
    assert "3→0" in finding
    assert "delta" not in scope["tables"][0]


def test_two_selected_visits_show_the_same_task_without_monthly_inference(history, tmp_path):
    from tests.integration.test_exercise_progress_425 import progress

    record, read = history
    for day, weight in [(2, 52), (9, 54.5), (15, 57), (26, 59.5)]:
        record(day, weight, [9] * 4)
    scope, finding, md = read(WEEK_CUTOFF)
    assert all(token in finding for token in ("4×9", "57→59.5 kg", "最近两场"))
    assert "52→59.5" not in finding
    assert not any(r["last"]["delta"] is not None for r in scope["rows"])
    previous = scope["prior_task"]
    assert previous["title"] in md and len(previous["refs"]) == 8
    assert set(previous["refs"]) == set(scope["finding_refs"]["last"])
    app = progress(tmp_path / "vectors.db")
    visible = " ".join(w.value for w in (*app.markdown, *app.caption))
    assert "最近两场" in visible and previous["title"] in visible
    assert "52→59.5" not in visible
    with closing(Repository(tmp_path / "vectors.db")) as repo:
        old = repo.one(
            "SELECT session_exercise_id AS id FROM strength_set WHERE load_value='54.5'"
        )["id"]
    app.selectbox[1].set_value(old).run()
    visible = " ".join(w.value for w in (*app.markdown, *app.caption))
    assert "所选两场" in visible and "54.5→59.5 kg" in visible
    assert "最近两场" not in visible


@pytest.mark.parametrize(
    "basis,unit,word",
    [
        ("added_load_kg", "kg", "附重"),
        ("dumbbells_total_kg", "kg", "哑铃合计"),
        ("assistance_setting", "stack_level", "助力第 8 档"),
        ("plates_per_side_kg", "kg", "每侧片重"),
    ],
)
def test_load_labels_preserve_recorded_convention(basis, unit, word):
    from healthzip.analytics.report_observations import load_label

    value = load_label(8, unit, basis)
    assert word in value and "16" not in value
    assert ("kg" in value) == (unit == "kg")


def test_approximate_rir_cannot_be_an_exact_change():
    from healthzip.training.sequence_review import compare_work_sets

    point = dict(
        set_type="work",
        completion_state="completed",
        set_number=1,
        exercise_id=BENCH,
        user_id="local",
        definition_version=1,
        reps=8,
        rir=1,
        load_value=61,
        load_unit="kg",
        condition=_condition(BENCH),
    )
    a, b = (
        dict(point, set_uuid="first"),
        dict(point, set_uuid="second", rir=3, rir_qualifier="approximate"),
    )
    (pair,) = compare_work_sets([a], [b])["comparisons"]
    assert pair["comparable"] and pair["reps_change"] == 0
    assert pair["rir_change"] is None


def test_confirmed_equipment_does_not_hide_missing_starts_in_a_mixed_month(history):
    record, read = history
    for i, day in enumerate((2, 8, 16, 25)):
        record(day, 57, [7 + i] * 3, no_start=True)
        record(day + 1, 5, [11 - i] * 3, ex=PULLDOWN, no_start=True)
    scope, finding, md = read()
    assert all(not i["missing"] and i["prior_unknown"] for i in scope["progress"])
    assert "7→10" in finding and "11→8" in finding
    assert finding.count("缺组开始时刻") == 1
    assert "开始本组" in md.split("各组下一步")[0]
