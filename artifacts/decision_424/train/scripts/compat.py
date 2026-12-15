"""Reopen actual 4.23 signed state and checked plan on the 4.24 tree."""

import gzip, json, sys, os, hashlib, subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from contextlib import closing
from uuid import uuid4


def data(x):
    return json.dumps(x, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()


def sha(x):
    return hashlib.sha256(data(x)).hexdigest()


def stage(name):
    from tests.integration.test_option_scope_422 import (
        Repository,
        TrainingService,
        save_state,
        synthetic_authority,
        save_profile,
    )
    from tests.integration.test_option_scope_422 import (
        load_review,
        seed,
        issue,
        command,
        events,
        send,
        existing_candidates,
        PLAN,
    )
    from healthzip.training.session_review import review_state
    import healthzip

    assert Path(healthzip.__file__).is_relative_to(Path(os.environ["ROOT"]) / "src")
    db = Path("synthetic.sqlite3")
    backup = Path("old.json")
    with closing(Repository(db)) as repo:
        svc = TrainingService(repo)

        def versions():
            return [
                dict(r)
                for r in repo.rows(
                    "SELECT revision_id,payload_json FROM source_revision WHERE table_name='subjective_log' ORDER BY revision_id"
                )
            ]

        def answers():
            return [dict(r) for r in repo.rows("SELECT * FROM subjective_log")]

        if name == "old":
            synthetic_authority(
                Path(".local/knowledge"), "external_total_kg", actions=["repetition_progression"]
            )
            save_profile(repo, {"training_goal": "strength"})
            _, (target,) = seed(svc, reps=(10,), plan=[{**PLAN, "load_value": 55}])
            answer = dict(
                pain="reported",
                pain_muscle="shoulders",
                pain_side="right",
                movement_impact="右肩不适，已核对本项无关",
                pain_actions=dict(
                    session_id=target["session_id"], unrelated=[target["session_exercise_id"]]
                ),
            )
            save_state(repo, **answer, event_id="old-state")
            signed = issue(svc, target)
            (candidate,) = existing_candidates(signed["actions"], include_plan_checks=True)
            req = command(signed, option=2, checked_plan_candidate_id=candidate["id"])
            receipt = send(
                svc, {**req, "action": "check_session_review_option", "id": str(uuid4())}
            )
            assert receipt["status"] == "saved" and not events(svc)
            req["payload"]["check_event_id"] = receipt["data"]["event_id"]
            backup.write_bytes(
                data(
                    dict(
                        target=target,
                        review=signed,
                        answer=answer,
                        states=answers(),
                        request=req,
                        check=receipt,
                        versions=versions(),
                    )
                )
            )
            return
        old = json.loads(backup.read_bytes())
        signed, target = old["review"], old["target"]
        sid = target["session_id"]
        uid = target["set_uuid"]
        current = lambda: load_review(repo, sid, signed["review_id"])
        assert signed == current() and versions() == old["versions"] and old["states"] == answers()
        assert "conditions" not in json.loads(answers()[0]["action_scope_json"])
        state = review_state(repo, sid)["status"]
        assert state == "stale", state
        rejection = send(svc, old["request"])
        assert rejection["status"] == "error" and not events(svc)
        assert not any(
            r["action"] == "apply_session_review_option" and r["status"] == "applied"
            for r in repo.rows("SELECT action,status FROM training_event")
        )
        assert svc.get_set(uid) == target
        fresh = issue(svc, target)
        assert not existing_candidates(fresh["actions"], include_plan_checks=True)
        assert not fresh["actions"][0]["local_applicability"]["candidate_permitted"]
        assert current() == signed and versions() == old["versions"] and answers() == old["states"]
        with closing(Repository(db)) as other:
            assert TrainingService(other).get_set(uid) == target
        save_state(repo, **old["answer"])
        new = issue(svc, target)
        (cand,) = existing_candidates(new["actions"], include_plan_checks=True)
        retry = command(new, option=2, checked_plan_candidate_id=cand["id"])
        refused = send(
            svc,
            dict(
                action=retry["action"],
                id=str(uuid4()),
                payload={
                    **retry["payload"],
                    "check_event_id": old["request"]["payload"]["check_event_id"],
                },
            ),
        )
        assert refused["status"] == "error" and not events(svc)
        check = send(svc, {**retry, "action": "check_session_review_option", "id": str(uuid4())})
        retry["payload"]["check_event_id"] = check["data"]["event_id"]
        accepted = send(svc, retry)
        assert accepted["status"] == "saved"
        with closing(Repository(db)) as other:
            final = TrainingService(other).get_set(uid)
            assert (
                final["planned"] == {**PLAN, "reps_min": 12}
                and final["completion_state"] == "draft"
            )
            assert final["load_value"] is final["reps"] is final["rir"] is None
        assert current() == signed and versions()[: len(old["versions"])] == old["versions"]
        Path("new.json").write_bytes(
            data(
                dict(
                    refreshed=fresh,
                    confirmed=new,
                    raw_states=answers(),
                    versions=versions(),
                    target=final,
                )
            )
        )
        Path("checks.json").write_bytes(
            data(
                dict(
                    before_hash=sha(signed),
                    after_hash=sha(current()),
                    before_schema=signed["schema_version"],
                    after_schema=fresh["schema_version"],
                    old_status=state,
                    unbound=fresh["today_reading"]["action"],
                    original_rejected=rejection,
                    old_confirmation_rejected=refused,
                    current_confirmation=check,
                    accepted=accepted,
                    events=events(svc),
                    old_versions_unchanged=True,
                    actual_unchanged=True,
                )
            )
        )


if __name__ == "__main__":
    if len(sys.argv) == 2:
        stage(sys.argv[1])
    else:
        base, current, dest = map(lambda x: Path(x).resolve(), sys.argv[1:])
        dest.mkdir(exist_ok=False, parents=True)
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            for step, root in [("old", base), ("new", current)]:
                paths = [root / "src", root, root / "tools", root / "tests/training"]
                env = {
                    **os.environ,
                    "ROOT": str(root),
                    "PYTHONPATH": os.pathsep.join(map(str, paths)),
                }
                subprocess.run(
                    [sys.executable, "-B", str(Path(__file__).resolve()), step],
                    env=env,
                    cwd=tmp,
                    check=True,
                )
                (dest / (step + ".json.gz")).write_bytes(
                    gzip.compress((folder / (step + ".json")).read_bytes())
                )
            info = json.loads((folder / "checks.json").read_bytes())
            (dest / "checks.json").write_text(json.dumps(info, ensure_ascii=False, indent=2))
            print(
                info["before_schema"],
                info["after_schema"],
                info["old_status"],
                info["events"],
                info["before_hash"] == info["after_hash"],
            )
