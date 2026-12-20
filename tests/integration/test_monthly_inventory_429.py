"""Reconcile identities and revisions, independently of report totals and labels."""

from contextlib import closing
from copy import deepcopy

import pytest

from artifacts.decision_428.month.replay import Z, f, seed
from healthzip.training.ontology import muscle_target_registry, validate_plan_goals
from tests.synthetic_arrival import fixture_sql


def reconcile(raw, summary):
    graph = summary["graph"]
    row_ids = {uid for scope in graph["scopes"] for row in scope["rows"] for uid in row["refs"]}
    records = {p["id"]: p for p in summary["records"] if p["phase"] == "in_period"}
    current = {uid for uid, r in raw.items() if r["ended_at"].startswith("2026-11-")}
    assert set(raw) == set(graph["marks"])  # Also check the separate October reference.
    assert current == row_ids == set(records)
    assert set(raw) - current == {
        uid for uid, row in graph["marks"].items() if row["date"] < "2026-11-01"
    }
    for uid, source in raw.items():
        mark = graph["marks"][uid]
        assert (source["revision"], source["reps"]) == (mark["revision"], mark["value"])
        if uid not in current:
            continue
        record = records[uid]
        for key in ("revision", "session_exercise_id", "session_id", "load_unit"):
            assert source[key] == mark[key] == record[key]
        assert source["reps"] == mark["value"] == record["value"]
        assert float(source["load_value"]) == mark["load_value"] == record["load"]


