"""Standard synthetic Apple XML and ordinary training events for F4."""
from contextlib import contextmanager
from datetime import datetime
from unittest.mock import patch
from zipfile import ZipFile

from healthzip.training.semantics import timestamp
from healthzip.training.service import TrainingService
from tests.product_refresh_fixture import CONDITION, EXERCISE
from tests.synthetic_arrival import publication_at

BEFORE = "2026-11-17T18:05:00+08:00"
SAVED = "2026-11-17T18:10:00+08:00"
AFTER = "2026-11-17T18:11:00+08:00"
START = "2026-11-16T23:00:00+08:00"
END = "2026-11-17T06:00:00+08:00"
ZONE = "Asia/Shanghai"


def standard_zip(path, *, days=(17,), other_watch=False):
    records = []
    for day in days:
        for source in (["Synthetic Watch A", "Synthetic Watch B"] if other_watch else ["Synthetic Watch A"]):
            for start, end in ((f"2026-11-{day - 1:02d} 23:00:00 +0800", f"2026-11-{day:02d} 06:00:00 +0800"),
                               (f"2026-11-{day:02d} 14:00:00 +0800", f"2026-11-{day:02d} 14:30:00 +0800")):
                records.append(f'<Record type="HKCategoryTypeIdentifierSleepAnalysis" '
                    f'value="HKCategoryValueSleepAnalysisAsleepCore" sourceName="{source}" sourceVersion="1" '
                    f'device="{source}" startDate="{start}" endDate="{end}"/>')
    xml = '<?xml version="1.0" encoding="UTF-8"?><HealthData locale="en_US">' + ''.join(records) + '</HealthData>'
    with ZipFile(path, "w") as archive:
        archive.writestr("apple_health_export/export.xml", xml)
    return path


def complete_training(repo, *, day=17):
    service = TrainingService(repo)
    if not repo.one("SELECT 1 FROM equipment_instance WHERE id='synthetic-smith'"):
        service.create_equipment("合成史密斯", "smith", equipment_id="synthetic-smith")
    at = f"2026-11-{day:02d}T18:04:00+08:00"
    with patch("healthzip.training.service.timestamp", side_effect=lambda value=None: timestamp(value) if value else at):
        session = service.start_session("标准ZIP训练", started_at=f"2026-11-{day:02d}T18:00:00+08:00")
        exercise = service.add_exercise(session["id"], EXERCISE, CONDITION)
        actual = service.add_set(exercise["id"], actual={"completion_state": "completed", "set_type": "work",
            "load_value": 30, "load_unit": "kg", "reps": 10, "rir": 2,
            "started_at": f"2026-11-{day:02d}T18:01:00+08:00", "ended_at": f"2026-11-{day:02d}T18:02:00+08:00"})
        service.end_session(session["id"], ended_at=at)
    return session, actual


@contextmanager
def confirmation_clock(click, published_at=None):
    """Simulate the UI event and SQLite acknowledgement as distinct instants."""
    from healthzip.training.history_candidates import _instant_microseconds

    at = published_at or click
    assert _instant_microseconds(at) >= _instant_microseconds(click)
    with patch("healthzip.ui.sleep_selection._now", return_value=datetime.fromisoformat(click)), \
            publication_at(at):
        yield


def declaration_app(path, *, clock=SAVED, published_at=None):
    from streamlit.testing.v1 import AppTest

    return AppTest.from_string(
        "from tests.final_sleep_zip_fixture import confirmation_clock\n"
        "from healthzip.db.repository import Repository\n"
        "from healthzip.analytics.v13 import analyze\n"
        "from healthzip.ui.sleep_selection import render_sleep_selection\n"
        f"repo=Repository({str(path)!r})\n"
        f"with confirmation_clock({clock!r}, {published_at!r}):\n"
        f" render_sleep_selection(repo,analyze(repo,cutoff_time={clock!r},timezone_name={ZONE!r}))\nrepo.close()"
    ).run(timeout=30)


def save_night(app, source, *, day=17):
    app.selectbox(key="analysis_sleep_stream").select(source).run(timeout=30)
    app.text_input(key="analysis_sleep_start").set_value(f"2026-11-{day - 1:02d}T23:00:00+08:00")
    app.text_input(key="analysis_sleep_end").set_value(f"2026-11-{day:02d}T06:00:00+08:00")
    app.text_input(key="analysis_sleep_date").set_value(f"2026-11-{day:02d}")
    app.button(key="analysis_sleep_add").click().run(timeout=30)
    episode = app.session_state["analysis_sleep_declarations"][-1]
    app.selectbox(key="analysis_sleep_main").select(episode["id"]).run(timeout=30)
    app.button(key="analysis_sleep_submit").click().run(timeout=30)
    assert not app.exception and not app.error
    return episode
