"""A calendar report and a plan must see the same past, including unsuccessful attempts."""
from contextlib import closing
from datetime import datetime

import pytest

from healthzip.ai.muscle_judgment import _case_packet
from healthzip.db.repository import Repository
from healthzip.training.service import TrainingService
from healthzip.training.session_review_facts import build_session_review
from tests.integration.test_attempt_relationships import _visits
from tests.integration.test_weekly_action_binding import _issue
from tests.muscle_judgment_fixture import (
    BACK,
    BENCH,
    CHEST,
    PULLDOWN,
    _condition,
    _selection,
    training_clock,
)
from tests.sleep_strength_fixture import import_sleep


@pytest.mark.parametrize("middle, edges, sleep_edges", [
    ("A", [(0, 1), (1, 2)], [(0, 1), (1, 2)]),
    ("AP", [(0, 1), (1, 3)], [(0, 1), (1, 3)]),  # unrelated exercise after bench
    ("PA", [], []),  # exercise order changed
    ("P", [(0, 2)], [(0, 2)]),  # a session without bench isn't an attempt
    ("B", [], []),  # different bar
    ("AB", [(0, 1)], []),  # one exposure, two tasks
    ("BA", [], []),
    ("AA", [], []),  # repeated indistinguishable task
    ("X", [], []),  # aborted due to pain
])
def test_actual_neighbors_precede_plan_and_target_selection(tmp_path, monkeypatch, middle, edges, sleep_edges):
    monkeypatch.chdir(tmp_path)
    tasks = {"A": (BENCH, CHEST, False, {}), "B": (BENCH, CHEST, False, {"equipment_instance_id": "other"}),
             "P": (PULLDOWN, BACK, False, {}), "X": (BENCH, CHEST, True, {})}
    cutoff = "2026-12-02T12:00:00+08:00"
    with closing(Repository(tmp_path / "test.db")) as repo:
        service = TrainingService(repo)
        with training_clock("2026-10-01T12:00:00+08:00"):
            service.create_equipment("other", "barbell", equipment_id="other")
        for day, minutes in [(4, 420), (10, 390), (16, 361)]:
            import_sleep(repo, datetime.fromisoformat(f"2026-11-{day:02d}T16:00:00+08:00"), minutes)
        ledger = _visits(repo, [[tasks[c] for c in session] for session in ("A", middle, "A")])
        refs = [row[0] for row in ledger]
        with training_clock("2026-11-18T15:00:00+08:00"):
            service.edit_set(refs[0], {"reps": 12}, base_revision=ledger[0][1])
            service.edit_set(refs[-1], {"reps": 8}, base_revision=ledger[-1][1])
        expected = [[refs[left], refs[right]] for left, right in edges]
        pairs = [[refs[left], refs[right]] for left, right in sleep_edges]
        _, month = _issue(repo, cutoff, period="month", report_month="2026-11")
        row, = [row for group in month["graph"]["scopes"] for row in group["rows"] if refs[0] in row["refs"]]
        assert row["qualified_edges"] == expected
        assert row["pairs"] == pairs

        previous = None
        with training_clock(cutoff):
            sid = service.start_session("plan", started_at=cutoff)["id"]
            for planned in ("A", "B"):
                service.add_exercise(sid, BENCH, {**_condition(BENCH), **tasks[planned][3]}, _selection(CHEST, 1),
                                     populate_sets=False)
                review = build_session_review(repo, service.get_session(sid), cutoff_time=cutoff, dependencies={},
                                              knowledge_root=tmp_path / "empty", with_judgment=True)
                action = review["actions"][0]
                track, = [t for t in action["comparison_trajectories"] if refs[0] in {p["id"] for p in t["points"]}]
                if previous is not None:
                    assert (track, action["recent_reading"]) == previous
                previous = (track, action["recent_reading"])
                assert track["qualified_edges"] == expected
                assert track["points"][-1]["previous_actual_ref"] == refs[-2 - int(middle.endswith("P"))]
                recent = [[e["from_ref"], e["to_ref"]] for e in track["qualified_segment"]["transitions"]]
                assert recent == (expected if expected and expected[-1][1] == refs[-1] else [])
                if not recent:
                    assert track["direction"] == "insufficient"
                    assert "回落" not in action["recent_reading"]["headline"]
                if middle == "X":
                    assert "中止" in action["recent_reading"]["brief"]
                    assert "暂停进阶" in str(review)
                case, = review["_muscle_judgment_cases"]
                index, = [i for i, result in enumerate(case["descriptive_facts"])
                          if any(point["id"] == refs[0] for point in result["points"])]
                sleep = case["descriptive_facts"][index]["body"]["sleep"]
                assert [[pair["from_ref"], pair["to_ref"]] for pair in sleep["pairs"]] == pairs
                model = _case_packet(case, False)[0]["computed_observations"][index]["body"]["sleep"]
                assert model["pairs_total"] == len(pairs)



@pytest.mark.parametrize("middle", ["B", "X"])
def test_progress_view_cannot_compare_across_intervening_attempt(tmp_path, middle):
    from tests.integration.test_exercise_progress_425 import progress
    from tests.integration.test_progress_slots_426 import machines, record, rendered

    database = tmp_path / "progress.db"
    with closing(Repository(database)) as repo:
        service = TrainingService(repo)
        machines(repo)
        first, = record(service, 21, [(4, 12)])
        record(service, 24, [(4, 0 if middle == "X" else 10)], machine=middle == "B")
        last, = record(service, 26, [(4, 9)])
    app = progress(database)
    app.selectbox[1].set_value(first["session_exercise_id"]).run()
    assert not app.exception
    assert [box.value for box in app.selectbox] == [last["session_exercise_id"], first["session_exercise_id"]]
    text = rendered(app)
    assert "→" not in text and "回落" not in text
    originals = " ".join(row.value for row in app.text)
    assert first["set_uuid"] in originals and last["set_uuid"] in originals
