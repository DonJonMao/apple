"""Use independent client inputs and actual SQLite and loopback boundaries."""

import json
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from pathlib import Path
from threading import Barrier, Thread
from unittest.mock import patch

import pytest

from healthzip.analytics.cache import cached
from healthzip.db import workspace
from healthzip.db.backup import backup_database, restore_database
from healthzip.db.repository import Repository
from healthzip.sync_server import HealthZipHTTPServer
from healthzip.ui.report_jobs import report_slot
from healthzip.workflows.period_report import create_report, load_report
from tests.reliability.test_workspace_edges import child_exit
from tests.unit.test_sync_server import _payload, _request

TOKEN = "synthetic-receiver"


@contextmanager
def receiver(path):
    with HealthZipHTTPServer(("127.0.0.1", 0), path, TOKEN, 2**20) as http:
        worker = Thread(target=http.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
        worker.start()
        try:
            yield http.server_address[1]
        finally:
            http.shutdown()
            worker.join(10)


def test_first_import_cannot_silently_create_a_second_database(tmp_path):
    def run(name):
        folder = tmp_path / name
        folder.mkdir()
        source = folder / "input.json"
        data = json.dumps(_payload()).encode()
        source.write_bytes(data)
        result = subprocess.run(
            [sys.executable, "-m", "healthzip", "--db-path", "main.db", "import-json", "input.json"],
            cwd=folder, capture_output=True,
            env={**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[2] / "src")},
        )
        assert source.read_bytes() == data
        return result.returncode

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(run, ("left", "right")))
    assert results.count(0) == 1
    path, = tmp_path.glob("*/main.db")
    assert workspace.active()["path"] == str(path)
    with closing(Repository(path)) as repo:
        assert repo.count("health_sample") == 1


@pytest.mark.parametrize("first", ["ui", "receiver", "concurrent"])
def test_receiver_and_page_share_one_activation_and_timezone_is_only_a_preference(tmp_path, first):
    path = tmp_path / "shared.db"
    if first == "ui":
        workspace.open_target(path, create=True)
    if first == "concurrent":
        barrier = Barrier(2)

        def page():
            barrier.wait()
            return workspace.open_target(path, create=True)

        with ThreadPoolExecutor(max_workers=1) as pool:
            result = pool.submit(page)
            barrier.wait()
            with receiver(path) as port:
                assert _request(port, "/health")[0] == 200
                assert result.result()["activation_id"] == workspace.active()["activation_id"]
    with receiver(path) as port:
        current = workspace.open_target(path)
        code, data = _request(port, "/v1/training/bootstrap", token=TOKEN)
        assert code == 200
        assert current["activation_id"] == data["activation_id"]
        assert current["workspace_uuid"] == data["workspace_uuid"]
        payload = {k: data[k] for k in ("workspace_uuid", "activation_id", "protocol")}
        payload.update(device_id="test", events=[dict(event_id="first", operation="start_session",
                                                      arguments={"session_id": "s"})])
        changed = workspace.activate(path, "Asia/Tokyo", expected=current["activation_id"])
        assert changed == {**current, "timezone": "Asia/Tokyo"}
        assert workspace.activate(path, "Asia/Tokyo", expected=current["activation_id"], settings=True) == changed
        assert _request(port, "/v1/training/events", payload, TOKEN)[1]["results"][0]["status"] == "applied"
    with receiver(path) as port:
        assert _request(port, "/v1/training/events", payload, TOKEN)[1]["results"][0]["result"]["replayed"]
        assert workspace.active()["timezone"] == "Asia/Tokyo"
    with closing(Repository(path)) as db:
        assert db.count("strength_session") == 1


