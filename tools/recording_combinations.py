"""Synthetic qualification matrix. PYTHONPATH=src:. python tools/recording_combinations.py OUT"""

import argparse
import json
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from contextlib import chdir, closing
from datetime import datetime, timedelta
from itertools import combinations, groupby, product
from pathlib import Path
from tempfile import TemporaryDirectory
from traceback import format_exc
from unittest.mock import patch

from healthzip.db.repository import Repository
from healthzip.training.service import TrainingService
from healthzip.ui.training_bridge import handle_command
from healthzip.workflows.period_report import create_report, load_report
from healthzip.workflows.report_objects import read_multi_period
from tests.integration.test_highlight_scope_4292 import _planned
from tests.integration.test_monthly_followup_handoff import _clock
from tests.muscle_judgment_fixture import BACK, CHEST, training_clock
from tests.sleep_strength_fixture import import_sleep

PRESS = "psa.ex.machine_chest_press"
SMITH = "psa.ex.smith_incline_press"
AUX = "psa.ex.barbell_bent_over_row"
SHOULDER = "muscle.deltoid.anterior"
CUTOFF = "2026-12-02T13:00:00+08:00"
RISK = {
    "decline": [False, True],
    "redistribute": [False, True],
    "execution": ["fixed", "less_reserve", "more_reserve", "longer_rest"],
    "shared": [False, True],
    "missing": ["none", "rir", "rest"],
}
GENERAL = {
    "record": ["planned", "free", "quick"],
    "items": ["one", "two", "same_name", "three"],
    "targets": ["none", "single", "multiple", "partial"],
    "order": ["same", "swap_aux"],
    "gap": ["none", "middle"],
    "equipment": ["same", "changed"],
    "maximum": ["once", "tied"],
    "boundary": ["day", "midnight", "month"],
    "source": ["before", "late", "after_cutoff"],
}


def grid(options):
    return (dict(zip(options, values, strict=True)) for values in product(*options.values()))


def pairs(row):
    return set(combinations(row.items(), 2))


def valid(row):
    # Swapping the two actions after the unchanged first requires three actions.
    return row["items"] == "three" or row["order"] == "same"


def covering_array():
    universe = list(grid(GENERAL))
    possible = [c for c in universe if valid(c)]
    masks = [pairs(c) for c in possible]
    remaining = set.union(*masks)
    excluded = set.union(*(pairs(row) for row in universe)) - remaining
    chosen = []
    coverage = {}
    while remaining:
        index = max(range(len(possible)), key=lambda i: len(masks[i] & remaining))
        row = possible[index]
        chosen.append(row)
        for pair in masks[index]:
            coverage.setdefault(pair, []).append(len(chosen))
        remaining -= masks[index]
    return chosen, {
        "inputs": GENERAL,
        "valid_rows": len(possible),
        "rows": chosen,
        "covered": [dict(pair=pair, rows=ids) for pair, ids in sorted(coverage.items())],
        "excluded": sorted(excluded),
        "reason": "首项不动，交换后续两个辅助动作要求至少三个动作实例。同名例只设两个实例。",
    }


def _specs(case, visit):
    if "decline" in case:
        # Independent series, one shared target. A repetition redistribution
        # on the second movement must not add a second multi-step decline.
        tail = (14, 14, 13, 12)[visit] if case["decline"] else 14
        yield PRESS, 7, [14, 14, tail], [CHEST]
        move = (0, 1, 1, 2)[visit] if case["redistribute"] else 0
        yield (
            SMITH,
            17.5,
            [13 + move, 13, 13 - move],
            [CHEST, SHOULDER] if case["shared"] else [CHEST],
        )
        return
    items = {"one": [], "two": [PRESS], "same_name": [SMITH], "three": [PRESS, AUX]}[case["items"]]
    if visit > 0 and case["order"] == "swap_aux":
        items.reverse()
    for index, exercise in enumerate([SMITH, *items]):
        basis = BACK if exercise == AUX else CHEST
        targets = {
            "none": [],
            "single": [basis],
            "multiple": [basis, SHOULDER],
            "partial": [] if visit == 1 else [basis],
        }[case["targets"]]
        top = (15.5, 16.5, 16.5 if case["maximum"] == "tied" else 17.5)[visit]
        load = top if not index else {SMITH: 12.5, PRESS: 7, AUX: 37.5}[exercise]
        yield exercise, load, [12 + visit - index, 11, 10], targets


