"""Independent original-set expectations for ordinary frozen report prose."""
import json
import re
from contextlib import closing
from datetime import datetime, timedelta
from unittest.mock import patch

import pytest
from streamlit.testing.v1 import AppTest

from healthzip.db.repository import Repository
from healthzip.training.semantics import timestamp
from healthzip.training.service import TrainingService
from healthzip.workflows.period_report import create_report, load_report
from healthzip.workflows.report_objects import audit_bundle
from tests.product_refresh_fixture import CONDITION, EXERCISE


def original_sets(path, *, variants=False, period="week"):
    """Write actual events; expected values never enter production functions."""
    originals = []
    with closing(Repository(path)) as repo:
        service = TrainingService(repo)
        service.create_equipment("史密斯甲", "smith", equipment_id="synthetic-smith")
        service.create_equipment("史密斯乙", "smith", equipment_id="synthetic-smith-b")
        dates = ("2026-11-21", "2026-11-28") if period == "week" else ("2026-10-21", "2026-11-21")
        for date, repetitions in zip(dates, ((9, 9, 8), (10, 9, 8))):
            at = datetime.fromisoformat(date + "T18:00:00+08:00")
            with patch("healthzip.training.service.timestamp", lambda value=None: timestamp(value or (at + timedelta(hours=1)).isoformat())):
                session = service.start_session("独立原组", started_at=at.isoformat())
                instance = service.add_exercise(session["id"], EXERCISE, CONDITION)
                for index, (reps, rir) in enumerate(zip(repetitions, (2, 1, None))):
                    start = at + timedelta(minutes=index * 3)
                    row = service.add_set(instance["id"], {"completion_state": "completed", "set_type": "work",
                        "load_value": 30, "load_unit": "kg", "reps": reps, "rir": rir,
                        "started_at": start.isoformat(), "ended_at": (start + timedelta(seconds=30)).isoformat()})
                    originals.append({"date": date, "position": index + 1, "reps": reps, "rir": rir,
                        "set_uuid": row["set_uuid"], "session_id": session["id"]})
                if variants:
                    # A different apparatus, a total-weight protocol, unknown
                    # conditions and a repeated instance cannot become its rows.
                    for condition in ({**CONDITION, "equipment_instance_id": "synthetic-smith-b"},
                                      {**CONDITION, "load_basis": "external_total_kg"}, {}):
                        other = service.add_exercise(session["id"], EXERCISE, condition)
                        service.add_set(other["id"], {"completion_state": "completed", "set_type": "work",
                            "load_value": 30, "load_unit": "kg", "reps": 5,
                            "started_at": (at + timedelta(minutes=20)).isoformat(),
                            "ended_at": (at + timedelta(minutes=21)).isoformat()})
                service.end_session(session["id"], ended_at=(at + timedelta(minutes=30)).isoformat())
            if variants:
                at += timedelta(hours=2)
                with patch("healthzip.training.service.timestamp", lambda value=None: timestamp(value or (at + timedelta(hours=1)).isoformat())):
                    session = service.start_session("同日第二场", started_at=at.isoformat())
                    instance = service.add_exercise(session["id"], EXERCISE, CONDITION)
                    for index, reps in enumerate((7, 7, 6)):
                        start = at + timedelta(minutes=index * 3)
                        service.add_set(instance["id"], {"completion_state": "completed", "set_type": "work",
                            "load_value": 30, "load_unit": "kg", "reps": reps, "rir": 2,
                            "started_at": start.isoformat(), "ended_at": (start + timedelta(seconds=30)).isoformat()})
                    service.end_session(session["id"], ended_at=(at + timedelta(minutes=30)).isoformat())
    return originals


