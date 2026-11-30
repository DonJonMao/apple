"""Shared real sleep binding and explicit complete/partial-day populations."""
from __future__ import annotations

from contextlib import closing

import pytest
from streamlit.testing.v1 import AppTest

from healthzip.analytics.body_metrics import analyze_body_metric
from healthzip.db.repository import Repository
from healthzip.workflows.multi_period import build_multi_period
from tests.integration.test_multi_period_boundaries import revision
from tests.product_repair_body_fixture import CUTOFF, NIGHT_METRICS, SOURCE, condition_records


@pytest.mark.parametrize("metric", NIGHT_METRICS)
@pytest.mark.parametrize("period", ["week", "month"])
def test_actual_detail_and_report_share_sleep_condition_identity(tmp_path, metric, period):
    with closing(Repository(tmp_path / "synthetic-conditions.sqlite3")) as repo:
        refs = condition_records(repo, metrics=[metric], coverage=False)
        detail = analyze_body_metric(repo, metric, window_start="2026-11-02T00:00:00+08:00",
            window_end=CUTOFF, cutoff_time=CUTOFF, timezone_name="Asia/Shanghai")
        report = build_multi_period(repo, {"cutoff_time": CUTOFF, "timezone": "Asia/Shanghai"}, period=period)
    streams = [s for s in report["body"] if s["metric"] == metric]
    assert len(streams) == 2
    details = detail["value"]["streams"]
    assert {tuple(s["source_identity"]) for s in streams} == {
        (s["source"], s["device"], s["protocol"], s["source_version"]) for s in details}
    for series in streams:
        observations = [o for p in series["points"] for o in p["observations"]]
        matched = bool(observations[0]["sleep_episode_ids"])
        value = NIGHT_METRICS[metric][0 if matched else 1]
        assert all(bool(o["sleep_episode_ids"]) == refs[o["id"]]["inside"] == matched for o in observations)
        assert all(o["value"] == value for o in observations)
        assert [p["value"] for p in series["periods"] if p["value"] is not None] == [value] * (3 if period == "week" else 1)
        if period == "week":
            assert series["comparison"]["difference"] == 0
        counterpart = next(s for s in details if s["protocol"] == series["source_identity"][2])
        assert {o["id"]: o["sleep_episode_ids"] for p in counterpart["points"] for o in p["observations"]} == {o["id"]: o["sleep_episode_ids"] for o in observations}


@pytest.mark.parametrize("period", ["week", "month"])
def test_two_complete_days_and_one_partial_day_are_explicit(tmp_path, period):
    with closing(Repository(tmp_path / "synthetic-partial-day.sqlite3")) as repo:
        condition_records(repo, metrics=["respiratory_rate_bpm"])
        data = build_multi_period(repo, {"cutoff_time": CUTOFF, "timezone": "Asia/Shanghai"}, period=period)
    series = next(s for s in data["body"] if s["metric"] == "resting_heart_rate_bpm")
    assert series["source"] == SOURCE
    assert series["periods"][-1]["value"] == 60.5
    assert len(series["points"]) == 3
    assert series["coverage"]["complete_recorded_days"] == 2
    assert series["coverage"]["partial_recorded_days"] == 1
    assert series["coverage"]["observed_recorded_days"] == 3
    assert [p["complete_day"] for p in series["points"]] == [True, True, False]
    assert "2 个完整记录日用于比较，另有 1 个部分日已有记录" in series["summary"]
    assert "仅覆盖 2 个实际记录日" not in series["summary"]


@pytest.mark.parametrize("metric", NIGHT_METRICS)
@pytest.mark.parametrize("filtered", [False, True])
def test_real_interval_endpoints_awake_gaps_and_conflicting_sources(tmp_path, metric, filtered):
    inside, outside, unit = NIGHT_METRICS[metric]
    sources = [SOURCE] if filtered else []
    with closing(Repository(tmp_path / "synthetic-endpoints.sqlite3")) as repo:
        revision(repo, 1, "sleep_stage", "asleepcore", "2026-11-28T07:00:00+08:00",
            start="2026-11-27T23:00:00+08:00", unit="category", source=SOURCE)
        revision(repo, 2, "sleep_stage", "awake", "2026-11-28T04:00:00+08:00",
            start="2026-11-28T03:00:00+08:00", unit="category", source=SOURCE)
        revision(repo, 3, "sleep_stage", "asleepdeep", "2026-11-28T05:00:00+08:00",
            start="2026-11-28T01:00:00+08:00", unit="category", source="合成另一睡眠来源")
        for identity, at in [(10, "2026-11-27T23:00:00+08:00"),
            (11, "2026-11-28T02:00:00+08:00"), (12, "2026-11-28T03:30:00+08:00"),
            (13, "2026-11-28T07:00:00+08:00")]:
            revision(repo, identity, metric, outside if identity == 13 else inside, at, unit=unit, source=SOURCE)
        repo.conn.commit()
        detail = analyze_body_metric(repo, metric, window_start="2026-11-23T00:00:00+08:00",
            window_end=CUTOFF, cutoff_time=CUTOFF, source_filter=sources)
        report = build_multi_period(repo, {"cutoff_time": CUTOFF, "timezone": "Asia/Shanghai", "source_filter": sources}, period="week")
    detail_observations = {o["id"]: o for s in detail["value"]["streams"] for p in s["points"] for o in p["observations"]}
    report_observations = {o["id"]: o for s in report["body"] if s["metric"] == metric for p in s["points"] for o in p["observations"]}
    assert detail_observations == report_observations
    assert bool(report_observations["health_sample:10"]["sleep_episode_ids"])
    assert len(report_observations["health_sample:11"]["sleep_episode_ids"]) == (1 if filtered else 2)
    assert bool(report_observations["health_sample:12"]["sleep_episode_ids"]) is (not filtered)
    assert report_observations["health_sample:13"]["sleep_episode_ids"] == []
    assert report_observations["health_sample:13"]["sleep_interval_match"]["label"] == "没有匹配到记录的睡眠区间"
    if not filtered:
        episodes = report_observations["health_sample:11"]["sleep_interval_match"]["episodes"]
        assert len({tuple(e["source_identity"]) for e in episodes}) == 2
        assert all(e["source_conflicts"] for e in episodes)
    # Preparation never changes the true raw source revisions retained for audit.
    assert all("sleep_episode_ids" not in r and "sleep_interval_match" not in r for r in report["raw_body_records"])


