"""The chart, observations and signed appendix must describe the same endpoints."""

from contextlib import closing

import pytest

from healthzip.db.repository import Repository
from healthzip.workflows.period_report import load_report
from healthzip.workflows.report_catalog import report_finding_links, trajectory_detail
from healthzip.workflows.report_objects import read_multi_period
from healthzip.workflows.report_reading import _period_outcome_reading
from tests.integration.test_work_reading_424 import machines, record
from tests.muscle_judgment_fixture import BENCH, MONTH_CUTOFF, WEEK_CUTOFF, _condition
from tests.report_fixture_421 import issue


@pytest.fixture
def repo(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    with closing(Repository(tmp_path / "read.db")) as repo:
        machines(repo)
        yield repo


@pytest.mark.parametrize("reps", [(6, 12), (12, 6), (8, 8), (4, 6, 12)])
def test_all_latest_candidates_survive_without_invented_direction(repo, reps):
    for day, value in [(17, 8), (21, 10)]:
        record(repo, day, value, condition=_condition(BENCH))
    refs = {record(repo, 25, v, condition=_condition(BENCH)) for v in reps}
    expected = "、".join(f"{v} 次" for v in sorted(reps))
    for cutoff in (WEEK_CUTOFF, MONTH_CUTOFF):
        doc, summary = issue(repo, cutoff)
        graph = summary["graph"]
        scope, = graph["scopes"]
        row, = scope["rows"]
        last = row["last"]
        assert last["tied"] and set(last["tied_refs"]) == set(last["refs"]) == refs
        assert last["after"] is last["before"] is last["delta"] is None
        assert all("先后不明" in row["breaks"][ref] for ref in refs)
        assert scope["sessions"] == len(reps) + (2 if cutoff == MONTH_CUTOFF else 0)
        if cutoff == WEEK_CUTOFF:
            assert row["aligned"]["sizes"] == [2, 0]
            assert "上周同期中位数（纳入 2 场）" in doc["markdown"]
            assert f"本周实记 {len(reps)} 场，纳入中位数 0 场" in doc["markdown"]
            assert row["aligned"]["delta"] is row["aligned"]["after"] is None
        md = doc["markdown"]
        assert expected in md and "同刻" in md
        assert "最近实际 2026-11-25 为" not in md
        assert "较上期+" not in md and "较上期0" not in md
        assert "2026-11-25 同一场中" not in md
        assert "2026-11-25→2026-11-25" not in md
        assert load_report(repo, doc["report_id"])["markdown"] == md
        links = [link for link in report_finding_links(repo, doc)
                 if "同刻记录" in link["statement"] and not link.get("observation_role")]
        assert links
        for link in links:
            assert set(link["tied_refs"]) == refs
            assert link["session_id"] is link["record_ref"] is None
            detail = trajectory_detail(repo, doc["report_id"], link["series_ids"][0], date=link["date"])
            assert {r["record_ref"] for r in detail["items"]} == refs
        strength, = read_multi_period(repo, doc, fields=("strength",))["strength"]
        assert strength["record_count"] == len(reps) + 2
        assert strength["comparable_session_count"] == 2


@pytest.mark.parametrize("early,late", [(12, 6), (6, 12)])
def test_distinct_times_same_day_do_have_a_last_value(repo, early, late):
    record(repo, 25, early, hour=8, condition=_condition(BENCH))
    later = record(repo, 25, late, hour=18, condition=_condition(BENCH))
    for cutoff in (WEEK_CUTOFF, MONTH_CUTOFF):
        doc, summary = issue(repo, cutoff)
        row, = summary["graph"]["scopes"][0]["rows"]
        assert not row["last"].get("tied")
        assert row["last"]["after"] == late
        assert row["last"]["refs"][-1] == later
        assert f"最近实际 2026-11-25 为 {late} 次" in doc["markdown"]


def test_later_unique_record_neither_rewrites_history_nor_bridges_a_tie(repo):
    for d, v in [(17, 8), (21, 10), (25, 6), (25, 12)]:
        record(repo, d, v, condition=_condition(BENCH))
    original, _ = issue(repo, WEEK_CUTOFF)
    latest = record(repo, 30, 7, condition=_condition(BENCH))
    doc, summary = issue(repo, MONTH_CUTOFF)
    row, = summary["graph"]["scopes"][0]["rows"]
    assert row["last"]["refs"] == [latest] and row["last"]["after"] == 7
    assert "最近实际 2026-11-30 为 7 次" in doc["markdown"]
    assert "2026-11-30 同一场中" not in doc["markdown"]
    assert "2026-11-21→2026-11-30" not in doc["markdown"]
    assert load_report(repo, original["report_id"])["markdown"] == original["markdown"]


def test_unknown_conditions_belong_to_the_original_group(repo):
    refs = [record(repo, d, v) for d, v in [(18, 12), (21, 10), (25, 7)]]
    confirmed, later = [record(repo, d, v, condition=_condition(BENCH))
                        for d, v in [(26, 10), (28, 11)]]
    for cutoff in (WEEK_CUTOFF, MONTH_CUTOFF):
        doc, summary = issue(repo, cutoff)
        graph = summary["graph"]
        assert "器械" in graph["marks"][refs[-1]]["missing"]
        assert not graph["marks"][confirmed]["missing"]
        row, = [r for r in graph["scopes"][0]["rows"] if confirmed in r["refs"]]
        assert row["refs"] == [confirmed, later] and row["direction"] == "rise"
        assert row["break_refs"][confirmed] == refs[-1]
        barrier = row["breaks"][confirmed]
        assert "11/25 条件未确认" in barrier and "11/26 条件已确认" in barrier
        lines = [s for s in doc["markdown"].splitlines() if f" · 原组 {confirmed} " in s]
        assert any(barrier in line for line in lines)
        assert all("待确认器械" not in line for line in lines)


def test_when_the_newer_record_is_missing_conditions_do_not_borrow_them(repo):
    record(repo, 25, 10, condition=_condition(BENCH))
    newer = record(repo, 26, 5)
    _, summary = issue(repo, MONTH_CUTOFF)
    graph = summary["graph"]
    row, = [r for r in graph["scopes"][0]["rows"] if newer in r["refs"]]
    assert "11/26 条件未确认" in row["breaks"][newer]
    assert "器械" in graph["marks"][newer]["missing"]


def test_reference_coverage_compares_instants_not_iso_strings():
    times = ["2026-11-21T08:00:00+08:00", "2026-11-25T00:00:00Z", "2026-11-25T08:00:00+08:00"]
    points = [(t[:10], dict(record_id=i, event_end=t, value=v, session_id=i, set_position=1,
                            recorded_load=60, recorded_load_unit="kg"))
              for i, (t, v) in enumerate(zip(times, [8, 6, 12], strict=True))]
    line = _period_outcome_reading("卧推", {"outcome_unit": "次", "points": []}, points)
    assert "6 次、12 次" in line and "先后不明" in line
    assert "首末值" not in line and "8→12 次" not in line