def _write(repo, case):
    service = TrainingService(repo)
    risk = "decline" in case
    mode = case.get("record", "planned")
    with training_clock("2026-10-20T12:00:00+08:00"):
        for key in (PRESS, SMITH, AUX):
            for suffix in ("", "-b", "-c"):
                name = "sim-" + key + suffix
                service.create_equipment(
                    name, service.get_exercise(key)["equipment_type"], equipment_id=name
                )
    days = ["11-04", "11-11", "11-18", "11-25"] if risk else ["11-05", "11-13", "11-23"]
    if case.get("boundary") == "month":
        days[0] = "10-31"
    for visit, day in enumerate(days):
        hour = "23:54" if visit == 0 and case.get("boundary") in ("month", "midnight") else "16:03"
        start = datetime.fromisoformat(f"2026-{day}T{hour}:00+08:00")
        if not risk:
            arrival = {
                "before": None,
                "late": "2026-11-28T12:00:00+08:00",
                "after_cutoff": "2026-12-03T12:00:00+08:00",
            }[case["source"]]
            import_sleep(repo, start, 433 + visit * 17, available_at=arrival)
        with training_clock(start) as clock:
            sid = service.start_session("合成测试", started_at=start.isoformat())["id"]
            for index, (key, load, reps, targets) in enumerate(_specs(case, visit)):
                c, plan = _planned(service, key, load, len(reps), index == 0)
                if mode != "planned":
                    plan = {}
                if targets:
                    plan["muscle_target_ids"] = targets
                if key == SMITH and index and not risk:
                    c["equipment_instance_id"] += "-c"
                elif key == SMITH and visit == 2 and case.get("equipment") == "changed":
                    c["equipment_instance_id"] += "-b"
                item = service.add_exercise(sid, key, c, plan, populate_sets=mode == "planned")
                unit = "level" if key == PRESS else "kg"
                for pos, n in enumerate(reps):
                    draft = item["sets"][pos] if mode == "planned" else service.add_set(item["id"])
                    if case.get("gap") == "middle" and visit == 1 and not index and pos == 1:
                        continue
                    rest = 137
                    reserve = 4
                    if risk and key == SMITH:
                        if case["execution"] == "longer_rest":
                            rest += 41 * visit
                        reserve = {"less_reserve": (4, 3, 2, 0), "more_reserve": (0, 2, 3, 4)}.get(
                            case["execution"], (4,) * 4
                        )[visit]
                    missing = case.get("missing") if key == SMITH and visit == pos == 1 else None
                    clock[0] += timedelta(seconds=rest)
                    began = clock[0].isoformat()
                    clock[0] += timedelta(seconds=38)
                    change = dict(
                        reps=n,
                        load_value=load,
                        load_unit=unit,
                        rir=None if missing == "rir" else reserve,
                    )
                    if pos and missing != "rest":
                        change["rest_recorded_s"] = rest
                    if mode == "quick":
                        cmd = dict(
                            id=f"quick-{visit}-{index}-{pos}",
                            action="save_set",
                            payload=dict(
                                set_id=draft["set_uuid"],
                                base_revision=draft["revision"],
                                changes=change,
                                complete=True,
                                ended_at=clock[0].isoformat(),
                            ),
                        )
                        assert handle_command(repo, cmd, {})["status"] == "saved"
                    else:
                        change.update(
                            completion_state="completed",
                            started_at=began,
                            ended_at=clock[0].isoformat(),
                            quality_status="acceptable",
                            pain_flag=False,
                        )
                        if "rest_recorded_s" in change:
                            change["rest_recorded_method"] = "manual"
                        service.edit_set(draft["set_uuid"], change, base_revision=draft["revision"])
            clock[0] += timedelta(minutes=2)
            service.end_session(sid)


