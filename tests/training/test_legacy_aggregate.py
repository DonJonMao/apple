"""Independent checks for the two encodings of a CSV occurrence and the two session editors."""

from contextlib import closing

import pytest

from healthzip.db.repository import Repository
from healthzip.strength_log import save_strength_log
from healthzip.training import TrainingService
from healthzip.training.exchange import export_training, import_training, preview_import
from healthzip.training.offline_basis import decision_state


@pytest.fixture
def desktop(tmp_path):
    with closing(Repository(tmp_path / "desktop.db")) as repo:
        yield TrainingService(repo)


@pytest.fixture
def old(desktop):
    result = save_strength_log(
        desktop.repo, session_date="2026-01-01", started_at="", name="Chest", notes="",
        sets=[dict(exercise_name="Bench", weight_kg=60, reps=n) for n in (8, 9)],
    )
    return result["session_id"], result["set_ids"]


@pytest.mark.parametrize("ext", ["json", "csv"])
@pytest.mark.parametrize("first", ["raw", "transfer"])
def test_file_occurrence_survives_reencoding_manual_match_and_deletion(desktop, tmp_path, first, ext):
    contents = "date,exercise_name,weight_kg,reps\n2026-01-01,Bench,60,8\n"
    raw, alt = tmp_path / "lf.csv", tmp_path / "crlf.csv"
    raw.write_bytes(contents.encode())
    alt.write_bytes(contents.replace("\n", "\r\n").encode())
    repo = desktop.repo
    assert import_training(repo, raw)["new"] == 1
    row, = desktop.legacy_records()
    with closing(Repository(tmp_path / "other.db")) as source:
        assert import_training(source, alt)["new"] == 1
        bundle = export_training(source, tmp_path / f"pack.{ext}")
    origin, number = (alt, "2") if first == "raw" else (bundle, "1")
    assert import_training(repo, origin)["pending"] == 1
    assert len(desktop.legacy_records()) == 1
    preview = preview_import(origin, repo=repo)
    choices = {number: row["fingerprint"]}
    changed = desktop.edit_legacy_set(row["id"], {"reps": 10}, base_revision=row["revision"])
    with pytest.raises(ValueError, match="重新预览"):
        import_training(repo, origin, preview=preview, legacy_choices=choices)
    assert import_training(repo, origin, preview=preview_import(origin, repo=repo),
                           legacy_choices=choices)["duplicate"] == 1
    for deleted in (False, True):
        if deleted:
            desktop.delete_set(row["id"], base_revision=changed["revision"])
        for path in (alt, bundle, raw):
            replay = import_training(repo, path, source_name="renamed", preview=preview_import(path, repo=repo))
            assert replay["duplicate"] == 1 and replay["new"] == replay["invalid"] == 0
        assert len(desktop.legacy_records()) == int(not deleted)
        kept, = desktop.legacy_records(include_deleted=True)
        assert kept["id"] == row["id"] and kept["reps"] == 10 and bool(kept["deleted_at"]) == deleted


@pytest.mark.parametrize("via", ["history", "repository"])
def test_date_delete_and_undo_are_one_aggregate(desktop, old, via):
    sid, ids = old
    first, second = ids
    svc = desktop
    svc.delete_set(first, base_revision=svc.get_set(first)["revision"])
    when = "2026-02-01T10:00:00+08:00"
    if via == "history":
        moved = svc.update_session(sid, {"started_at": when}, base_revision=svc.get_session(sid)["revision"])
    else:
        svc.repo.update_strength_session(sid, session_date=when[:10], started_at=when, name="Chest", notes="")
        moved = svc.audit_events()[-1]["result"]
    assert moved["undo_target"]
    for day in ("2026-02-01", "2026-01-01"):
        if day == "2026-01-01":
            undone = svc.undo_event(moved["undo_target"], base_revision=None)
            assert len(undone["effects"]) == 3
        assert svc.get_session(sid)["session_date"] == day
        assert [svc.get_set(k)["set_date"] for k in ids] == [day, day]
    original = svc.get_session(sid)
    if via == "history":
        deleted = svc.delete_session(sid, base_revision=original["revision"],
                                     expected_children=original["child_digest"])
    else:
        assert svc.repo.delete_strength_session(sid) == 1
        deleted = svc.audit_events()[-1]["result"]
    assert len(deleted["effects"]) == 2 and not svc.legacy_records()
    assert svc.get_set(second)["deleted_at"] == svc.get_session(sid)["deleted_at"]
    with pytest.raises(ValueError):
        svc.edit_legacy_set(second, {"reps": 11}, base_revision=svc.get_set(second)["revision"])
    if via == "history":
        svc.undo_event(deleted["undo_target"], base_revision=None)
    else:
        svc.repo.restore_strength_session(sid, deleted_at=deleted["deleted_at"])
    row, = svc.legacy_records()
    assert row["id"] == second and row["reps"] == 9
    assert svc.get_set(first)["deleted_at"]


