"""Benchmark acceptance fails on actual frozen/result dependency tampering."""
from __future__ import annotations

import copy
from contextlib import closing

import pytest

from healthzip.db.repository import Repository
from healthzip.workflows.period_report import create_report, load_report
from tests.product_refresh_fixture import make_trajectory
from tools.product_repair_backend_benchmark import verify_dependencies, verify_reading


@pytest.fixture(scope="module")
def saved(tmp_path_factory):
    directory = tmp_path_factory.mktemp("benchmark-evidence")
    database = directory / "synthetic.sqlite3"
    fixture = make_trajectory(database, [10, 11, 10])
    with closing(Repository(database)) as repo:
        report = create_report(repo, fixture, period="week", knowledge_root=directory / "missing")
        full = load_report(repo, report["report_id"], include_details=True)
    return database, report, full


def test_compact_sample_verifies_real_saved_reading_and_retains_no_view(saved):
    database, report, _ = saved
    with closing(Repository(database)) as repo:
        sample, response = verify_reading(repo, report)
    assert sample["all_frozen_reading_fields_exact"]
    assert sample["global_metric_count"] == 77
    assert sample["reading_response_utf8_bytes"] == len(response)
    assert not any(isinstance(value, (dict, list)) for value in sample.values())
    assert "reading_view" not in sample


def test_returned_view_cannot_disagree_with_saved_frozen_reading(saved):
    database, report, _ = saved
    forged = copy.deepcopy(report)
    forged["reading_view"]["findings"] = ["synthetic incorrect returned finding"]
    with closing(Repository(database)) as repo, pytest.raises(AssertionError):
        verify_reading(repo, forged)


@pytest.mark.parametrize("field", ["period", "created_at", "unexpected_extra_field"])
def test_returned_metadata_and_key_set_must_match_the_real_saved_report(saved, field):
    database, report, _ = saved
    forged = copy.deepcopy(report)
    forged[field] = "synthetic altered response metadata"
    with closing(Repository(database)) as repo, pytest.raises(AssertionError):
        verify_reading(repo, forged)


@pytest.mark.parametrize("omission", ["raw_training_records", "raw_body_records", "strength_point_ref"])
def test_fresh_asof_dependency_check_rejects_nonvacuous_omissions(saved, omission):
    database, _, full = saved
    forged = copy.deepcopy(full)
    multi = forged["multi_period"]
    if omission == "strength_point_ref":
        assert multi["strength"][0]["points"][0]["record_refs"]
        multi["strength"][0]["points"][0]["record_refs"].pop()
    else:
        assert multi[omission]
        multi[omission].pop()
    with closing(Repository(database)) as repo:
        assert verify_dependencies(repo, full)["complete"]
        with pytest.raises(AssertionError):
            verify_dependencies(repo, forged)
