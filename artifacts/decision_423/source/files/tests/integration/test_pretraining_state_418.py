"""4.18 state isolation and plan write checks using synthetic service ledgers."""
import json
from contextlib import closing
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest

from healthzip.ai.muscle_judgment import _case_packet, existing_candidates
from healthzip.db.repository import Repository
from healthzip.state_log import ANCHORS, SCALE_VERSION, save_state
from healthzip.training.current import current_advice
from healthzip.training.daily_decisions import session_applicability, session_state_observations
from healthzip.training.semantics import TrainingError
from healthzip.training.session_review import capture_request, issue_review, load_review
from healthzip.ui.training_bridge import _session_review_reading, handle_command
from tests.integration.test_daily_training_page import ordinary_setup
from tests.integration.test_monthly_followup_handoff import CHEST, _read, _ready, _save_state
from tests.integration.test_v171_phase3_workbench_review import _numerical_review

AT = "2026-12-05T17:05:00+08:00"


def _observation(metric, value, muscle=None, *, identity=1, side=None):
    row = {"observed_at": AT, "available_at": AT, "id": f"subjective_log:{identity}", "value": value,
           "muscle": muscle, "side": side, "scale_version": SCALE_VERSION, "anchors": json.dumps(ANCHORS)}
    return {metric: {"value": {"observations": [row]}, "source_record_ids": [row["id"]]}}


def _project(**metrics):
    return session_state_observations({"metrics": metrics}, "2026-12-05T18:00:00+08:00", "Asia/Shanghai")


@pytest.mark.parametrize("muscle", [None, "chest", "左胸", "胸部", CHEST, "左胸附近不清楚"])
def test_legacy_combined_answer_keeps_fatigue_global_and_soreness_local(muscle):
    observations = _project(**_observation("STATE-FATIGUE", 3, muscle),
                            **_observation("STATE-SORENESS", 2, muscle))
    chest = session_applicability(observations, [], ["chest"])
    assert chest["status"] == "fatigue"
    back = session_applicability(observations, [], ["back"])
    assert back["status"] == "fatigue"
    assert [r["metric"] for r in chest["observations"]] == ["STATE-FATIGUE", "STATE-SORENESS"]
    assert chest["observations"][0]["muscle"] is None and chest["observations"][0]["side"] is None
    if muscle == "左胸":
        sore = chest["observations"][1]
        assert (sore["muscle"], sore["side"], sore["raw_scope"]["muscle"]) == ("chest", "left", muscle)
        assert [r["metric"] for r in back["observations"]] == ["STATE-FATIGUE"]


@pytest.mark.parametrize(("text", "resolved", "side"), [
    ("左胸", "chest", "left"), ("胸部", "chest", None), ("胸大肌", CHEST, None), (CHEST, CHEST, None),
    ("右侧胸大肌", CHEST, "right"), ("左胸部附近", None, None), ("胸大肌？", None, None),
])
def test_checked_scope_decides_restriction_with_explicit_targets(tmp_path, monkeypatch, text, resolved, side):
    monkeypatch.chdir(tmp_path)
    with closing(Repository(tmp_path / "state.db")) as repo:
        _, new = _ready(repo)
        _save_state(repo, AT, fatigue=3, pain="reported", muscle=text)
        facts, actions, ui = _read(repo, new)
        action = facts["actions"][0]
        local = action["local_applicability"]
        assert local["status"] == ("restricted" if resolved else "fatigue")
        assert not local["candidate_permitted"] and local["recordable"]
        assert local["instance_id"] == action["instance_id"]
        pain, = (s for s in local["observations"] if s["metric"] == "STATE-PAIN")
        assert pain["muscle"] == resolved and pain["side"] == side
        assert pain["raw_scope"]["muscle"] == text
        assert pain["source_revision_id"] and pain["observed_at"] and pain["available_at"]
        assert bool(local["pending"]) == (resolved is None)
        assert not existing_candidates(facts["actions"])
        case, = facts["_muscle_judgment_cases"]
        assert case["local_action_restriction"] == "pretraining_action_not_applicable"
        for sensitive in (True, False):
            packet = json.dumps(_case_packet(case, sensitive)[0], ensure_ascii=False)
            assert "STATE-PAIN" not in packet and "STATE-FATIGUE" not in packet
            assert "raw_scope" not in packet
        text = ui["observation_actions"][0]["local_applicability"]["reading"]
        assert "疲劳" in text and "不适" in text and "不为复测" in text
        if side == "left":
            assert "左" in text
        assert all(a["local_applicability"]["status"] == local["status"] for a in actions)


