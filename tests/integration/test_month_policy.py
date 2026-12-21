"""The requested analysis and the archive address must agree, before any write."""
from contextlib import closing

import pytest

from healthzip.db.repository import Repository
from healthzip.workflows.observation_followup import prior_issues
from healthzip.workflows.period_report import create_report, open_month
from tests.muscle_judgment_fixture import report_clock
from tests.synthetic_arrival import publication_at


def issue(db, month, request, context=None):
    end = f"2025-{month+1:02d}-01T12:00:00+08:00"
    with report_clock(end), publication_at(end):
        data = {"timezone": "Asia/Shanghai", "cutoff_time": end}
        if context is not None:
            data["selection_context"] = context
        return create_report(db, data, period="month", report_month=f"2025-{month:02d}", request_id=request)


@pytest.mark.parametrize("custom_first", [True, False])
def test_default_and_short_reference_do_not_compete(tmp_path, custom_first):
    with closing(Repository(tmp_path / "month.db")) as db:
        contexts = {"short": {"baseline_days": 3}, "original": None}
        for key in (contexts if custom_first else reversed(contexts)):
            saved = issue(db, 1, key, contexts[key])
            assert saved["archive_kind"] == ("custom" if key == "short" else "official")
        original = open_month(db, "2025-01")
        assert original == issue(db, 1, "original", {"baseline_days": 28})
        assert issue(db, 1, "short", contexts["short"])["report_id"] != original["report_id"]
        with pytest.raises(ValueError, match="different_inputs"):
            issue(db, 1, "original", contexts["short"])
        assert list(prior_issues(db, None, "strict")["issues"]) == [original["report_id"]]


@pytest.mark.parametrize("context", [{"baseline_days": value} for value in [0, False, 7.25, "28", -1]]
                         + [{"undocumented_scientific_input": "yes"}])
def test_invalid_context_cannot_return_an_existing_owner(tmp_path, context):
    with closing(Repository(tmp_path / "month.db")) as db:
        issue(db, 1, "ordinary")
        with pytest.raises(ValueError):
            issue(db, 1, "different", context)
        assert db.one("SELECT count(*) FROM joint_period_report")[0] == 1


def test_history_query_count_does_not_scale_with_months(tmp_path):
    with closing(Repository(tmp_path / "month.db")) as db:
        counts, issued = [], []
        for month in range(1, 5):
            issued.append(issue(db, month, str(month))["report_id"])
            trace = []
            db.conn.set_trace_callback(trace.append)
            results = prior_issues(db, None, "strict")["issues"]
            db.conn.set_trace_callback(None)
            assert list(results) == issued
            assert all(row["eligibility"] == "visible" for row in results.values())
            counts.append(len(trace))
        assert len(set(counts)) == 1, counts


def test_attachment_is_readable_but_not_a_prior_judgment(tmp_path, monkeypatch):
    from healthzip.training import session_review
    from healthzip.workflows import period_report
    from healthzip.workflows.muscle_judgment_reading import comparison_reading
    from tests.integration.test_muscle_judgment_issuance import (
        _checked,
        _new_review,
        _runtime,
        seeded,
    )
    from tests.muscle_judgment_fixture import (
        CHEST,
        SESSION_CUTOFF,
        append_judgment_followup,
        training_clock,
    )

    path, knowledge, fixture = seeded.__wrapped__(tmp_path, monkeypatch)
    transport = _runtime(lambda _a, _b, payload, _d: _checked(payload))
    end = "2026-12-01T00:00:01+08:00"
    with closing(Repository(path)) as db:
        with report_clock(end), publication_at(end):
            issue = create_report(db, {"cutoff_time": end, "timezone": "Asia/Shanghai"}, period="month",
                                  report_month="2026-11", knowledge_root=knowledge)
            period_report.explain_month(db, issue["report_id"], judgment_request=transport, request_id="explain",
                                        request_owner="owner", request_scope="month", knowledge_root=knowledge)
        append_judgment_followup(db)
    _, request = _new_review((path, knowledge, fixture), monkeypatch, transport)
    with closing(Repository(path)) as db, training_clock(SESSION_CUTOFF):
        result = session_review.issue_review(db, request, judgment_request=transport)
        entry, = result["review"]["muscle_judgments"]
        assert entry["target_id"] == CHEST
        assert entry["prior_report_id"] is None
        assert "已保存独立解释，未纳入前序比较" in comparison_reading(entry)
        assert not period_report.month_explanation_limit(db, issue, transport, knowledge)
        stale = {**issue, "explanation_inputs": {"$frozen_object": "absent"}}
        assert period_report.month_explanation_limit(db, stale, transport, knowledge) == "frozen_explanation_inputs_unavailable"
        with db.transaction():
            db.conn.execute("UPDATE schema_meta SET value='different' WHERE key='activation_id'")
        assert period_report.month_explanation_limit(db, issue, transport, knowledge) == "frozen_explanation_authority_changed"


