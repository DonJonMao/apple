"""Repeated movements have local task identity and a shared actual chronology."""
from contextlib import closing

import pytest

from healthzip.analytics.report_observations import ambiguity
from healthzip.analytics.weekly_observations import bind_neighbors
from healthzip.db.repository import Repository
from healthzip.training.service import TrainingService
from tests.integration.test_attempt_relationships import _visits
from tests.integration.test_weekly_action_binding import _issue
from tests.muscle_judgment_fixture import BENCH, CHEST, training_clock


@pytest.mark.parametrize("variant", ["identical", "equipment", "range"])
def test_another_instance_preserves_only_unambiguous_signed_edges(tmp_path, monkeypatch, variant):
    monkeypatch.chdir(tmp_path)
    bench = (BENCH, CHEST, False, {})
    extra = {"identical": {}, "equipment": {"equipment_instance_id": "other-bar"},
             "range": {"rom_protocol": "partial"}}[variant]
    with closing(Repository(tmp_path / "same-name.db")) as repo:
        svc = TrainingService(repo)
        with training_clock("2026-10-01T12:00:00+08:00"):
            svc.create_equipment("other-bar", "barbell", equipment_id="other-bar")
        rows = _visits(repo, [[bench], [bench, (BENCH, CHEST, False, extra)]])
        a, b, c = [r[0] for r in rows]
        with training_clock("2026-11-11T17:00:00+08:00"):
            svc.edit_set(b, {"reps": 12}, base_revision=rows[1][1])
            svc.edit_set(c, {"reps": 4}, base_revision=rows[2][1])
        _, summary = _issue(repo, "2026-12-02T12:00:00+08:00", period="month", report_month="2026-11")
    graph = summary["graph"]
    marks = graph["marks"]
    assert set(marks) == {a, b, c}
    assert [marks[k]["value"] for k in (a, b, c)] == [9, 12, 4]
    assert [marks[k]["revision"] for k in (a, b, c)] == [1, 2, 2]
    assert marks[b]["session_exercise_id"] != marks[c]["session_exercise_id"]
    row, = [r for s in graph["scopes"] for r in s["rows"] if a in r["refs"]]
    if variant == "identical":
        assert row["refs"] == [a, b, c] and set(row["ambiguous"]) == {b, c}
        assert not marks[b]["comparison_eligible"] and not marks[c]["comparison_eligible"]
        assert not row["qualified_edges"] and row["direction"] is None
    else:
        assert marks[a]["condition_id"] == marks[b]["condition_id"] != marks[c]["condition_id"]
        assert row["refs"] == [a, b] and not row["ambiguous"]
        assert marks[b]["comparison_eligible"] and marks[c]["comparison_eligible"]
        assert row["qualified_edges"] == [[a, b]] and row["direction"] == "rise"


@pytest.mark.parametrize("variant", ["known", "tie", "missing", "instance", "unknown", "duplicate"])
def test_condition_identity_never_rewrites_or_skips_an_actual_predecessor(variant):
    def point(key, session, hour, series):
        return dict(id=key, session_id=session, series_id=series, session_exercise_id=key,
                    occurred_at=f"2026-11-11T{hour:02d}:00:00Z", set_position=1, exercise_id=BENCH,
                    comparison_eligible=True, limitations=[])

    past = point("old", 1, 8, "A")
    first = point("current", 2, 10, "A")
    other = point("other", 2, 10 if variant == "tie" else 11, "B")
    later = point("later", 3, 13, "A")
    if variant == "missing":
        del other["series_id"]
    if variant == "instance":
        del other["session_exercise_id"]
    if variant == "unknown":
        other["limitations"] = ["conditions_unknown"]
        other["comparison_eligible"] = False
    if variant == "duplicate":
        other["series_id"] = "A"
    group = [past, first, other, later]
    reason = "ambiguous_time" if variant == "tie" else "repeated_session_instance"
    blocked = {} if variant == "known" else {"current": reason, "other": reason}
    assert ambiguity(group) == ambiguity(group[::-1]) == blocked
    bind_neighbors({p["id"]: p for p in group[::-1]}, [])
    assert first["previous_actual_ref"] == "old"
    assert first["comparison_eligible"] is (not blocked)
    assert later["previous_actual_ref"] == (None if variant == "tie" else "other")
    assert bool(later.get("previous_uncertain")) == bool(blocked)


def test_repeated_task_does_not_claim_its_neighbor_with_a_different_condition():
    points = [
        dict(id=key, session_id=1, series_id=series, session_exercise_id=key,
             occurred_at=f"2026-11-18T{hour}:00:00+08:00")
        for key, series, hour in [("early", "A", 10), ("independent", "B", 11), ("late", "A", 12)]
    ]
    assert ambiguity(points) == dict.fromkeys(("early", "late"), "repeated_session_instance")