@pytest.mark.parametrize("period", ["week", "month"])
def test_original_positions_share_one_body_table_and_only_first_changes(tmp_path, period):
    path = tmp_path / "original.sqlite3"
    originals = original_sets(path, period=period)
    with closing(Repository(path)) as repo:
        report = create_report(repo, {"cutoff_time": "2026-11-29T23:00:00+08:00", "timezone": "Asia/Shanghai"},
            period=period, knowledge_root=tmp_path / "missing", include_details=True)
        section = report["markdown"].split("## 力量训练怎样变化", 1)[1].split("## 身体状态怎样变化", 1)[0]
        assert len([line for line in section.splitlines() if line.startswith("### ")]) == 1
        assert section.count("| 原组位 |") == 1
        assert "只有第 1 组多了 1 次" in section
        rows = [line.split("|") for line in section.splitlines() if line.startswith("| 原第 ")]
        assert len(rows) == 6
        for original in originals:
            matching = [row for row in rows if row[1].strip() == f"原第 {original['position']} 组"
                and original["date"] in row[2]]
            assert len(matching) == 1
            assert matching[0][4].strip() == str(original["reps"])
            assert matching[0][5].strip() == (str(original["rir"]) if original["rir"] is not None else "未填")
        assert all(original["set_uuid"] in json.dumps(audit_bundle(repo, report["report_id"])) for original in originals)
        binding = report["multi_period"]["reading_strength_groups"][0]
        assert "只有第 1 组多了 1 次" in binding["statement"]
        assert binding["statement"] in section
        assert binding["positions"] == [1, 2, 3]
        assert set(binding["series_ids"]) == {item["series_id"] for item in report["multi_period"]["strength"]}
        assert "reading_strength_groups" not in load_report(repo, report["report_id"])["multi_period"]


@pytest.mark.parametrize("period", ["week", "month"])
def test_new_signed_body_and_reading_omit_internal_values_but_audit_keeps_them(tmp_path, period):
    path = tmp_path / "ordinary.sqlite3"
    original_sets(path, period=period)
    with closing(Repository(path)) as repo:
        report = create_report(repo, {"cutoff_time": "2026-11-29T23:00:00+08:00", "timezone": "Asia/Shanghai"},
            period=period, knowledge_root=tmp_path / "missing", include_details=True)
        body = repo.one("SELECT markdown FROM joint_period_report WHERE report_id=?", (report["report_id"],))[0]
        internal = [report["version"], report["report_id"], report["content_signature"], report["freeze_request_id"],
            report["analysis_run_id"], report["current"]["algorithm_version"], report["multi_period"]["version"],
            report["multi_period"]["fact_id"], report["multi_period"]["focus_fact"]["fact_id"],
            *[item["series_id"] for item in report["multi_period"]["strength"]]]
        assert all(value not in body for value in internal)
        assert not any(label in body for label in ("冻结格式", "事实快照", "多期算法", "测试信息"))
        assert body == report["markdown"] == load_report(repo, report["report_id"])["markdown"]
        assert "30 kg" in body and "RIR" in body and "未填" in body and "实际" in body
        audit = json.dumps(audit_bundle(repo, report["report_id"]), ensure_ascii=False)
        assert all(value in audit for value in internal)
        identity = report["report_id"]
    script = ("from healthzip.db.repository import Repository\n"
        "from healthzip.workflows.period_report import load_report\n"
        "from healthzip.ui.review_page import _render_readable_report\n"
        f"repo=Repository({str(path)!r})\nreport=load_report(repo,{identity!r})\n"
        "_render_readable_report(report,'prose',repo=repo)\nrepo.close()")
    app = AppTest.from_string(script).run(timeout=30)
    assert not app.exception
    # Hidden receipt attributes deliberately carry identities for provenance.
    visible = "\n".join(item.value for item in app.markdown if 'style="display:none"' not in item.value
        and "<span hidden" not in item.value)
    # New ordinary reports link to exact frozen versions. Exclude only the
    # routing attributes. Keep the actual anchor text and accessible labels.
    visible = re.sub(r' (?:data-hz-report-id|href)="[^"]*"', "", visible)
    assert all(value not in visible for value in internal)


def test_legacy_signed_markdown_and_download_bytes_are_never_rewritten(tmp_path):
    with closing(Repository(tmp_path / "legacy.sqlite3")) as repo:
        TrainingService(repo)
        old = {"report_id": "legacy-original", "version": "legacy-format", "period": "week"}
        body = "# 原历史正文\n事实快照 `old-fact-identity`；正常 DOI 10.1000/182\n30 kg、9 次、RIR 2\n"
        repo.conn.execute("INSERT INTO joint_period_report VALUES(?,?,?,?,?)",
            (old["report_id"], "local", "2026-11-01", json.dumps(old), body))
        repo.conn.commit()
        before = tuple(repo.one("SELECT payload_json,markdown FROM joint_period_report WHERE report_id=?", (old["report_id"],)))
        assert load_report(repo, old["report_id"])["markdown"].encode() == body.encode()
        assert tuple(repo.one("SELECT payload_json,markdown FROM joint_period_report WHERE report_id=?", (old["report_id"],))) == before


