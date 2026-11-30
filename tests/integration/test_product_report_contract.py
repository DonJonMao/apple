"""Action-free fixed reports retain their actual facts and historical identities."""
import json
from contextlib import closing

import pytest
from streamlit.testing.v1 import AppTest

from healthzip.db.repository import Repository
from healthzip.workflows.period_report import REPORT_SECTIONS, create_report, load_report
from healthzip.workflows.report_objects import audit_bundle, read_multi_period, reconstruct_report
from tests.integration.test_report_repair_contract import CUTOFF, independent_records


def test_new_report_has_five_sections_without_actions_and_frozen_raw_revisions(tmp_path, monkeypatch):
    import healthzip.workflows.actions as actions

    with closing(Repository(tmp_path / "synthetic.sqlite3")) as repo:
        independent_records(repo)
        # Existing history remains untouched and is never needed to generate.
        repo.conn.execute("INSERT INTO review_action(action_id,user_id,question_id,selected_at,review_due,action_text,baseline_json,source_filter_json) VALUES(?,?,?,?,?,?,?,?)",
            ("old", "local", "W4", CUTOFF, CUTOFF, "历史行动原文", '{"original":"old"}', "[]"))
        repo.conn.commit()
        history = tuple(repo.one("SELECT * FROM review_action WHERE action_id='old'"))
        def forbidden(*args, **kwargs):
            raise AssertionError("default report loaded action history")
        monkeypatch.setattr(actions, "list_actions", forbidden)
        monkeypatch.setattr(actions, "followup", forbidden)
        report = create_report(repo, {"cutoff_time": CUTOFF, "timezone": "Asia/Shanghai"},
            period="week", knowledge_root=tmp_path / "missing")
        assert [line[3:] for line in report["markdown"].splitlines() if line.startswith("## ")] == list(REPORT_SECTIONS)
        assert "上次行动观察" not in report["markdown"]
        assert "历史行动原文" not in report["markdown"]
        assert report["workflow_run_ids"] == report["historical_run_ids"] == []
        assert all(not q.get("action_reviews") for q in report["questions"])
        assert "raw_body_records" not in report["multi_period"]
        assert "raw_training_records" not in report["multi_period"]
        detail = read_multi_period(repo, report)
        assert detail["raw_body_records"]
        assert detail["window"]["display_count"] == 8
        assert report["reading_view"]["multi_period"]["findings"] == detail["findings"]
        assert all(finding in report["markdown"] for finding in detail["findings"])
        full = load_report(repo, report["report_id"], include_details=True)
        assert full["multi_period"] == detail
        exported = json.loads(json.dumps(audit_bundle(repo, report["report_id"])))
        assert reconstruct_report(exported) == full
        repo.conn.execute("DELETE FROM source_revision")
        repo.conn.commit()
        assert load_report(repo, report["report_id"]) == report
        assert read_multi_period(repo, report) == detail
        assert tuple(repo.one("SELECT * FROM review_action WHERE action_id='old'")) == history


def test_display_and_comparison_version_are_frozen_cache_inputs(tmp_path, monkeypatch):
    from healthzip.workflows import multi_period

    with closing(Repository(tmp_path / "synthetic.sqlite3")) as repo:
        independent_records(repo)
        args = {"cutoff_time": CUTOFF, "timezone": "Asia/Shanghai"}
        options = {"period": "month", "knowledge_root": tmp_path / "missing"}
        first = create_report(repo, args, **options)
        again = create_report(repo, args, **options)
        short = create_report(repo, args, display_count=3, **options)
        assert first["multi_period"]["window"]["display_count"] == 6
        assert short["multi_period"]["window"]["display_count"] == 3
        assert first["report_id"] != again["report_id"]
        assert first["content_signature"] == again["content_signature"]
        assert short["content_signature"] != first["content_signature"]
        monkeypatch.setattr(multi_period, "VERSION", "synthetic-changed-comparison")
        revised = create_report(repo, args, **options)
        assert revised["multi_period"]["version"] == "synthetic-changed-comparison"
        assert revised["content_signature"] != first["content_signature"]
        assert load_report(repo, first["report_id"]) == first
        with pytest.raises(ValueError, match="report_display_count_out_of_range"):
            create_report(repo, args, display_count=True, **options)


