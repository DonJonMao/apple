"""F4: explicit ordinary saves, rather than browsing snapshots, feed reports."""
import json
from contextlib import closing

import pytest

from healthzip.analytics.v13 import analyze, persist
from healthzip.db.repository import Repository
from healthzip.db.sleep_selection import confirmations_as_of
from healthzip.importers.apple_xml import import_apple_zip
from healthzip.workflows.period_report import create_report, load_report
from healthzip.workflows.report_objects import read_multi_period
from tests.final_sleep_zip_fixture import (
    AFTER,
    BEFORE,
    SAVED,
    ZONE,
    complete_training,
    declaration_app,
    save_night,
    standard_zip,
)
from tests.synthetic_arrival import fixture_sql


def populated(tmp_path, *, days=(17,), other_watch=False):
    repo = Repository(tmp_path / "standard.sqlite3")
    archive = standard_zip(tmp_path / "standard.zip", days=days, other_watch=other_watch)
    assert import_apple_zip(archive, repo).status == "completed"
    # Synthetic arrival clock; original standard XML contains no private metadata.
    fixture_sql(repo.conn, "UPDATE source_revision SET available_at='2026-11-17T17:00:00+08:00'")
    repo.conn.commit()
    sessions = [complete_training(repo, day=day) for day in days]
    source = next(s["stream_id"] for s in analyze(repo, cutoff_time=SAVED, timezone_name=ZONE)["sleep_options"]["streams"]
                  if s["source_name"] == "Synthetic Watch A")
    return repo, source, sessions


@pytest.mark.parametrize("period", ["week", "month"])
def test_standard_zip_saved_main_flows_to_frozen_reports_and_preserves_old_cutoff(tmp_path, period):
    repo, source, sessions = populated(tmp_path)
    fields = {"cutoff_time": BEFORE, "timezone": ZONE}
    old = create_report(repo, fields, period=period, knowledge_root=tmp_path / "no-knowledge")
    old_text = old["markdown"].encode()
    old_full = json.dumps(read_multi_period(repo, old), sort_keys=True)
    path = repo.path
    repo.close()
    app = declaration_app(path)
    episode = save_night(app, source)
    with closing(Repository(path)) as repo:
        new = create_report(repo, {**fields, "cutoff_time": AFTER}, period=period, knowledge_root=tmp_path / "no-knowledge")
        full = read_multi_period(repo, new)
        group = next(g for g in full["sleep_strength"]["value"]["groups"] if g["sleep_definition"] == "main")
        row, = group["rows"]
        assert row["sleep_minutes"] == 420 and row["sleep_24h_observed_minutes"] == 450
        nap = repo.one("SELECT id FROM health_sample WHERE julianday(start_utc)=julianday('2026-11-17T14:00:00+08:00')")
        assert nap is not None
        nap_ref = "health_sample:" + str(nap["id"])
        assert nap_ref not in row["sleep_source_record_ids"]
        assert nap_ref in row["sleep_24h_source_record_ids"]
        assert row["record_refs"] == [sessions[0][1]["set_uuid"]]
        assert float(row["recorded_load"]) == 30 and row["reps"] == 10 and row["rir"] == 2
        assert row["sleep_declaration"]["id"] == episode["id"]
        assert row["sleep_declaration"]["saved_at"] == SAVED
        assert row["known_before_training"] is True
        assert row["sleep_confirmation_known_before_training"] is False
        assert group["complete_main_sleep_count"] == group["distinct_sleep_nights"] == 0
        assert group["groups"]["shorter"]["session_count"] == group["groups"]["typical"]["session_count"] == 0
        assert not group["support"] and not group["counterexamples"]
        assert "事后确认的主睡眠片段" in new["markdown"]
        assert "420 分钟" in new["markdown"]
        assert "450 分钟（同来源" in new["markdown"]
        assert "事后确认；保存于 2026-11-17 18:10" in new["markdown"]
        compact_audit, = new["multi_period"]["sleep_strength"]["value"]["sleep_declaration_audit"]
        assert compact_audit["accepted"] is True and "declaration" not in compact_audit
        assert json.dumps(read_multi_period(repo, old), sort_keys=True) == old_full
        assert load_report(repo, old["report_id"])["markdown"].encode() == old_text
        replay = create_report(repo, fields, period=period, knowledge_root=tmp_path / "no-knowledge")
        assert json.dumps(read_multi_period(repo, replay), sort_keys=True) == old_full