def test_restore_then_switch_back_refuses_old_exporters_before_inbox(tmp_path):
    a, b = tmp_path / "first/data.db", tmp_path / "second/data.db"
    with receiver(a) as old:
        before = workspace.active()
        restore_database(backup_database(a, tmp_path / "backup.db"), b)
        middle = workspace.activate(b, expected=before["activation_id"])
        assert _request(old, "/health")[0] == 409
        current = workspace.activate(a, expected=middle["activation_id"])
        assert current["activation_id"] != before["activation_id"]
        assert _request(old, "/health")[0] == 409
        with receiver(a) as live:
            for route in ("health", "strength"):
                url = "/v1/ingest/" + route
                for data in [_payload(), {**_payload(), "activation_id": before["activation_id"],
                                         "workspace_uuid": before["workspace_uuid"]}]:
                    for port in (old, live):
                        assert _request(port, url, data, TOKEN)[0] == 409
            assert not any(p.parent.joinpath("inbox").exists() for p in (a, b))
            data = dict(_payload(), activation_id=current["activation_id"], workspace_uuid=current["workspace_uuid"])
            assert _request(live, "/v1/ingest/health", data, TOKEN)[1]["new"] == 1


@pytest.mark.parametrize("cancel", [False, True])
def test_exit_during_first_schema_can_continue_or_cancel_without_unlinking_data(tmp_path, cancel):
    path = tmp_path / "first.db"

    def interrupt():
        with patch.object(Repository, "_migrate_schema", lambda *_: os._exit(76)):
            workspace.activate(path, create=True)

    child_exit(interrupt)
    assert path.is_file()
    if cancel:
        before = path.read_bytes()
        assert workspace.activate(None, resume="back")["state"] == "cancelled"
        assert path.read_bytes() == before and workspace.active() is None
    else:
        assert workspace.activate(None, resume="continue")["path"] == str(path)
        with closing(Repository(path)) as db:
            assert db.one("SELECT count(*) FROM training_event")[0] == 0


def test_identical_requests_and_filenames_stay_local(tmp_path, monkeypatch):
    # The database, job key, cached value and download are each checked independently.
    from tests.integration.test_followup_conditions import _visit
    from tests.muscle_judgment_fixture import BENCH, EQUIPMENT, training_clock

    records = []
    for user, reps in [("one", 7), ("two", 12)]:
        folder = tmp_path / user
        monkeypatch.setenv("HOME", str(folder))
        db = folder / "same.db"
        workspace.open_target(db, create=True)
        with closing(Repository(db)) as repo:
            from healthzip.training import TrainingService

            key, kind, *_ = EQUIPMENT[BENCH]
            with training_clock("2026-10-01T12:00:00+08:00"):
                TrainingService(repo).create_equipment(key, kind, equipment_id=key)
            uid, _ = _visit(repo, 11, reps)
            assert cached(repo, "owner", {}, lambda: reps) == reps
            params = dict(cutoff_time="2026-12-01T00:00:00+08:00", timezone="Asia/Shanghai")
            options = dict(period="month", report_month="2026-11", request_id="same")
            with pytest.raises(ValueError, match="unsupported_report_user"):
                create_report(repo, dict(params, user_id="unknown"), **options)
            report = create_report(repo, params, **options)
            text = load_report(repo, report["report_id"])["markdown"]
            assert uid in text and str(reps) + " 次" in text
            records.append((report_slot(db, None, "same"), uid, text))
    assert records[0][0] != records[1][0]
    assert records[0][1] not in records[1][2] and records[1][1] not in records[0][2]

def test_unrecognized_owner_is_rejected_before_receiving_files(tmp_path):
    path = tmp_path / "local.db"
    with receiver(path) as port:
        for route in ("training/events", "training/inspect", "ingest/strength", "ingest/health"):
            status, data = _request(port, "/v1/" + route, dict(_payload(), user_id="unknown"), TOKEN)
            assert (status, data["processed"]) == (400, 0)
    assert not path.with_name("inbox").exists()


def test_first_creation_does_not_adopt_another_file_after_an_interruption(tmp_path):
    path = tmp_path / "new.db"

    def interrupt():
        with patch.object(Repository, "_migrate_schema", lambda *_: os._exit(76)):
            workspace.activate(path, create=True)

    child_exit(interrupt)
    path.rename(tmp_path / "interrupted.db")
    path.write_bytes(b"another database")
    with pytest.raises(workspace.WorkspaceError, match="新建文件已变化"):
        workspace.activate(None, resume="continue")
    assert workspace.activate(None, resume="back")["state"] == "cancelled"
    assert path.read_bytes() == b"another database"


