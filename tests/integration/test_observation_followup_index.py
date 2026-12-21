"""Related frozen observations survive unrelated history without full scans."""
import json
from contextlib import closing
from copy import deepcopy

import pytest

from healthzip.db.repository import Repository
from healthzip.science.contracts import canonical_hash
from healthzip.training import session_review
from healthzip.training.service import TrainingService
from healthzip.workflows import report_objects
from healthzip.workflows.observation_followup import (
    INDEX_VERSION,
    _context,
    bind_observation_followups,
)
from healthzip.workflows.period_report import create_report
from tests.monthly_report_v3_fixture import append_monthly_v3_followup, seed_monthly_v3
from tests.muscle_judgment_fixture import BENCH, CHEST, INCLINE, report_clock, training_clock
from tests.synthetic_arrival import publication_at

HISTORY_ISSUED = "2026-12-02T00:00:00+08:00"


def _report(repo, seeded, *, month="2026-11", cutoff=None, sources=None):
    analysis = deepcopy(seeded["analysis"])
    if cutoff:
        analysis["cutoff_time"] = cutoff
    if sources is not None:
        analysis["selection_context"]["source_filter"] = sources
    with report_clock(analysis["cutoff_time"]):
        return create_report(repo, analysis, period="month", report_month=month,
                             knowledge_root=repo.path.parent / "no-knowledge")


def _insert(repo, identity, payload):
    repo.conn.execute("INSERT INTO joint_period_report VALUES(?,?,?,?,?)",
        (identity, "local", HISTORY_ISSUED, json.dumps(payload), "合成冻结历史"))


@pytest.mark.parametrize("legacy", [False, True])
def test_thirteen_unrelated_reports_do_not_hide_latest_compatible_observation(tmp_path, monkeypatch, legacy):
    with closing(Repository(tmp_path / "history.db")) as repo:
        seeded = seed_monthly_v3(repo, with_plan=False)
        original = _report(repo, seeded)
        manifest = json.loads(repo.one("SELECT payload_json FROM joint_period_report WHERE report_id=?",
                                      (original["report_id"],))[0])
        index = manifest["observation_index"]
        assert index["version"] == INDEX_VERSION
        assert len(index["entries"]) == 1
        assert len(json.dumps(index)) < 3000
        assert "descriptive_facts" not in json.dumps(index)
        latest = original["report_id"]
        if legacy:
            # Force the normal compatibility reader without damaging the signature.
            monkeypatch.setattr("healthzip.workflows.observation_followup.INDEX_VERSION",
                                "report-observation-index-next")
        for number in range(13):
            other = deepcopy(index["entries"][0])
            other["target_id"] = "muscle.latissimus_dorsi"
            # A missing reference would fail loudly if an unrelated trajectory
            # were opened. Eligibility scanning must only consume its header.
            other["details_ref"] = {"$frozen_object": "unrelated-missing-object"}
            _insert(repo, f"unrelated-{number}", {"period": "month",
                "observation_index": {"version": INDEX_VERSION, "entries": [other]}})
        if legacy:
            for number in range(13):
                _insert(repo, f"legacy-unrelated-{number}", {"period": "week", "muscle_judgments": [{
                    "target_id": "muscle.latissimus_dorsi", "scope": {"cutoff_time": "2026-12-02T00:00:00+08:00",
                        "timezone": "Asia/Shanghai", "observation_context": _context()},
                    "outcomes": [], "attribution": {}, "observation_actions": [{"id": "unrelated"}]}]})
        # A more recent result with another goal revision or source selection
        # cannot displace the original compatible observation.
        for reason in ("goal", "source"):
            other = deepcopy(index["entries"][0])
            other["cutoff_time"] = "2026-12-02T00:00:00+08:00"
            other["details_ref"] = {"$frozen_object": "incompatible-missing-object"}
            if reason == "goal":
                other["goal_domains"] = [["local_muscular_endurance", "2"]]
            else:
                other["context_fingerprint"] = canonical_hash(_context({"source_filter": ["另一来源"]}))
            _insert(repo, "incompatible-" + reason, {"period": "month",
                "observation_index": {"version": INDEX_VERSION, "entries": [other]}})
        with publication_at(HISTORY_ISSUED):
            repo.conn.commit()
        append_monthly_v3_followup(repo, bench=10)
        reads = []
        real = report_objects.read_muscle_judgment

        def observed_read(repo, report, target):
            reads.append(target)
            return real(repo, report, target)

        monkeypatch.setattr(report_objects, "read_muscle_judgment", observed_read)
        later = _report(repo, seeded, month="2026-12", cutoff="2026-12-03T00:00:00+08:00")
        actions = {action["exercise_id"]: action for action in later["multi_period"]["observation_summary"]["actions"]}
        assert reads == [CHEST]
        assert actions[BENCH]["prior_observation"]["source_id"] == latest
        assert actions[BENCH]["status"] == "observed_rise"
        assert actions[INCLINE]["status"] == "awaiting_observation"