def main_rows(repo, cutoff=AFTER):
    from healthzip.workflows.multi_period import build_multi_period

    multi = build_multi_period(repo, {"cutoff_time": cutoff, "timezone": ZONE}, period="week")
    return [row for group in multi["sleep_strength"]["value"]["groups"] if group["sleep_definition"] == "main"
            for row in group["rows"]], multi["sleep_strength"]["value"]


def test_browsing_or_persisting_analysis_does_not_confirm_and_missing_main_is_not_guessed(tmp_path):
    from healthzip.analytics.sleep_selection import declare_episode

    repo, source, _ = populated(tmp_path)
    original = analyze(repo, cutoff_time=SAVED, timezone_name=ZONE)
    declaration = declare_episode(original["sleep_options"], source, start="2026-11-16T23:00:00+08:00",
        end="2026-11-17T06:00:00+08:00", attribution_date="2026-11-17", declared_at=SAVED)
    selected = {"stream_id": source, "episodes": [declaration], "main_episode_id": declaration["id"]}
    viewed = analyze(repo, cutoff_time=SAVED, timezone_name=ZONE, context={"sleep_selection": selected})
    persist(repo, viewed)
    assert confirmations_as_of(repo, AFTER, ZONE) == []
    assert main_rows(repo)[0] == []
    path = repo.path
    repo.close()
    app = declaration_app(path)
    app.selectbox(key="analysis_sleep_stream").select(source).run(timeout=30)
    for key, value in (("analysis_sleep_start", "2026-11-16T23:00:00+08:00"),
                       ("analysis_sleep_end", "2026-11-17T06:00:00+08:00"), ("analysis_sleep_date", "2026-11-17")):
        app.text_input(key=key).set_value(value)
    app.button(key="analysis_sleep_add").click().run(timeout=30)
    app.button(key="analysis_sleep_submit").click().run(timeout=30)
    with closing(Repository(path)) as repo:
        assert confirmations_as_of(repo, AFTER, ZONE) == []
        assert main_rows(repo)[0] == []


def test_two_nights_duplicate_save_refresh_and_workspace_are_independent(tmp_path):
    clock = "2026-11-19T18:10:00+08:00"
    repo, source, sessions = populated(tmp_path, days=(17, 18))
    path = repo.path
    repo.close()
    app = declaration_app(path, clock=clock)
    save_night(app, source, day=17)
    app.button(key="analysis_sleep_submit").click().run(timeout=30)
    save_night(app, source, day=18)
    with closing(Repository(path)) as repo:
        confirmations = confirmations_as_of(repo, clock, ZONE)
        assert [row["attribution_date"] for row in confirmations] == ["2026-11-17", "2026-11-18"]
        assert repo.one("SELECT COUNT(*) AS n FROM sleep_main_selection")["n"] == 2
        rows, _ = main_rows(repo, cutoff=clock)
        assert len(rows) == 2 and {row["sleep_minutes"] for row in rows} == {420}
        assert {row["record_refs"][0] for row in rows} == {actual["set_uuid"] for _, actual in sessions}
        assert confirmations_as_of(repo, BEFORE, ZONE) == []
        assert confirmations_as_of(repo, clock, "UTC") == []
    # A new page session can read and explicitly withdraw one persisted night.
    fresh = declaration_app(path, clock="2026-11-19T18:11:00+08:00")
    fresh.selectbox(key="analysis_sleep_withdraw_night").select("2026-11-18").run(timeout=30)
    fresh.button(key="analysis_sleep_withdraw").click().run(timeout=30)
    with closing(Repository(path)) as repo:
        assert [row["status"] for row in confirmations_as_of(repo, "2026-11-19T18:12:00+08:00", ZONE)] == ["confirmed", "withdrawn"]
        rows, _ = main_rows(repo, cutoff="2026-11-19T18:12:00+08:00")
        assert len(rows) == 1 and rows[0]["sleep_date"] == "2026-11-17"
        assert len(main_rows(repo, cutoff=clock)[0]) == 2
        report = create_report(repo, {"cutoff_time": "2026-11-19T18:12:00+08:00", "timezone": ZONE},
            period="week", knowledge_root=tmp_path / "none")
        withdrawal = next(line for line in report["markdown"].splitlines() if "2026-11-18 主睡眠选择：" in line)
        assert "已撤回" in withdrawal and "需重新确认" not in withdrawal
    with closing(Repository(tmp_path / "another-workspace.sqlite3")) as other:
        assert confirmations_as_of(other, clock, ZONE) == []


