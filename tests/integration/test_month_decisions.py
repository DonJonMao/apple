"""Compare independently known calendar choices, publications and frozen observations."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime
from threading import Barrier, Event, local

import pytest

from healthzip.analytics.cache import clear
from healthzip.db import publication
from healthzip.db.repository import Repository
from healthzip.training.service import TrainingService
from healthzip.workflows import muscle_judgment, period_report
from healthzip.workflows.observation_followup import _report_candidates, prior_issues
from healthzip.workflows.period_report import (
    create_report,
    explain_month,
    load_report,
    open_month,
    report_identity_for_request,
)
from healthzip.workflows.report_catalog import (
    month_explanations,
    month_request,
    report_history_page,
)
from healthzip.workflows.report_objects import audit_bundle
from tests.integration.test_followup_conditions import _visit
from tests.integration.test_followup_conditions import repo as repo
from tests.integration.test_month_archive import MONTH, _counts, _issue
from tests.integration.test_muscle_judgment_issuance import _checked, _runtime
from tests.integration.test_muscle_judgment_issuance import seeded as seeded
from tests.integration.test_report_month_identity import END, ZONE
from tests.muscle_judgment_fixture import BENCH, CHEST, _session, report_clock, training_clock
from tests.sleep_strength_fixture import import_sleep
from tests.synthetic_arrival import publication_at

NEXT = "2026-12-07T12:00:00+08:00"


@pytest.mark.parametrize("old", [True, False])
@pytest.mark.parametrize("count,official", [(2, False), (6, True)])
def test_month_classification_survives_missing_kind(repo, monkeypatch, old, count, official):
    _visit(repo, 20, 8)
    with monkeypatch.context() as patch, report_clock(END), publication_at(END):
        if old:
            # Before revision 17 there was neither a type marker nor a directory.
            patch.setattr(period_report, "month_kind", lambda *_: None)
        month = _issue(repo, display_count=count)
    rid = month["report_id"]
    original = audit_bundle(repo, rid)
    _session(repo, "2026-12-03", {BENCH: 10}, order=(BENCH,), target=CHEST)
    basis = prior_issues(repo, NEXT, "strict")
    assert (rid in basis["issues"]) == official
    for selection in (None, basis):
        assert (rid in dict(_report_candidates(repo, basis=selection))) == official
    assert bool(open_month(repo, MONTH)) == official
    week = create_report(repo, {"cutoff_time": NEXT, "timezone": ZONE},
                         period="week", week_start="2026-11-30")
    action, = week["multi_period"]["observation_summary"]["actions"]
    assert (action.get("prior_observation", {}).get("source_id") == rid) == official
    if official:
        assert (action["followup"]["before"], action["followup"]["after"]) == (8, 10)
    assert month == load_report(repo, rid)
    assert original == audit_bundle(repo, rid)


def test_overlap_reads_confirmed_winner_on_both_first_attempts(tmp_path, monkeypatch):
    path = tmp_path / "race.sqlite"
    with closing(Repository(path)) as db:
        TrainingService(db)
    local_state = local()
    prepared, committed, handoff = Barrier(2, timeout=20), Event(), Event()
    begin, confirm = publication.PublicationConnection.begin_write, publication._confirm

    def pause_confirmation(conn, **kw):
        if local_state.first and local_state.signing:
            committed.set()
            assert handoff.wait(20)
        return confirm(conn, **kw)

    def release(conn, **kw):
        try:
            return begin(conn, **kw)
        except publication.PublicationPending:
            assert not conn.in_transaction
            handoff.set()
            raise

    def issue(first):
        local_state.first, local_state.signing = first, False

        def stage(name):
            if name == "保存冻结版本":
                prepared.wait()
                local_state.signing = True
                if not first:
                    assert committed.wait(20)

        with closing(Repository(path)) as db:
            return _issue(db, str(first), cutoff=END if first else NEXT, progress=stage)

    with monkeypatch.context() as patch, ThreadPoolExecutor(2) as pool:
        patch.setattr(publication, "_confirm", pause_confirmation)
        patch.setattr(publication.PublicationConnection, "begin_write", release)
        first, second = pool.map(issue, [True, False])
    assert committed.is_set() and handoff.is_set()
    assert first == second
    with closing(Repository(path)) as db:
        before = _counts(db)
        assert before[:4] == (1, 1, 1, 1)
        assert _issue(db, "True") == _issue(db, "False", cutoff=NEXT) == first
        assert _counts(db) == before


def test_unconfirmed_month_is_not_readable_by_request_address_or_id(tmp_path):
    path = tmp_path / "blocked.sqlite"
    with closing(Repository(path)) as writer, closing(Repository(path)) as reader:
        writer.conn.execute("""CREATE TEMP TRIGGER interrupt BEFORE UPDATE OF published_us
            ON fact_publication WHEN NEW.input_change=0 BEGIN SELECT RAISE(ABORT,'stop'); END""")
        with pytest.raises(publication.PublicationPending):
            _issue(writer)
        rid = reader.one("SELECT report_id FROM month_archive")[0]
        assert report_history_page(reader)["items"] == []
        for operation in [lambda: load_report(reader, rid), lambda: open_month(reader, MONTH),
                          lambda: audit_bundle(reader, rid),
                          lambda: _issue(reader), lambda: _issue(reader, "second")]:
            with pytest.raises(publication.PublicationPending):
                operation()
        assert _counts(reader)[:4] == (1, 1, 1, 0)
    with closing(Repository(path)) as recovered:
        assert _issue(recovered)["report_id"] == rid
        assert _issue(recovered, "second") == open_month(recovered, MONTH)
        assert _counts(recovered)[:4] == (1, 1, 1, 1)


def _original(db, knowledge):
    return create_report(db, {"cutoff_time": END, "timezone": ZONE}, period="month", report_month=MONTH,
                         knowledge_root=knowledge, request_id="facts")


def _explain(db, knowledge, facts, request, key):
    return explain_month(db, facts["report_id"], judgment_request=request, request_id=key,
                         request_owner="owner", request_scope="month", knowledge_root=knowledge)


def test_frozen_explanation_ignores_later_records_and_live_history(seeded, monkeypatch):
    database, knowledge, fixture = seeded
    calls = []

    def transport(_endpoint, _config, request, _timeout):
        calls.append(request)
        return _checked(request)

    def reject_live_lookup(*args, **kwargs):
        pytest.fail("historical explanation consulted live training or advice")

    request = _runtime(transport)
    with closing(Repository(database)) as db:
        facts = _original(db, knowledge)
        bundle = audit_bundle(db, facts["report_id"])
        assert _explain(db, knowledge, facts, request, "before") == facts
        assert len(calls) == 1
        service = TrainingService(db)
        with training_clock("2026-12-15T17:00:00+08:00"):
            group = fixture["records"]["2026-11-23"][BENCH]
            service.edit_set(group["set_uuid"], {"reps": 17}, base_revision=group["revision"])
            service.start_session("later-session")
        with publication_at("2026-12-16T10:00:00+08:00"):
            import_sleep(db, datetime.fromisoformat("2026-11-23T17:00:00+08:00"), 256,
                         available_at="2026-12-16T10:00:00+08:00", namespace="late-watch")
        clear()
        monkeypatch.setattr(muscle_judgment, "_prior_judgments", reject_live_lookup)
        monkeypatch.setattr(muscle_judgment, "_changes_since", reject_live_lookup)
        for _ in range(2):
            assert _explain(db, knowledge, facts, request, "after") == facts
        assert len(calls) == 2 and calls[0] == calls[1]
        after, before = month_explanations(db, facts)
        for field in ("input_record_refs", "source_refs", "prior_comparison"):
            assert after["muscle_judgments"][0][field] == before["muscle_judgments"][0][field]
        assert month_request(db, report_identity_for_request("after"))["explanation_status"] == "completed"
        assert open_month(db, MONTH) == facts
        assert audit_bundle(db, facts["report_id"]) == bundle


@pytest.mark.parametrize("restored", [False, True])
def test_uncertain_explanation_delivery_never_resends_on_same_request(seeded, restored):
    import sqlite3

    database, knowledge, _ = seeded
    calls = []

    def transport(_endpoint, _config, request, _timeout):
        calls.append(request)
        return _checked(request)

    request = _runtime(transport)
    with closing(Repository(database)) as db:
        facts = _original(db, knowledge)
        db.conn.execute("""CREATE TEMP TRIGGER stop BEFORE INSERT ON report_content_object
            WHEN NEW.kind='month-explanation' BEGIN SELECT RAISE(IGNORE); END""")
        with pytest.raises(ValueError, match="explanation_mismatch"):
            _explain(db, knowledge, facts, request, "lost")
        assert not list(month_explanations(db, facts))
        if restored:
            database = database.with_name("restored.sqlite")
            with closing(sqlite3.connect(database)) as backup:
                db.conn.backup(backup)
    clear()
    with closing(Repository(database)) as db:
        with pytest.raises(ValueError, match="uncertain"):
            _explain(db, knowledge, facts, request, "lost")
        assert len(calls) == 1 and open_month(db, MONTH) == facts
        with pytest.raises(ValueError, match="uncertain"):
            _issue(db, "lost")
        assert not month_request(db, report_identity_for_request("lost"))
        assert _explain(db, knowledge, facts, request, "explicit-new") == facts
        assert len(calls) == 2 and len(list(month_explanations(db, facts))) == 1


@pytest.mark.parametrize("change", ["model_failure", "knowledge", "workspace", "revoked", "missing"])
def test_explanation_rechecks_authority_and_inputs_at_delivery(seeded, change):
    from urllib.error import URLError

    from healthzip.ai.consent import NetworkConsent

    database, knowledge, _ = seeded
    consent, calls = NetworkConsent(True), []

    def transport(_endpoint, _config, payload, _timeout):
        calls.append(payload)
        if change == "model_failure":
            raise URLError("synthetic outage")
        if change == "knowledge":
            (knowledge / "theories.sqlite3").rename(knowledge / "retired.sqlite3")
        if change == "workspace":
            with db.transaction():
                db.conn.execute("UPDATE schema_meta SET value='replaced' WHERE key='activation_id'")
        return _checked(payload)

    request = _runtime(transport, consent=consent)
    with closing(Repository(database)) as db:
        facts = _original(db, knowledge)
        if change == "revoked":
            consent.set_allowed(False)
        if change == "missing":
            with db.transaction():
                db.conn.execute("DELETE FROM report_content_object WHERE kind='month-explanation-inputs'")
        for _ in range(2):
            assert _explain(db, knowledge, facts, request, change) == facts
        assert len(calls) == int(change not in ("missing", "revoked"))
        assert not list(month_explanations(db, facts))
        assert load_report(db, facts["report_id"])["markdown"] == facts["markdown"]
        result = month_request(db, report_identity_for_request(change))
        assert result["explanation_status"] in {"not_run", "failed"} and result["reason_code"]


def test_legacy_custom_month_cannot_supply_model_comparison(seeded, monkeypatch):
    path, knowledge, _ = seeded

    def transport(_endpoint, _config, payload, _timeout):
        return _checked(payload)

    with closing(Repository(path)) as db:
        with monkeypatch.context() as patch, report_clock(END), publication_at(END):
            patch.setattr(period_report, "month_kind", lambda *_: None)
            report = create_report(db, {"cutoff_time": END, "timezone": ZONE}, period="month",
                                   report_month=MONTH, knowledge_root=knowledge, display_count=2,
                                   judgment_request=_runtime(transport))
        assert report["muscle_judgments"][0]["status"] == "completed"
        assert not list(muscle_judgment._report_judgment_previews(db, NEXT, [CHEST], "local"))
        assert not list(_report_candidates(db)) and open_month(db, MONTH) is None
        # An unreadable calendar address cannot grant the permissions of a week.
        rid = report["report_id"]
        with db.transaction():
            db.conn.execute("UPDATE joint_period_report SET payload_json=json_remove(payload_json,'$.report_month') "
                            "WHERE report_id=?", (rid,))
        assert prior_issues(db, NEXT, "strict")["issues"][rid]["eligibility"] == "unverified"
        assert dict(_report_candidates(db))[rid]["invalid_index"]
        with pytest.raises(ValueError, match="history_unverified"):
            list(muscle_judgment._report_judgment_previews(db, NEXT, [CHEST], "local"))


def test_an_actual_workspace_switch_during_explanation_cannot_publish(seeded, tmp_path, monkeypatch):
    from healthzip.db import workspace

    database, knowledge, _ = seeded
    monkeypatch.setenv("HOME", str(tmp_path))
    state = workspace.activate(database)
    other = tmp_path / "other.sqlite3"
    sent = []

    def transport(_endpoint, _config, payload, _timeout):
        sent.append(payload)
        workspace.activate(other, create=True, expected=state["activation_id"])
        return _checked(payload)

    with closing(Repository(database)) as db:
        facts = _original(db, knowledge)
        with pytest.raises(workspace.WorkspaceError):
            _explain(db, knowledge, facts, _runtime(transport), "switch")
        assert len(sent) == 1
        assert not list(month_explanations(db, facts))
        assert _counts(db)[:4] == (1, 1, 1, 0)
    with closing(Repository(other)) as db:
        assert _counts(db)[:4] == (0, 0, 0, 0)


@pytest.mark.parametrize("change", ["custom_window", "source", "retrospective"])
def test_six_legacy_periods_alone_are_not_proof_of_an_official_issue(repo, monkeypatch, change):
    _visit(repo, 20, 8)
    selection = {}
    if change == "custom_window":
        selection["comparison_window"] = {"start": "2026-10-10T00:00:00+08:00",
                                          "end": "2026-10-12T00:00:00+08:00"}
    elif change == "source":
        selection["source_filter"] = ["synthetic-alternate"]
    with monkeypatch.context() as patch, report_clock(END), publication_at(END):
        patch.setattr(period_report, "month_kind", lambda *_: None)
        view = {"cutoff_time": END, "timezone": ZONE, "selection_context": selection}
        old = create_report(repo, view, period="month", report_month=MONTH, display_count=6,
                            mode="retrospective" if change == "retrospective" else "strict")
    assert len(old["multi_period"]["periods"]) == 6
    assert not open_month(repo, MONTH)
    assert not prior_issues(repo, NEXT, "strict")["issues"]
    assert not list(_report_candidates(repo))
    assert load_report(repo, old["report_id"]) == old