def test_unreadable_attachment_cannot_suppress_the_signed_history(tmp_path, monkeypatch):
    from healthzip.workflows import muscle_judgment, report_catalog
    from healthzip.workflows.muscle_judgment_reading import comparison_reading

    def damaged(*args):
        raise ValueError("frozen_report_explanation_mismatch")

    case = {"target_id": "sample"}
    monkeypatch.setattr(report_catalog, "independent_explanations", damaged)
    monkeypatch.setattr(muscle_judgment, "_prior_judgments",
                        lambda *_a, **_kw: ({}, {"sample": {"status": "not_visible"}}))
    with closing(Repository(tmp_path / "damage.db")) as db:
        prior, *_ = muscle_judgment.judgment_comparisons(db, [case], None, {}, tmp_path)["targets"]["sample"]
        assert prior["status"] == "not_visible"
        assert "独立解释未通过核对" in comparison_reading({"prior_comparison": prior})


def test_shared_month_rule_controls_issuance_and_prior_eligibility(tmp_path, monkeypatch):
    from healthzip.workflows import period_report, report_catalog

    with closing(Repository(tmp_path / "address.db")) as db:
        official = issue(db, 1, "first")
        rid = official["report_id"]
        assert report_catalog.month_membership(db, "local")[rid] == "official"
        assert period_report.month_kind is report_catalog.month_kind
        with monkeypatch.context() as patch:
            # The imported name and the defining module point to one classifier.
            def custom(*args):
                return "custom"

            patch.setattr(report_catalog, "month_kind", custom)
            patch.setattr(period_report, "month_kind", custom)
            assert issue(db, 2, "second")["archive_kind"] == "custom"
            assert prior_issues(db, None, "strict")["issues"][rid]["eligibility"] == "unverified"
            with pytest.raises(ValueError, match="archive_mismatch"):
                open_month(db, "2025-01")
        assert open_month(db, "2025-01")["report_id"] == rid
        assert open_month(db, "2025-02") is None


@pytest.mark.parametrize("field", ["sleep_selection", "reference_selection"])
@pytest.mark.parametrize("default_first", [True, False])
def test_empty_selection_is_an_explicit_attempt_not_a_calendar_default(tmp_path, field, default_first):
    with closing(Repository(tmp_path / "scope.db")) as db:
        initial = issue(db, 1, "regular") if default_first else None
        denied = issue(db, 1, "attempt", {field: {}})
        owner = initial or issue(db, 1, "regular")
        assert denied["archive_kind"] == "custom"
        assert denied["report_id"] != owner["report_id"]
        assert open_month(db, "2025-01")["report_id"] == owner["report_id"]
        assert list(prior_issues(db, None, "strict")["issues"]) == [owner["report_id"]]
        with pytest.raises(ValueError, match="different_inputs"):
            issue(db, 1, "attempt")
