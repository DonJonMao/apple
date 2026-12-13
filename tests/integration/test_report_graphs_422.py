"""A chart uses only the values and identities in its own signed scope."""

from contextlib import closing

import pytest

from healthzip.db.repository import Repository
from healthzip.workflows.period_report import load_report
from tests.decision_fixture_421 import build


@pytest.mark.parametrize("case,week,reference", [("A", "week", 11), ("A-wed", "wed", 12)])
def test_two_week_comparisons_survive_compaction(tmp_path, monkeypatch, case, week, reference):
    monkeypatch.chdir(tmp_path)
    with closing(Repository(tmp_path / "test.db")) as repo:
        data = build(repo, case, issue=False)
        report = data["reports"][week]
        view = report["multi_period"]["observation_summary"]["graph"]
        assert (
            view
            == load_report(repo, report["report_id"])["multi_period"]["observation_summary"][
                "graph"
            ]
        )
        (scope,) = view["scopes"]
        bench, incline, fly = scope["rows"]
        assert [x["last"]["delta"] for x in scope["rows"]] == [-2, -2, 0]
        assert [x["aligned"]["delta"] for x in scope["rows"]] == [8 - reference, 8 - reference, 0]
        assert len(incline["aligned"]["refs"]) == (3 if week == "week" else 2)
        assert incline["aligned"]["before"] == reference
        assert len(incline["last"]["refs"]) == 2
        assert not set(bench["last"]["refs"]) & set(incline["last"]["refs"])
        assert all(
            view["marks"][ref]["exercise"] == "上斜哑铃卧推" for ref in incline["aligned"]["refs"]
        )
        assert fly["last"]["before"] == fly["last"]["after"] == 12
        assert len(view["sleep"]) == 2
        assert {x["minutes"] for x in view["sleep"].values()} == {450}


def test_month_marks_include_peak_counterexample_last_and_prior_samples(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    with closing(Repository(tmp_path / "test.db")) as repo:
        data = build(repo, "A", issue=False)
        report = data["reports"]["month"]
        view = load_report(repo, report["report_id"])["multi_period"]["observation_summary"][
            "graph"
        ]
        (scope,) = view["scopes"]
        assert len(scope["rows"]) == 3
        bench, incline, fly = scope["rows"]
        for row in [bench, incline]:
            marks = [view["marks"][ref] for ref in row["refs"]]
            assert [p["value"] for p in marks] == [8, 9, 10, 12, 10, 8]
            assert [view["sleep"][p["night"]]["minutes"] for p in marks] == [
                450,
                450,
                405,
                450,
                450,
                450,
            ]
            assert [row["aligned"][k] for k in ("before", "after", "delta")] == [8, 9.5, 1.5]
            assert len(row["aligned"]["refs"]) == 8
            assert all(p["revision"] and p["session_exercise_id"] for p in marks)
        assert [view["marks"][r]["value"] for r in fly["refs"]] == [12] * 6
        assert len(view["sleep"]) == 6


@pytest.mark.parametrize("case, barrier", [("W05", "动作换序"), ("load", "换重")])
def test_month_interrupted_sequence_does_not_bridge_body_or_medians(
    tmp_path, monkeypatch, case, barrier
):
    from healthzip.workflows.period_report import create_report
    from tests.muscle_judgment_fixture import MONTH_CUTOFF
    from tests.weekly_fixture import seed_week

    monkeypatch.chdir(tmp_path)
    with closing(Repository(tmp_path / "barrier.db")) as repo:
        request = seed_week(repo, case)
        request["cutoff_time"] = MONTH_CUTOFF
        report = create_report(
            repo, request, period="month", report_month="2026-11", knowledge_root=tmp_path / "no-kb"
        )
        graph = report["multi_period"]["observation_summary"]["graph"]
        rows = graph["scopes"][0]["rows"]
        changed = [row for row in rows if barrier in row["breaks"].values()]
        assert len(changed) == 2
        assert all(row["aligned"]["delta"] is None for row in changed)
        assert all(b not in row["breaks"] for row in changed for a, b in row["pairs"])
        if case == "W05":
            assert "9→8" in graph["scopes"][0]["titles"]["month"]
            assert "原位置 12 次另看" in report["markdown"]
        else:
            assert {graph["marks"][r]["date"] for row in changed for r in row["breaks"]} == {
                "2026-11-21",
                "2026-11-25",
            }
            assert all("回落" not in row["course"] for row in changed)