def test_reselecting_same_night_changes_only_effective_source_and_revision_requires_confirmation(tmp_path):
    repo, source_a, _ = populated(tmp_path, other_watch=True)
    options = analyze(repo, cutoff_time=SAVED, timezone_name=ZONE)["sleep_options"]
    source_b = next(row["stream_id"] for row in options["streams"] if row["source_name"] == "Synthetic Watch B")
    path = repo.path
    repo.close()
    save_night(declaration_app(path), source_a)
    save_night(declaration_app(path, clock="2026-11-17T18:12:00+08:00"), source_b)
    with closing(Repository(path)) as repo:
        rows, _ = main_rows(repo, cutoff="2026-11-17T18:13:00+08:00")
        assert len(rows) == 1 and rows[0]["sleep_protocol"][0] == "Synthetic Watch B"
        old_rows, _ = main_rows(repo, cutoff=AFTER)
        assert len(old_rows) == 1 and old_rows[0]["sleep_protocol"][0] == "Synthetic Watch A"
        # A genuinely newer source revision is appended; earlier cutoffs retain
        # the exact original version, while current reads must ask to reconfirm.
        original = repo.one("SELECT * FROM source_revision WHERE json_extract(payload_json,'$.source_name')=? "
            "AND json_extract(payload_json,'$.start_utc') LIKE '%T15:00:%'", ("Synthetic Watch B",))
        assert original is not None
        payload = json.loads(original["payload_json"])
        payload["end_utc"] = "2026-11-16T21:30:00+00:00"
        fixture_sql(repo.conn, "INSERT INTO source_revision(table_name,record_id,available_at,payload_json,temporal_provenance) "
            "VALUES('health_sample',?,?,?,'synthetic_correction')", (original["record_id"], "2026-11-17T18:14:00+08:00", json.dumps(payload)))
        repo.conn.commit()
        rows, value = main_rows(repo, cutoff="2026-11-17T18:15:00+08:00")
        assert rows == []
        invalid, = value["sleep_declaration_audit"]
        assert not invalid["accepted"] and "sleep_source_revisions_changed_reconfirmation_required" in invalid["reason_codes"]
        assert main_rows(repo, cutoff="2026-11-17T18:13:00+08:00")[0][0]["sleep_minutes"] == 420
        report = create_report(repo, {"cutoff_time": "2026-11-17T18:15:00+08:00", "timezone": ZONE},
            period="week", knowledge_root=tmp_path / "none")
        assert "来源记录版本已变化" in report["markdown"] and "需重新确认" in report["markdown"]


def test_complete_source_night_remains_separate_when_user_fragment_is_added(tmp_path):
    from datetime import datetime

    from tests.sleep_strength_fixture import import_sleep

    repo, source, _ = populated(tmp_path)
    import_sleep(repo, datetime.fromisoformat("2026-11-16T00:00:00+08:00"), 460)
    complete_training(repo, day=16)
    before, before_value = main_rows(repo)
    assert len(before) == 1 and before[0]["sleep_episode_complete"] is True
    path = repo.path
    repo.close()
    save_night(declaration_app(path), source)
    with closing(Repository(path)) as repo:
        after, value = main_rows(repo)
        complete = [row for row in after if row["sleep_episode_complete"] is True]
        assert complete == before
        assert len(after) == 2
        groups = value["groups"]
        assert sum(group["complete_main_sleep_count"] for group in groups) == 1
        complete_before = next(group for group in before_value["groups"] if group["sleep_episode_complete"] is True)
        complete_after = next(group for group in groups if group["sleep_episode_complete"] is True)
        assert complete_after["groups"] == complete_before["groups"]
        partial = next(group for group in groups if group["sleep_episode_complete"] is False)
        assert partial["complete_main_sleep_count"] == 0 and not partial["support"] and not partial["counterexamples"]


