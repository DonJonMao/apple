"""Compare two product revisions using only generated histories and isolated local rule fixtures.

Run from the source root with PYTHONPATH=src:. . Use an older checkout's
src/ and tests/ in PYTHONPATH to exercise the same scenarios before the fix.
"""
import argparse
import json
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from pytest import MonkeyPatch

from healthzip.advice import save_profile
from healthzip.ai.muscle_judgment import existing_candidates
from healthzip.state_log import save_state
from healthzip.training import current, session_review
from healthzip.training.session_review import capture_request, issue_review, load_review
from healthzip.ui.training_bridge import _session_review_reading, handle_command
from tests.integration.test_daily_training_page import ordinary_setup
from tests.integration.test_v171_phase3_workbench_review import _numerical_review


def answer(repo, svc, instance, values):
    save_profile(repo, {"training_goal": "strength"})
    if values:
        save_state(repo, **values)
    sid = instance["session_id"]
    signed = issue_review(repo, capture_request(repo, sid, request_id="synthetic-state-replay"))
    assert signed["status"] == "ready"
    review = signed["review"]
    rendered = _session_review_reading(repo, svc.get_session(sid), {})["review"]["actions"][0]
    local = rendered["local_applicability"]
    advice = current.current_advice(repo, instance["id"])
    return {"input": values, "status": local["status"], "reading": rendered["state_reading"],
            "review_id": review["review_id"], "decision": local,
            "sources": [dict(row) for row in repo.rows(
                "SELECT id,fatigue,soreness,pain,muscle,side,location,observed_at,available_at FROM subjective_log")],
            "signed_options": len(existing_candidates(review["actions"])),
            "individual_options": sum(o["load"] is not None for g in advice["groups"] for o in g["options"])}


def confirm(repo, svc, instance, variant):
    sid = instance["session_id"]
    other = svc.add_exercise(sid, instance["catalog_id"], instance["condition"])
    repeated = svc.add_set(other["id"], planned=instance["sets"][0]["planned"])
    second = svc.add_set(instance["id"], planned=instance["sets"][0]["planned"])
    first = instance["sets"][0]
    svc.edit_set(first["set_uuid"], {"load_value": 44, "load_unit": "kg", "reps": 3},
                 base_revision=first["revision"])
    alternate = svc.start_session("切换到另一场合成训练")
    review, _, target, command = _numerical_review(repo, instance)
    payload = command["payload"]
    payload["set_id"] = target["set_uuid"]
    state = {"session_id": review["session_uuid"]}
    if variant == "switch_session":
        state.update(session_id=alternate["session_uuid"])
    elif variant == "switch_group":
        payload.update(group_index=1, base_revision=second["revision"])
    elif variant == "switch_instance":
        payload.update(instance_id=other["id"], base_revision=repeated["revision"])
    elif variant == "pain":
        save_state(repo, muscle="左胸", pain="reported")
    elif variant == "revoked":
        Path(".local/knowledge").rename(".local/withdrawn")
    elif variant == "locked":
        svc.add_set(other["id"], {"completion_state": "completed", "reps": 4})

    def read():
        return [dict(row) for row in repo.rows(
            "SELECT set_uuid,planned_json,load_value,reps,revision FROM strength_set WHERE session_id=? ORDER BY id",
            (sid,))]

    before = read()
    result = handle_command(repo, command, state)
    after = read()
    return {"change": variant, "status": result["status"], "message": result.get("message"),
            "adoption": result.get("data", {}).get("adoption"), "selector": payload,
            "before": before, "after": after, "unchanged": before == after,
            "frozen": load_review(repo, sid, review["review_id"]) == review}


def replay(function, variant):
    with TemporaryDirectory() as root, MonkeyPatch.context() as monkeypatch:
        repo, svc, instance, *_ = ordinary_setup(Path(root), monkeypatch)
        with closing(repo):
            return function(repo, svc, instance, variant)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    answers = [{}, {"pain": "denied", "fatigue": 0, "muscle": "chest"},
               *[{"fatigue": 3, "soreness": 2, "muscle": muscle}
                 for muscle in (None, "chest", "左胸", "胸大肌", "位置不清")],
               *[{"pain": "reported", "fatigue": 3, "muscle": muscle}
                 for muscle in ("左胸", "胸部", "位置不清")]]
    rows = [replay(answer, a) for a in answers]
    edits = [replay(confirm, variant) for variant in (
        "unchanged", "switch_session", "switch_group", "switch_instance", "pain", "revoked", "locked")]
    result = {"source_version": session_review.VERSION, "action_version": current.SESSION_ACTION_VERSION,
              "synthetic_only": True, "model_calls": 0, "questionnaire": rows, "adoption": edits}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(result["source_version"], result["action_version"])
    for r in rows:
        print(r["input"], r["status"], r["signed_options"], r["individual_options"], r["reading"])
    for r in edits:
        print(r["change"], r["status"], r["unchanged"], r["frozen"])


if __name__ == "__main__":
    main()
