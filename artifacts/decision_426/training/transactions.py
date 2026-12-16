"""Synthetic plan-change and progress checks. Use only in an isolated source tree."""

import json
import sys
from contextlib import chdir, closing
from pathlib import Path
from tempfile import TemporaryDirectory

from healthzip.advice import save_profile
from healthzip.db.repository import Repository
from healthzip.training.service import TrainingService
from healthzip.training.session_review import load_review, review_state
from tests.integration.test_exercise_progress_425 import progress
from tests.integration.test_option_scope_422 import command, events, issue, seed, send
from tests.integration.test_review_candidate_flow import synthetic_authority
from tests.integration.test_training_guard_424 import choices

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "tests/integration"))
sys.path.insert(0, str(Path.cwd() / "artifacts/decision_425/training/scripts"))
from sample import extract
from test_progress_slots_426 import rendered, seed_progress


def transaction(path, case):
    with closing(Repository(path)) as repo:
        synthetic_authority(Path(".local/knowledge"), "external_total_kg", ["double_progression"])
        save_profile(repo, {"training_goal": "strength"})
        svc = TrainingService(repo)
        history, (target,) = seed(svc)
        output = dict(initial=extract(target), history=list(map(extract, history)))
        warm = svc.add_set(
            target["session_exercise_id"], {"set_type": "warmup", "completion_state": "draft"}
        )
        signed = issue(svc, target)
        output["initial_count"] = len(choices(signed))
        request = command(signed)
        with closing(Repository(path)) as other:
            writer = TrainingService(other)
            changed = writer.edit_set(
                warm["set_uuid"],
                dict(completion_state="skipped", pain_flag=case != "ordinary"),
                base_revision=warm["revision"],
            )
            output["disclosure"] = extract(changed)
            if case == "corrected":
                output["correction"] = extract(
                    writer.edit_set(
                        warm["set_uuid"], {"pain_flag": False}, base_revision=changed["revision"]
                    )
                )
        output["state"] = review_state(repo, target["session_id"])["status"]
        if case in ("fresh", "corrected"):
            review = issue(svc, target)
            output["renewed_count"] = len(choices(review))
            output["alert"] = review["today_reading"]["alert"]
            request = command(review)
        output["request"] = request
        receipt = send(svc, request)
        output["receipt"] = {k: receipt[k] for k in ("id", "message", "status") if k in receipt}
    with closing(Repository(path)) as other:
        svc = TrainingService(other)
        output["saved"] = extract(svc.get_set(target["set_uuid"]))
        output["warmup"] = extract(svc.get_set(warm["set_uuid"]))
        output["adoption_events"] = events(svc)
        output["ledger"] = [
            dict(r)
            for r in other.rows(
                "SELECT event_id,action,status,entity_id,recorded_at FROM training_event "
                "WHERE entity_id IN (?,?) OR action='apply_session_review_option' ORDER BY rowid",
                (target["set_uuid"], warm["set_uuid"]),
            )
        ]
        assert load_review(other, target["session_id"], signed["review_id"]) == signed
    return output


def main(path):
    results = {}
    for case in ["stale", "fresh", "ordinary", "corrected", "mixed", "lighter", "machine", "side"]:
        with TemporaryDirectory() as tmp, chdir(tmp):
            db = Path(tmp) / "test.sqlite"
            if case in ("mixed", "lighter", "machine", "side"):
                with closing(Repository(db)) as repo:
                    history = seed_progress(TrainingService(repo), case)
                view = progress(db)
                results[case] = dict(
                    records=list(map(extract, history)),
                    display=rendered(view),
                    originals=[t.value for t in view.text],
                )
            else:
                results[case] = transaction(db, case)
    path.write_text(json.dumps(results, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve())
