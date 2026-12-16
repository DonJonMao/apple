"""Interleave a second writer, a stale command, and two refreshed attempts."""

import json
import sys
from contextlib import chdir, closing
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

from healthzip.db.repository import Repository
from healthzip.training.service import TrainingService
from healthzip.training.session_review import load_review
from tests.integration.test_option_scope_422 import command, events, issue, send
from tests.integration.test_training_guard_424 import choices

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "tests/integration"))
sys.path.insert(0, str(Path.cwd() / "artifacts/decision_425/training/scripts"))
from sample import extract
from test_workbench_restrictions_426 import dual_template


def apply(svc, request):
    response = send(svc, request)
    return {
        "request": request,
        "receipt": {k: response.get(k) for k in ("id", "message", "status")},
    }


def row(source):
    return {**extract(source), "side": source["condition"]["side"]}


def run(db, order, side):
    with closing(Repository(db)) as repo:
        svc = TrainingService(repo)
        spec = dual_template(svc, order)
        sid = svc.start_session("双侧", template_id=spec["template"]["id"])["id"]
        items = svc.get_session(sid)["exercises"]
        targets = [r["sets"][0] for r in items]
        before = issue(svc, targets[0])
        result = dict(
            order=order,
            side=side,
            source=items[order.index(side)]["id"],
            initial=list(map(row, targets)),
            count=len(choices(before)),
        )
        with closing(Repository(db)) as other:
            stopped = TrainingService(other).add_set(
                result["source"],
                dict(
                    set_type="warmup",
                    completion_state="aborted",
                    stop_reason="pain",
                    pain_flag=True,
                    quality_status="acceptable",
                    load_value=8,
                    load_unit="kg",
                    reps=0,
                    ended_at=datetime.now(timezone.utc).isoformat(),
                ),
            )
        result["stale"] = apply(svc, command(before))
        after = issue(svc, targets[0])
        result["renewed_count"] = len(choices(after))
        result["reading"] = {
            k: after["today_reading"][k] for k in ("instance_id", "alert", "current_plan")
        }
        result["attempts"] = []
        for target in targets:
            request = command(
                after,
                instance_id=target["session_exercise_id"],
                set_id=target["set_uuid"],
                base_revision=target["revision"],
            )
            result["attempts"].append(apply(svc, request))
    with closing(Repository(db)) as repo:
        svc = TrainingService(repo)
        result["saved"] = [row(svc.get_set(t["set_uuid"])) for t in targets]
        result["stop"] = row(svc.get_set(stopped["set_uuid"]))
        result["adoption_events"] = events(svc)
        for review in (before, after):
            assert load_review(repo, sid, review["review_id"]) == review
    return result


def main(path):
    results = []
    for order in (["left", "right"], ["right", "left"]):
        for side in order:
            with TemporaryDirectory() as temp, chdir(temp):
                results.append(run(Path(temp) / "dual.sqlite", order, side))
    path.write_text(json.dumps(results, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve())
