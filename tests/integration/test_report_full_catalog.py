"""Full frozen trajectory selection and real storage-to-plot gap regression."""
import json
from contextlib import closing
from copy import deepcopy

from streamlit.testing.v1 import AppTest

from healthzip.db.repository import Repository
from healthzip.ui.review_page import report_line_points
from healthzip.workflows.period_report import create_report, load_report
from healthzip.workflows.report_objects import read_multi_period, read_series_directory
from tests.report_catalog_fixture import make_catalog


def make_report(tmp_path):
    path = tmp_path / "catalog.sqlite3"
    fields = make_catalog(path)
    with closing(Repository(path)) as repo:
        report = create_report(repo, {key: fields[key] for key in ("cutoff_time", "timezone")}, period="week", display_count=3,
            knowledge_root=tmp_path / "missing")
    return path, fields, report


def script(path, report_id):
    return ("from healthzip.db.repository import Repository\n"
        "from healthzip.workflows.period_report import load_report\n"
        "from healthzip.ui.review_page import _render_readable_report\n"
        f"repo=Repository({str(path)!r})\n"
        f"report=load_report(repo,{report_id!r})\n"
        "_render_readable_report(report,'catalog',repo=repo)\nrepo.close()\n")


def test_frozen_compact_reading_retains_actual_missing_week(tmp_path):
    path, _, report = make_report(tmp_path)
    series = report["reading_view"]["multi_period"]["strength"][0]
    assert [point["value"] for point in report_line_points(series)] == [10, None, 10]
    app = AppTest.from_string(script(path, report["report_id"])).run(timeout=60)
    assert not app.exception
    traces = json.loads(app.get("plotly_chart")[0].proto.spec)["data"]
    assert traces[0]["y"] == [10, 10]
    assert traces[1]["y"] == [10, None, 10]


def test_ordinary_page_offers_full_catalog_beyond_twelve_per_kind(tmp_path):
    path, fields, report = make_report(tmp_path)
    with closing(Repository(path)) as repo:
        frozen = read_multi_period(repo, report)
    assert len(frozen["strength"]) == len(frozen["body"]) == 17
    app = AppTest.from_string(script(path, report["report_id"])).run(timeout=60)
    assert not app.exception
    scope = next((radio for radio in app.radio if "全部轨迹" in radio.options), None)
    assert scope is not None, "ordinary chart has no complete frozen catalog entrance"
    scope.set_value("全部轨迹").run(timeout=60)
    for kind, label, expected in (("力量", "轨迹动作17", 10), ("身体", "合成身体17", 67)):
        app.selectbox(key="multi_period_kind:catalog").set_value(kind).run(timeout=60)
        menu = app.selectbox(key="multi_period_chart:catalog:all:" + kind)
        assert len(menu.options) == 17
        option = next(index for index, value in enumerate(menu.options) if label in value)
        menu.set_value(option).run(timeout=60)
        assert not app.exception
        trace = json.loads(app.get("plotly_chart")[0].proto.spec)["data"][0]
        assert trace["y"] == [expected, expected]
        assert trace["x"] == ["2026-11-03", "2026-11-17"]
    assert fields["expected"]["strength"]["轨迹动作17"][-1]["reps"] == 10


def test_default_and_refresh_read_only_small_projection_then_catalog_members(tmp_path, monkeypatch):
    from healthzip.workflows import report_objects
    path, _, report = make_report(tmp_path)
    actual = report_objects.read_object
    reads = []
    with closing(Repository(path)) as repo:
        kinds = {row[0]: row[1] for row in repo.conn.execute("SELECT object_id,kind FROM report_content_object")}

    def counted(repo, reference, **kwargs):
        reads.append(kinds[reference["$frozen_object"]])
        return actual(repo, reference, **kwargs)

    monkeypatch.setattr(report_objects, "read_object", counted)
    app = AppTest.from_string(script(path, report["report_id"])).run(timeout=60)
    app.run(timeout=60)
    assert not app.exception
    assert "report-multi-period" not in reads
    assert "report-series-directory" not in reads
    assert "report-series-reading" not in reads
    app.radio(key="multi_period_scope:catalog").set_value("全部轨迹").run(timeout=60)
    assert "report-series-directory" in reads and "report-series-reading" in reads
    assert "report-multi-period" not in reads
    app.text_input(key="multi_period_search:catalog").set_value("轨迹动作17").run(timeout=60)
    assert len(app.selectbox(key="multi_period_chart:catalog:all:力量").options) == 1
    assert "report-multi-period" not in reads