def _originals(repo):
    # All fixtures use Asia/Shanghai offsets. Membership is determined from
    # actual SQL writes, including across session start and month boundaries.
    return {
        r["set_uuid"]: dict(r)
        for r in repo.rows(
            """SELECT s.*, x.planned_json AS targets, x.position AS item_order
               FROM strength_set s JOIN training_session_exercise x ON x.id=s.session_exercise_id
               WHERE s.completion_state='completed' AND s.set_type='work' AND s.deleted_at IS NULL
               AND substr(s.ended_at,1,7)='2026-11' ORDER BY s.ended_at"""
        )
    }


def _membership(src, summary, facts):
    # Expected membership and chronological vectors come from the SQL writes.
    # An exercise can have several visits per date or several target scopes.
    scopes, tasks, visits = defaultdict(set), defaultdict(list), defaultdict(list)
    for uid, row in src.items():
        visits[row["session_exercise_id"]].append(uid)
        for target in json.loads(row["targets"]).get("muscle_target_ids") or [None]:
            scopes[target].add(uid)
            tasks[target, row["exercise_id"]].append(uid)
    actual = {
        scope["target_id"]: {u for r in scope["rows"] for u in r["refs"]}
        for scope in summary["graph"]["scopes"]
    }
    assert actual == scopes
    for kind, expected in (("visit", visits), ("task", tasks)):
        groups = [tuple(f["refs"]) for f in facts if f["kind"] == kind]
        assert len(groups) == len(set(groups))
        assert set(groups) == {tuple(ids) for ids in expected.values()}


def _verify(case, src, summary, md):
    plotted = {r["id"]: r for r in summary["records"] if r["phase"] == "in_period"}
    assert len(plotted) == sum(r["phase"] == "in_period" for r in summary["records"])
    other = {r["id"] for r in summary.get("unplotted", ())}
    assert not plotted.keys() & other and plotted.keys() | other == src.keys()
    counts = [
        len({r["ended_at"][:10] for r in src.values()}),
        len({r["session_id"] for r in src.values()}),
        len({r["exercise_id"] for r in src.values()}),
        len(src),
    ]
    overview, coverage = summary["overview"], summary["coverage"]
    assert counts == [
        overview["training_days"],
        coverage["sessions"],
        overview["exercises"],
        coverage["recorded_work_sets"],
    ]
    by_slot = Counter((r["session_id"], r["exercise_id"], r["set_number"]) for r in src.values())
    for uid, row in plotted.items():
        raw = src[uid]
        for k in (
            "revision",
            "exercise_id",
            "session_id",
            "session_exercise_id",
            "load_basis",
            "load_unit",
            "rir",
        ):
            assert row[k] == raw[k], (k, row[k], raw[k])
        assert row["date"] == raw["ended_at"][:10]
        assert row["set_position"] == raw["set_number"]
        assert row["value"] == raw["reps"] and row["load"] == float(raw["load_value"])
        assert row.get("rest_seconds") == raw["rest_recorded_s"]
        assert row.get("set_started_at") == raw["started_at"]
        assert (
            row["condition"]["equipment_instance_id"]
            == json.loads(raw["condition_json"])["equipment_instance_id"]
        )
        if case.get("source") != "before":
            assert not row.get("sleep")
        if case.get("source") == "after_cutoff":
            assert not row.get("late_body") and not row.get("retrospective_sleep")
        if raw["ended_at"].startswith("2026-11-23"):
            if case.get("source") == "before":
                # Repeated instances of one exercise in one visit are not
                # allowed to share a strict comparison, even on distinct bars.
                slot = (raw["session_id"], raw["exercise_id"], raw["set_number"])
                assert by_slot[slot] == (2 if case["items"] == "same_name" else 1)
                if by_slot[slot] == 2:
                    assert "repeated_session_instance" in row["limitations"]
                    assert not row["comparison_eligible"] and row["sleep"] is None
                else:
                    assert [s["minutes"] for s in row["sleep"]] == [467]
            if case.get("source") == "late":
                assert [s["value"] for s in row["late_body"]] == [467]
    doc = summary["month_document"]
    facts = list(doc["facts"].values())
    _membership(src, summary, facts)
    for f in facts:
        if f["kind"] not in {"visit", "task", "rir", "rest_seconds", "decline"}:
            continue
        ids = f["refs"]
        assert len(ids) == len(set(ids))
        assert f["subjects"] == sorted({src[u]["exercise_id"] for u in ids})
        assert len(f["subjects"]) == 1
        values = f["values"]
        if f["kind"] == "visit":
            assert len({src[u]["session_exercise_id"] for u in ids}) == 1
            assert values["vector"] == [src[u]["reps"] for u in ids]
        elif f["kind"] == "task":
            visits = groupby(ids, key=lambda u: src[u]["session_exercise_id"])
            expected = [[src[u]["reps"] for u in group] for _, group in visits]
            assert values["vectors"] == expected and values["totals"] == [sum(v) for v in expected]
        elif f["kind"] in {"rir", "rest_seconds"}:
            key = "rir" if f["kind"] == "rir" else "rest_recorded_s"
            assert values["sequence"] == [src[u][key] for u in ids]
            assert values["missing"] == [u for u in ids if src[u][key] is None]
    if "decline" in case:
        _check_cross(case, src, facts, md)
    return dict(counts=counts, facts=len(facts), represented=len(plotted), unplotted=len(other))


