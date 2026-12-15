"""One traceable SDNN value per unpaired sample, retaining local calendar boundaries."""

import json

from streamlit.testing.v1 import AppTest

from healthzip.analytics.body_questions import sleep_sdnn_associations


def samples(protocol="declared"):
    observations = [
        {"start": instant, "end": instant, "value": value, "source_record_id": record}
        for instant, value, record in [
            ("2026-12-12T22:15:00Z", 99, "early"),
            ("2026-12-13T00:30:00Z", 46, "later"),
        ]
    ]
    return {
        ("watch", "w", protocol, "1"): [
            {"date": "2026-12-13", "value": 72.5, "observations": observations}
        ]
    }


def sleep(name):
    return {
        "date": "2026-12-13",
        "episode_id": name,
        "event_start": "2026-12-12T15:30:00Z",
        "event_end": "2026-12-12T23:00:00Z",
        "protocol": (name, "device", "sleep", "1"),
        "value": 450,
    }


def test_unmatched_samples_keep_actual_values_and_refs():
    result = sleep_sdnn_associations([sleep("watch")], samples(), timezone_name="Asia/Shanghai")
    assert result["pairs"][0]["value"] == 46
    (early,) = result["unmatched"]
    assert early["value"] == 99 and early["source_record_id"] == "early" and early["unit"] == "ms"
    assert early["start"] == "2026-12-12T22:15:00Z" and early["source"] == "watch"
    conflict = sleep_sdnn_associations(
        [sleep("a"), sleep("b")], samples(), timezone_name="Asia/Shanghai"
    )
    late = conflict["unmatched"][1]
    assert late["reason"] == "可选睡眠来源不唯一" and late["value"] == 46
    unknown = sleep_sdnn_associations([], samples(None), timezone_name="Asia/Shanghai")
    assert unknown["coverage"]["unmatched_observations"] == 2
    assert [u["value"] for u in unknown["unmatched"]] == [99, 46]


def test_source_reference_fallback_and_timezone_for_older_question():
    script = """from healthzip.ui.question_page import _association
_association({"groups": [],"timezone":"Asia/Shanghai",
    "unmatched":[{"source_record_id":"early","date":"2026-12-13","reason":"测量过早"}],
    "raw_sdnn_observations":[{"date":"2026-12-13","source":"手表","value":99,
        "end":"2026-12-12T22:15:00Z","source_record_id":"early"}],
    "exploratory_history":{"scope":{"start":"2026-10-19T17:00:00+08:00","end":"2026-12-14T09:00:00Z"}}})
"""
    app = AppTest.from_string(script).run(timeout=30)
    assert not app.exception
    trace = json.loads(app.get("plotly_chart")[0].proto.spec)["data"][0]
    assert trace["x"] == ["2026-12-13T06:15:00+08:00"] and trace["y"] == [99]
    text = " ".join(element.value for element in [*app.markdown, *app.caption])
    assert "99 ms" in text and "06:15" in text and "测量过早" in text
    assert "2026-10-19 17:00 — 2026-12-14 17:00" in text