def test_desktop_restart_recovery_and_timezone_do_not_rebind_a_stale_job(tmp_path, monkeypatch):
    from streamlit.testing.v1 import AppTest

    from healthzip.training import TrainingService
    from healthzip.ui import report_jobs
    from tests.integration.test_followup_conditions import _visit
    from tests.muscle_judgment_fixture import BENCH, EQUIPMENT, training_clock

    monkeypatch.chdir(tmp_path)
    app = Path(__file__).resolve().parents[2] / "app.py"

    def desktop(state):
        page = AppTest.from_file(str(app), default_timeout=30).run()
        assert not page.exception and not page.error
        assert page.session_state["activation_id"] == state["activation_id"]
        assert page.session_state["database_path"] == state["path"]
        assert page.session_state["analysis_timezone"] == state["timezone"]
        return page

    first, restored = tmp_path / "a.db", tmp_path / "b.db"
    initial = workspace.open_target(first, create=True)
    analysis = {"cutoff_time": "2026-12-01T00:00:00+08:00", "timezone": initial["timezone"]}
    with closing(Repository(first)) as db:
        key, kind, *_ = EQUIPMENT[BENCH]
        with training_clock("2026-10-01T12:00:00+08:00"):
            TrainingService(db).create_equipment(key, kind, equipment_id=key)
        uid, _ = _visit(db, 11, 7)
        issue = create_report(db, analysis, period="month", report_month="2026-11")
        assert uid in issue["markdown"]
    stale = desktop(initial)
    changed = workspace.activate(first, "America/Los_Angeles", expected=initial["activation_id"], settings=True)
    assert changed["activation_id"] == initial["activation_id"]
    desktop(changed)
    with closing(Repository(first)) as db:
        assert load_report(db, issue["report_id"])["markdown"] == issue["markdown"]
        assert db.one("SELECT set_date FROM strength_set WHERE set_uuid=?", (uid,))[0] == "2026-11-11"

    pending = []
    monkeypatch.setattr(report_jobs, "submit_job", lambda key, worker: pending.append(worker))
    job = report_jobs.submit_report(first, cutoff_time=analysis["cutoff_time"], timezone_name=changed["timezone"],
                                    period="month", report_month="2026-10", context_id=None, revision="test")
    restore_database(backup_database(first, tmp_path / "saved.db"), restored)
    current = workspace.activate(restored, expected=initial["activation_id"])
    assert first.is_file() and Path(current["preserved"]).is_file()
    desktop(current)
    desktop(current)
    stale.run()
    assert any("先前工作区" in error.value for error in stale.error)
    with pytest.raises(workspace.WorkspaceError):
        pending[0]()
    assert report_jobs.poll_report(job, database=restored)["status"] == "expired"
    with closing(Repository(restored)) as db:
        assert db.one("SELECT count(*) FROM joint_period_report")[0] == 1
        assert load_report(db, issue["report_id"])["markdown"] == issue["markdown"]


@pytest.mark.parametrize("phase", ["prepared", "created", "committed", "selected"])
def test_first_activation_can_recover_on_either_side_of_publishing_the_selector(tmp_path, phase):
    path = tmp_path / "first.db"

    def interrupt():
        save = workspace._save

        def stop(pointer, state):
            active = state["state"] == "active"
            if phase == "committed" and active:
                os._exit(76)
            save(pointer, state)
            if phase == ("selected" if active else "created" if "created_file" in state else "prepared"):
                os._exit(76)

        with patch.object(workspace, "_save", stop):
            workspace.activate(path, create=True)

    child_exit(interrupt)
    if phase != "selected":
        with pytest.raises(workspace.WorkspaceError):
            workspace.open_target(path, create=True)
        workspace.activate(None, resume="continue")
    state = workspace.open_target(path)
    assert state["generation"] == 1
    with closing(Repository(path)) as db:
        assert db.activation_id == state["activation_id"]
        assert db.one("PRAGMA integrity_check")[0] == "ok"
