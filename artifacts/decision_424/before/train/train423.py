"""From 401b4e61 repo root run PYTHONPATH=src:.:tools:tests/training python /path/to/train423.py.
Uses isolated temporary directories, synthetic strength permissions, SQLite, no model calls.
"""

import json
import os
from contextlib import chdir, closing, contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from healthzip.advice import save_profile
from healthzip.ai.muscle_judgment import existing_candidates
from healthzip.db.repository import Repository
from healthzip.training.current import current_advice, save_equipment_loads
from healthzip.training.service import TrainingService
from healthzip.ui.training_bridge import _session_review_reading
from tests.integration.test_option_scope_422 import PLAN, command, issue, send
from tests.integration.test_review_candidate_flow import synthetic_authority
from tests.muscle_judgment_fixture import BENCH, training_clock

OUT = Path(__file__).resolve().parent


@contextmanager
def sandbox(permit=True, strategies=None, plan=PLAN, value=12, timeline=()):
    with (
        TemporaryDirectory() as tmp,
        chdir(tmp),
        closing(Repository(Path(tmp) / "test.sqlite3")) as repo,
    ):
        os.environ["HOME"] = tmp
        if permit:
            synthetic_authority(
                Path(tmp) / ".local/knowledge",
                "external_total_kg",
                actions=strategies or ["double_progression"],
            )
        save_profile(repo, {"training_goal": "strength"})
        svc = TrainingService(repo)
        station = svc.create_equipment("合成器械", "barbell")
        cond = dict(
            equipment_instance_id=station["id"],
            load_basis="external_total_kg",
            load_basis_confirmed=True,
            side="both",
            repetition_semantics="simultaneous",
            rom_protocol="full",
            settings={"position": "fixed"},
            settings_confirmed=True,
            reference_protocol=dict(
                protocol_id="synthetic",
                version="1",
                reference_policy_id="first_work_set",
                effort_protocol="self_reported_RIR",
                tempo="controlled",
                rest_protocol="180s",
            ),
        )
        recorded = [add_session(svc, cond, 5, "completed", value)]
        for days, kind in timeline:
            if kind:
                recorded.append(add_session(svc, cond, days, kind))
        template = svc.create_template(
            "合成计划", [{"exercise_id": BENCH, "condition": cond, "targets": {"sets": [plan]}}]
        )
        session = svc.start_session("本次", template_id=template["id"])
        item = svc.get_session(session["id"])["exercises"][0]
        save_equipment_loads(repo, item["id"], [50, 55, 60, 65, 70], load_unit="kg")
        yield svc, recorded, item["sets"][0]


def add_session(svc, cond, days, kind, value=12):
    when = datetime.now(timezone.utc) - timedelta(days=days)
    if kind == "other_equipment":
        cond = {**cond, "equipment_instance_id": svc.create_equipment("器械乙", "barbell")["id"]}
    with training_clock(when) as clock:
        sid = svc.start_session(kind)["id"]
        inst = svc.add_exercise(sid, BENCH, cond)["id"]
        clock[0] += timedelta(minutes=1)
        action = dict(
            completion_state="completed",
            load_value=60,
            load_unit="kg",
            reps=value,
            rir=2,
            started_at=when.isoformat(),
            ended_at=clock[0].isoformat(),
            quality_status="acceptable",
            pain_flag=False,
            stop_reason="target_rir",
            set_type="work",
        )
        if kind == "warmup":
            action.update(set_type="warmup", load_value=20, reps=5)
        if kind == "aborted":
            action.update(completion_state="aborted", reps=0, stop_reason="pain", pain_flag=True)
        if kind == "pain":
            action.update(reps=5, stop_reason="pain", pain_flag=True)
        if kind == "limited":
            action.update(reps=5, stop_reason="technical_limit", quality_status="technique_limited")
        if kind == "skipped":
            action = {"completion_state": "skipped", "set_type": "work"}
        if kind == "draft":
            action = {"completion_state": "draft", "set_type": "work"}
        row = svc.add_set(inst, action)
        clock[0] += timedelta(minutes=1)
        svc.end_session(sid)
        return row


def short(row):
    return {
        "equipment": (row.get("condition") or {}).get("equipment_instance_id"),
        "side": (row.get("condition") or {}).get("side"),
        **{
            k: row.get(k)
            for k in (
                "set_uuid",
                "session_id",
                "session_exercise_id",
                "revision",
                "set_type",
                "completion_state",
                "ended_at",
                "load_value",
                "reps",
                "rir",
                "quality_status",
                "stop_reason",
                "pain_flag",
                "planned",
            )
        },
    }