def test_user_identity_confirmation_preserves_exact_source_complete_night(tmp_path):
    from datetime import datetime

    from tests.sleep_strength_fixture import import_sleep

    path = tmp_path / "complete.sqlite3"
    with closing(Repository(path)) as repo:
        imported = import_sleep(repo, datetime.fromisoformat("2026-11-17T00:00:00+08:00"), 420)
        complete_training(repo)
        before, _ = main_rows(repo)
        assert before[0]["sleep_episode_complete"] is True
        source, = analyze(repo, cutoff_time=SAVED, timezone_name=ZONE)["sleep_options"]["streams"]
    app = declaration_app(path)
    app.selectbox(key="analysis_sleep_stream").select(source["stream_id"]).run(timeout=30)
    for key, value in (("analysis_sleep_start", imported["start"]), ("analysis_sleep_end", imported["end"]),
                       ("analysis_sleep_date", "2026-11-17")):
        app.text_input(key=key).set_value(value)
    app.button(key="analysis_sleep_add").click().run(timeout=30)
    app.selectbox(key="analysis_sleep_main").select(app.session_state["analysis_sleep_declarations"][0]["id"]).run(timeout=30)
    app.button(key="analysis_sleep_submit").click().run(timeout=30)
    assert not app.exception and not app.error
    with closing(Repository(path)) as repo:
        rows, value = main_rows(repo)
        assert len(rows) == 1 and rows[0]["sleep_episode_complete"] is True
        assert rows[0]["sleep_minutes"] == 420
        original, = [item for item in value["sleep_episodes"] if item["classification"] == "main"]
        assert original["completeness_basis"] == "explicit_source_declaration_not_independent_validation"
        assert original["declaration"]["origin"] == "source_session" and original["user_confirmation"]["origin"] == "user_declared"


def test_same_request_cache_reuses_current_confirmation_but_save_invalidates_old_content(tmp_path):
    repo, source, _ = populated(tmp_path)
    fields = {"cutoff_time": AFTER, "timezone": ZONE}
    old = create_report(repo, fields, period="week", knowledge_root=tmp_path / "none")
    path = repo.path
    repo.close()
    save_night(declaration_app(path), source)
    with closing(Repository(path)) as repo:
        first = create_report(repo, fields, period="week", knowledge_root=tmp_path / "none")
        second = create_report(repo, fields, period="week", knowledge_root=tmp_path / "none")
        assert first["markdown"] == second["markdown"] and first["markdown"] != old["markdown"]
        assert json.dumps(read_multi_period(repo, first), sort_keys=True) == json.dumps(read_multi_period(repo, second), sort_keys=True)


def test_delayed_earlier_save_cannot_replace_a_later_effective_confirmation(tmp_path):
    repo, source, _ = populated(tmp_path)
    path = repo.path
    repo.close()
    later = save_night(declaration_app(path, clock="2026-11-17T18:12:00+08:00"), source)
    # A second browser's older save finishes later; append order is not its
    # actual confirmation time, so it cannot displace the 18:12 declaration.
    save_night(declaration_app(path, clock="2026-11-17T18:11:00+08:00",
                               published_at="2026-11-17T18:12:30+08:00"), source)
    with closing(Repository(path)) as repo:
        current, = confirmations_as_of(repo, "2026-11-17T18:13:00+08:00", ZONE)
        assert current["declaration"]["id"] == later["id"]
        assert confirmations_as_of(repo, "2026-11-17T18:11:30+08:00", ZONE) == []
        historical, = confirmations_as_of(repo, "2026-11-17T18:12:01+08:00", ZONE)
        assert historical["declaration"]["id"] == later["id"]


def test_pretraining_click_published_after_training_cannot_be_used_as_prior_knowledge(tmp_path):
    repo, source, _ = populated(tmp_path)
    path = repo.path
    repo.close()
    click = "2026-11-17T17:59:00+08:00"
    save_night(declaration_app(path, clock=click, published_at=SAVED), source)
    with closing(Repository(path)) as repo:
        assert confirmations_as_of(repo, BEFORE, ZONE) == []
        (row,), _ = main_rows(repo, cutoff=AFTER)
        assert row["sleep_declaration"]["saved_at"] == click
        assert row["sleep_declaration"]["published_at"] == SAVED
        assert row["known_before_training"] is True
        assert row["sleep_confirmation_known_before_training"] is False
        assert row["review_only"] is True
        report = create_report(repo, {"cutoff_time": AFTER, "timezone": ZONE},
                               period="week", knowledge_root=tmp_path / "none")
        assert "事后确认；保存于 2026-11-17 18:10" in report["markdown"]