def test_declared_and_ordinary_share_only_the_report_inventory(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    path = tmp_path / "mixed.db"
    with closing(f.Repository(path)) as repo:
        seed(repo, "E")
        raw = f.independently(path)
        doc, summary = f.issue(repo, f.MONTH_CUTOFF)
        assert f.load_report(repo, doc["report_id"])["markdown"] == doc["markdown"]
    reconcile(raw, summary)
    scopes = {s["target_id"]: s for s in summary["graph"]["scopes"]}
    assert {r["exercise_id"] for r in scopes[None]["rows"]} == {Z}
    assert Z not in {r["exercise_id"] for r in scopes[f.CHEST]["rows"]}
    assert "新动作卧推" in doc["markdown"]
    assert summary["coverage"]["recorded_work_sets"] == len(
        [r for r in raw.values() if r["ended_at"].startswith("2026-11-")]
    )
    assert summary["overview"]["plotted_work_sets"] == len(
        [r for r in raw.values() if r["ended_at"].startswith("2026-11-")]
    )
    # A substituted set could pass a check based only on cardinality.
    swapped = deepcopy(summary)
    replaced = swapped["graph"]["scopes"][0]["rows"][0]["refs"]
    replaced[0] = "not-the-original"
    with pytest.raises(AssertionError):
        reconcile(raw, swapped)


def test_lower_body_and_trunk_are_explicit_choices_only():
    choices = {row["target_id"]: row["kind"] for row in muscle_target_registry()["entities"]}
    expected = {
        "group.quadriceps": "muscle_group",
        "group.hamstrings": "muscle_group",
        "muscle.gluteus_maximus": "muscle",
        "group.triceps_surae": "muscle_group",
        "region.trunk": "training_region",
    }
    assert expected.items() <= choices.items()
    plan = {"muscle_target_ids": list(expected)}
    assert validate_plan_goals(plan) == plan
    assert validate_plan_goals({}) == {}


def test_picker_choice_is_single_use_and_cannot_imply_anatomy(tmp_path, monkeypatch):
    from tests.integration.test_training_bridge import send

    monkeypatch.chdir(tmp_path)
    with closing(f.Repository(tmp_path / "picker.db")) as repo:
        svc = f.TrainingService(repo)
        bench = (repo, svc, {})
        session = send(bench, "start_session")["data"]
        choice = {"exercise_id": "psa.ex.barbell_back_squat", "defer_conditions": True}
        response = send(
            bench,
            "add_exercises",
            session_id=session["id"],
            base_revision=1,
            exercises=[dict(choice, target_id="group.quadriceps"), dict(choice, allow_repeat=True)],
        )
        assert response["status"] == "saved"
        first, second = svc.get_session(session["id"])["exercises"]
        assert first["planned"]["muscle_target_ids"] == ["group.quadriceps"]
        assert "muscle_target_ids" not in second["planned"]
        assert first["reviewed_anatomy_snapshot"] is None
        bad = send(
            bench,
            "add_exercises",
            session_id=session["id"],
            base_revision=2,
            exercises=[dict(choice, allow_repeat=True, target_id="group.guessed")],
        )
        assert bad["status"] == "error" and len(svc.get_session(session["id"])["exercises"]) == 2


def test_assignment_of_one_visit_splits_a_physical_track_without_rewriting_the_past(
    tmp_path, monkeypatch
):
    from datetime import datetime, timedelta
    from random import Random

    from tests.muscle_judgment_fixture import BENCH, EQUIPMENT, _condition
    from tests.report_fixture_421 import WED

    monkeypatch.chdir(tmp_path)
    rng = Random(91872)
    path = tmp_path / "partial.db"
    days = sorted(rng.sample(range(2, 24), 4))
    weight = rng.randrange(33, 58)
    equipment = f"machine-{rng.randrange(10000)}"
    with closing(f.Repository(path)) as repo:
        svc = f.TrainingService(repo)
        with f.training_clock("2026-10-08T14:00:00+08:00"):
            svc.create_equipment("合成器械", EQUIPMENT[BENCH][1], equipment_id=equipment)
        ids = []
        for ix, day in enumerate(days):
            at = datetime.fromisoformat(f"2026-11-{day:02}T17:30:00+08:00")
            with f.training_clock(at) as now:
                session = svc.start_session("合成未指定", started_at=at.isoformat())
                cond = dict(_condition(BENCH), equipment_instance_id=equipment)
                ex = svc.add_exercise(session["id"], BENCH, cond, populate_sets=False)
                now[0] = at + timedelta(minutes=4)
                row = svc.add_set(
                    ex["id"],
                    dict(
                        set_type="work",
                        completion_state="completed",
                        reps=8 + ix,
                        rir=2,
                        started_at=(at + timedelta(minutes=3)).isoformat(),
                        ended_at=now[0].isoformat(),
                        load_unit="kg",
                        load_value=weight,
                        quality_status="acceptable",
                        pain_flag=False,
                    ),
                )
                ids.append(row["set_uuid"])
                svc.end_session(session["id"], ended_at=now[0].isoformat())
        old, original = f.issue(repo, f.MONTH_CUTOFF)
        assert [s["target_id"] for s in original["graph"]["scopes"]] == [None]
        with f.training_clock("2026-11-25T15:12:00+08:00"):
            svc.confirm_set_target_attribution(
                ids[-1], "region.trunk", base_revision=row["revision"], attribution_revision=0
            )
        doc, updated = f.issue(repo, f.MONTH_CUTOFF)
        assert doc["report_id"] != old["report_id"]
        assert f.load_report(repo, old["report_id"])["markdown"] == old["markdown"]
        assert f.load_report(repo, doc["report_id"])["markdown"] == doc["markdown"]
        reconcile(f.independently(path), updated)
        scopes = {
            s["target_id"]: {i for r in s["rows"] for i in r["refs"]}
            for s in updated["graph"]["scopes"]
        }
        assert scopes == {"region.trunk": {ids[-1]}, None: set(ids[:-1])}
        assert updated["overview"]["exercises"] == 1
        _, week = f.issue(repo, WED)
        assert {i for s in week["graph"]["scopes"] for r in s["rows"] for i in r["refs"]} == {
            uid for uid, day in zip(ids, days, strict=True) if day >= 23
        }


def test_end_order_is_not_a_known_start_boundary():
    from healthzip.workflows.multi_period import _training_context, common_context

    rows = [
        dict(
            session_id="s",
            set_uuid=str(i),
            set_type="work",
            completion_state="completed",
            ended_at=f"2026-11-08T17:0{i}:00+08:00",
        )
        for i in (2, 5)
    ]
    context = _training_context([], rows)["5"]
    assert context["prior_work_boundary"] == "recorded_end"
    assert context["prior_completed_work_sets"] == 1
    point = dict(context, session_id="s", date="2026-11-08", record_refs=["5"])
    result = common_context(
        [dict(points=[point], series_id="t", measurement_mode="duration")], [], [], "Asia/Shanghai"
    )
    assert result["pairs"][0]["prior_completed_work_sets"] is None
    assert result["pairs"][0]["prior_set_refs"] == []


def test_wearable_only_workouts_do_not_turn_into_work_sets(tmp_path, monkeypatch):
    from zipfile import ZipFile

    from healthzip.importers.apple_xml import import_apple_zip

    monkeypatch.chdir(tmp_path)
    archive = tmp_path / "watch.zip"
    with ZipFile(archive, "w") as stream:
        stream.writestr(
            "apple_health_export/export.xml",
            '<HealthData locale="zh_CN">'
            '<ExportDate value="2026-11-29 12:00:00 +0800"/>'
            + "".join(
                f'<Workout workoutActivityType="HKWorkoutActivityTypeTraditionalStrengthTraining" '
                f'sourceName="Synthetic Watch" device="sim" duration="60" durationUnit="min" '
                f'startDate="2026-11-{d:02} 18:00:00 +0800" endDate="2026-11-{d:02} 19:00:00 +0800"/>'
                for d in (4, 11, 18, 25)
            )
            + "</HealthData>",
        )
    with closing(f.Repository(tmp_path / "watch.db")) as repo:
        for status in ("completed", "already_imported"):
            assert import_apple_zip(archive, repo).status == status
        # Set the import clock, never the contents of the report.
        fixture_sql(repo.conn, "UPDATE source_revision SET available_at='2026-11-29T13:00:00+08:00'")
        repo.conn.commit()
        doc, summary = f.issue(repo, f.MONTH_CUTOFF)
        assert len(summary["workout_only"]["records"]) == 4
        assert summary["coverage"]["recorded_work_sets"] == summary["coverage"]["sessions"] == 0
        assert "已导入运动 4 场" in doc["markdown"] and "逐组" in doc["markdown"]
        assert summary["brief"]["finding"].count("工作组") == 1
        assert f.load_report(repo, doc["report_id"])["markdown"] == doc["markdown"]


def test_other_records_keep_units_and_identity_and_cannot_masquerade_as_chart_marks():
    from healthzip.workflows.work_inventory import _check_mark, _unplotted

    source = {
        "set_uuid": "set-custom",
        "session_id": "s",
        "session_exercise_id": "ex",
        "exercise_id": "custom",
        "revision": 3,
        "duration_s": 45,
        "ended_at": "2026-11-08T17:04:21+08:00",
        "measurement_mode": "duration",
    }
    item = _unplotted(source, "无法核对动作实例")
    assert (item["id"], item["revision"], item["actual"], item["reason"]) == (
        "set-custom",
        3,
        "45 秒",
        "无法核对动作实例",
    )
    common = dict(source, value=45, load_basis=None, load_unit=None)
    record = dict(common, mode="duration", load=None, unit="s")
    mark = dict(common, occurred_at=source["ended_at"], load_value=None, unit="秒")
    _check_mark(source, mark, record)
    for change in (
        {"unit": "次"},
        {"revision": 2},
        {"session_exercise_id": "other"},
        {"value": 46},
    ):
        with pytest.raises(ValueError, match="停止签发"):
            _check_mark(source, {**mark, **change}, record)
