"""The trusted, bundled reader has to survive the host's HTML processing."""

import re

from healthzip.ui.report_graph import graph_html, reader_script


def test_reader_script_has_no_tag_like_comparisons():
    # Streamlit's DOMPurify removes script elements containing tag-like text,
    # including otherwise valid JavaScript comparisons such as n<0 or t<slot.
    assert not re.search(r"<[/\w!]", reader_script())


def test_signed_chart_compatibility_and_escaping():
    report = {"report_id": "receipt"}
    summary = {
        "period": "week",
        "window": {"start": "2026-11-23", "observed_end": "2026-11-30"},
        "coverage": {},
        "brief": {"finding": "<script>privateLabel()</script>"},
        "version": "frozen",
        "last_training_date": "2026-11-25",
    }
    for contract in ["working-set-graph-1", "working-set-graph-2", "working-set-graph-3", "working-set-graph-4"]:
        html = graph_html(report, dict(summary, graph={"version": contract}))
        assert contract in html and "data-hz-view=" in html
        assert html.count("<script>") == html.count("</script>") == 1
        assert "&lt;script&gt;privateLabel()&lt;/script&gt;" in html
    assert not graph_html(report, summary)
    assert not graph_html(report, dict(summary, graph={"version": "unsupported"}))


def test_large_chart_roundtrip_preserves_strings_and_uses_inert_attribute():
    import base64
    import gzip
    import json

    summary = {
        "period": "month",
        "window": {"start": "2026-11-01", "observed_end": "2026-12-01"},
        "coverage": {},
        "brief": {"finding": "<script>privateLabel()</script>"},
        "version": "frozen",
        "last_training_date": "2026-11-25",
        "graph": {"version": "working-set-graph-2", "marks": {"a": "未改动" * 90000}},
    }
    html = graph_html({"report_id": "immutable"}, summary)
    assert 'data-hz-report-id-pending="immutable"' in html
    assert "privateLabel()" not in html
    encoded = re.search('data-hz-gzip="([^"]+)"', html)[1]
    decoded = json.loads(gzip.decompress(base64.b64decode(encoded)))
    assert decoded["marks"] == summary["graph"]["marks"]
    assert decoded["brief"] == summary["brief"]


def test_history_view_rechecks_actual_frozen_bytes_and_workspace(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from healthzip.workflows import report_objects

    first = SimpleNamespace(path=tmp_path / "first")
    second = SimpleNamespace(path=tmp_path / "second")
    memory = {}
    doc = {"reading_ref": "abc"}
    raw = '{"mark":"' + "a" * 530000 + '"}'
    monkeypatch.setattr(report_objects, "_read_object_json", lambda *args: raw)

    def read(repo):
        return report_objects.read_reading(repo, doc, reading_cache=memory)

    original = read(first)
    assert original is read(first)
    assert read(second) is not original
    raw = '{"mark":"b"}'
    assert read(second) == {"mark": "b"}
    assert not memory
