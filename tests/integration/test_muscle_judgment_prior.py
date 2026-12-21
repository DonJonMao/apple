"""Signed judgment lookup over frozen headers and the pretraining ledger."""
import json
from contextlib import closing

import pytest

from healthzip.db.repository import Repository
from healthzip.training.service import TrainingService
from healthzip.workflows import report_objects
from healthzip.workflows.muscle_judgment import _prior_judgments
from healthzip.workflows.muscle_judgment_reading import comparison_reading
from tests.muscle_judgment_fixture import BACK, CHEST, ZONE, training_clock
from tests.synthetic_arrival import publication_at

EARLIER = "2026-11-23T19:00:00+08:00"
ISSUED = "2026-11-23T20:00:00+08:00"
LATER = "2026-12-04T17:00:00+08:00"
COMPARISON_SCOPE = "same-workspace-scope"


def _entry(*, target=CHEST, kind="week", cutoff=EARLIER, comparison_scope=COMPARISON_SCOPE,
           timezone=ZONE, outcome="local_muscular_endurance", goal_revision="1"):
    return {"status": "completed", "target_id": target, "comparison_scope": comparison_scope,
            "direction": "improving", "confidence": "moderate", "judgment_scope": "target_tasks",
            "outcomes": [outcome], "scope": {"kind": kind, "cutoff_time": cutoff, "timezone": timezone},
            "attribution": {"declarations": [{"basis": "declared_training_target", "domain": outcome,
                                               "goal_revision": goal_revision}]}}


def _save_report(repo, identity, entry, *, issued=ISSUED, user="local", published=None):
    if user == "local":
        details = report_objects.save_object(repo, "muscle-judgment", entry)
        reading = report_objects.save_object(repo, "report-reading-view", {
            "muscle_judgments": [{**entry, "details_ref": details}]})
        storage = {"storage_format": "frozen-report-references-2", "reading_ref": reading["$frozen_object"]}
    else:
        storage = {"muscle_judgments": [entry]}
    header = {"version": "joint-period-report-4.13.0", "report_id": identity, "period": "week",
              "cutoff_time": entry["scope"]["cutoff_time"], **storage}
    repo.conn.execute("INSERT INTO joint_period_report VALUES (?,?,?,?,?)",
                      (identity, user, issued, json.dumps(header), f"# Frozen {identity}\n"))
    with publication_at(published or issued):
        repo.conn.commit()


def _save_review(repo, identity, entry, *, issued=ISSUED, user="local"):
    review = {"review_id": identity, "session_uuid": identity + "-session", "user_id": user,
              "cutoff_time": entry["scope"]["cutoff_time"], "muscle_judgments": [entry]}
    with training_clock(issued):
        TrainingService(repo, user_id=user)._mutate(
            "issue_session_pretraining_review", "session_pretraining_review", review["session_uuid"], {},
            lambda *_: {"status": "ready", "review": review, "review_id": identity},
            event_id=identity, invalidates=False)


@pytest.mark.parametrize("unrelated", [0, 11, 12, 30])
def test_report_lookup_is_independent_of_unrelated_frozen_count(tmp_path, monkeypatch, unrelated):
    with closing(Repository(tmp_path / "training.sqlite3")) as repo:
        _save_report(repo, "chest-week", _entry())
        for index in range(unrelated):
            _save_report(repo, f"back-{index}", _entry(target=BACK))
        reads = []
        original = report_objects.read_object

        def read_detail(repo, reference, **kwargs):
            result = original(repo, reference, **kwargs)
            reads.append(result["target_id"])
            return result

        monkeypatch.setattr(report_objects, "read_object", read_detail)
        previous, _ = _prior_judgments(repo, [_entry(kind="month", cutoff=LATER)], COMPARISON_SCOPE)
        assert previous[CHEST][1] == "chest-week"
        assert reads == [CHEST]


@pytest.mark.parametrize("next_kind", ["pretraining", "month"])
def test_review_lookup_is_independent_of_unrelated_frozen_count(tmp_path, next_kind):
    with closing(Repository(tmp_path / "training.sqlite3")) as repo:
        _save_review(repo, "chest-review", _entry(kind="pretraining"))
        for index in range(12):
            _save_review(repo, f"back-review-{index}", _entry(target=BACK, kind="pretraining"))
        previous, _ = _prior_judgments(repo, [_entry(kind=next_kind, cutoff=LATER)], COMPARISON_SCOPE)
        assert previous[CHEST][1] == "chest-review"


