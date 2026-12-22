"""A foreign database's integer session id cannot identify a submitted set."""

from contextlib import closing

import pytest

from healthzip.db.repository import Repository
from healthzip.normalize import LEGACY_SET_FIELDS, stable_fingerprint
from healthzip.strength_log import (
    append_quick_strength_set,
    save_strength_log,
    validate_strength_session,
)
from healthzip.training import TrainingService
from healthzip.training.exchange import export_training, import_training, preview_import


def form(repo, name="Chest", reps=(8, 7)):
    return save_strength_log(
        repo, session_date="2026-01-01", started_at="", name=name, notes="",
        sets=[dict(exercise_name="Bench", weight_kg=60, reps=n) for n in reps],
    )


def send(a, b, path):
    packet = export_training(a, path)
    return import_training(b, packet, preview=preview_import(packet, repo=b))


@pytest.mark.parametrize("ext", ["json", "csv"])
def test_same_form_has_one_identity_even_if_parent_row_ids_are_swapped(tmp_path, ext):
    with closing(Repository(tmp_path / "a.db")) as a, closing(Repository(tmp_path / "b.db")) as b:
        first = form(a)
        form(b, "Evening", (8, 6))  # different first session, coincident first set
        second = form(b)
        assert first["session_id"] != second["session_id"]
        r = send(a, b, tmp_path / f"in.{ext}")
        assert (r["new"], r["duplicate"], r["invalid"]) == (0, 2, 0)
        r = send(b, a, tmp_path / f"back.{ext}")
        assert (r["new"], r["duplicate"], r["invalid"]) == (2, 2, 0)
        for repo in (a, b):
            assert sorted(x["reps"] for x in TrainingService(repo).legacy_records()) == [6, 7, 8, 8]


@pytest.mark.parametrize("ext", ["json", "csv"])
def test_form_resubmission_after_transfer_cannot_revive_or_duplicate(tmp_path, ext):
    with closing(Repository(tmp_path / "a.db")) as a, closing(Repository(tmp_path / "b.db")) as b:
        one, two = form(a)["set_ids"]
        svc = TrainingService(a)
        svc.delete_set(one, base_revision=svc.get_set(one)["revision"])
        svc.edit_legacy_set(two, {"reps": 11}, base_revision=svc.get_set(two)["revision"])
        form(b, "Different", (15,))
        assert send(a, b, tmp_path / f"sent.{ext}")["new"] == 2
    with closing(Repository(tmp_path / "b.db")) as b:
        assert form(b)["sets_inserted"] == 0
        assert [(s["reps"], bool(s["deleted_at"])) for s in TrainingService(b).legacy_records(include_deleted=True)] == [
            (15, False), (8, True), (11, False)
        ]


def test_pre_upgrade_form_replays_locally_and_ambiguous_transfer_rolls_back(tmp_path):
    # Manufacture the exact old identities through the compatibility API.
    with closing(Repository(tmp_path / "a.db")) as a, closing(Repository(tmp_path / "b.db")) as b:
        form(b, "Other", (12,))
        fresh = form(b)
        fingerprint = b.one("SELECT fingerprint FROM strength_session WHERE id=?", (fresh["session_id"],))[0]
        session, sets = validate_strength_session(
            session_date="2026-01-01", started_at="", name="Chest", notes="",
            sets=[dict(exercise_name="Bench", weight_kg=60, reps=n) for n in (8, 7)],
        )
        sid, _ = a.create_strength_session(**session, fingerprint=fingerprint)
        for values in sets:
            old = stable_fingerprint([sid, *(values[k] for k in LEGACY_SET_FIELDS)])
            a.insert_strength_set(sid, values, fingerprint=old)
        assert not form(a)["sets_inserted"]
        before = TrainingService(b).legacy_records(include_deleted=True)
        r = send(a, b, tmp_path / "old.json")
        assert r["invalid"] == 1 and not r["new"] and "核对" in r["errors"][0]["reason"]
        assert TrainingService(b).legacy_records(include_deleted=True) == before


@pytest.mark.parametrize("ext", ["json", "csv"])
def test_quick_receipt_survives_transfer_and_original_number_outlives_edit(tmp_path, ext):
    def quick(repo, reps=8, event="same"):
        return append_quick_strength_set(repo, session_key="s", session_date="2026-01-01", started_at="",
                                         exercise_name="Bench", weight_kg=60, reps=reps, client_event_id=event)

    with closing(Repository(tmp_path / "a.db")) as a, closing(Repository(tmp_path / "b.db")) as b:
        uid = quick(a)["set_id"]
        svc = TrainingService(a)
        svc.edit_legacy_set(uid, {"reps": 11, "set_number": 3}, base_revision=svc.get_set(uid)["revision"])
        assert send(a, b, tmp_path / f"quick.{ext}")["new"] == 1
        for _ in range(2):
            retry = quick(b)
            assert retry["replayed"] and retry["set_number"] == 1 and not retry["set_inserted"]
            with pytest.raises(ValueError, match="请求"):
                quick(b, 11)
        assert quick(b, event="fresh")["set_number"] == 4
        assert [s["reps"] for s in TrainingService(b).legacy_records()] == [11, 8]


def test_identical_explicit_lines_keep_their_original_occurrences(tmp_path):
    line = dict(exercise_name="Bench", weight_kg=60, reps=8, set_number=1)
    with closing(Repository(tmp_path / "a.db")) as repo:
        args = dict(session_date="2026-01-01", started_at="", name="Push", notes="", sets=[line, line])
        saved = save_strength_log(repo, **args)
        assert len(set(saved["set_ids"])) == saved["sets_inserted"] == 2
        assert save_strength_log(repo, **args)["set_ids"] == saved["set_ids"]


def test_pre_upgrade_quick_transfer_without_original_receipt_fails_closed(tmp_path):
    with closing(Repository(tmp_path / "old.db")) as old, closing(Repository(tmp_path / "b.db")) as b:
        sid, _ = old.create_strength_session(session_date="2026-01-01", name="手机快速记录", source="mobile_quick",
                                             fingerprint=stable_fingerprint(["quick_strength_session", "s"]))
        key = stable_fingerprint(["legacy_quick:same"])
        old.insert_strength_set(sid, dict(set_date="2026-01-01", set_number=1, exercise_name="Bench",
                                          weight_kg=60, reps=8), fingerprint=key)
        assert send(old, b, tmp_path / "old.json")["new"] == 1
        for reps in (8, 11):
            with pytest.raises(ValueError, match="无法核实"):
                append_quick_strength_set(b, session_key="s", session_date="2026-01-01", started_at="",
                                          exercise_name="Bench", weight_kg=60, reps=reps, client_event_id="same")
        assert [s["reps"] for s in TrainingService(b).legacy_records()] == [8]
