"""Only the CSV is a commit marker for its exact .legacy.json companion."""

import os
import subprocess
import sys
from contextlib import closing
from pathlib import Path

import pytest

from healthzip.db.repository import Repository
from healthzip.db.workspace import WorkspaceError
from healthzip.training import TrainingError, TrainingService
from healthzip.training.exchange import export_training, import_training, preview_import


def _export(root, legacy):
    destination = root / "训练.csv"
    with closing(Repository(root / "synthetic.db")) as repo:
        TrainingService(repo).start_session("synthetic", session_id="S", event_id="start")
        if legacy:
            source = root / "input.csv"
            source.write_text("date,exercise_name,weight,reps\n" + "".join(
                f"2026-11-{i+1:02},合成,60,{i+8}\n" for i in range(legacy)))
            import_training(repo, source)
        return export_training(repo, destination, session_ids=None if legacy else ["S"])


def _pair(root):
    return tuple(f.read_bytes() if f.exists() else None
                 for f in (root / "训练.csv", root / "训练.csv.legacy.json"))


def _crash(root, legacy, after_main):
    result = subprocess.run([sys.executable, "-c", """
import os, runpy, sys
from pathlib import Path
export = runpy.run_path(sys.argv[1])['_export']
replace = Path.replace
def stop(self, target):
    if target == Path(sys.argv[2]) / '训练.csv':
        if sys.argv[4] == 'after':
            replace(self, target)
        os._exit(83)
    return replace(self, target)
Path.replace = stop
export(Path(sys.argv[2]), int(sys.argv[3]))
""", __file__, str(root), str(legacy), "after" if after_main else "before"],
        env={**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[2] / "src")})
    assert result.returncode == 83


@pytest.mark.parametrize("old,new", [(None, 1), (0, 1), (1, 0), (1, 2)])
def test_replace_error_restores_both_names(tmp_path, old, new, monkeypatch):
    if old is not None:
        _export(tmp_path, old)
    before = _pair(tmp_path)
    replace = Path.replace

    def interrupt(self, path):
        if path == tmp_path / "训练.csv":
            raise OSError("interrupt")
        return replace(self, path)

    with monkeypatch.context() as patch:
        patch.setattr(Path, "replace", interrupt)
        with pytest.raises(OSError, match="interrupt"):
            _export(tmp_path, new)
    assert _pair(tmp_path) == before
    path = _export(tmp_path, new)
    assert preview_import(path)["legacy_unassigned_sets"] == new
    assert (_pair(tmp_path)[1] is not None) == bool(new)


@pytest.mark.parametrize("old,new", [(None, 1), (0, 1), (1, 0), (1, 2)])
@pytest.mark.parametrize("after_main", [False, True])
def test_next_reader_proves_generation_after_exit(tmp_path, old, new, after_main):
    if old is not None:
        _export(tmp_path, old)
    before = _pair(tmp_path)
    _crash(tmp_path, new, after_main)
    path = tmp_path / "训练.csv"
    expected = new if after_main else old
    if expected is None:
        with pytest.raises((FileNotFoundError, TrainingError)):
            preview_import(path)
    else:
        assert preview_import(path)["legacy_unassigned_sets"] == expected
    if not after_main:
        assert _pair(tmp_path) == before
    assert (_pair(tmp_path)[1] is not None) == bool(expected)


def test_recovery_before_overwrite_and_direct_sidecar_read(tmp_path):
    path = _export(tmp_path, 1)
    side = tmp_path / "训练.csv.legacy.json"
    before = _pair(tmp_path)
    _crash(tmp_path, 2, False)
    assert preview_import(side)["legacy_unassigned_sets"] == 1
    assert _pair(tmp_path) == before
    _crash(tmp_path, 2, False)
    _export(tmp_path, 0)
    assert not side.exists() and preview_import(path)["legacy_unassigned_sets"] == 0


def test_unknown_files_are_preserved_and_mixed_generation_refused(tmp_path):
    path = _export(tmp_path, 1)
    _crash(tmp_path, 2, False)
    side = tmp_path / "训练.csv.legacy.json"
    side.write_bytes(b"unrelated")
    damaged = _pair(tmp_path)
    for operation in (lambda: preview_import(path), lambda: _export(tmp_path, 1)):
        with pytest.raises(TrainingError):
            operation()
        assert _pair(tmp_path) == damaged


def test_existing_unrelated_companion_and_alias_cannot_be_replaced(tmp_path):
    path = _export(tmp_path, 0)
    side = tmp_path / "训练.csv.legacy.json"
    side.write_bytes(b"private")
    with pytest.raises(TrainingError):
        _export(tmp_path, 1)
    assert side.read_bytes() == b"private"
    side.unlink()
    side.hardlink_to(path)
    before = _pair(tmp_path)
    with pytest.raises((TrainingError, WorkspaceError)):
        _export(tmp_path, 1)
    assert _pair(tmp_path) == before


def test_corrupt_recovery_copy_does_not_overwrite_or_discard_evidence(tmp_path):
    path = _export(tmp_path, 1)
    _crash(tmp_path, 2, False)
    journal, = tmp_path.glob(".healthzip-pair-*")
    assert (journal / "old.csv").read_bytes() == path.read_bytes()
    (journal / "old.csv.legacy.json").write_bytes(b"truncated")
    before = _pair(tmp_path)
    with pytest.raises(TrainingError, match="完整代次"):
        preview_import(path)
    assert journal.is_dir() and _pair(tmp_path) == before


def test_error_following_final_rename_reverts_both_files(tmp_path, monkeypatch):
    path = _export(tmp_path, 1)
    before = _pair(tmp_path)
    replace = Path.replace

    def interrupt(self, target):
        result = replace(self, target)
        if target == path:
            raise OSError("after rename")
        return result

    monkeypatch.setattr(Path, "replace", interrupt)
    with pytest.raises(OSError, match="after rename"):
        _export(tmp_path, 2)
    assert _pair(tmp_path) == before
    assert preview_import(path)["legacy_unassigned_sets"] == 1


@pytest.mark.parametrize("interrupted", [False, True])
def test_unrelated_export_cannot_replace_a_pair_or_preempt_recovery(tmp_path, interrupted):
    from healthzip.db.workspace import write_output

    path = _export(tmp_path, 1)
    old = _pair(tmp_path)
    if interrupted:
        _crash(tmp_path, 0, False)  # old CSV is present, old sidecar now exists only in journal
    current = _pair(tmp_path)
    for target in (path, tmp_path / "训练.csv.legacy.json"):
        with pytest.raises(WorkspaceError):
            write_output(tmp_path / "synthetic.db", target, "not a training exchange")
        assert _pair(tmp_path) == current
    assert preview_import(path)["legacy_unassigned_sets"] == 1
    assert _pair(tmp_path) == old