def test_changed_child_invalidates_inverse_and_parent_write_rolls_back(desktop, old):
    sid, ids = old
    moved = desktop.update_session(sid, {"started_at": "2026-02-01T10:00:00+08:00"},
                                   base_revision=desktop.get_session(sid)["revision"])
    child = desktop.get_set(ids[0])
    desktop.edit_legacy_set(child["id"], {"reps": 11}, base_revision=child["revision"])
    events = len(desktop.audit_events())
    with pytest.raises(ValueError, match="修订已变化"):
        desktop.undo_event(moved["undo_target"], base_revision=None)
    assert len(desktop.audit_events()) == events
    assert desktop.get_session(sid)["session_date"] == "2026-02-01"
    assert [desktop.get_set(k)["set_date"] for k in ids] == ["2026-02-01"] * 2
    assert desktop.get_set(child["id"])["reps"] == 11


def test_stale_session_change_previews_each_child_and_applies_same_delta(desktop, old):
    sid, ids = old
    revision = desktop.get_session(sid)["revision"]
    desktop.update_session(sid, {"notes": "late note"}, base_revision=revision)
    conflict = desktop.update_session(sid, {"started_at": "2026-02-01T10:00:00+08:00"},
                                      base_revision=revision)["conflict_id"]
    preview = decision_state(desktop, conflict)
    assert "apply_proposed" in preview["allowed_decisions"], preview["preview_warning"]
    assert {x["set_uuid"] for x in preview["related_changes"]} == set(map(str, ids))
    result = desktop.resolve_conflict(conflict, choice="apply_proposed", decision_basis=preview["decision_basis"])
    assert result["status"] == "saved" and desktop.get_session(sid)["notes"] == "late note"
    for delta in preview["related_changes"]:
        row = desktop.get_set(int(delta["set_uuid"]))
        assert delta["set_date"] == ["2026-01-01", row["set_date"]]
        assert delta["revision"][1] == row["revision"]


@pytest.mark.parametrize("ext", ["csv", "json"])
def test_deleted_session_roundtrip_never_reopens_or_guesses_a_restore(desktop, old, tmp_path, ext):
    sid, ids = old
    desktop.repo.delete_strength_session(sid)
    package = export_training(desktop.repo, tmp_path / f"history.{ext}")
    with closing(Repository(tmp_path / "copy.db")) as copy:
        copy_svc = TrainingService(copy)
        assert import_training(copy, package)["new"] == len(ids)
        assert import_training(copy, package)["duplicate"] == len(ids)
        assert not copy_svc.list_sessions() and not copy_svc.legacy_records()
        tombstone, = copy_svc.list_sessions(include_deleted=True)
        assert tombstone["deleted_at"] == desktop.get_session(sid)["deleted_at"]
        assert len(copy_svc.legacy_records(include_deleted=True)) == len(ids)
        with pytest.raises(ValueError, match="无法唯一核对"):
            copy.restore_strength_session(tombstone["id"], deleted_at=tombstone["deleted_at"])


def test_transfer_keeps_first_receipt_and_does_not_ignore_an_external_edit(desktop, tmp_path):
    raw = tmp_path / "raw.csv"
    raw.write_text("date,exercise_name,weight_kg,reps\n2026-01-01,Bench,60,8\n")
    with closing(Repository(tmp_path / "other.db")) as source:
        assert import_training(source, raw)["new"] == 1
        first = export_training(source, tmp_path / "first.json")
        assert import_training(desktop.repo, first)["new"] == 1
        target, = desktop.legacy_records()
        desktop.edit_legacy_set(target["id"], {"reps": 9}, base_revision=target["revision"])
        assert import_training(desktop.repo, first)["duplicate"] == 1
        remote = TrainingService(source)
        origin, = remote.legacy_records()
        remote.edit_legacy_set(origin["id"], {"reps": 10}, base_revision=origin["revision"])
        second = export_training(source, tmp_path / "second.csv")
        assert import_training(desktop.repo, second)["invalid"] == 1
        assert desktop.get_set(target["id"])["reps"] == 9