def test_unrecognized_pain_and_side_disagreement_require_clarification():
    for muscle, side in (("左胸部附近", None), ("右胸", "left"), ("胸大肌", "前侧")):
        readings = _project(**_observation("STATE-PAIN", "reported", muscle, side=side))
        verdict = session_applicability(readings, [], ["chest", CHEST])
        assert verdict["status"] == "verify"
        assert verdict["pending"] and not verdict["candidate_permitted"]
        assert all(c["applicable"] is not True for c in verdict["checks"])


def test_local_sides_do_not_move_to_other_instance():
    readings = _project(**_observation("STATE-PAIN", "reported", "左胸"))
    assert session_applicability(readings, [], ["chest"], action_side="left")["status"] == "restricted"
    assert session_applicability(readings, [], ["chest"], action_side="both")["status"] == "restricted"
    other = session_applicability(readings, [], ["chest"], action_side="right")
    assert not other["observations"] and other["status"] == "verify"
    assert other["candidate_permitted"]


def test_legacy_pain_does_not_inherit_soreness_location():
    readings = _project(**_observation("STATE-SORENESS", 2, "左胸"),
                        **_observation("STATE-PAIN", "reported", "左胸"))
    verdict = session_applicability(readings, [], ["back"])
    assert not verdict["candidate_permitted"] and verdict["pending"]
    pain, = verdict["observations"]
    assert pain["metric"] == "STATE-PAIN" and pain["muscle"] is None and pain["side"] is None
    assert pain["raw_scope"]["muscle"] == "左胸"


def test_independent_answer_scopes_are_atomic_idempotent_and_frozen(tmp_path, monkeypatch):
    repo, svc, instance, *_ = ordinary_setup(tmp_path, monkeypatch)
    with closing(repo):
        back = svc.add_exercise(instance["session_id"], "psa.ex.barbell_bent_over_row", {})
        answers = dict(fatigue=3, soreness=2, soreness_muscle="back", soreness_side="right",
                       soreness_location="自由补充", pain="reported", pain_muscle="chest", pain_side="left",
                       pain_location="靠近肩部", movement_impact="推时不舒服", event_id="synthetic")
        saved = save_state(repo, **answers)
        assert save_state(repo, **answers) == saved
        with pytest.raises(ValueError, match="event_id_reused"):
            save_state(repo, **{**answers, "pain_side": "right"})
        with pytest.raises(ValueError, match="event_id_reused"):
            save_state(repo, **{**answers, "pain": None})
        rows = [dict(r) for r in repo.rows("SELECT * FROM subjective_log ORDER BY id")]
        assert len(rows) == 3 and len({r["observed_at"] for r in rows}) == 1
        assert all(sum(r[k] is not None for k in ("soreness", "pain", "fatigue")) == 1 for r in rows)
        assert next(r for r in rows if r["fatigue"])["muscle"] is None
        assert next(r for r in rows if r["soreness"])["location"] == "自由补充"
        assert next(r for r in rows if r["pain"])["movement_impact"] == "推时不舒服"
        req = capture_request(repo, instance["session_id"], request_id="state")
        review = issue_review(repo, req)["review"]
        first, second = (a["local_applicability"] for a in review["actions"])
        assert first["status"] == "restricted" and second["status"] == "fatigue"
        assert second["instance_id"] == back["id"]
        assert {r["metric"] for r in first["observations"]} == {"STATE-PAIN", "STATE-FATIGUE"}
        # An impact statement cannot be ruled out by a different display region.
        assert {r["metric"] for r in second["observations"]} == {"STATE-SORENESS", "STATE-FATIGUE", "STATE-PAIN"}
        assert second["pending"] and "推时不舒服" in second["pending"][0]
        assert current_advice(repo, instance["id"])["local_applicability"] == first
        displayed = _session_review_reading(repo, svc.get_session(instance["session_id"]), {})["review"]
        assert displayed["actions"][0]["state_reading"] != displayed["actions"][1]["state_reading"]
        assert "左" in displayed["actions"][0]["state_reading"] and "右" in displayed["actions"][1]["state_reading"]
        assert load_review(repo, instance["session_id"], review["review_id"]) == review