def test_apparatus_basis_unknown_and_same_day_second_session_keep_actual_rows(tmp_path):
    from healthzip.workflows.report_reading import strength_groups

    path = tmp_path / "conditions.sqlite3"
    original_sets(path, variants=True)
    with closing(Repository(path)) as repo:
        report = create_report(repo, {"cutoff_time": "2026-11-29T23:00:00+08:00", "timezone": "Asia/Shanghai"},
            period="week", knowledge_root=tmp_path / "missing", include_details=True)
        groups = strength_groups(report["multi_period"]["strength"])
        assert len(groups) == 5  # unknown conditions from different sessions stay separate
        for items in groups:
            assert len({(item["condition_key"], item["load_basis"], item["load"], item["set_type"]) for item in items}) == 1
            if not items[0]["condition_known"]:
                assert len(items) == 1
        body = report["markdown"].split("## 力量训练怎样变化", 1)[1].split("## 身体状态怎样变化", 1)[0]
        assert body.count("| 原组位 |") == 5
        assert "合计外重 30 kg" in body and "单边片重 30 kg" in body
        assert "2026-11-28 18:00" in body and "2026-11-28 20:00" in body
        assert body.count("| 原第 ") == 18  # six original groups, six second-session groups, six independent conditions
        assert "未填" in body and "未确认" in body


def test_duplicate_same_condition_instances_are_not_presented_as_paired_sets(tmp_path):
    from healthzip.workflows.report_reading import strength_groups

    path = tmp_path / "duplicate.sqlite3"
    original_sets(path)
    with closing(Repository(path)) as repo:
        service = TrainingService(repo)
        at = datetime.fromisoformat("2026-11-28T20:00:00+08:00")
        with patch("healthzip.training.service.timestamp", lambda value=None: timestamp(value or (at + timedelta(hours=1)).isoformat())):
            session = service.start_session("重复实例", started_at=at.isoformat())
            for index in range(2):
                instance = service.add_exercise(session["id"], EXERCISE, CONDITION)
                start = at + timedelta(minutes=index * 3)
                service.add_set(instance["id"], {"completion_state": "completed", "set_type": "work",
                    "load_value": 30, "load_unit": "kg", "reps": 5 + index, "rir": 2,
                    "started_at": start.isoformat(), "ended_at": (start + timedelta(seconds=30)).isoformat()})
            service.end_session(session["id"], ended_at=(at + timedelta(minutes=30)).isoformat())
        report = create_report(repo, {"cutoff_time": "2026-11-29T23:00:00+08:00", "timezone": "Asia/Shanghai"},
            period="week", knowledge_root=tmp_path / "missing", include_details=True)
        groups = strength_groups(report["multi_period"]["strength"])
        duplicate = next(item for item in report["multi_period"]["strength"] if item["position"] == 1)
        assert any(not point["comparison_eligible"] for point in duplicate["points"])
        assert next(items for items in groups if duplicate in items) == [duplicate]
        body = report["markdown"]
        assert "同场相同组位有重复实例，未自动选配" in body
        assert "| 5 | 2 |" in body and "| 6 | 2 |" in body


def test_question_generation_keeps_normal_doi_and_numbers_without_snapshot_metadata():
    from healthzip.workflows.period_report import render_question_report

    report = {"period": "week", "version": "internal-format-value", "analysis_run_id": "internal-fact-value",
        "current": {"window_start": "2026-11-23T00:00:00+08:00", "cutoff_time": "2026-11-29T23:00:00+08:00",
            "timezone": "Asia/Shanghai", "strength_tasks": []},
        "questions": [{"id": "W4", "title": "可核对说明", "report_status": "available",
            "observation": "30 kg、10 次，反例仍为 10 次；个人因果未知。", "steps": [], "rows": [],
            "evidence": {"items": [{"claim_id": "private-claim-identity", "version": "private-claim-version",
                "statement": "正常文献定位保留。", "limitations": ["不能推断个人因果。"],
                "citations": [{"source_id": "source", "version": "1", "title": "公开文献",
                    "url": "https://doi.org/10.1007/s40279-022-01706-y", "section": "Table 5"}]}]}}]}
    body = render_question_report(None, report, runs=[])
    assert "10.1007/s40279-022-01706-y" in body and "Table 5" in body
    assert "30 kg" in body and "反例仍为 10 次" in body and "个人因果未知" in body
    for internal in ("internal-format-value", "internal-fact-value", "private-claim-identity", "private-claim-version"):
        assert internal not in body
