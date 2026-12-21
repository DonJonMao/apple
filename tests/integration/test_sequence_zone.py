"""Sequence navigation and warm workbench calendars follow the analysis zone."""
from contextlib import closing

import pytest
from streamlit.testing.v1 import AppTest

from healthzip.db.repository import Repository
from healthzip.training.service import TrainingService
from healthzip.ui.training_bridge import build_snapshot


@pytest.fixture
def inventory(tmp_path):
    with closing(Repository(tmp_path / "synthetic.db")) as repo:
        svc = TrainingService(repo)
        # Insertion order, ISO text order and raw date labels all disagree.
        svc.start_session("B", started_at="2026-11-30T22:30:00Z")
        svc.start_session("A", started_at="2026-11-30T23:30:00+08:00")
        svc.start_session("same", started_at="2026-12-01T06:30:00+08:00")
        yield repo


@pytest.mark.parametrize("zone,day", [("Asia/Shanghai", "2026-12-01"), ("UTC", "2026-11-30")])
def test_sequence_uses_real_instants_and_strictly_earlier_sessions(inventory, zone, day):
    panel = AppTest.from_string(
        "from contextlib import closing\n"
        "import streamlit as st\n"
        "from healthzip.db.repository import Repository\n"
        "from healthzip.ui.sequence_review import render_sequence_review\n"
        f"st.session_state.analysis_timezone={zone!r}\n"
        f"with closing(Repository({str(inventory.path)!r})) as repo:\n"
        "    render_sequence_review(repo)\n"
    ).run(timeout=20)
    assert not panel.exception
    assert set(panel.selectbox(key="sequence_current").options[:2]) == {day + " · B", day + " · same"}
    assert panel.selectbox(key="sequence_previous").options == ["2026-11-30 · A"]


def test_calendar_hot_and_cold_switch_dates_together(inventory):
    state = {"month": "2026-12"}

    def labels(zone, cache):
        return {(row["name"], row["date"]) for row in build_snapshot(inventory, cache, zone)["calendar"]}

    for zone, expected in (("Asia/Shanghai", {"B", "same"}), ("UTC", set()), ("Asia/Shanghai", {"B", "same"})):
        assert labels(zone, state) == labels(zone, {"month": state["month"]}) == {
            (name, "2026-12-01") for name in expected
        }