def test_default_review_and_question_surfaces_do_not_offer_manual_actions(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    path = tmp_path / "empty.sqlite3"
    with closing(Repository(path)):
        pass
    for page in ("overview", "review_page", "question_page"):
        function = {"overview": "render_overview", "review_page": "render_review", "question_page": "render_questions"}[page]
        script = ("from healthzip.db.repository import Repository\n"
            f"from healthzip.ui.{page} import {function}\n"
            f"repo=Repository({str(path)!r})\n"
            f"{function}(repo, timezone_name='Asia/Shanghai')\nrepo.close()\n")
        app = AppTest.from_string(script).run(timeout=30)
        assert not app.exception
        labels = [button.label for button in app.button]
        assert not any(label in {"保存这项行动", "保存执行与复评", "查看执行与后续观察"} for label in labels)
        if page == "review_page":
            assert "行动复评" not in app.radio(key="review_section").options
            assert app.number_input(key="report_display_count:week").value == 8
            app.radio(key="review_period").set_value("本月").run(timeout=30)
            assert not app.exception
            assert app.number_input(key="report_display_count:month").value == 6
            app.button(key="open_legacy_actions").click().run(timeout=30)
            assert not app.exception
            assert any(button.label == "返回周月复盘" for button in app.button)
            assert not any(button.label == "保存执行与复评" for button in app.button)
            app.button(key="close_legacy_action").click().run(timeout=30)
            assert not app.exception
            assert app.radio(key="review_section").value == "周月复盘"


def test_period_and_longer_history_render_separate_actual_pair_counts():
    script = '''from healthzip.analytics.body_questions import sleep_sdnn_associations
from tests.science.test_repair_association_training import association_inputs
from healthzip.ui.question_page import _association
episodes, points = association_inputs(3, n=28)
key = next(iter(points))
history = sleep_sdnn_associations(episodes, points, timezone_name="Asia/Shanghai")
period = sleep_sdnn_associations(episodes[-7:], {key: points[key][-7:]}, timezone_name="Asia/Shanghai")
period["exploratory_history"] = {**history, "label": "近 8 周、实际 28 个配对日", "scope": {"start": "2024-02-03", "end": "2024-03-02"}}
_association(period)
'''
    app = AppTest.from_string(script).run(timeout=30)
    assert not app.exception
    plots = [json.loads(chart.proto.spec)["data"][0] for chart in app.get("plotly_chart")]
    assert len(plots) == 2
    assert len(plots[0]["x"]) == 7
    assert len(plots[1]["x"]) == 28
    assert plots[0]["text"] == plots[1]["text"][-7:]
    assert any("7 个配对日期" in caption.value for caption in app.caption)
    assert any("28 个配对日期" in caption.value for caption in app.caption)


def test_unknown_pairing_conditions_still_render_true_sdnn_values():
    script = '''from healthzip.ui.question_page import _association
_association({"groups": [], "reason": "设备条件未知", "unmatched": [{"date": "2024-03-01", "reason": "条件未知", "value": 41.5, "source_record_id": "synthetic:1"}],
    "raw_sdnn_observations": [{"date": "2024-03-01", "value": 41.5, "source": "合成甲", "device": None, "end": "2024-03-01T08:00:00+08:00", "source_record_id": "synthetic:1"},
        {"date": "2024-03-02", "value": 39.25, "source": "合成甲", "device": None, "end": "2024-03-02T08:00:00+08:00", "source_record_id": "synthetic:2"}]})
'''
    app = AppTest.from_string(script).run(timeout=30)
    assert not app.exception
    trace = json.loads(app.get("plotly_chart")[0].proto.spec)["data"][0]
    assert trace["y"] == [41.5, 39.25]
    assert trace["x"] == ["2024-03-01T08:00:00+08:00", "2024-03-02T08:00:00+08:00"]
    assert any("设备条件未知" in caption.value for caption in app.caption)


@pytest.mark.parametrize("selection", [{}, {"selection": {"points": []}},
    {"selection": {"points": [{"point_index": -1}]}},
    {"selection": {"points": [{"point_index": 8}]}},
    {"selection": {"points": [{"point_index": True}]}},
    {"selection": {"points": [{"point_index": 0, "curve_number": 1}]}},
    {"selection": {"points": [{"point_index": 0}, {"point_index": 1}]}}])
def test_invalid_or_ambiguous_chart_selection_never_opens_another_session(selection):
    from healthzip.ui.review_page import selected_training_point
    series = {"points": [{"date": "2026-11-03", "value": None, "session_id": 99},
        {"date": "2026-11-04", "value": 10, "session_id": 7}]}
    assert selected_training_point(series, selection) is None


def test_selection_uses_server_point_and_all_frozen_groups_not_client_or_current_rows(tmp_path):
    from healthzip.ui.review_page import frozen_session_sets, selected_training_point
    from tests.product_refresh_fixture import make_trajectory

    database = tmp_path / "synthetic.sqlite3"
    fixture = make_trajectory(database)
    with closing(Repository(database)) as repo:
        report = create_report(repo, {"cutoff_time": fixture["cutoff_time"], "timezone": fixture["timezone"]},
            period="week", knowledge_root=tmp_path / "missing")
        series = report["reading_view"]["multi_period"]["strength"][0]
        point = selected_training_point(series, {"selection": {"points": [{"point_index": 0,
            "curve_number": 0, "session_id": 9999, "x": "forged", "y": 999}]}})
        assert point == series["points"][0]
        multi = read_multi_period(repo, report)
        rows = frozen_session_sets(multi, point)
        assert len(rows) == 3
        assert [row["reps"] for row in rows] == [5, 4, 3]
        from healthzip.training.service import TrainingService
        TrainingService(repo).edit_set(rows[0]["set_uuid"], {"reps": 999},
            base_revision=rows[0]["revision"], event_id="synthetic-later-correction")
        frozen = read_multi_period(repo, load_report(repo, report["report_id"]))
        assert frozen_session_sets(frozen, point) == rows
        assert [row["reps"] for row in frozen_session_sets(frozen, point)] == [5, 4, 3]


def test_selected_frozen_group_times_use_the_report_timezone():
    script = '''from healthzip.ui.review_page import _render_selected_training_sets
_render_selected_training_sets({"session_id": 7, "date": "2026-11-03", "timezone": "America/New_York"},
    [{"set_uuid": "synthetic-1", "exercise_name": "合成卧推", "set_number": 1,
      "load_value": 30, "load_unit": "kg", "reps": 10, "rir": 2, "completion_state": "completed",
      "ended_at": "2026-11-03T13:00:00+00:00"}], "synthetic-report")
'''
    app = AppTest.from_string(script).run(timeout=30)
    assert not app.exception
    assert any("2026-11-03 08:00" in text.value for text in app.caption)
    assert not any("2026-11-03 21:00" in text.value for text in app.caption)


def test_empty_native_redraw_reuses_only_the_validated_original_point_index():
    from streamlit.elements.plotly_chart import PlotlySelectionState, PlotlyState

    from healthzip.ui.review_page import selected_training_point, training_point_at_index

    series = {"points": [{"date": "2026-11-03", "value": None, "session_id": 99},
        {"date": "2026-11-04", "value": 10, "session_id": 7}]}
    native = PlotlyState({"selection": PlotlySelectionState({"points": [{"curve_number": 0, "point_index": 0}]})})
    point = selected_training_point(series, native)
    assert point["session_id"] == 7
    remembered = [p for p in series["points"] if p["value"] is not None].index(point)
    empty = PlotlyState({"selection": PlotlySelectionState({"points": []})})
    assert selected_training_point(series, empty) is None
    assert training_point_at_index(series, remembered) == point
    assert training_point_at_index(series, None) is None
    assert training_point_at_index(series, True) is None
    assert training_point_at_index(series, 999) is None


@pytest.mark.parametrize("period_label,period,count", [("本周", "week", 6), ("本月", "month", 4)])
def test_custom_report_display_range_survives_real_page_navigation(tmp_path, monkeypatch, period_label, period, count):
    from pathlib import Path

    root = Path(__file__).resolve().parents[2]
    monkeypatch.chdir(tmp_path)
    database = tmp_path / "synthetic.sqlite3"
    Repository(database).close()
    script = ("import runpy\nimport streamlit as st\n"
        f"st.session_state.setdefault('database_path',{str(database)!r})\n"
        "st.session_state.setdefault('main_workspace','复盘')\n"
        f"runpy.run_path({str(root / 'app.py')!r},run_name='__main__')\n")
    app = AppTest.from_string(script).run(timeout=30)
    assert not app.exception
    if period_label != "本周":
        app.radio(key="review_period").set_value(period_label).run(timeout=30)
    app.number_input(key="report_display_count:" + period).set_value(count).run(timeout=30)
    assert not app.exception
    assert app.number_input(key="report_display_count:" + period).value == count
    app.radio(key="main_workspace").set_value("总览").run(timeout=30)
    assert not app.exception
    app.radio(key="main_workspace").set_value("复盘").run(timeout=30)
    assert not app.exception
    assert app.radio(key="review_period").value == period_label
    assert app.number_input(key="report_display_count:" + period).value == count
