"""A picker must resolve identical measured values from independent source revisions."""

from unittest.mock import Mock

import pytest

from healthzip.ui import report_observations as ui
from healthzip.workflows.monthly_facts import route_for
from tests.integration.test_body_pair_reliability import sign as sign


def test_same_date_same_value_different_devices(sign, monkeypatch):
    _, summary, _ = sign(
        [10, 9, 10, 8], [450, 415, 460, 400], [65, 62, 63, 61], other=[65, 62, 63, 68]
    )
    doc = summary["month_document"]
    (key,) = [p["fact_id"] for p in doc["layout"]["body"] if p["fact_id"]]
    report = dict(report_id="signed", multi_period=dict(observation_summary=summary))

    class Selected(Exception):
        pass

    def inspect(_, options, *, format_func, key):
        captions = [format_func(i) for i in options]
        assert len(captions) == len(set(captions)) == 9
        for values in ("65→62", "62→63"):
            matching = [c for c in captions if values in c]
            assert len(matching) == 2 and matching[0][:5] != matching[1][:5]
            assert any("clockB" in c for c in matching) and any("clock ·" in c for c in matching)
        raise Selected

    st = Mock()
    st.selectbox = inspect
    monkeypatch.setattr(ui, "st", st)

    with pytest.raises(Selected):
        ui.render_evidence(None, report, "test", route_for("signed", doc, key))


@pytest.mark.parametrize(
    "other", [("clock", "B", "p", "1"), ("clock", "A", "q", "1"), ("clock", "A", "p", "2")]
)
def test_same_named_measurements_show_the_distinguishing_protocol_field(other):
    from healthzip.workflows.month_body_review import _protocol_label

    streams = [dict(source_protocol=protocol) for protocol in [("clock", "A", "p", "1"), other]]
    labels = [_protocol_label(s, streams) for s in streams]
    assert labels[0] != labels[1] and all("clock" in label for label in labels)
    assert labels == [_protocol_label(s, streams[::-1]) for s in streams]