def test_changed_source_selection_does_not_borrow_an_earlier_action(tmp_path):
    with closing(Repository(tmp_path / "source.db")) as repo:
        seeded = seed_monthly_v3(repo, with_plan=False)
        _report(repo, seeded)
        append_monthly_v3_followup(repo, bench=10)
        later = _report(repo, seeded, month="2026-12", cutoff="2026-12-03T00:00:00+08:00", sources=["另一来源"])
        actions = later["multi_period"]["observation_summary"]["actions"]
        assert actions and all("prior_observation" not in action for action in actions)


def _observation_entry(status):
    point = {"id": "old-set", "revision": 1, "session_id": 1, "date": "2026-11-25", "value": 8,
             "occurred_at": "2026-11-25T18:00:00+08:00", "comparison_eligible": True}
    return {"status": status, "target_id": CHEST, "outcomes": ["fixed_load_repetitions"],
        "scope": {"kind": "pretraining", "cutoff_time": "2026-11-30T18:00:00+08:00",
                  "timezone": "Asia/Shanghai", "observation_context": _context()},
        "attribution": {"declarations": [{"basis": "declared_training_target", "domain": "local_muscular_endurance",
                                           "goal_revision": "1"}]},
        "descriptive_facts": [{"condition_key": "same-condition", "exercise_id": BENCH, "points": [point]}],
        "observation_actions": [{"id": "pending-bench", "exercise_id": BENCH, "condition_key": "same-condition",
            "set_position": 1, "baseline": {key: point[key] for key in ("id", "revision", "session_id", "date", "value")},
            "finding_refs": [point["id"]], "status": "awaiting_observation", "plan": None}]}


def _save_observation_review(repo, identity, entry, *, ready=True, user="local", at="2026-11-30T19:00:00+08:00"):
    review = {"review_id": identity, "session_uuid": identity + "-session", "user_id": user,
              "cutoff_time": entry["scope"]["cutoff_time"], "muscle_judgments": [entry]}
    with training_clock(at):
        TrainingService(repo, user_id=user)._mutate(
            "issue_session_pretraining_review", "session_pretraining_review", review["session_uuid"], {},
            lambda *_: {"status": "ready" if ready else "stale", "review": review, "review_id": identity},
            event_id=identity, invalidates=False)


@pytest.mark.parametrize("status", ["completed", "unavailable"])
def test_observation_history_remains_independent_of_completed_model_preview_api(tmp_path, monkeypatch, status):
    with closing(Repository(tmp_path / "pretraining.db")) as repo:
        earlier = _observation_entry(status)
        _save_observation_review(repo, "earlier-observation", earlier)
        for identity, user in (("stale-own", "local"), ("foreign", "other")):
            other = deepcopy(earlier)
            other["scope"]["cutoff_time"] = "2026-12-01T18:00:00+08:00"
            _save_observation_review(repo, identity, other, ready=user != "local", user=user,
                                     at="2026-12-01T19:00:00+08:00")
        headers = list(session_review.judgment_previews_as_of(repo, "2026-12-03T18:00:00+08:00", targets=[CHEST]))
        assert len(headers) == (1 if status == "completed" else 0)
        if headers:
            assert json.loads(headers[0]["entry"])["target_id"] == CHEST
        # The model-only stream deliberately omits unavailable judgments. Its
        # shape or filter must not discard valid model-free observations.
        monkeypatch.setattr(session_review, "judgment_previews_as_of",
                            lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("model prior API used")))
        case = deepcopy(earlier)
        case["scope"]["cutoff_time"] = "2026-12-03T18:00:00+08:00"
        new = {**case["descriptive_facts"][0]["points"][0], "id": "new-set", "date": "2026-12-02",
               "session_id": 2, "occurred_at": "2026-12-02T18:00:00+08:00", "value": 10}
        case["descriptive_facts"][0]["points"].append(new)
        case["observation_actions"][0]["baseline"] = {key: new[key] for key in ("id", "revision", "session_id", "date", "value")}
        bind_observation_followups(repo, [case])
        action, = case["observation_actions"]
        assert action["prior_observation"]["source_id"] == "earlier-observation"
        assert action["status"] == "observed_rise" and action["followup"]["before"] == 8


@pytest.mark.parametrize("matching", [False, True])
def test_unverified_month_cannot_hide_or_supply_an_unrelated_task(tmp_path, matching):
    from healthzip.workflows.observation_followup import observation_entry_index

    with closing(Repository(tmp_path / "gap.db")) as repo:
        old = _observation_entry("completed")
        _save_observation_review(repo, "first", old)
        gap = observation_entry_index(old)
        gap["cutoff_time"] = gap["observed_end"] = "2026-12-01T18:00:00+08:00"
        if not matching:
            gap["condition_keys"] = ["other-exercise"]
        _insert(repo, "gap", {"period": "month", "observation_index": {"version": INDEX_VERSION, "entries": [gap]}})
        with publication_at(HISTORY_ISSUED):
            repo.conn.commit()
        current = deepcopy(old)
        current["scope"]["cutoff_time"] = "2026-12-03T18:00:00+08:00"
        bind_observation_followups(repo, [current])
        action, = current["observation_actions"]
        if matching:
            assert current["unverified_history"] and "prior_observation" not in action
        else:
            assert action["prior_observation"]["source_id"] == "first"
            assert not current.get("unverified_history")