def test_prior_filters_user_context_goal_outcome_timezone_and_visibility_before_ranking(tmp_path):
    with closing(Repository(tmp_path / "training.sqlite3")) as repo:
        _save_report(repo, "same-signed-2026", _entry(), issued="2026-11-23T12:00:00+00:00")
        _save_report(repo, "earlier-signature", _entry(), issued="2026-11-23T19:30:00+08:00")
        _save_report(repo, "a-same-cutoff-and-signature", _entry())
        cutoff = "2026-12-01T19:00:00+08:00"
        issued = "2026-12-01T20:00:00+08:00"
        _save_report(repo, "foreign", _entry(cutoff=cutoff), issued=issued, user="other")
        _save_review(repo, "foreign-review", _entry(kind="pretraining", cutoff=cutoff), issued=issued, user="other")
        _save_report(repo, "other-context-or-source", _entry(cutoff=cutoff, comparison_scope="other"), issued=issued)
        _save_report(repo, "other-zone", _entry(cutoff=cutoff, timezone="UTC"), issued=issued)
        _save_report(repo, "revised-goal", _entry(cutoff=cutoff, goal_revision="2"), issued=issued)
        _save_report(repo, "different-outcome", _entry(cutoff=cutoff, outcome="local_muscle_morphology"), issued=issued)
        _save_report(repo, "postdated-report", _entry(cutoff=cutoff), issued="2026-12-05T10:00:00+08:00")
        _save_review(repo, "postdated-review", _entry(kind="pretraining", cutoff=cutoff), issued="2026-12-05T11:00:00+08:00")
        _save_report(repo, "future-cutoff", _entry(cutoff="2026-12-31T23:59:59+08:00"), issued=issued)
        current = _entry(kind="month", cutoff=LATER)
        for _ in range(2):
            previous, boundaries = _prior_judgments(repo, [current], COMPARISON_SCOPE)
            assert not boundaries and previous[CHEST][1] == "same-signed-2026"
        previous, _ = _prior_judgments(repo, [current], COMPARISON_SCOPE, user_id="other")
        assert previous[CHEST][1] == "foreign"
        previous, _ = _prior_judgments(repo, [{**current, "scope": {**current["scope"],
            "cutoff_time": "2026-12-06T15:00:00+08:00"}}], COMPARISON_SCOPE)
        assert previous[CHEST][1] == "postdated-review"


def test_lookup_distinguishes_first_late_and_incompatible_signatures(tmp_path):
    with closing(Repository(tmp_path / "training.sqlite3")) as repo:
        cases = [_entry(kind="month", cutoff=LATER)]
        assert _prior_judgments(repo, cases, COMPARISON_SCOPE) == ({}, {CHEST: {"status": "first"}})
        _save_report(repo, "later-signature", _entry(), issued="2026-12-05T10:00:00+08:00")
        assert _prior_judgments(repo, cases, COMPARISON_SCOPE) == ({}, {CHEST: {"status": "not_visible"}})
        _save_report(repo, "changed-goal", _entry(goal_revision="2"))
        result = _prior_judgments(repo, cases, COMPARISON_SCOPE)
        assert result == ({}, {
            CHEST: {"status": "incompatible", "reason_code": "comparison_goal_changed"}})
        assert comparison_reading({"status": "completed", "prior_comparison": result[1][CHEST]}) == (
            "本次适用的训练目标与前序不同，方向无法直接比较")


@pytest.mark.parametrize("period", ["week", "month"])
def test_prior_supports_frozen_content_without_reading_projection(tmp_path, period):
    with closing(Repository(tmp_path / "training.sqlite3")) as repo:
        judgment = report_objects.save_object(repo, "muscle-judgment", _entry(comparison_scope="legacy-path-digest"))
        content = report_objects.save_object(repo, "frozen-report-references-1", {
            "muscle_judgments": [judgment], "multi_period": {"$frozen_object": "not-opened"}})
        legacy = {"storage_format": "frozen-report-references-1", "content_ref": content["$frozen_object"],
                  "version": "joint-period-report-4.13.0", "report_id": "old-chest", "period": period}
        repo.conn.execute("INSERT INTO joint_period_report VALUES (?,?,?,?,?)",
                          ("old-chest", "local", ISSUED, json.dumps(legacy), "# Original frozen bytes\n"))
        with publication_at(ISSUED):
            repo.conn.commit()
        # A readable legacy object does not attest a calendar month or its
        # comparison options. The original weekly projection remains usable.
        assert report_objects.read_object(repo, judgment)["target_id"] == CHEST
        assert repo.one("SELECT markdown FROM joint_period_report WHERE report_id='old-chest'")[0] == "# Original frozen bytes\n"
        current = [_entry(kind="pretraining", cutoff=LATER), _entry(target=BACK, cutoff=LATER)]
        _save_report(repo, "other-target", _entry(target=BACK))
        previous, gaps = _prior_judgments(repo, current, COMPARISON_SCOPE, legacy_scope="legacy-path-digest")
        assert previous[BACK][1] == "other-target"
        if period == "week":
            assert previous[CHEST][1] == "old-chest"
        else:
            assert CHEST not in previous and gaps[CHEST] == {"status": "lookup_failed"}
            _save_report(repo, "newer", _entry(cutoff="2026-11-27T18:00:00+08:00"),
                         issued="2026-11-27T19:00:00+08:00")
            previous, _ = _prior_judgments(repo, current, COMPARISON_SCOPE, legacy_scope="legacy-path-digest")
            assert previous[CHEST][1] == "newer"


def test_prior_uses_confirmed_publication_when_signature_precedes_cutoff(tmp_path):
    with closing(Repository(tmp_path / "training.sqlite3")) as repo:
        published = "2026-12-04T17:00:00.000001+08:00"
        _save_report(repo, "delayed", _entry(), issued=ISSUED, published=published)
        cases = [_entry(kind="month", cutoff=LATER)]
        assert _prior_judgments(repo, cases, COMPARISON_SCOPE) == ({}, {CHEST: {"status": "not_visible"}})
        previous, boundaries = _prior_judgments(repo, [_entry(kind="month", cutoff=published)], COMPARISON_SCOPE)
        assert not boundaries and previous[CHEST][1] == "delayed"
