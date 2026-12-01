"""Stored day summaries and shared limitations retain their real scope."""
import json
from contextlib import closing

import pytest
from streamlit.testing.v1 import AppTest

from healthzip.db.repository import Repository
from healthzip.ui.review_page import body_point_records_label, frozen_body_point_details
from healthzip.workflows.period_report import create_report
from healthzip.workflows.report_objects import read_multi_period
from tests.product_refresh_fixture import make_trajectory


def legacy_day(*, references=False, observations=False):
    point = {"date": "2026-11-17", "value": 62, "n": 4}
    if references:
        point["record_refs"] = ["health_sample:old-1", "health_sample:old-2"]
    if observations:
        point["observations"] = [{"source_record_id": "health_sample:old-1", "value": 60,
            "unit": "count/min"}, {"source_record_id": "health_sample:old-2", "value": 64,
            "unit": "count/min"}]
    series = {"series_id": "stored-rhr-day", "title": "日静息心率", "kind": "daily",
        "metric": "resting_heart_rate_bpm", "unit": "bpm", "points": [point]}
    return {"body": [series]}, series


@pytest.mark.parametrize("references", [False, True])
def test_old_summary_count_is_not_an_original_sample_count(references):
    multi, series = legacy_day(references=references)
    detail = frozen_body_point_details(multi, series, 0)
    assert detail["point"]["value"] == 62 and detail["point"]["n"] == 4
    assert detail["observations"] == []
    label = body_point_records_label(detail)
    assert "已保存计数 n=4" in label
    assert "原样本未保存" in label
    assert ("2 条引用" in label) is references
    assert "4 条原观测" not in label


def test_actual_saved_samples_keep_their_values_and_identities():
    multi, series = legacy_day(references=True, observations=True)
    detail = frozen_body_point_details(multi, series, 0)
    assert [row["value"] for row in detail["observations"]] == [60, 64]
    assert detail["record_refs"] == ["health_sample:old-1", "health_sample:old-2"]
    assert "2 条原观测或记录事件" in body_point_records_label(detail)


def test_legacy_day_page_names_the_saved_summary_and_preserves_old_bytes(tmp_path):
    path = tmp_path / "legacy-day.sqlite3"
    multi, series = legacy_day()
    payload = {"report_id": "old-day-report", "period": "week", "version": "joint-period-report-4.0.0",
        "multi_period": multi, "reading_view": {"version": "report-reading-view-3", "multi_period": multi}}
    encoded = json.dumps(payload, ensure_ascii=False)
    body = "# 旧复盘\n\n## 本期主要发现\n\n日静息心率62 bpm。原下载字节保留。"
    with closing(Repository(path)) as repo:
        from healthzip.training.service import TrainingService
        TrainingService(repo)
        repo.conn.execute("INSERT INTO joint_period_report VALUES(?,?,?,?,?)",
            ("old-day-report", "local", "2026-11-20T18:05:00+08:00", encoded, body))
        repo.conn.commit()
    # A server selection event exercises the same page branch; the real browser
    # acceptance additionally uses the actual marker and ordinary saved report.
    script = ("import streamlit as st\nfrom unittest.mock import patch\n"
        "from healthzip.db.repository import Repository\n"
        "from healthzip.workflows.period_report import load_report\n"
        "from healthzip.ui.review_page import _render_readable_report\n"
        "original_plot=st.plotly_chart\n"
        "def select_plot(*args,**kwargs):\n original_plot(*args,**kwargs)\n return {'selection':{'points':[{'point_index':0,'curve_number':0}]}}\n"
        f"repo=Repository({str(path)!r})\nreport=load_report(repo,'old-day-report')\n"
        "with patch.object(st,'plotly_chart',side_effect=select_plot):\n _render_readable_report(report,'old-day',repo=repo)\nrepo.close()\n")
    app = AppTest.from_string(script).run(timeout=60)
    assert not app.exception
    visible = "\n".join(item.value for item in [*app.caption, *app.markdown])
    assert "冻结日代表值" in visible
    assert "已保存计数 n=4" in visible and "原样本未保存" in visible
    assert "62.0 bpm" in visible
    assert "本报告冻结保存的身体原记录" not in visible
    with closing(Repository(path)) as repo:
        assert tuple(repo.one("SELECT payload_json,markdown FROM joint_period_report WHERE report_id='old-day-report'")) == (encoded, body)


def test_common_sleep_limits_print_once_without_merging_original_positions_or_windows(tmp_path):
    path = tmp_path / "no-sleep.sqlite3"
    fields = make_trajectory(path, [9, 10], extra_sets=True)
    with closing(Repository(path)) as repo:
        report = create_report(repo, {key: fields[key] for key in ("cutoff_time", "timezone")},
            period="week", knowledge_root=tmp_path / "missing")
        multi = read_multi_period(repo, report)
    common = multi["sleep_strength"]["value"]["groups"][0]["limitations"]
    assert common
    section = report["markdown"].split("## 共同观察与反例", 1)[1].split("## 下期关注", 1)[0]
    for limitation in common:
        assert section.count(limitation) == 1, (limitation, section.count(limitation))
    for key, count in (("sleep_strength_current", 1), ("sleep_strength", 2)):
        groups = multi[key]["value"]["groups"]
        assert len(groups) == 3
        assert {group["position"] for group in groups} == {1, 2, 3}
        assert all(group["candidate_session_count"] == count and group["paired_session_count"] == 0 for group in groups)
        assert all(group["summary"] in section for group in groups)
    assert len(multi["raw_training_records"]) == 6


def test_position_specific_limit_and_counterexample_survive_shared_presentation(tmp_path):
    from unittest.mock import patch

    from healthzip.training.service import TrainingService
    from tests.sleep_strength_fixture import make_sleep_strength

    path = tmp_path / "unique-limit.sqlite3"
    fields = make_sleep_strength(path, extra_sets=True)
    with closing(Repository(path)) as repo:
        service = TrainingService(repo)
        actual = service.get_set(fields["sets"][13])  # Nov 17, original position 2.
        with patch("healthzip.training.service.timestamp", return_value="2026-11-21T20:00:00+08:00"):
            service.edit_set(actual["set_uuid"], {"rir": None}, base_revision=actual["revision"])
        report = create_report(repo, {key: fields[key] for key in ("cutoff_time", "timezone")},
            period="week", knowledge_root=tmp_path / "missing")
        multi = read_multi_period(repo, report)
    section = report["markdown"].split("## 共同观察与反例", 1)[1].split("## 下期关注", 1)[0]
    unique = "RIR 缺失或只有边界时保留原协议，不能认定努力相同。"
    assert section.count(unique) == 1
    line, = [line for line in section.splitlines() if unique in line]
    assert "本期睡眠与同条件次数：原第 2 组" in line
    assert "显示范围内的睡眠与同条件次数：原第 2 组" in line
    assert "原第 1 组" not in line and "原第 3 组" not in line
    assert "2026-11-17 睡眠相对较短（355 分钟），仍完成 10 次" in section
    for key, count in (("sleep_strength_current", 2), ("sleep_strength", 6)):
        groups = multi[key]["value"]["groups"]
        assert len(groups) == 3
        assert all(group["candidate_session_count"] == count and group["paired_session_count"] == count
            and group["summary"] in section for group in groups)
        assert [unique in group["limitations"] for group in sorted(groups, key=lambda group: group["position"])] == [False, True, False]
    assert len(multi["raw_training_records"]) == 18
