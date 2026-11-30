"""Frozen sentence drilldown and visible missing observations in report charts."""
import json
from contextlib import closing

from streamlit.testing.v1 import AppTest

from healthzip.db.repository import Repository
from healthzip.ui.review_page import report_line_points
from healthzip.workflows.period_report import create_report
from tests.sleep_strength_fixture import make_sleep_strength


def test_report_sentence_lazy_loads_frozen_nights_and_original_sets(tmp_path, monkeypatch):
    path = tmp_path / "synthetic.sqlite3"
    fields = make_sleep_strength(path)
    with closing(Repository(path)) as repo:
        report = create_report(repo, fields, period="week", knowledge_root=tmp_path / "missing")
    group = report["reading_view"]["multi_period"]["sleep_strength"]["value"]["groups"][0]
    from healthzip.workflows import report_objects
    actual = report_objects.read_multi_period
    reads = []

    def counted(repo, selected):
        reads.append(selected["report_id"])
        return actual(repo, selected)

    monkeypatch.setattr(report_objects, "read_multi_period", counted)
    script = ("from healthzip.db.repository import Repository\n"
        "from healthzip.workflows.period_report import load_report\n"
        "from healthzip.ui.review_page import _render_readable_report\n"
        f"repo=Repository({str(path)!r})\n"
        f"report=load_report(repo,{report['report_id']!r})\n"
        "_render_readable_report(report,'longitudinal',repo=repo)\nrepo.close()\n")
    app = AppTest.from_string(script).run(timeout=30)
    assert not app.exception
    assert reads == []
    button = next(item for item in app.button if item.label == group["summary"])
    button.click().run(timeout=30)
    assert not app.exception
    assert reads == [report["report_id"]]
    assert any("实际配对 6 场" in item.value and "6 夜" in item.value for item in app.caption)
    assert any("345 min" in item.value and "对应睡眠" in item.value for item in app.markdown)
    assert any("30 kg × 9 次" in item.value for item in app.markdown)
    selector = next(item for item in app.selectbox if item.label == "这条观察中的实际训练与睡眠")
    selector.set_value(4).run(timeout=30)
    assert not app.exception
    assert any("355 min" in item.value and "对应睡眠" in item.value for item in app.markdown)
    assert any("30 kg × 10 次" in item.value for item in app.markdown)


def test_missing_local_days_and_calendar_periods_break_lines_but_estimates_stay_points():
    body = {"metric": "resting_heart_rate_bpm", "kind": "daily", "points": [
        {"date": "2026-11-01", "value": 60}, {"date": "2026-11-03", "value": 62}]}
    assert [(p["date"], p["value"]) for p in report_line_points(body)] == [
        ("2026-11-01", 60), ("2026-11-02", None), ("2026-11-03", 62)]
    estimate = {**body, "kind": "estimate"}
    assert report_line_points(estimate) == []
    strength = {"points": [{"date": "2026-11-01", "value": 10, "session_id": "a"},
        {"date": "2026-11-21", "value": 10, "session_id": "b"}], "periods": [
        {"start": "2026-11-02T00:00:00+08:00", "value": None},
        {"start": "2026-11-09T00:00:00+08:00", "value": None}]}
    assert [p["value"] for p in report_line_points(strength)] == [10, None, None, 10]
    assert [p["session_id"] for p in strength["points"]] == ["a", "b"]


def test_reading_and_cached_audit_recheck_current_rights_without_changing_original_bytes(tmp_path, monkeypatch):
    from healthzip.knowledge import KnowledgeWorkbench, topics
    from tests.integration.test_followup_report_evidence import claim

    monkeypatch.chdir(tmp_path)
    with closing(KnowledgeWorkbench(tmp_path / ".local/knowledge", environment_kind="synthetic_test")) as kb:
        claim(kb, "frozen-synthetic", ["measurement"], topic="W6")
        evidence = topics.question_sources(kb, "W6", include_evidence=True)
        source_span = evidence["evidence_spans"][0]
        bundle = {"content_objects": {"source": source_span, "question": {
            "evidence": {"evidence_spans": [{"$frozen_object": "source"}]}}},
            "analysis_objects": {"facts": {"reps": 10}}}
        original = json.dumps(bundle, ensure_ascii=False)
        script = ("import streamlit as st\n"
            "from healthzip.ui.review_page import _render_frozen_evidence,_audit_download\n"
            f"st.session_state.setdefault('audit:rights',{original!r})\n"
            f"_render_frozen_evidence(None,{evidence!r})\n"
            "_audit_download(None,{'report_id':'synthetic-frozen-report'},'rights')\n")
        app = AppTest.from_string(script).run(timeout=30)
        assert not app.exception
        assert len(app.get("download_button")) == 1
        assert json.loads(app.json[0].value)["evidence_spans"][0]["content"] == source_span["content"]
        kb.lib.update_state("frozen-synthetic", "withdrawn", "Synthetic scientific correction")
        app.run(timeout=30)
        assert not app.exception
        assert len(app.get("download_button")) == 1
        with kb.lib.sources:
            kb.lib.sources.execute("UPDATE version SET rights_json=? WHERE source_id=?",
                (json.dumps({"index_allowed": False}), "frozen-synthetic"))
        app.run(timeout=30)
        assert not app.exception
        shown = json.loads(app.json[0].value)["evidence_spans"][0]
        assert "content" not in shown and shown["content_status"] == "withheld_current_rights"
        assert len(app.get("download_button")) == 0
        assert app.session_state["audit:rights"] == original
        assert bundle["content_objects"]["source"]["content"] == source_span["content"]
