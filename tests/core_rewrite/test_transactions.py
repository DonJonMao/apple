"""An inner success must remain reversible until the caller commits."""

import sqlite3
from contextlib import closing

import pytest

from healthzip.analytics.v13 import persist
from healthzip.db.repository import Repository
from healthzip.training import TrainingService
from healthzip.training.catalog_media import fetch_media, reuse_media_cache
from healthzip.workflows import WorkflowRequest, check_current_use, run_workflow
from healthzip.workflows.period_report import create_report
from healthzip.workflows.report_objects import save_content


def _state(repo):
    tables = ("strength_session", "training_event", "training_effect", "training_publication",
              "training_invalidation", "fact_publication", "workflow_use_check", "analysis_run",
              "report_content_object", "catalog_media")
    return {table: list(map(tuple, repo.rows(f"SELECT * FROM {table} ORDER BY 1"))) for table in tables}


@pytest.mark.parametrize("operation", ["check", "reuse", "fetch", "analysis", "content"])
def test_inner_success_keeps_outer_training_unpublished(tmp_path, operation):
    path = tmp_path / "training.db"
    root = tmp_path / "missing"
    with closing(Repository(path)) as repo, closing(Repository(path, read_only=True)) as observer:
        svc = TrainingService(repo)
        svc.start_session("preserved", event_id="first")
        run = run_workflow(repo, WorkflowRequest("W2"), knowledge_root=root)
        with repo.transaction():
            repo.conn.execute("""INSERT INTO catalog_media VALUES
                ('item','a','v','image','{"original_url":"synthetic"}',1,'pending',NULL,NULL,NULL,NULL)""")
        before = _state(observer)
        with pytest.raises(InterruptedError), repo.transaction(immediate=True):
            svc.start_session("rollback", event_id="second")
            if operation == "check":
                check_current_use(repo, run["run_id"], knowledge_root=root)
                assert repo.one("SELECT 1 FROM workflow_use_check WHERE run_id=?", (run["run_id"],))
            elif operation == "reuse":
                assert reuse_media_cache(repo, observer)["attached_verified_media"] == 0
            elif operation == "fetch":
                def offline(url):
                    raise OSError("synthetic failure")
                assert len(fetch_media(repo, tmp_path / "cache", downloader=offline)["failed"]) == 1
                assert repo.one("SELECT fetch_status FROM catalog_media WHERE media_id='item'")[0] == "failed"
            elif operation == "analysis":
                run_id = persist(repo, {"cutoff_time": "2026-03-05T10:00:00Z", "algorithm_version": "synthetic",
                                        "data_hash": "fixture", "data_version": svc.data_version()})
                assert repo.one("SELECT 1 FROM analysis_run WHERE run_id=?", (run_id,))
            else:
                manifest = save_content(repo, {"analysis_run_id": "synthetic", "period": "week",
                                               "version": "synthetic", "current": {}})
                assert repo.one("SELECT 1 FROM report_content_object WHERE object_id=?", (manifest["reading_ref"],))
            assert repo.conn.in_transaction
            assert _state(observer) == before
            raise InterruptedError
    with closing(Repository(path, read_only=True)) as reopened:
        assert _state(reopened) == before


def test_issuing_a_report_rejects_pending_edits_before_writing(tmp_path):
    with closing(Repository(tmp_path / "reports.db")) as repo, repo.transaction():
        repo.conn.execute("INSERT INTO schema_meta VALUES('pending','caller')")
        before = repo.conn.total_changes
        with pytest.raises(ValueError, match="save_pending_edits_before_report"):
            create_report(repo, {"cutoff_time": "2026-03-05T10:00:00Z", "timezone": "Asia/Shanghai"},
                          period="week", knowledge_root=tmp_path / "missing")
        assert repo.conn.in_transaction and repo.conn.total_changes == before


def test_interrupted_content_freeze_rolls_back_all_objects_only(tmp_path):
    path = tmp_path / "content.db"
    with closing(Repository(path)) as repo, repo.transaction():
        repo.conn.execute("INSERT INTO schema_meta VALUES('pending','caller')")
        repo.conn.execute("""CREATE TEMP TRIGGER refuse_reading BEFORE INSERT ON report_content_object
            WHEN NEW.kind='report-reading-view' BEGIN SELECT RAISE(ABORT,'stop freeze'); END""")
        with pytest.raises(sqlite3.IntegrityError, match="stop freeze"):
            save_content(repo, {"analysis_run_id": "synthetic", "version": "v", "period": "week",
                                "current": {}, "explanation_inputs": {"raw": "fixture"}})
        assert repo.conn.in_transaction
        assert not repo.one("SELECT 1 FROM report_content_object")
    with closing(Repository(path, read_only=True)) as reopened:
        assert reopened.one("SELECT value FROM schema_meta WHERE key='pending'")[0] == "caller"
        assert not reopened.one("SELECT 1 FROM report_content_object")


