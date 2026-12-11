"""One report can reuse its library without freezing live source authority."""
import json
import os
import sqlite3
from contextlib import closing
from copy import deepcopy

import pytest
from test_repair_question_evidence import add_claim

import healthzip.knowledge
from healthzip.analytics import body_metrics
from healthzip.db.repository import Repository
from healthzip.knowledge import KnowledgeWorkbench
from healthzip.workflows import reports
from healthzip.workflows.period_report import create_report
from tests.monthly_report_v3_fixture import seed_monthly_v3

CURRENT = {"window_start": "2026-11-01T00:00:00+00:00", "window_end": "2026-12-01T00:00:00+00:00",
           "cutoff_time": "2026-12-01T00:00:00+00:00", "timezone": "UTC"}
SLEEP = {"fact_id": "synthetic-pairing", "value": {"groups": [{"paired_session_count": 1}]}}


def _seed(kb):
    add_claim(kb, "period-method", "W6", ["measurement"])
    add_claim(kb, "sleep-method", "SLEEP-STRENGTH", ["measurement", "comparison", "mechanism_or_exception"])


def _factory(monkeypatch):
    opened = []

    def factory(root):
        workbench = KnowledgeWorkbench(root, environment_kind="synthetic_test")
        entry = {"workbench": workbench, "closed": 0, "tally_scans": 0,
                 "in_report_scope": reports._REPORT_QUESTION_SOURCES.get() is not None}
        opened.append(entry)
        close = workbench.close

        def trace(statement):
            if "COUNT(*) AS excluded_unit_count" in statement:
                entry["tally_scans"] += 1

        def closed():
            entry["closed"] += 1
            close()

        workbench.lib.sources.set_trace_callback(trace)
        workbench.close = closed
        return workbench

    monkeypatch.setattr(healthzip.knowledge, "KnowledgeWorkbench", factory)
    return opened


def _stub_question(monkeypatch):
    monkeypatch.setattr(body_metrics, "analyze_questions", lambda *a, **kw: [
        {"id": "W6", "title": "Synthetic scope question", "report_status": "available", "rows": [], "steps": []}])


def _pair(repo, root):
    questions = reports.period_questions(repo, CURRENT, period="month", knowledge_root=root, cycle_enabled=False)
    return reports.append_sleep_strength_question(questions, SLEEP, root)


def _without_audit_ids(value):
    if isinstance(value, dict):
        return {key: _without_audit_ids(item) for key, item in value.items() if key != "audit_id"}
    if isinstance(value, list):
        return [_without_audit_ids(item) for item in value]
    return value


def _audits(kb):
    if not kb.lib.sources.execute("SELECT 1 FROM sqlite_master WHERE name='metric_retrieval_audit'").fetchone():
        return 0
    return kb.lib.sources.execute("SELECT count(*) FROM metric_retrieval_audit").fetchone()[0]


def test_shared_producers_keep_all_evidence_and_audits_with_one_tally_scan(kb, tmp_path, monkeypatch,
                                                                        record_testsuite_property):
    _seed(kb)
    _stub_question(monkeypatch)
    opened = _factory(monkeypatch)
    with closing(Repository(tmp_path / "synthetic.sqlite3")) as repo:
        before = _audits(kb)
        separate = _pair(repo, kb.root)
        separate_audits = _audits(kb) - before
        assert len(opened) == 2 and sum(item["tally_scans"] for item in opened) == 2
        assert all(item["closed"] == 1 for item in opened)
        opened.clear()
        before = _audits(kb)
        with reports.report_question_sources(kb.root):
            shared = _pair(repo, kb.root)
            assert len(opened) == 1 and opened[0]["closed"] == 0
        assert opened[0]["closed"] == 1 and opened[0]["tally_scans"] == 1
        assert _audits(kb) - before == separate_audits
        assert _without_audit_ids(shared) == _without_audit_ids(separate)
    record_testsuite_property("report_source_scope_counts", json.dumps({
        "separate_workbenches": 2, "shared_workbenches": 1, "separate_tally_scans": 2,
        "shared_tally_scans": opened[0]["tally_scans"], "retrieval_audits_preserved": separate_audits}))


@pytest.mark.parametrize("changed", ["claim", "rights"])
@pytest.mark.parametrize("other_connection", [False, True])
def test_live_revocation_between_question_producers_is_not_cached(kb, tmp_path, monkeypatch,
                                                                changed, other_connection):
    _seed(kb)
    _stub_question(monkeypatch)
    opened = _factory(monkeypatch)
    with closing(Repository(tmp_path / "synthetic.sqlite3")) as repo, reports.report_question_sources(kb.root):
        questions = reports.period_questions(repo, CURRENT, period="month", knowledge_root=kb.root, cycle_enabled=False)
        assert [item["claim_id"] for item in questions[0]["evidence"]["items"]] == ["period-method"]
        original = deepcopy(questions)
        current = kb if other_connection else opened[0]["workbench"]
        if changed == "claim":
            current.core_state("claim", "sleep-method", "1", "revoked", actor="Synthetic", rationale="Between producers")
        else:
            with current.lib.sources:
                current.lib.sources.execute("UPDATE version SET rights_json=? WHERE source_id='sleep-method'",
                                            (json.dumps({"index_allowed": False, "license_id": "CC0"}),))
        reports.append_sleep_strength_question(questions, SLEEP, kb.root)
        assert questions[-1]["evidence"]["items"] == []
        assert questions[0] == original[0]
        assert len(opened) == 1  # Live checks, rather than reopening, see the revocation.


