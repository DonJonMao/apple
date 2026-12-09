"""J10 software check with synthetic authority and actual service-derived numbers."""
import json
import sys
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from pytest import MonkeyPatch

from healthzip.advice import save_profile
from healthzip.ai.client import AIConfig
from healthzip.ai.consent import NetworkConsent
from healthzip.ai.muscle_judgment import MuscleJudgmentClient
from healthzip.db.repository import Repository
from healthzip.knowledge import KnowledgeWorkbench
from healthzip.training import session_review
from healthzip.training.current import save_equipment_loads
from healthzip.training.service import TrainingService
from healthzip.ui.training_bridge import handle_command
from healthzip.workflows.muscle_judgment import JudgmentRequest
from tests.integration.test_review_candidate_flow import synthetic_authority
from tests.muscle_judgment_fixture import BENCH, CHEST, training_clock
from tests.muscle_judgment_knowledge_fixture import ENDPOINT, seed_muscle_judgment_knowledge
from tests.muscle_judgment_model_fixture import controlled_response


def run(tmp_path, patch, variant="positive"):
    patch.chdir(tmp_path)
    root = tmp_path / ".local/knowledge"
    if variant != "no-rule":
        synthetic_authority(root, "external_total_kg")
    seed_muscle_judgment_knowledge(root)
    patch.setattr("healthzip.knowledge.KnowledgeWorkbench",
                  lambda folder, **kwargs: KnowledgeWorkbench(
                      folder, **({"environment_kind": "synthetic_test"} | kwargs)))
    with closing(Repository(tmp_path / "j10-synthetic.sqlite3")) as repo:
        service = TrainingService(repo)
        equipment = service.create_equipment("Synthetic fixed bench station", "barbell")
        condition = {"equipment_instance_id": equipment["id"], "load_basis": "external_total_kg",
                     "load_basis_confirmed": True, "side": "both", "repetition_semantics": "simultaneous",
                     "rom_protocol": "synthetic-full-range", "settings": {"position": "fixed"},
                     "settings_confirmed": True, "reference_protocol": {"protocol_id": "j10-standard",
                         "version": "1", "reference_policy_id": "first_work_set", "effort_protocol": "self_reported_RIR",
                         "tempo": "controlled", "rest_protocol": "180s"}}
        targets = {"muscle_target_ids": [CHEST], "sets": [{"reps_min": 8, "reps_max": 12, "rir": 2}]}
        originals = []
        for age, reps in ((13, 9), (7, 10), (3, 11)):
            past = datetime.now(timezone.utc) - timedelta(days=age)
            with training_clock(past) as clock:
                old = service.start_session("Synthetic ordinary training", session_goals={"muscle_target_ids": [CHEST]})
                instance = service.add_exercise(old["id"], BENCH, condition, targets, populate_sets=False)
                start = past + timedelta(minutes=1)
                end = start + timedelta(seconds=40)
                clock[0] = end
                row = service.add_set(instance["id"], {"completion_state": "completed", "load_value": 55,
                    "load_unit": "kg", "reps": reps, "rir": 2, "quality_status": "acceptable", "pain_flag": False,
                    "stop_reason": "target_rir", "started_at": start.isoformat(), "ended_at": end.isoformat()})
                originals.append(row["set_uuid"])
                clock[0] = end + timedelta(minutes=2)
                service.end_session(old["id"])
        save_profile(repo, {"training_goal": "strength"})
        template = service.create_template("Synthetic confirmation plan", [
            {"exercise_id": BENCH, "condition": condition, "targets": targets}],
            template_goals={"muscle_target_ids": [CHEST]})
        day = service.start_session("Synthetic next draft", template_id=template["id"])
        action = service.get_session(day["id"])["exercises"][0]
        save_equipment_loads(repo, action["id"], [50, 55, 60, 65],
                             load_unit=None if variant == "missing-plate-unit" else "kg")
        if variant in {"pain", "conflict"}:
            latest = service.get_set(originals[-1])
            change = service.edit_set(latest["set_uuid"], {"pain_flag": True, "quality_status": "technique_limited"},
                                      base_revision=0 if variant == "conflict" else latest["revision"])
            assert (change.get("status") == "conflicted" if variant == "conflict" else change["pain_flag"])
        frozen_id = action["sets"][0]["set_uuid"]
        initial = service.get_set(frozen_id)
        calls = []

        def controlled(_endpoint, _settings, wire, _timeout):
            assert _endpoint == ENDPOINT
            packet = json.loads(wire["messages"][1]["content"])
            case = packet["case"]
            options = case["numeric_options"]
            if variant != "positive":
                assert not options, options
                calls.append((None, None))
                return controlled_response(wire, direction="indeterminate", confidence="limited",
                    narrative={"summary": "现有记录仍不足以确定当场表现变化。",
                               "condition": "沿用原器械和顺序记录首个工作组及余力。",
                               "would_support": "同条件下再次出现先前的表现变化。",
                               "would_weaken": "同条件下变化消失或方向相反。"})
            choices = [(key, item) for key, item in options.items() if item["strategy"] == "heavier_lower_reps"]
            assert choices, {"options": options, "planned": case["action_options"]}
            selector, option = choices[0]
            calls.append((selector, option))
            assert option == {"action": "A1", "strategy": "heavier_lower_reps",
                              "load": 60, "load_unit": "kg", "reps": 8, "rir": 2}
            assert len(case["records"]) == 3 and case["entry"] == "pretraining"
            assert frozen_id not in wire["messages"][1]["content"]
            assert service.get_set(frozen_id) == initial
            return controlled_response(wire, action=option["action"], candidate=selector,
                narrative={"condition": "核对当前器械档位后按试做方案完成首个工作组。", "would_support": "既定余力下动作条件一致。"})

        owner = NetworkConsent(True)
        runtime = JudgmentRequest(MuscleJudgmentClient(AIConfig(ENDPOINT, "controlled", "synthetic"),
                                                       transport=controlled), owner.grant())
        receipt = session_review.issue_review(repo,
            session_review.capture_request(repo, day["id"], request_id="j10-confirmation",
                                           knowledge_root=root, judgment_request=runtime), judgment_request=runtime)
        assert receipt["status"] == "ready", receipt
        review = receipt["review"]
        if not calls:
            raise AssertionError({"verdicts":review["muscle_judgments"],
                "service_options":[(x.get("strategy"), x.get("load"), x.get("reps"), x["metric"].get("reason_codes"),
                                    x["metric"].get("candidate_applicability"), x["basis"].get("rules"))
                    for x in review["actions"][0]["groups"][0]["options"]]})
        judgment, = review["muscle_judgments"]
        assert judgment["status"] == "completed", judgment
        next_step = judgment["next_step"]
        if variant != "positive":
            assert judgment["direction"] == "indeterminate"
            assert next_step["kind"] == "repeat_original_conditions" and next_step["candidate_ref"] is None
            assert "candidate" not in next_step and len(calls) == 1
            options = [row for item in review["actions"] for group in item["groups"] for row in group["options"]]
            assert all(row["load"] is None for row in options)
            assert service.get_set(frozen_id) == initial
            print(json.dumps({"variant": variant, "model_calls": len(calls), "model_numeric_options": 0,
                "signed_state": judgment["status"], "direction": judgment["direction"], "action": next_step["kind"],
                "unchanged_plan": True, "reason_codes": sorted({reason for item in options
                    for reason in item["metric"]["reason_codes"]})}, ensure_ascii=False))
            return
        candidate = next_step["candidate"]
        assert (next_step["kind"], next_step["candidate_ref"]) == ("review_existing_candidate", calls[0][0])
        assert candidate["target_set_uuid"] == frozen_id and candidate["instance_id"] == action["id"]
        assert candidate["source_set_id"] == originals[-1]
        assert candidate["revision"] == initial["revision"]
        selected_action, = review["actions"]
        group = selected_action["groups"][candidate["group_index"]]
        option = group["options"][candidate["option_index"]]
        assert group["set_uuid"] == frozen_id
        assert (candidate["load"], candidate["load_unit"], candidate["reps"], candidate["rir"]) == (
            option["load"], option["load_unit"], option["reps"], option["rir"]) == (60, "kg", 8, 2)
        assert option["basis"]["rules"] and len(calls) == 1
        assert service.get_set(frozen_id) == initial
        state = {"session_id": day["id"]}
        command = {"action": "apply_session_review_option", "id": str(uuid4()), "payload": {
            "session_id": day["id"], "instance_id": action["id"], "review_id": review["review_id"],
            "plan_revision": review["plan_revision"], "base_revision": candidate["revision"],
            "group_index": candidate["group_index"], "option_index": candidate["option_index"]}}
        confirmation = handle_command(repo, command, state)
        assert confirmation["status"] == "saved", confirmation
        after = service.get_set(frozen_id)
        assert after["revision"] == initial["revision"] + 1
        assert (after["planned"]["load_value"], after["planned"]["load_unit"], after["planned"]["reps_min"],
                after["planned"]["reps_max"], after["planned"]["rir"]) == (60, "kg", 8, 8, 2)
        assert after["completion_state"] == "draft" and after["load_value"] is None and after["reps"] is None
        revision = after["revision"]
        replay = handle_command(repo, command, state)
        assert replay["replayed"] and service.get_set(frozen_id)["revision"] == revision
        assert session_review.load_review(repo, day["id"], review["review_id"]) == review
        assert len(calls) == 1
        print(json.dumps({"software_only": True, "status": "passed", "model_calls": len(calls),
            "native_option": calls[0][1], "candidate_alias": calls[0][0], "same_frozen_original": True,
            "original_plan_untouched_before_apply": True, "before_revision": initial["revision"],
            "after_revision": revision, "planned": after["planned"], "actual_reps": after["reps"],
            "actual_load": after["load_value"], "apply_replay_same_revision": True, "frozen_review_unchanged": True},
            ensure_ascii=False, indent=2))


if __name__ == "__main__":
    with TemporaryDirectory(prefix="healthzip-j10-only-synthetic-") as sandbox, MonkeyPatch.context() as patch:
        run(Path(sandbox), patch, sys.argv[1] if len(sys.argv) > 1 else "positive")
