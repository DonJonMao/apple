"""Daily reading must expose signed facts without inventing another comparison."""
from contextlib import closing
from unittest.mock import patch

from healthzip.db.repository import Repository
from healthzip.training.session_review import capture_request, issue_review
from healthzip.ui.training_bridge import _session_review_reading
from tests.integration.test_monthly_followup_handoff import CHECK, _ready
from tests.muscle_judgment_fixture import training_clock


def test_shown_review_keeps_instance_record_and_separates_questions(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    with closing(Repository(tmp_path / "reader.db")) as repo:
        old, new = _ready(repo)
        with training_clock(CHECK), patch("healthzip.training.session_review.timestamp", return_value=CHECK):
            req = capture_request(repo, new["id"], request_id="read-back")
            signed = issue_review(repo, req)["review"]
            shown = _session_review_reading(repo, new, {})["review"]
            assert signed["today_reading"] == shown["today_reading"]
            assert signed["today_reading"]["instance_id"] in [a["instance_id"] for a in signed["actions"]]
            assert shown["target_performance"]["targets"][0]["headline"]
            assert {a["prior_source_id"] for a in shown["observations"]["followup"]} == {old["report_id"]}
            assert all(not a["prior_source_id"] for a in shown["observations"]["direct"])
            for action, projection in zip(signed["actions"], shown["actions"], strict=True):
                assert projection["recent_reading"] == action["recent_reading"]
                assert all(p["record_refs"] and p["revision"] for p in action["recent_reading"]["records"])
            with patch("healthzip.training.session_review.review_reading_status", return_value="revoked"):
                limited = _session_review_reading(repo, new, {})["review"]
            assert limited["target_performance"] is None and not limited.get("today_reading")
            assert all(not a["groups"] and a["history"] for a in limited["actions"])


def test_same_group_used_by_two_targets_only_counts_once():
    from healthzip.ui.training_bridge import _review_observations

    current = {"id": "pair", "exercise_id": "a", "plan_status": "selected", "prior_source_id": None,
               "records": [{"id": "from", "revision": 1}, {"id": "to", "revision": 1}]}
    previous = {**current, "prior_source_id": "signed"}
    other = {**current, "records": [{"id": "other-set", "revision": 1}]}
    assert _review_observations([{"observation_actions": [current, other]}, {"observation_actions": [previous]}]) == {
        "direct": [other], "followup": [previous]}