@pytest.mark.parametrize("change", ["session", "set", "repeat", "pain", "fatigue", "locked", "revoked", "none"])
def test_adoption_is_bound_to_real_target_state_and_keeps_actual_draft(tmp_path, monkeypatch, change):
    repo, svc, instance, *_ = ordinary_setup(tmp_path, monkeypatch)
    with closing(repo):
        sid = instance["session_id"]
        duplicate = svc.add_exercise(sid, instance["catalog_id"], instance["condition"])
        duplicate_set = svc.add_set(duplicate["id"], planned=instance["sets"][0]["planned"])
        next_set = svc.add_set(instance["id"], planned=instance["sets"][0]["planned"])
        duplicate_set = svc.get_set(duplicate_set["set_uuid"])
        next_set = svc.get_set(next_set["set_uuid"])
        original = instance["sets"][0]
        svc.edit_set(original["set_uuid"], {"load_value": 44, "load_unit": "kg", "reps": 3}, base_revision=original["revision"])
        review, option, target, command = _numerical_review(repo, instance)
        payload = command["payload"]
        payload.update(set_id=target["set_uuid"])
        state = {"session_id": review["session_uuid"]}
        if change == "session":
            state.update(session_id="not-current-session")
        elif change == "set":
            payload["group_index"] = 1
            payload["base_revision"] = next_set["revision"]
        elif change == "repeat":
            payload.update(instance_id=duplicate["id"], base_revision=duplicate_set["revision"])
        elif change == "pain":
            save_state(repo, muscle="左胸", pain="reported")
        elif change == "fatigue":
            save_state(repo, fatigue=3, soreness=2, muscle="左胸")
        elif change == "locked":
            svc.add_set(duplicate["id"], {"completion_state": "completed", "reps": 4})
        elif change == "revoked":
            from pathlib import Path
            Path(".local/knowledge").rename(".local/withdrawn")
        result = handle_command(repo, command, state)
        assert result["status"] == ("saved" if change == "none" else "error")
        after = svc.get_set(target["set_uuid"])
        assert (float(after["load_value"]), after["reps"]) == (44, 3)
        assert svc.get_set(next_set["set_uuid"]) == next_set
        assert svc.get_set(duplicate_set["set_uuid"]) == duplicate_set
        if change == "none":
            assert after["planned"]["load_value"] == option["load"]
            assert result["data"]["adoption"]["review_id"] == review["review_id"]
            assert result["data"]["adoption"]["source_set_id"] == option["basis"]["source_set_id"]
        else:
            assert after == target and "输入已保留" in result["message"]
            recorded = handle_command(repo, {"id": str(uuid4()), "action": "save_set", "payload": {
                "set_id": target["set_uuid"], "base_revision": target["revision"], "complete": True,
                "changes": {"load_value": 44, "load_unit": "kg", "reps": 3}}}, {"session_id": sid})
            assert recorded["status"] == "saved"
        assert load_review(repo, sid, review["review_id"]) == review


def test_write_service_rechecks_even_when_source_version_did_not_change(tmp_path, monkeypatch):
    repo, svc, instance, *_ = ordinary_setup(tmp_path, monkeypatch)
    with closing(repo):
        # Already saved, not yet observed. Crossing this point adds no new SQL revision.
        observed = (datetime.now(timezone.utc) + timedelta(minutes=2)).isoformat()
        save_state(repo, observed_at=observed, fatigue=3)
        review, _, row, command = _numerical_review(repo, instance)
        from healthzip.training import session_review
        monkeypatch.setattr(session_review, "timestamp",
                            lambda: (datetime.now(timezone.utc) + timedelta(minutes=3)).isoformat())
        with pytest.raises(TrainingError, match="状态|回顾已更新"):
            svc.apply_session_review_option({**command["payload"], "set_id": row["set_uuid"]},
                                            current_session_id=review["session_uuid"])
        assert svc.get_set(row["set_uuid"]) == row


@pytest.mark.parametrize(("muscle", "pain", "fatigue", "expected"), [
    ("左胸", None, 3, "fatigue"), (None, None, 3, "fatigue"), ("chest", None, 3, "fatigue"),
    ("左胸局部不清楚", "reported", 0, "verify"), ("左胸", "reported", 0, "restricted"),
    ("chest", "denied", 0, "conditional"), (None, None, None, "verify"),
])
def test_real_synthetic_rules_and_numeric_gate_across_scopes(
    tmp_path, monkeypatch, muscle, pain, fatigue, expected
):
    repo, svc, instance, *_ = ordinary_setup(tmp_path, monkeypatch)
    with closing(repo):
        from healthzip.advice import save_profile
        save_profile(repo, {"training_goal": "strength"})
        if fatigue is not None:
            save_state(repo, fatigue=fatigue, muscle=muscle, pain=pain, soreness=2 if not pain else None)
        review = issue_review(repo, capture_request(repo, instance["session_id"], request_id="state"))["review"]
        local = review["actions"][0]["local_applicability"]
        assert local["status"] == expected
        permitted = pain == "denied" or fatigue is None
        assert bool(existing_candidates(review["actions"])) == permitted
        options = current_advice(repo, instance["id"])["groups"][0]["options"]
        assert any(opt["load"] is not None for opt in options) == permitted
        displayed = _session_review_reading(repo, svc.get_session(instance["session_id"]), {})["review"]
        assert displayed["actions"][0]["local_applicability"] == local