def _check_cross(case, src, facts, md):
    assert len(src) == 24
    refs = [u for u, r in src.items() if r["exercise_id"] == SMITH]
    tail = [u for u, r in src.items() if r["exercise_id"] == PRESS and r["set_number"] == 3][-3:]
    declines = [f for f in facts if f["kind"] == "decline" and f["subjects"] == [PRESS]]
    assert [f["refs"] for f in declines] == ([tail] if case["decline"] else [])
    (task,) = [f for f in facts if f["kind"] == "task" and f["subjects"] == [SMITH]]
    assert task["refs"] == refs and task["values"]["totals"] == [39] * 4
    assert task["values"]["vectors"][-1] == ([15, 13, 11] if case["redistribute"] else [13] * 3)
    if case["redistribute"]:
        assert "39 次" in md and task["values"]["kind"] == "split"
    if case["decline"]:
        assert declines[0]["values"]["sequence"] == [14, 13, 12]
    for kind, missing in (("rir", "rir"), ("rest_seconds", "rest")):
        seq = [f for f in facts if f["kind"] == kind and f["subjects"] == [SMITH]]
        if case["missing"] == missing:
            assert [u for f in seq for u in f["values"]["missing"]] == [refs[4]]
        if kind == "rir" and case["execution"] in ("more_reserve", "less_reserve"):
            assert any(f["values"]["state"] == "changed" for f in seq)
        if kind == "rest_seconds" and case["execution"] == "longer_rest":
            assert any(f["values"]["state"] == "changed" for f in seq)


def run_case(case):
    with TemporaryDirectory() as root, chdir(root), closing(Repository("synthetic.db")) as repo:
        _write(repo, case)
        raw = _originals(repo)
        with patch("healthzip.workflows.period_report.datetime", _clock(CUTOFF)):
            doc = create_report(
                repo,
                dict(cutoff_time=CUTOFF, timezone="Asia/Shanghai", selection_context={}),
                period="month",
                report_month="2026-11",
                display_count=2,
            )
        assert load_report(repo, doc["report_id"])["markdown"] == doc["markdown"]
        summary = read_multi_period(repo, doc, fields=("observation_summary",))[
            "observation_summary"
        ]
        return _verify(case, raw, summary, doc["markdown"])


def attempt(case):
    try:
        return {"row": case, "passed": True, **run_case(case)}
    except Exception:
        return {"row": case, "passed": False, "failure": format_exc()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--jobs", type=int, default=2)
    args = parser.parse_args()
    args.out.mkdir(exist_ok=True, parents=True)
    general, manifest = covering_array()
    risks = list(grid(RISK))
    manifest.update(risk=RISK, risk_rows=risks)
    (args.out / "coverage.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2))
    passed = 0
    with ProcessPoolExecutor(args.jobs) as pool, (args.out / "cases.jsonl").open("w") as log:
        for i, case in enumerate(pool.map(attempt, [*general, *risks]), 1):
            print(json.dumps(case, ensure_ascii=False), file=log, flush=True)
            if not case["passed"]:
                print(i, case["row"], case["failure"], flush=True)
            passed += case["passed"]
    print(
        f"Passed {passed}/{i}, including {len(general)} pairwise and {len(risks)} exhaustive rows."
    )
    if passed != i:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