def test_registration_uses_the_original_activation_not_a_fresh_path(tmp_path, monkeypatch):
    from healthzip.advice import _register_parameters
    from healthzip.db import workspace

    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    path = tmp_path / "private.db"
    old = workspace.activate(path, create=True)
    with closing(Repository(path)) as stale:
        workspace.activate(path, expected=old["activation_id"])
        with pytest.raises(workspace.WorkspaceError):
            _register_parameters(stale, {"id": "x"}, {}, [40, 45], "synthetic")
    with closing(Repository(path)) as live:
        assert not live.one("SELECT 1 FROM sqlite_master WHERE name='parameter_version'")
        _register_parameters(live, {"id": "x"}, {}, [40, 45], "synthetic")
    with closing(Repository(path, read_only=True)) as reader:
        assert reader.one("SELECT count(*) FROM parameter_version")[0] == 2


def test_registry_never_commits_an_existing_transaction(tmp_path):
    from healthzip.science.registry import ParameterRegistry

    path = tmp_path / "science.db"
    with closing(ParameterRegistry(str(path))) as registry:
        registry.conn.execute("BEGIN IMMEDIATE")
        registry.register_family("abc", 0.05, {"declared_before": "2026-01-01T00:00:00Z", "metrics": ["test"]})
        registry.allocate_look("abc", "data", "test")
        assert registry.conn.in_transaction
        registry.conn.rollback()
    with closing(sqlite3.connect(path)) as conn:
        assert not conn.execute("SELECT 1 FROM analysis_family").fetchone()
        assert not conn.execute("SELECT 1 FROM analysis_look").fetchone()


def test_invalid_noncommitting_save_does_not_seed_or_write(tmp_path):
    with closing(Repository(tmp_path / "analysis.db")) as repo:
        before = repo.conn.total_changes
        with pytest.raises(ValueError, match="analysis_persistence_requires_caller_transaction"):
            persist(repo, {}, commit=False)
        assert repo.conn.total_changes == before
        assert not repo.conn.in_transaction


@pytest.mark.parametrize("fault", ["before_event", "before_confirmation", "after_confirmation", "lost_response"])
def test_interruption_reopens_with_original_training_receipt(tmp_path, monkeypatch, fault):
    from healthzip.db import workspace
    from healthzip.db.publication import PublicationPending, published_read

    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    path = tmp_path / "main.db"
    workspace.activate(path, create=True)

    def record(repo):
        return TrainingService(repo).start_session("second", event_id="e2")

    with closing(Repository(path)) as writer:
        TrainingService(writer).start_session("first", event_id="e1")
        before = _state(writer)
        with monkeypatch.context() as patch:
            if fault == "before_event":
                writer.conn.execute("""CREATE TEMP TRIGGER stop_event BEFORE INSERT ON training_event
                    WHEN NEW.event_id='e2' AND (SELECT count(*) FROM strength_session)=2
                    BEGIN SELECT RAISE(ABORT,'stop before receipt'); END""")
                with pytest.raises(sqlite3.IntegrityError, match="stop before receipt"):
                    record(writer)
            elif fault == "before_confirmation":
                writer.conn.execute("""CREATE TEMP TRIGGER stop_confirmation BEFORE UPDATE OF published_us
                    ON fact_publication BEGIN SELECT RAISE(ABORT,'stop before confirmation'); END""")
                with pytest.raises(PublicationPending):
                    record(writer)
            elif fault == "after_confirmation":
                def interrupt(path, state):
                    assert state["watermark"][0] == 2
                    raise OSError("selector unavailable")
                patch.setattr(workspace, "_save", interrupt)
                with pytest.raises(PublicationPending):
                    record(writer)
            else:
                record(writer)
    with closing(Repository(path, read_only=True)) as raw:
        if fault == "before_event":
            assert _state(raw) == before
        else:
            assert raw.one("SELECT count(*) FROM strength_session")[0] == 2
            stamp = raw.one("SELECT published_us FROM fact_publication WHERE sequence=2")[0]
            assert (stamp is None) == (fault == "before_confirmation")
            if stamp is None:
                with pytest.raises(PublicationPending), published_read(raw):
                    pytest.fail("unconfirmed facts became visible")
        receipt = raw.one("SELECT result_json FROM training_event WHERE event_id='e2'")
        assert workspace.active()["watermark"][0] == (2 if fault == "lost_response" else 1)
    with closing(Repository(path)) as recovered:
        replay = record(recovered)
        assert bool(replay.get("replayed")) == (fault != "before_event")
        assert record(recovered)["replayed"]
    with closing(Repository(path, read_only=True)) as final:
        state = _state(final)
        assert [r[0] for r in final.rows("SELECT event_id FROM training_event ORDER BY event_id")] == ["e1", "e2"]
        assert len(state["strength_session"]) == len(state["training_effect"]) == len(state["training_invalidation"]) == 2
        if receipt is not None:
            assert final.one("SELECT result_json FROM training_event WHERE event_id='e2'") == receipt
        marker = final.one("""SELECT p.sequence,p.published_at,p.publication_id FROM training_publication t
                            JOIN fact_publication p USING(sequence) WHERE t.event_id='e2'""")
        assert marker[0] == 2 and all(marker) and list(marker) == workspace.active()["watermark"]
