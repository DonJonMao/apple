"""Observe production service decisions on separate seeded workspaces."""

import sys, json
from datetime import datetime, timezone
from uuid import uuid4
from contextlib import closing, chdir
from tempfile import TemporaryDirectory
from pathlib import Path
from sample import seed, extract, read, limited
from healthzip.db.repository import Repository
from healthzip.training.service import TrainingService
from healthzip.training.current import current_advice
from healthzip.training.session_review import load_review, review_state
from tests.integration.test_option_scope_422 import command, issue, send
from tests.integration.test_training_guard_424 import choices


def run(case):
    with (
        TemporaryDirectory() as tmp,
        chdir(tmp),
        closing(Repository(Path(tmp) / "sample.sqlite3")) as db,
    ):
        svc = TrainingService(db)
        spec = seed(svc, "normal" if case in ("conflict-warm", "late") else case)
        session = svc.start_session("本次安排", template_id=spec["template"]["id"])
        target = svc.get_session(session["id"])["sets"][0]
        check = issue(svc, target)
        previous = None
        if case in {
            "race",
            "active-stopped",
            "active-untimed",
            "active-ordinary",
            "active-pain",
            "conflict-warm",
            "conflict-work",
            "late",
        }:
            assert choices(check)
            with closing(Repository(db.path)) as other:
                alt = TrainingService(other)
                if case == "race":
                    row = limited(alt, spec)
                elif case.startswith("active-"):
                    row = alt.add_set(
                        target["session_exercise_id"],
                        dict(
                            set_type="warmup",
                            completion_state="completed"
                            if case == "active-ordinary"
                            else "aborted",
                            reps=5 if case == "active-ordinary" else 0,
                            load_value=24,
                            load_unit="kg",
                            stop_reason="pain" if case == "active-pain" else "target_rir",
                            pain_flag=case == "active-pain",
                            quality_status="acceptable",
                            ended_at=datetime.now(timezone.utc).isoformat(),
                        ),
                    )
                    if case == "active-untimed":
                        row = alt.edit_set(
                            row["set_uuid"],
                            dict(started_at=None, ended_at=None),
                            base_revision=row["revision"],
                        )
                elif case == "late":
                    old = spec["history"][-1]
                    row = alt.edit_set(
                        old["set_uuid"],
                        dict(
                            completion_state="aborted", pain_flag=True, stop_reason="pain", reps=0
                        ),
                        base_revision=old["revision"],
                    )
                else:
                    old = spec["history"][-1]
                    conflict = alt.edit_set(
                        old["set_uuid"], dict(pain_flag=True), base_revision=old["revision"] - 1
                    )
                    assert conflict["status"] == "conflicted"
                    row = alt.get_set(old["set_uuid"])
            state = review_state(db, session["id"])
            old = send(svc, command(check))
            assert load_review(db, session["id"], check["review_id"]) == check
            previous = dict(
                receipt=old["status"],
                choices=choices(check),
                row=extract(read(db.path, target["set_uuid"])),
                mutation=extract(row),
                state=state["status"],
                signed=check["review_id"],
            )
            if case.startswith("conflict"):
                previous["conflict"] = {
                    "id": conflict["conflict_id"],
                    "status": conflict["status"],
                    "proposed": {"pain_flag": True},
                }
            check = issue(svc, target)
        action = check["actions"][0]
        history = action["history"]
        daily = current_advice(db, target["session_exercise_id"])
        request = command(check)
        if case == "light" and choices(check):
            (option,) = choices(check)
            request["payload"]["checked_plan_candidate_id"] = option["id"]
            trial = send(
                svc, {**request, "action": "check_session_review_option", "id": str(uuid4())}
            )
            if trial["status"] == "saved":
                request["payload"]["check_event_id"] = trial["data"]["event_id"]
        result = send(svc, request)
        after = read(db.path, target["set_uuid"])
        if case.startswith("conflict"):
            svc.resolve_conflict(conflict["conflict_id"], choice="keep_current")
            previous["resolved_state"] = review_state(db, session["id"])["status"]
            previous["resolved_choices"] = choices(issue(svc, target))
        return dict(
            actual=[extract(r) for r in spec["history"]],
            initial=extract(target),
            after=extract(after),
            review=check["review_id"],
            decision=check["today_reading"]["action"],
            prior=previous,
            eligible=action["local_applicability"]["candidate_permitted"],
            daily=daily["local_applicability"]["candidate_permitted"],
            restrictions=[extract(r) for r in history["restriction_records"]],
            completed=[extract(r) for r in history["latest_work_completions"]],
            resolved=history["resolved_restrictions"],
            choices=choices(check),
            receipt=result["status"],
        )


if __name__ == "__main__":
    dest = Path(sys.argv[1]).resolve()
    dest.mkdir(exist_ok=True, parents=True)
    allcases = {}
    for case in [
        "plain",
        "warm",
        "same",
        "light",
        "second",
        "tied",
        "later",
        "missing",
        "unknown",
        "other",
        "test",
        "fatigue",
        "normal",
        "work",
        "race",
        "no-permission",
        "active-stopped",
        "active-untimed",
        "active-ordinary",
        "active-pain",
        "conflict-warm",
        "conflict-work",
        "late",
    ]:
        o = allcases[case] = run(case)
        print(
            case,
            o["eligible"],
            o["daily"],
            len(o["choices"]),
            o["receipt"],
            o["decision"],
            flush=True,
        )
    (dest / "cases.json").write_text(json.dumps(allcases, indent=2, ensure_ascii=False))
