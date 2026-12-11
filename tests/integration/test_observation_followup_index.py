"""Related frozen observations survive unrelated history without full scans."""
import json
from contextlib import closing
from copy import deepcopy

import pytest

from healthzip.db.repository import Repository
from healthzip.science.contracts import canonical_hash
from healthzip.workflows import report_objects
from healthzip.workflows.observation_followup import INDEX_VERSION, _context
from healthzip.workflows.period_report import create_report
from tests.monthly_report_v3_fixture import append_monthly_v3_followup, seed_monthly_v3
from tests.muscle_judgment_fixture import BENCH, CHEST, INCLINE


def _report(repo, seeded, *, month="2026-11", cutoff=None, sources=None):
    analysis = deepcopy(seeded["analysis"])
    if cutoff:
        analysis["cutoff_time"] = cutoff
    if sources is not None:
        analysis["selection_context"]["source_filter"] = sources
    return create_report(repo, analysis, period="month", report_month=month,
                         knowledge_root=repo.path.parent / "no-knowledge")


def _insert(repo, identity, payload):
    repo.conn.execute("INSERT INTO joint_period_report VALUES(?,?,?,?,?)",
        (identity, "local", "2026-12-02T00:00:00+08:00", json.dumps(payload), "合成冻结历史"))


@pytest.mark.parametrize("legacy", [False, True])
def test_thirteen_unrelated_reports_do_not_hide_latest_compatible_observation(tmp_path, monkeypatch, legacy):
    with closing(Repository(tmp_path / "history.db")) as repo:
        seeded = seed_monthly_v3(repo)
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
            copied = {key: value for key, value in manifest.items() if key != "observation_index"}
            latest = "legacy-related"
            _insert(repo, latest, copied)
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
        seeded = seed_monthly_v3(repo)
        _report(repo, seeded)
        append_monthly_v3_followup(repo, bench=10)
        later = _report(repo, seeded, month="2026-12", cutoff="2026-12-03T00:00:00+08:00", sources=["另一来源"])
        actions = later["multi_period"]["observation_summary"]["actions"]
        assert actions and all("prior_observation" not in action for action in actions)
