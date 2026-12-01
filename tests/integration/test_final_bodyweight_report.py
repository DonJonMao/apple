"""Known no external load uses the existing ordinary comparable-set contract."""
import json
from contextlib import closing
from datetime import datetime, timedelta
from unittest.mock import patch

import pytest

from healthzip.db.repository import Repository
from healthzip.training.semantics import timestamp
from healthzip.training.service import TrainingService
from healthzip.workflows.period_report import create_report
from healthzip.workflows.report_objects import audit_bundle
from healthzip.workflows.report_reading import strength_groups
from tests.product_refresh_fixture import CONDITION


def bodyweight_records(path, *, period="week", variants=False, duplicate=False):
    originals = []
    with closing(Repository(path)) as repo:
        svc = TrainingService(repo)
        svc.create_equipment("徒手训练地面", "other", equipment_id="synthetic-floor")
        exercise = svc.create_exercise("俯卧撑", "repetitions", "other", "bodyweight_no_external",
            exercise_id="synthetic.final.pushup")
        condition = {**CONDITION, "equipment_instance_id": "synthetic-floor", "load_basis": "bodyweight_no_external"}
        for date, reps in zip(("2026-11-21", "2026-11-28") if period == "week" else ("2026-10-21", "2026-11-21"), ((9, 9, 8), (10, 9, 8))):
            at = datetime.fromisoformat(date + "T18:00:00+08:00")
            with patch("healthzip.training.service.timestamp", lambda value=None: timestamp(value or (at + timedelta(hours=1)).isoformat())):
                session = svc.start_session("徒手原组", started_at=at.isoformat())
                configurations = [(condition, None, None, 1)]
                if variants:
                    configurations += [({**condition, "load_basis": basis}, load, unit, 1) for basis, load, unit in (
                        ("added_load_kg", 10, "kg"), ("assistance_setting", 0, "level"), ("external_total_kg", 0, "kg"))]
                    configurations += [({}, None, None, 1)]
                if duplicate:
                    configurations = [(condition, None, None, 2)]
                for selected, load, unit, instances in configurations:
                    for _ in range(instances):
                        instance = svc.add_exercise(session["id"], exercise["exercise_id"], selected)
                        for index, (quantity, rir) in enumerate(zip(reps, (2, 1, None))):
                            started = at + timedelta(minutes=index * 3)
                            row = svc.add_set(instance["id"], {"completion_state": "completed", "set_type": "work",
                                "load_value": load, "load_unit": unit, "reps": quantity, "rir": rir,
                                "started_at": started.isoformat(), "ended_at": (started + timedelta(seconds=30)).isoformat()})
                            originals.append({"date": date, "position": index + 1, "reps": quantity,
                                "rir": rir, "set_uuid": row["set_uuid"], "basis": instance["condition"].get("load_basis")})
                svc.end_session(session["id"], ended_at=(at + timedelta(minutes=45)).isoformat())
    return originals


@pytest.mark.parametrize("period", ["week", "month"])
def test_three_known_bodyweight_positions_share_one_ordinary_table(tmp_path, period):
    path = tmp_path / "bodyweight.sqlite3"
    originals = bodyweight_records(path, period=period)
    with closing(Repository(path)) as repo:
        report = create_report(repo, {"cutoff_time": "2026-11-29T23:00:00+08:00", "timezone": "Asia/Shanghai"},
            period=period, knowledge_root=tmp_path / "missing", include_details=True)
        audit = json.dumps(audit_bundle(repo, report["report_id"]))
        assert all(original["set_uuid"] in audit for original in originals)
    section = report["markdown"].split("## 力量训练怎样变化", 1)[1].split("## 身体状态怎样变化", 1)[0]
    assert len(strength_groups(report["multi_period"]["strength"])) == 1
    assert section.count("| 原组位 |") == 1
    assert "只有第 1 组多了 1 次" in section
    assert "徒手／无外加负荷" in section and "负荷口径未确认" not in section
    assert "0 kg" not in section and "未填 单位未填" not in section
    rows = [line.split("|") for line in section.splitlines() if line.startswith("| 原第 ")]
    assert len(rows) == 6
    for original in originals:
        row, = [r for r in rows if r[1].strip() == f"原第 {original['position']} 组" and original["date"] in r[2]]
        assert row[3].strip() == "徒手／无外加负荷"
        assert row[4].strip() == str(original["reps"])
        assert row[5].strip() == (str(original["rir"]) if original["rir"] is not None else "未填")
    assert all(point["load"] is None and point["recorded_load"] is None
        for item in report["multi_period"]["strength"] for point in item["points"])


def test_bodyweight_is_distinct_from_added_assisted_zero_and_unknown(tmp_path):
    path = tmp_path / "conditions.sqlite3"
    bodyweight_records(path, variants=True)
    with closing(Repository(path)) as repo:
        report = create_report(repo, {"cutoff_time": "2026-11-29T23:00:00+08:00", "timezone": "Asia/Shanghai"},
            period="week", knowledge_root=tmp_path / "missing", include_details=True)
    groups = strength_groups(report["multi_period"]["strength"])
    bodyweight, = [g for g in groups if g[0]["load_basis"] == "bodyweight_no_external"]
    assert len(bodyweight) == 3
    assert all(len({(s["condition_key"], s["load_basis"], s["load"], s["set_type"]) for s in g}) == 1 for g in groups)
    assert all(len(g) == 1 for g in groups if not g[0]["condition_known"])
    text = report["markdown"].split("## 力量训练怎样变化", 1)[1].split("## 身体状态怎样变化", 1)[0]
    assert "附重 10 kg" in text and "辅助负荷 0 level" in text and "合计外重 0 kg" in text
    assert "负荷口径未确认" in text


def test_repeated_same_session_bodyweight_instances_are_not_paired(tmp_path):
    path = tmp_path / "repeated.sqlite3"
    bodyweight_records(path, duplicate=True)
    with closing(Repository(path)) as repo:
        report = create_report(repo, {"cutoff_time": "2026-11-29T23:00:00+08:00", "timezone": "Asia/Shanghai"},
            period="week", knowledge_root=tmp_path / "missing", include_details=True)
    assert len(strength_groups(report["multi_period"]["strength"])) == 3
    assert all(not p["comparison_eligible"] for s in report["multi_period"]["strength"] for p in s["points"])
    assert "同场相同组位有重复实例，未自动选配" in report["markdown"]