def test_sleep_correction_and_later_availability_obey_cutoff_and_cache(tmp_path):
    early = "2026-11-29T21:00:00+08:00"
    late = "2026-11-29T23:00:00+08:00"
    with closing(Repository(tmp_path / "synthetic-asof.sqlite3")) as repo:
        revision(repo, 1, "sleep_stage", "asleepcore", "2026-11-28T07:00:00+08:00",
            start="2026-11-27T23:00:00+08:00", unit="category", source=SOURCE)
        revision(repo, 2, "respiratory_rate_bpm", 12, "2026-11-28T06:30:00+08:00", source=SOURCE)
        repo.conn.commit()
        def read(cutoff):
            return analyze_body_metric(repo, "respiratory_rate_bpm", window_start="2026-11-23T00:00:00+08:00",
                window_end=cutoff, cutoff_time=cutoff)
        original = read(early)
        revision(repo, 1, "sleep_stage", "asleepcore", "2026-11-28T06:00:00+08:00",
            start="2026-11-27T23:00:00+08:00", unit="category", source=SOURCE,
            available="2026-11-29T22:00:00+08:00")
        repo.conn.commit()
        corrected = read(late)
        # A conservative revision clock may recompute; every fact and source
        # identity remains exact, while only the run timestamp may be new.
        again = read(early)
        assert {k: v for k, v in again.items() if k != "computed_at"} == {
            k: v for k, v in original.items() if k != "computed_at"}
    a = original["value"]["streams"][0]
    b = corrected["value"]["streams"][0]
    assert a["points"][0]["observations"][0]["sleep_episode_ids"]
    assert b["points"][0]["observations"][0]["sleep_episode_ids"] == []
    assert a["comparison_identity"] != b["comparison_identity"]


def test_normal_body_navigation_can_rerun_after_plotly_registers_selection_state(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    database = tmp_path / "synthetic-body-navigation.sqlite3"
    with closing(Repository(database)) as repo:
        condition_records(repo)
    script = ("import streamlit as st\n"
        "from healthzip.ui.navigation import initialize_navigation\n"
        "from healthzip.ui.body_workspace import render_body\n"
        "from healthzip.db.repository import Repository\n"
        "st.session_state.setdefault('main_workspace','身体')\n"
        "st.session_state.setdefault('body_section','夜间生理')\n"
        "initialize_navigation()\n"
        f"repo=Repository({str(database)!r})\n"
        "render_body(repo,timezone_name='Asia/Shanghai')\nrepo.close()\n")
    app = AppTest.from_string(script).run(timeout=30)
    assert not app.exception
    assert len(app.get("plotly_chart")) == 2
    app.run(timeout=30)
    assert not app.exception


def test_selected_real_sleep_episode_uses_original_source_refs_without_sample_id(tmp_path):
    database = tmp_path / "synthetic-sleep-point.sqlite3"
    with closing(Repository(database)) as repo:
        revision(repo, 1, "sleep_stage", "asleepcore", "2026-11-28T07:00:00+08:00",
            start="2026-11-27T23:00:00+08:00", unit="category", source=SOURCE)
        repo.conn.commit()
    script = ("import streamlit as st\n"
        "from healthzip.db.repository import Repository\n"
        "from healthzip.analytics.body_metrics import analyze_body_metric\n"
        "from healthzip.ui.body_workspace import _metric_chart\n"
        f"repo=Repository({str(database)!r})\n"
        "stream=analyze_body_metric(repo,'sleep_stage',window_start='2026-11-23T00:00:00+08:00',"
        f"window_end={CUTOFF!r},cutoff_time={CUTOFF!r})['value']['streams'][0]\n"
        "assert 'id' not in stream['points'][0]['observations'][0]\n"
        "st.session_state['opened_body_point:sleep-real:'+stream['fact_id']]=0\n"
        "_metric_chart(stream,'min','sleep-real',kind='sleep_stage')\nrepo.close()\n")
    app = AppTest.from_string(script).run(timeout=30)
    assert not app.exception
    assert app.dataframe[0].value.iloc[0]["来源记录"] == "health_sample:1"
    assert str(app.dataframe[0].value.iloc[0]["睡眠事件引用"][0]).startswith("observed-sleep:")
    assert any('data-hz-body-selected-record-ids="health_sample:1"' in str(item.value) for item in app.markdown)
