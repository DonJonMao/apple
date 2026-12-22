"""Batch outcomes must mean the same thing at the three entry points."""
import json
import sqlite3
from contextlib import closing
from zipfile import ZipFile

import pytest

from healthzip.cli import main
from healthzip.db.repository import Repository
from healthzip.importers.csv_importers import import_nutrition_csv
from healthzip.ui.settings_page import import_feedback
from tests.integration.test_incremental_lineage import payload
from tests.reliability.test_entry_authority import TOKEN, receiver
from tests.unit.test_sync_server import _request


def cli(capsys, db, *args):
    capsys.readouterr()  # Ignore earlier loopback receiver logs.
    code = main(["--db-path", str(db), *map(str, args)])
    return code, json.loads(capsys.readouterr().out)


@pytest.mark.parametrize("valid,broken", [(False, True), (True, True), (True, False)])
def test_apple_partial_and_duplicate(tmp_path, db_path, capsys, valid, broken):
    source = tmp_path / "steps.zip"
    times = ["2024-02-22 12:00:00 +0800"] * valid + ["bad"] * broken
    rows = ''.join(f'<Record type="HKQuantityTypeIdentifierStepCount" value="23" unit="count" '
                   f'startDate="{at}" endDate="{at}"/>' for at in times)
    with ZipFile(source, "w") as archive:
        archive.writestr("export.xml", f"<HealthData>{rows}</HealthData>")
    for retry in (False, True):
        code, result = cli(capsys, db_path, "import-apple", source)
        assert code == int(broken)
        assert result["records_inserted"] == int(valid and not retry)
        assert result["records_deduplicated"] == int(valid and retry)
        assert result["errors_count"] == int(broken)
        assert result["status"] == ("partial_failed" if broken else "already_imported" if retry else "completed")
        assert import_feedback(result)[0] == ("warning" if broken else "info" if retry else "success")
        with closing(sqlite3.connect(db_path)) as conn:
            assert conn.execute("SELECT COUNT(*) FROM health_sample").fetchone() == (int(valid),)
            assert conn.execute("SELECT status,errors_count FROM import_batch WHERE id=?",
                                (result["batch_id"],)).fetchone() == ("partial_failed" if broken else "completed", int(broken))


def test_observation_csv_row_error_and_fatal_rollback(tmp_path, db_path, capsys):
    path = tmp_path / "food.csv"
    path.write_text("date,log_status,energy_kcal\n2024-03-01,partial,0\n2024-03-02,complete,123\n")
    with closing(Repository(db_path)) as repo:
        repo.conn.execute("""CREATE TEMP TRIGGER stop_csv BEFORE INSERT ON nutrition_day
            WHEN NEW.day='2024-03-02' BEGIN SELECT RAISE(ABORT,'stop_csv'); END""")
        with pytest.raises(sqlite3.IntegrityError, match="stop_csv"):
            import_nutrition_csv(path, repo)
    with closing(sqlite3.connect(db_path)) as conn:
        assert conn.execute("SELECT count(*) FROM nutrition_day").fetchone() == (0,)
    path.write_text(path.read_text().replace("complete", "typo"))
    code, result = cli(capsys, db_path, "import-nutrition", path)
    assert code == 1 and result["inserted"] == 1 and result["errors"][0]["line"] == 3
    with closing(sqlite3.connect(db_path)) as conn:
        assert conn.execute("SELECT day,energy_kcal FROM nutrition_day").fetchall() == [("2024-03-01", 0)]


def test_http_cli_ui_distinguish_review_from_invalid_and_duplicate(tmp_path, db_path, capsys):
    folder = tmp_path / "phone"
    folder.mkdir()
    original = [payload(70, key=str(i), sync_version=3)["samples"][0] for i in range(23)]
    incoming = {"samples": [dict(item, value=72) for item in original] + [
        payload("bad", key="bad")["samples"][0], payload(80, key="new")["samples"][0]]}
    with receiver(db_path) as port:
        def send(body):
            return _request(port, "/v1/ingest/health", body, TOKEN)

        assert send({"samples": original})[1]["new"] == 23
        status, result = send(incoming)
        assert status == 200 and result["status"] == "partial_failed"
        assert result["invalid"] == 24 and result["new"] == 1
        assert result["review"] == 23 and len(result["conflicts"]) == 20
        status, rejected = send({"unrecognized": True})
        assert status == 400 and rejected["status"] == "failed" and rejected["processed"] == 0
    (folder / "data.json").write_text(json.dumps(incoming))
    code, scan = cli(capsys, db_path, "sync-folder", folder)
    batch, = scan["batches"]
    assert code == 1 and batch["status"] == "partial_failed" and batch["duplicate"] == 1
    assert (batch["review"], batch["invalid"]) == (23, 24)
    style, message = import_feedback(scan, sync=True)
    assert style == "warning" and all(s in message for s in ("待核 23 条", "无效 1 条", "重复 1 条"))
    with closing(sqlite3.connect(db_path)) as conn:
        for receipt in (batch, result):
            assert conn.execute("SELECT count(*) FROM ingest_event WHERE batch_id=? AND error='same_version_conflict'",
                                (receipt["batch_id"],)).fetchone() == (23,)
        assert conn.execute("SELECT normalized_value,count(*) FROM health_sample GROUP BY 1 ORDER BY 1").fetchall() == [
            (70, 23), (80, 1)]


@pytest.mark.parametrize("http", [True, False])
def test_import_confirmation_interrupted(db_path, tmp_path, capsys, monkeypatch, http):
    path = tmp_path / "body.json"
    path.write_text(json.dumps(payload(81, sync_version=2)))
    from healthzip.db import publication

    original = publication._confirm

    def stop(conn, **kw):
        if conn.execute("SELECT 1 FROM ingest_event").fetchone():
            patch.setattr(publication, "_confirm", original)
            raise publication.PublicationPending("待确认")
        return original(conn, **kw)

    with monkeypatch.context() as patch:
        patch.setattr(publication, "_confirm", stop)
        if http:
            with receiver(db_path) as port:
                code, result = _request(port, "/v1/ingest/health", json.loads(path.read_text()), TOKEN)
                assert code == 503 and "processed" not in result
        else:
            code, result = cli(capsys, db_path, "import-json", path)
            assert code == 1
        assert result["status"] == "publication_pending"
        assert "确认" in import_feedback(result, sync=True)[1]
    with closing(Repository(db_path)) as repo:
        assert repo.count("health_sample") == 1
        assert tuple(repo.one("SELECT status,records_new FROM import_batch")) == ("completed", 1)
        assert not repo.one("SELECT * FROM sync_file")
    code, retry = cli(capsys, db_path, "import-json", path)
    assert code == 0 and retry["duplicate"] == 1