def test_legacy_full_reference_and_partial_inline_report_keep_actual_saved_scope(tmp_path, monkeypatch):
    from healthzip.workflows import report_objects
    path, _, report = make_report(tmp_path)
    with closing(Repository(path)) as repo:
        for complete in (True, False):
            old = deepcopy(report)
            old.pop("multi_period_directory_ref")
            old.pop("markdown")
            if not complete:
                old.pop("multi_period_details_ref")
            old["report_id"] = "legacy-full" if complete else "legacy-partial"
            old["version"] = "joint-period-report-4.3.0"
            original = json.dumps(old, ensure_ascii=False)
            markdown = "旧正文 原字节 60 bpm 与 DOI 10.1000/182"
            repo.conn.execute("INSERT INTO joint_period_report VALUES(?,?,?,?,?)",
                (old["report_id"], "local", "2026-11-22T23:00:00+08:00", original, markdown))
            repo.conn.commit()
            loaded = load_report(repo, old["report_id"])
            reads = []
            actual = report_objects.read_multi_period
            with monkeypatch.context() as scoped:
                def counted(*args):
                    reads.append(True)
                    return actual(*args)
                scoped.setattr(report_objects, "read_multi_period", counted)
                app = AppTest.from_string(script(path, old["report_id"])).run(timeout=60)
                app.run(timeout=60)
                assert not app.exception
                assert reads == []
            directory = read_series_directory(repo, loaded)
            assert len(directory["entries"]) == (34 if complete else 24)
            assert "当前数据库" in directory["limitation"]
            app.radio(key="multi_period_scope:catalog").set_value("全部轨迹").run(timeout=60)
            app.selectbox(key="multi_period_kind:catalog").set_value("身体").run(timeout=60)
            menu = app.selectbox(key="multi_period_chart:catalog:all:身体")
            assert len(menu.options) == (17 if complete else 12)
            menu.set_value(len(menu.options) - 1).run(timeout=60)
            assert not app.exception
            trace = json.loads(app.get("plotly_chart")[0].proto.spec)["data"][0]
            assert trace["x"] == ["2026-11-03", "2026-11-17"]
            assert trace["y"] == ([67, 67] if complete else [62, 62])
            assert tuple(repo.one("SELECT payload_json,markdown FROM joint_period_report WHERE report_id=?",
                (old["report_id"],))) == (original, markdown)


def test_sleep_chart_hover_preserves_imported_partial_main_semantics(tmp_path):
    from tests.repair_sleep_strength_fixture import make_goal_fixture
    path = tmp_path / "sleep-hover.sqlite3"
    fields = make_goal_fixture(path, complete=False)
    with closing(Repository(path)) as repo:
        report = create_report(repo, fields, period="week", knowledge_root=tmp_path / "missing")
    series = next(item for item in report["multi_period"]["body"] if item["metric"] == "sleep_stage")
    partial = next(point for point in series["points"] if point["date"] == "2026-11-17")
    assert partial["sleep_observation_text"] == "该次主睡眠记录到 355 分钟，整夜时长未知"
    app = AppTest.from_string(script(path, report["report_id"])).run(timeout=60)
    menu = app.selectbox(key="multi_period_chart:catalog")
    index = next(i for i, label in enumerate(menu.options) if "已记录睡眠" in label or "睡眠事件" in label)
    menu.set_value(index).run(timeout=60)
    assert not app.exception
    trace = json.loads(app.get("plotly_chart")[0].proto.spec)["data"][0]
    assert "该次主睡眠记录到 355 分钟，整夜时长未知" in trace["customdata"]
    assert "%{customdata}" in trace["hovertemplate"]


def test_old_sleep_hover_missing_completeness_stays_unknown():
    from healthzip.workflows.report_objects import compact_multi_period
    old = {"body": [{"series_id": "historical-sleep", "metric": "sleep_stage", "kind": "sleep",
        "points": [{"date": "2026-11-17", "value": 355,
            "observations": [{"classification": "main", "value": 355}]}],
        "periods": [{"daily_points": [{"date": "2026-11-17", "value": 355, "n": 1}]}]}]}
    point, = compact_multi_period(old)["body"][0]["points"]
    assert point["sleep_observation_text"] == "该次主睡眠记录到 355 分钟，整夜时长未知（完整性未知）"
