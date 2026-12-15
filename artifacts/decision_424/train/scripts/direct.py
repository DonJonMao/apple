"""Additional independent current-service checks outside the main test count."""

import sys, os, json, gzip
from tempfile import TemporaryDirectory
from contextlib import chdir, closing
from uuid import uuid4
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tests.integration.test_training_guard_424 import (
    seed,
    choices,
    command,
    send,
    record,
    scope,
    change,
    issue,
    read,
    events,
    PLAN,
    save_state,
    save_profile,
    save_equipment_loads,
    BENCH,
    synthetic_authority,
    Repository,
    TrainingService,
)

cases = [
    "correct",
    "correct_undo",
    "returning_pain",
    "no_history",
    "duplicate_after_reorder",
    "unrelated_after_reorder",
    "double_legal",
    "machine_round_trip",
    "old_check_gear",
    "old_check_draft",
    "old_check_state",
    "missing_unit",
]


def run_case(case, output):
    with TemporaryDirectory() as tmp, chdir(tmp), closing(Repository("test.sqlite3")) as repo:
        svc = TrainingService(repo)
        synthetic_authority(
            Path(".local/knowledge"),
            "external_total_kg",
            actions=["double_progression", "repetition_progression"],
        )
        save_profile(repo, {"training_goal": "strength"})
        checks = case.startswith("old_check") or case == "missing_unit"
        plan = {**PLAN, "load_value": 55 if checks else 60}
        _, (target,) = seed(
            svc, reps=() if case == "no_history" else (10,) if checks else (12,), plan=[plan]
        )
        uid, sid, tid = target["session_exercise_id"], target["session_id"], target["set_uuid"]
        at = datetime.now(timezone.utc) - timedelta(days=2)
        original = issue(svc, target)
        evidence = {}
        ok = case in {"correct", "unrelated_after_reorder", "double_legal"}
        if case in {"correct", "correct_undo", "returning_pain"}:
            barrier = record(svc, target, "abort", at)
            held = issue(svc, target)
            assert (
                not choices(held)
                and not held["actions"][0]["local_applicability"]["candidate_permitted"]
            )
            evidence["held"] = held
            if case == "returning_pain":
                record(svc, target, "complete", at + timedelta(hours=2))
                assert choices(issue(svc, target))
                save_state(
                    repo,
                    pain="reported",
                    pain_side="right",
                    pain_muscle="shoulders",
                    movement_impact="右肩又疼",
                )
            else:
                fixed = svc.edit_set(
                    barrier["set_uuid"],
                    dict(
                        completion_state="completed",
                        reps=12,
                        stop_reason="target_rir",
                        pain_flag=False,
                    ),
                    base_revision=barrier["revision"],
                    event_id="actual-corrected",
                )
                if case == "correct_undo":
                    svc.undo_event("actual-corrected", base_revision=fixed["revision"])
        elif case == "no_history":
            assert original["actions"][0]["history"]["status"] == "no_history" and not choices(
                original
            )
        elif case in {"unrelated_after_reorder", "duplicate_after_reorder"}:
            second = (
                svc.add_exercise(sid, BENCH, target["condition"])
                if case == "duplicate_after_reorder"
                else svc.add_exercise(sid, "psa.ex.barbell_back_squat", {})
            )
            save_state(repo, **scope(target))
            svc.reorder_exercises(
                sid, [second["id"], uid], base_revision=svc.get_session(sid)["revision"]
            )
        elif case == "double_legal":
            save_state(repo, **scope(target))
        elif case == "machine_round_trip":
            save_state(repo, **scope(target))
            machine = svc.create_equipment("第二台", "barbell")
            change(svc, target, equipment_instance_id=machine["id"])
            change(svc, target, equipment_instance_id=target["condition"]["equipment_instance_id"])
            save_equipment_loads(repo, uid, [60, 65], load_unit="kg")
        elif checks:
            (first,) = choices(original)
            req = command(
                original, option=first["option_index"], checked_plan_candidate_id=first["id"]
            )
            with closing(Repository(repo.path)) as db:
                if case == "old_check_gear":
                    save_equipment_loads(db, uid, [55, 65], load_unit="kg")
                elif case == "missing_unit":
                    save_equipment_loads(db, uid, [55, 60], load_unit=None)
                elif case == "old_check_draft":
                    TrainingService(db).edit_set(
                        tid, {"reps": 7, "rir": 0}, base_revision=target["revision"]
                    )
                elif case == "old_check_state":
                    save_state(db, fatigue=4)
            for action in ["check_session_review_option", "apply_session_review_option"]:
                evidence[action] = send(
                    svc, dict(action=action, payload=req["payload"], id=str(uuid4()))
                )
                assert evidence[action]["status"] == "error"
            assert not events(svc)
        fresh = issue(svc, target)
        current = next(a for a in fresh["actions"] if a["instance_id"] == uid)
        candidate = choices({**fresh, "actions": [current]})
        if case in {"unrelated_after_reorder", "duplicate_after_reorder"}:
            assert current["local_applicability"]["candidate_permitted"]
            if case == "duplicate_after_reorder":
                assert (
                    current["groups"][0]["options"][0]["confirmation"]["status"]
                    == "conditions_unconfirmed"
                )
                assert not choices(fresh)
        if case not in ["old_check_draft"]:
            assert bool(candidate) == ok, (case, current["local_applicability"], len(candidate))
            request = command(
                {**fresh, "actions": [current]},
                option=(candidate[0]["option_index"] if candidate else 2 if checks else 0),
            )
            if case == "unrelated_after_reorder":
                request["payload"]["checked_plan_candidate_id"] = candidate[0]["id"]
                check = send(
                    svc,
                    dict(
                        action="check_session_review_option",
                        payload=request["payload"],
                        id=str(uuid4()),
                    ),
                )
                assert check["status"] == "saved", check
                request["payload"]["check_event_id"] = check["data"]["event_id"]
                evidence["check"] = check
            receipt = send(svc, request)
            assert receipt["status"] == ("saved" if ok else "error"), receipt
            read(svc, target, {**plan, "load_value": 65, "reps_max": 8} if ok else plan)
            evidence["final"] = receipt
        with closing(Repository(repo.path)) as db:
            row = TrainingService(db).get_set(tid)
            if case == "old_check_draft":
                assert (
                    row["planned"] == plan
                    and row["reps"] == 7
                    and float(row["rir"]) == 0
                    and row["completion_state"] == "draft"
                )
            evidence.update(
                original=original,
                fresh=fresh,
                row=row,
                events=[
                    dict(r)
                    for r in db.rows(
                        "SELECT event_id,action,status,recorded_at FROM training_event ORDER BY rowid"
                    )
                ],
            )
        (output / (case + ".json.gz")).write_bytes(
            gzip.compress(json.dumps(evidence, ensure_ascii=False, default=str).encode())
        )
        return dict(
            case=case,
            result="pass",
            plan=row["planned"],
            events=events(svc),
            permitted=current["local_applicability"]["candidate_permitted"],
            candidates=len(candidate),
            reading=fresh["today_reading"]["action"],
        )


if __name__ == "__main__":
    dest = Path(sys.argv[1]).resolve()
    dest.mkdir(parents=True, exist_ok=False)
    results = []
    for case in cases:
        item = run_case(case, dest)
        print(case, item["result"], flush=True)
        results.append(item)
        (dest / "checks.json").write_text(json.dumps(results, ensure_ascii=False, indent=2))
