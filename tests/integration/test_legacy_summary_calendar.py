"""Old chart previews reuse their frozen calendar without restoring raw data."""
import json
from contextlib import closing
from copy import deepcopy

import pytest
from streamlit.testing.v1 import AppTest

from healthzip.db.repository import Repository
from healthzip.workflows.period_report import create_report
from healthzip.workflows.report_objects import save_object
from tests.integration.test_report_full_catalog import script
from tests.report_catalog_fixture import make_catalog


def legacy_report(tmp_path, *, complete, cutoff):
    path = tmp_path / "old-calendar.sqlite3"
    fields = make_catalog(path)
    with closing(Repository(path)) as repo:
        fresh = create_report(repo, {"cutoff_time": cutoff, "timezone": fields["timezone"]},
            period="week", display_count=3, knowledge_root=tmp_path / "missing")
        manifest = json.loads(repo.one("SELECT payload_json FROM joint_period_report WHERE report_id=?", (fresh["report_id"],))[0])
        old = deepcopy(fresh)
        old.pop("multi_period_directory_ref")
        if not complete:
            old.pop("multi_period_details_ref")
        # This is the actual old compact shape: the report's calendar was
        # retained while each original-position strength preview lost periods.
        for multi in (old["multi_period"], old["reading_view"]["multi_period"]):
            for series in multi["strength"]:
                series.pop("periods", None)
        old["version"] = "joint-period-report-4.3.0"
        old["report_id"] = "old-complete" if complete else "old-partial"
        if complete:
            manifest.update(report_id=old["report_id"], version=old["version"],
                reading_ref=save_object(repo, "report-reading-view", {k: v for k, v in old.items() if k != "markdown"})["$frozen_object"])
            payload = json.dumps(manifest, ensure_ascii=False)
        else:
            payload = json.dumps({k: v for k, v in old.items() if k != "markdown"}, ensure_ascii=False)
        body = old["markdown"]
        repo.conn.execute("INSERT INTO joint_period_report VALUES(?,?,?,?,?)",
            (old["report_id"], "local", "2026-11-22", payload, body))
        repo.conn.commit()
        return path, old["report_id"], (payload, body)


@pytest.mark.parametrize("complete", [True, False])
@pytest.mark.parametrize("cutoff", ["2026-11-22T23:00:00+08:00", "2026-11-17T23:00:00+08:00"])
def test_old_summary_and_all_views_break_only_the_actual_missing_week(tmp_path, monkeypatch, complete, cutoff):
    from healthzip.workflows import report_objects

    path, identity, original = legacy_report(tmp_path, complete=complete, cutoff=cutoff)
    read = report_objects.read_object
    reads = []
    def counted(repo, reference, **kwargs):
        reads.append(repo.one("SELECT kind FROM report_content_object WHERE object_id=?", (reference["$frozen_object"],))[0])
        return read(repo, reference, **kwargs)
    monkeypatch.setattr(report_objects, "read_object", counted)
    app = AppTest.from_string(script(path, identity)).run(timeout=60)
    app.run(timeout=60)
    assert not app.exception
    assert "report-multi-period" not in reads
    traces = json.loads(app.get("plotly_chart")[0].proto.spec)["data"]
    assert traces[0]["y"] == [10, 10]
    assert traces[1]["y"] == [10, None, 10]
    assert traces[1]["x"] == ["2026-11-03", "2026-11-09", "2026-11-17"]
    app.radio(key="multi_period_scope:catalog").set_value("全部轨迹").run(timeout=60)
    assert not app.exception
    traces = json.loads(app.get("plotly_chart")[0].proto.spec)["data"]
    assert traces[0]["y"] == [10, 10]
    assert traces[1]["y"] == [10, None, 10]
    if not complete:
        assert "report-multi-period" not in reads
    with closing(Repository(path)) as repo:
        assert tuple(repo.one("SELECT payload_json,markdown FROM joint_period_report WHERE report_id=?", (identity,))) == original


def chart(multi):
    app = AppTest.from_string("from healthzip.ui.review_page import _render_multi_period_chart\n"
        + f"_render_multi_period_chart({multi!r},'calendar-unit')\n").run(timeout=30)
    assert not app.exception
    return json.loads(app.get("plotly_chart")[0].proto.spec)["data"]


CALENDAR = [{"start": "2026-11-02T00:00:00+08:00", "end": "2026-11-09T00:00:00+08:00"},
    {"start": "2026-11-09T00:00:00+08:00", "end": "2026-11-16T00:00:00+08:00"},
    {"start": "2026-11-16T00:00:00+08:00", "end": "2026-11-23T00:00:00+08:00",
        "observed_end": "2026-11-17T23:00:00+08:00"}]
POINTS = [{"date": "2026-11-03", "value": 10}, {"date": "2026-11-17", "value": 10}]


def test_original_series_periods_take_priority_over_calendar_fallback():
    # A stored series may retain a middle-period value even if its inline point
    # preview omits that record. Its explicit frozen period semantics win.
    series = {"series_id": "old-explicit-periods", "exercise": "同条件动作", "points": POINTS,
        "periods": [{**period, "value": 10} for period in CALENDAR]}
    data = chart({"strength": [series], "periods": CALENDAR})
    assert data[1]["y"] == [10, 10]


@pytest.mark.parametrize("kind", ["daily", "estimate"])
def test_body_missing_days_and_estimate_publications_ignore_strength_calendar(kind):
    series = {"series_id": "body-calendar-control", "metric": "resting_heart_rate_bpm",
        "kind": kind, "points": POINTS, "unit": "count/min"}
    data = chart({"body": [series], "periods": CALENDAR})
    assert data[0]["y"] == [10, 10]
    if kind == "estimate":
        assert len(data) == 1
    else:
        assert len(data[1]["y"]) == 15
        assert data[1]["y"] == [10, *([None] * 13), 10]