def test_atomic_database_replacement_reopens_the_new_inode(kb, tmp_path, monkeypatch):
    _seed(kb)
    replacement = tmp_path / "replacement-sources.sqlite3"
    with closing(sqlite3.connect(replacement)) as db:
        kb.lib.sources.backup(db)
        with db:
            db.execute("UPDATE source SET scientific_state='withdrawn',scientific_epoch=scientific_epoch+1")
    _stub_question(monkeypatch)
    opened = _factory(monkeypatch)
    with closing(Repository(tmp_path / "synthetic.sqlite3")) as repo, reports.report_question_sources(kb.root):
        questions = reports.period_questions(repo, CURRENT, period="month", knowledge_root=kb.root, cycle_enabled=False)
        assert questions[0]["evidence"]["items"]
        original_inode = (kb.root / "sources.sqlite3").stat().st_ino
        os.replace(replacement, kb.root / "sources.sqlite3")
        assert (kb.root / "sources.sqlite3").stat().st_ino != original_inode
        reports.append_sleep_strength_question(questions, SLEEP, kb.root)
        assert questions[-1]["evidence"]["items"] == []
        assert len(opened) == 2 and opened[0]["closed"] == 1
    assert opened[1]["closed"] == 1


def test_other_library_and_scope_exit_cannot_reuse_an_open_workbench(kb, tmp_path, monkeypatch):
    _seed(kb)
    other_root = tmp_path / "other-kb"
    with closing(KnowledgeWorkbench(other_root, environment_kind="synthetic_test")) as other:
        add_claim(other, "foreign-method", "SLEEP-STRENGTH", ["measurement"])
    _stub_question(monkeypatch)
    opened = _factory(monkeypatch)
    with closing(Repository(tmp_path / "synthetic.sqlite3")) as repo:
        with pytest.raises(RuntimeError, match="scope exit"):
            with reports.report_question_sources(kb.root):
                questions = reports.period_questions(repo, CURRENT, period="month", knowledge_root=kb.root, cycle_enabled=False)
                reports.append_sleep_strength_question(questions, SLEEP, other_root)
                assert [item["claim_id"] for item in questions[-1]["evidence"]["items"]] == ["foreign-method"]
                raise RuntimeError("scope exit")
        assert len(opened) == 2 and all(item["closed"] == 1 for item in opened)
        _pair(repo, kb.root)
        assert len(opened) == 4 and all(item["closed"] == 1 for item in opened)


@pytest.mark.parametrize("missing", [False, True])
def test_missing_and_failed_libraries_keep_the_existing_fact_statuses(tmp_path, monkeypatch, missing):
    root = tmp_path / "missing-or-failed"
    if not missing:
        root.mkdir()
        for name in ("sources.sqlite3", "theories.sqlite3"):
            (root / name).touch()
    _stub_question(monkeypatch)

    def fail(root):
        raise ValueError("synthetic library unavailable")

    monkeypatch.setattr(healthzip.knowledge, "KnowledgeWorkbench", fail)
    with closing(Repository(tmp_path / "synthetic.sqlite3")) as repo, reports.report_question_sources(root):
        questions = _pair(repo, root)
    for question in questions:
        assert question["evidence"] == {"status": "not_configured" if missing else "service_failure",
            "items": [], "reason": "local_knowledge_store_missing" if missing else "ValueError"}


def test_real_report_assembly_uses_one_source_scope(kb, tmp_path, monkeypatch, record_testsuite_property):
    _seed(kb)
    opened = _factory(monkeypatch)
    with closing(Repository(tmp_path / "synthetic-report.sqlite3")) as repo:
        seeded = seed_monthly_v3(repo)
        report = create_report(repo, seeded["analysis"], period="month", report_month="2026-11", knowledge_root=kb.root)
    scoped = [item for item in opened if item["in_report_scope"]]
    assert len(scoped) == 1 and scoped[0]["closed"] == 1 and scoped[0]["tally_scans"] == 1
    assert report["reading_view"] and report["markdown"]
    record_testsuite_property("actual_assemble_source_scope", json.dumps({
        "source_scope_workbenches": len(scoped), "tally_scans": scoped[0]["tally_scans"],
        "actual_frozen_report_generated": True}))