def describe(svc, target, rev):
    actions = rev["actions"]
    view = _session_review_reading(svc.repo, svc.get_session(target["session_id"]), {})
    choices = existing_candidates(actions, include_plan_checks=True)
    output = {
        "today": {k: v for k, v in rev["today_reading"].items() if isinstance(v, str)},
        "actions": [],
    }
    for i, a in enumerate(actions):
        loc = a["local_applicability"]
        detail = current_advice(svc.repo, a["instance_id"])["local_applicability"]
        keys = ["status", "candidate_permitted", "limitations", "pending", "record_refs"]
        output["actions"].append(
            {
                "id": a["instance_id"],
                "side": a["condition"].get("side"),
                "source_selection": [s["set_uuid"] for s in a["history"]["records"]],
                "restriction_records": [s["set_uuid"] for s in a["history"]["restriction_records"]],
                "symptom_matches": [
                    c["scope_status"] for c in loc["checks"] if "scope_status" in c
                ],
                "review": {k: loc[k] for k in keys},
                "current_advice": {k: detail[k] for k in keys},
                "bridge_options": len(view["review"]["actions"][i]["option_selectors"]),
                "candidates": [
                    {
                        k: x.get(k)
                        for k in [
                            "group_index",
                            "option_index",
                            "strategy",
                            "load",
                            "reps",
                            "source_set_id",
                            "target_set_uuid",
                        ]
                    }
                    for x in choices
                    if x["instance_id"] == a["instance_id"]
                ],
            }
        )
    return output


def confirm(svc, rev, idx=0):
    action = rev["actions"][idx]
    choices = existing_candidates([action], include_plan_checks=True)
    req = command({**rev, "actions": [action]})
    audit = {}
    if choices:
        c = choices[0]
        req = command(
            {**rev, "actions": [action]}, c["group_index"], c["option_index"], candidate_id=c["id"]
        )
        binding = action["groups"][c["group_index"]]["options"][c["option_index"]]["confirmation"]
        audit["binding"] = binding
        if binding["status"] == "check_plan":
            req["payload"]["checked_plan_candidate_id"] = c["id"]
            checked = send(
                svc, {**req, "action": "check_session_review_option", "id": str(uuid4())}
            )
            audit["check"] = checked["status"]
            if checked["status"] == "saved":
                req["payload"]["check_event_id"] = checked["data"]["event_id"]
    result = send(svc, req)
    return {
        **audit,
        "status": result["status"],
        "message": result.get("message"),
        "adoption": (result.get("data") or {}).get("adoption"),
    }


def readback(svc, targets):
    with closing(Repository(svc.repo.path)) as conn:
        service = TrainingService(conn)
        return {
            "rows": [short(service.get_set(t["set_uuid"])) for t in targets],
            "events": [
                r[0]
                for r in conn.rows(
                    "SELECT action FROM training_event WHERE status='applied' AND (action LIKE '%session_review_option' OR action='update_set_target') ORDER BY rowid"
                )
            ],
        }


def history_case(first, second, permit=True):
    with sandbox(permit=permit, timeline=[(3, first), (1, second)]) as (svc, recorded, target):
        rev = issue(svc, target)
        result = {
            "permission": permit,
            "input": [short(row) for row in recorded],
            "target": short(target),
            **describe(svc, target, rev),
        }
        result["attempt"] = confirm(svc, rev)
        return {**result, "after": readback(svc, [target])}


def run(cases, file):
    out = {}
    for label, func in cases.items():
        row = func()
        out[label] = row
        (OUT / file).write_text(json.dumps(out, ensure_ascii=False, indent=2))
        print(
            label,
            row.get("attempt", {}).get("status"),
            [x["bridge_options"] for x in row.get("actions", [])],
            row.get("today", {}).get("action"),
            flush=True,
        )


if __name__ == "__main__":
    cases = {
        f"{a}_{b}": (lambda a=a, b=b: history_case(a, b))
        for a, b in [
            (None, None),
            ("aborted", None),
            ("aborted", "warmup"),
            ("pain", None),
            ("pain", "warmup"),
            ("limited", "warmup"),
            ("aborted", "draft"),
            ("aborted", "skipped"),
            ("aborted", "other_equipment"),
            ("aborted", "completed"),
        ]
    }
    cases["aborted_warmup_no_permission"] = lambda: history_case("aborted", "warmup", False)
    run(cases, "history.json")