def test_confirmation_changes_report_clock_without_resigning_existing_training_advice(tmp_path):
    from datetime import datetime
    from unittest.mock import patch

    from healthzip.training.current import current_advice
    from healthzip.training.semantics import timestamp
    from healthzip.training.service import TrainingService
    from healthzip.workflows.dependencies import input_version
    from tests.product_refresh_fixture import CONDITION, EXERCISE

    class FixedClock(datetime):
        @classmethod
        def now(cls, tz=None):
            value = datetime.fromisoformat("2026-11-17T17:55:00+08:00")
            return value.astimezone(tz) if tz else value.replace(tzinfo=None)

    repo, source, _ = populated(tmp_path)
    service = TrainingService(repo)
    with patch("healthzip.training.service.timestamp", side_effect=lambda value=None: timestamp(value) if value else "2026-11-17T17:54:00+08:00"):
        session = service.start_session("冻结练前建议", started_at="2026-11-17T17:54:00+08:00")
        instance = service.add_exercise(session["id"], EXERCISE, CONDITION)
    with patch("healthzip.training.current.datetime", FixedClock):
        advice = current_advice(repo, instance["id"], knowledge_root=tmp_path / "none")
    frozen = repo.one("SELECT payload_json FROM current_training_advice WHERE advice_id=?", (advice["advice_id"],))[0]
    original_clock = input_version(repo, None)
    report_clock = input_version(repo, None, include_sleep_selection=True)
    path = repo.path
    repo.close()
    save_night(declaration_app(path), source)
    with closing(Repository(path)) as repo:
        assert input_version(repo, None) == original_clock
        assert input_version(repo, None, include_sleep_selection=True) != report_clock
        assert repo.one("SELECT payload_json FROM current_training_advice WHERE advice_id=?", (advice["advice_id"],))[0] == frozen
        with patch("healthzip.training.current.datetime", FixedClock):
            replay = current_advice(repo, instance["id"], knowledge_root=tmp_path / "none")
        assert replay["advice_id"] == advice["advice_id"]


@pytest.mark.parametrize("period", ["week", "month"])
def test_explicit_report_generation_uses_click_clock_after_a_cached_preview(tmp_path, period):
    from streamlit.testing.v1 import AppTest

    repo, _, _ = populated(tmp_path)
    path = repo.path
    repo.close()
    script = (
        "from datetime import datetime\nfrom unittest.mock import patch\nimport streamlit as st\n"
        "from healthzip.db.repository import Repository\n"
        "from healthzip.analytics.workspace_summary import workspace_summary\n"
        "from healthzip.ui.review_page import _render_period_preview\n"
        "class PreviewClock(datetime):\n @classmethod\n def now(cls,tz=None):\n"
        "  value=datetime.fromisoformat('2026-11-17T18:05:00+08:00')\n"
        "  return value.astimezone(tz) if tz else value.replace(tzinfo=None)\n"
        "class ClickClock(datetime):\n @classmethod\n def now(cls,tz=None):\n"
        "  value=datetime.fromisoformat('2026-11-17T18:11:00+08:00')\n"
        "  return value.astimezone(tz) if tz else value.replace(tzinfo=None)\n"
        "def capture(database,**kwargs):\n st.session_state['submitted_cutoff']=kwargs['cutoff_time']\n"
        " st.session_state['submit_count']=st.session_state.get('submit_count',0)+1\n return 'period-report:'+'a'*64\n"
        f"st.session_state.setdefault('review_period',{'本周' if period == 'week' else '本月'!r})\n"
        f"repo=Repository({str(path)!r})\n"
        "with patch('healthzip.analytics.workspace_summary.datetime',PreviewClock), "
        "patch('healthzip.analytics.workspaces.datetime',ClickClock), "
        "patch('healthzip.ui.report_jobs.submit_report',side_effect=capture), "
        "patch('healthzip.ui.report_jobs.poll_report',return_value={'status':'pending','elapsed_seconds':0}):\n"
        " _render_period_preview(repo,'Asia/Shanghai','周月复盘')\nrepo.close()"
    )
    app = AppTest.from_string(script).run(timeout=30)
    app.button(key="generate_period_report").click().run(timeout=30)
    assert not app.exception
    assert app.session_state["submitted_cutoff"] == "2026-11-17T10:11:00+00:00"
    app.run(timeout=30)
    assert app.button(key="generate_period_report").disabled
    assert app.session_state["submit_count"] == 1
