"""Local export safety and recoverability with synthetic, disposable files."""

from contextlib import closing
from pathlib import Path

import pytest

from healthzip.db import workspace
from healthzip.db.backup import backup_database
from healthzip.db.repository import Repository
from healthzip.training import TrainingService
from tests.app_navigation import go, legacy_analysis


@pytest.fixture
def live(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("HOME", str(tmp_path))
    path = tmp_path / "live.sqlite"
    workspace.activate(path, create=True)
    with closing(Repository(path)) as repo:
        TrainingService(repo).start_session("合成", event_id="first")
    return path


def test_first_open_and_period_exports(live, tmp_path):
    from streamlit.testing.v1 import AppTest

    app = AppTest.from_file(str(Path(__file__).resolve().parents[2] / "app.py"), default_timeout=60).run()
    go(app, "复盘")
    legacy_analysis(app, "报告")
    assert not app.exception and not app.error
    assert len([x for x in app.text_input if x.label == "搜索冻结复盘正文"]) == 1
    app.button(key="review_compute").click().run()
    assert not app.exception and not app.error
    backup = backup_database(live, tmp_path / "backup.sqlite")
    original = backup.read_bytes()
    for period in ("本周", "本月", "当前分析窗口"):
        app.selectbox(key="review_report_period").select(period).run()
        path = tmp_path / "out" / (period + ".md")
        for target in (path, backup):
            next(w for w in app.text_input if w.label == "报告输出路径").set_value(str(target))
            next(w for w in app.button if w.label == "生成 Markdown 报告").click().run()
            assert not app.exception
            assert bool(app.error) == (target == backup)
            assert backup.read_bytes() == original
        assert path.read_text().startswith("#")
        assert any(item.value == path.read_text().strip() for item in app.markdown)


def test_protected_paths_and_aliases(live, tmp_path):
    from healthzip.preferences import _path

    backup = backup_database(live, tmp_path / "no-extension")
    preferences = _path(live)
    preferences.parent.mkdir(exist_ok=True)
    preferences.write_text("{}")
    link = tmp_path / "link"
    link.symlink_to(backup)
    alias = tmp_path / "also-settings"
    alias.hardlink_to(workspace.selector())
    protected = [
        workspace.selector(), preferences, alias, link, tmp_path / ".local/sync_token",
        tmp_path / ".healthzip-pair-example/proof",
        tmp_path / ".local/healthzip.json",
        *(Path(str(base) + suffix) for base in (live, backup) for suffix in ("", "-wal", "-shm", "-journal")),
    ]
    for path in protected:
        with pytest.raises(workspace.WorkspaceError):
            workspace.check_output(live, path)


def test_failed_staging_preserves_previous_output(live, tmp_path, monkeypatch):
    from healthzip.reporting import render_report

    output = tmp_path / "out.md"
    output.write_text("previous")
    write = Path.write_bytes

    def truncate(path, content):
        return write(path, content[:-1])

    with monkeypatch.context() as patch:
        patch.setattr(Path, "write_bytes", truncate)
        with pytest.raises(OSError, match="复读"):
            render_report({}, {}, output)
    assert output.read_text() == "previous"
    with workspace.staged_output(live, output) as temporary:
        temporary.write_text("replacement")
        assert output.read_text() == "previous"
    assert output.read_text() == "replacement"


def test_recheck_destination_before_publish(live, tmp_path):
    output = tmp_path / "out.md"
    with pytest.raises(workspace.WorkspaceError):
        with workspace.staged_output(live, output) as temporary:
            temporary.write_text("new")
            backup_database(live, output)
            before = output.read_bytes()
    assert output.read_bytes() == before


def test_cli_and_zip_do_not_replace_backups(live, tmp_path):
    import json

    from healthzip import cli
    from healthzip.reporting import render_report
    from healthzip.training.catalog_media import offline_package

    backup = backup_database(live, tmp_path / "archive.zip")
    before = backup.read_bytes()
    with closing(Repository(live)) as repo, pytest.raises(workspace.WorkspaceError):
        offline_package(repo, backup, include_media=False)
    with pytest.raises(workspace.WorkspaceError):
        render_report({}, {}, backup)
    for command in ("report", "analyze-v13"):
        with pytest.raises(workspace.WorkspaceError):
            cli.main([command, "--output", str(backup)])
        path = tmp_path / command
        assert cli.main([command, "--output", str(path)]) == 0
        if command == "report":
            assert "Health ZIP Workbench" in path.read_text()
        else:
            assert json.loads(path.read_text())["analysis_run_id"]
    assert backup.read_bytes() == before
