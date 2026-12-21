"""An explicit load convention belongs to the saved set, including its original revisions."""

from contextlib import closing

import pytest

from healthzip.analytics.p1 import strength_quality
from healthzip.db.repository import Repository
from healthzip.strength_log import append_quick_strength_set, update_strength_session
from healthzip.training import TrainingError, TrainingService
from healthzip.training.exchange import export_training, import_training

PRESS = "psa.ex.smith_incline_press"
TOTAL = {"load_basis": "external_total_kg", "load_basis_confirmed": True}
SIDE = {"load_basis": "plates_per_side_kg", "load_basis_confirmed": True}
ACTUAL = {"completion_state": "completed", "load_value": "60.00", "load_unit": "kg", "reps": 8}
FUTURE = "2099-01-01T00:00:00Z"


@pytest.fixture
def service(tmp_path):
    with closing(Repository(tmp_path / "local.db")) as repo:
        svc = TrainingService(repo)
        svc.start_session("合成", session_id="session")
        svc.add_exercise("session", PRESS, TOTAL, session_exercise_id="press")
        yield svc


@pytest.mark.parametrize("location", ["actual", "planned"])
def test_g09_new_side_draft_requires_fresh_input(service, location):
    svc = service
    value = {"load_value": 60, "load_unit": "kg", ("reps" if location == "actual" else "reps_min"): 8}
    row = svc.add_set("press", **{location: value})
    old = svc.get_set(row["id"])
    with pytest.raises(TrainingError, match="另建动作"):
        svc.update_condition("press", SIDE, base_revision=1)
    new = svc.add_exercise("session", PRESS, SIDE)
    assert not svc.last_values(new["id"])["suggested_actual"]
    blank = svc.add_set(new["id"])
    assert blank["load_value"] is None and blank["reps"] is None
    assert not (blank.get("planned") or {}).get("load_value")
    with pytest.raises(TrainingError):
        svc.edit_set(blank["id"], {"completion_state": "completed"}, base_revision=1)
    entered = svc.edit_set(blank["id"], {**ACTUAL, "load_value": "20"}, base_revision=1)
    assert (entered["reps"], entered["load_value"], entered["load_basis"]) == (8, "20", SIDE["load_basis"])
    assert svc.get_set(row["id"]) == old and old["load_basis"] == TOTAL["load_basis"]


@pytest.mark.parametrize("extension", ["json", "csv"])
def test_g11_original_revisions_survive_replacement_restore_and_transfer(service, tmp_path, extension):
    svc = service
    svc.add_set("press", ACTUAL, set_id="first")

    def history():
        return [tuple(row) for row in svc.conn.execute("SELECT * FROM training_event ORDER BY rowid")]

    def appended(before):
        now = history()
        assert now[: len(before)] == before and len(now) > len(before)
        return now

    before = history()
    deleted = svc.delete_set("first", base_revision=1)
    before = appended(before)
    second = svc.replace_exercise("press", PRESS, SIDE, base_revision=1, reason="换杆")
    before = appended(before)
    svc.add_set(second["id"], {**ACTUAL, "load_value": "20"}, set_id="second")
    before = appended(before)
    svc.undo_event(deleted["undo_target"], base_revision=2)
    before = appended(before)
    copy = export_training(svc.repo, tmp_path / ("both." + extension))
    with closing(Repository(tmp_path / "other.db")) as other:
        assert import_training(other, copy)["new"] == 2
        for reader in (svc, TrainingService(other)):
            actual = {
                r["set_uuid"]: (r["session_exercise_id"], r["load_value"], r["load_basis"], r["reps"])
                for r in reader.history_as_of(cutoff_time=FUTURE)
            }
            assert actual == {
                "first": ("press", "60.00", "external_total_kg", 8),
                "second": (second["id"], "20", "plates_per_side_kg", 8),
            }
    assert history() == before


def test_g14_quick_edit_changes_month_not_fingerprint_or_unknowns(tmp_path):
    with closing(Repository(tmp_path / "old.db")) as repo:
        svc = TrainingService(repo)

        def quick():
            return append_quick_strength_set(
                repo,
                session_key="legacy",
                session_date="2025-10-31",
                started_at="2025-10-31",
                exercise_name="bench",
                weight_kg=42,
                reps=8,
                client_event_id="first",
            )

        def months():
            return [
                [
                    (row["id"], row["reps"])
                    for row in strength_quality(repo, f"2025-{m}-01", f"2025-{m}-{end}")["sets"]
                ]
                for m, end in ((10, 31), (11, 30))
            ]

        receipt = quick()
        (row,) = svc.legacy_records()
        one = row["id"]
        assert months() == [[(one, 8)], []]
        corrected = svc.edit_legacy_set(one, {"reps": 9}, base_revision=row["revision"])
        assert months() == [[(one, 9)], []]
        update_strength_session(
            repo,
            receipt["session_id"],
            session_date="2025-11-01",
            started_at="2025-11-01",
            name="legacy",
            notes="",
        )
        assert quick()["replayed"] and months() == [[], [(one, 9)]]
        (final,) = svc.legacy_records()
        for item in (row, corrected, final):
            assert item["fingerprint"] == row["fingerprint"] and row["fingerprint"]
            assert item["catalog_id"] is None and item["load_basis"] == "unknown"
        assert final["set_date"] == "2025-11-01"


def test_g14_original_template_and_free_set(tmp_path):
    with closing(Repository(tmp_path / "template.db")) as repo:
        svc = TrainingService(repo)
        plan = svc.create_template(
            "original", [{"exercise_id": PRESS, "condition": TOTAL, "targets": {"sets": [{"reps_min": 8}]}}]
        )
        session = svc.start_session(template_id=plan["id"])
        svc.update_template(plan["id"], "changed", [], base_revision=1)
        assert svc.get_set(session["sets"][0]["id"])["planned"]["reps_min"] == 8
        free = svc.start_session("free")
        action = svc.add_exercise(free["id"], PRESS, {"load_basis": "unknown"})
        row = svc.add_set(action["id"])
        assert row["load_basis"] == "unknown" and row["load_value"] is None
