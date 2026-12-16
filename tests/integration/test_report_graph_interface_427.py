"""The signed v5 chart and the uncompressed text route must identify the same sets."""

import base64
import gzip
import json
import re
from html import unescape

import pytest

from healthzip.ui.report_graph import graph_html


def receipt():
    name = '器械 "A" <script>privateName()</script>'
    marks = {}
    for ref, day, weight, reps, effort in [
        ("other", 26, 20, 10, "未填"),
        ("old", 21, 60, 11, "≥2"),
        ("current", 26, 65, 8, "0"),
    ]:
        marks[ref] = dict(
            date=f"2026-11-{day}",
            local_time="18:05",
            exercise=name,
            set_position=1,
            load=f"{weight} kg",
            value=reps,
            unit="次",
            rir_label=effort,
            revision=day,
        )
    scope = dict(
        titles={"last": "换重，分开看"},
        notes={"last": "60 kg × 11 次，65 kg × 8 次"},
        action_refs=["old", "current"],
        rows=[dict(last=dict(before=None, display_before=11, after=8, delta=None))],
    )
    return dict(
        version="observation-reading-12",
        window=dict(start="2026-11-23", observed_end="2026-11-30"),
        coverage={},
        period="week",
        brief={"finding": "重点"},
        last_training_date="2026-11-26",
        graph=dict(version="working-set-graph-5", marks=marks, scopes=[scope]),
    )


def attr(page, name):
    return re.search(f'data-hz-{name}="([^"]+)"', page)[1]


@pytest.mark.parametrize("preview", [False, True])
def test_frozen_display_pair_is_distinct_from_strict_comparison(preview):
    summary = receipt()
    html = graph_html({"report_id": "signed"}, summary, preview=preview)
    assert attr(html, "fact-preview" if preview else "report-id") == "signed"
    assert html.count("<script>") == html.count("</script>") == 1
    data = json.loads(unescape(attr(html, "view")))
    assert data["marks"] == summary["graph"]["marks"]
    assert data["scopes"][0]["rows"][0]["last"] == dict(
        before=None, display_before=11, after=8, delta=None
    )


def test_no_gzip_route_has_both_loads_zero_rir_and_all_revisions():
    summary = receipt()
    summary["brief"]["finding"] *= 150000
    html = graph_html({"report_id": "signed"}, summary)
    assert attr(html, "report-id-pending") == "signed"
    assert "privateName()" not in html
    assert (
        json.loads(gzip.decompress(base64.b64decode(attr(html, "gzip"))))["marks"]
        == summary["graph"]["marks"]
    )
    note = base64.b64decode(attr(html, "summary")).decode()
    assert "换重，分开看" in note and "60 kg × 11 次，65 kg × 8 次" in note
    plain = json.loads(base64.b64decode(attr(html, "origins")))
    assert [(key, rev) for key, rev, _ in plain] == [("old", 21), ("current", 26), ("other", 26)]
    assert "60 kg · 11 次 · 自报余力 ≥2" in plain[0][2]
    assert "65 kg · 8 次 · 自报余力 0" in plain[1][2]
    assert "自报余力 未填" in plain[2][2]
