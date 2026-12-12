"""Deterministic synthetic input values for the week → workout handoff.

All training writes go through TrainingService. Only the business clocks and
arrival time of our synthetic samples are simulated. Use in an empty directory.
"""

from copy import deepcopy
from datetime import datetime, timedelta
from unittest.mock import patch

from healthzip.training import session_review
from healthzip.training.service import TrainingService
from healthzip.workflows.period_report import create_report, load_report
from tests.integration.test_monthly_followup_handoff import CHECK, START, _clock, _save_state
from tests.muscle_judgment_fixture import (
    BENCH,
    CHEST,
    EQUIPMENT,
    FLY,
    INCLINE,
    MONTH_CUTOFF,
    WEEK_CUTOFF,
    _items,
    training_clock,
)
from tests.sleep_strength_fixture import import_sleep

DAYS = ("2026-11-16", "2026-11-21", "2026-11-25")
MULTI = {
    "diverge": [(8, 8, 8), (10, 7, 7), (12, 6, 5)],
    "reverse": [(12, 6, 5), (10, 7, 7), (8, 8, 8)],
    "fall": [(12, 11, 10), (10, 9, 8), (8, 7, 6)],
    "rise": [(8, 7, 6), (10, 9, 8), (12, 11, 10)],
    "level": [(9, 9, 8), (9, 9, 8), (9, 9, 8)],
    "dip": [(10, 10, 9), (10, 10, 9), (8, 10, 9)],
}
UP, DOWN, LEVEL = (8, 10, 12), (12, 10, 8), (10, 10, 10)
THREE = {
    "rise32": (UP, UP, (None, 10, 12)), "down32": (DOWN, DOWN, (None, 10, 8)),
    "different": (UP, (8, 9, 12), (None, 10, 11)),
    "opposing": (UP, DOWN, LEVEL), "stable_fall": (LEVEL, DOWN, LEVEL),
    "swapped": (LEVEL, LEVEL, DOWN), "same": (DOWN, DOWN, DOWN),
    "bounce": ((14, 8, 10), UP, (None, 10, 12)), "partial": (DOWN, DOWN, (None, None, 8)),
}
EXTRA = ("sleep225", "sleep480", "sleep_missing", "sleep_late", "sleep_other", "sleep_unknown",
         "missing_state", "pain", "fatigue", "unknown", "one", "first", "only_first", "recovered",
         "repeated", "load", "both", "revised", "ineligible", "late_report", "backfill")
CASES = [f"{case}{suffix}" for case in MULTI for suffix in ("-plain", "", "-unmarked")] + list(THREE) + list(EXTRA)


def inputs(name):
    if name not in CASES:
        raise ValueError(name)
    variant = name.split("-")[0]
    reps = MULTI.get(variant, MULTI["fall"])
    actions = (BENCH,)
    sessions = {day: {BENCH: list(row)} for day, row in zip(DAYS, reps, strict=True)}
    if name in THREE:
        actions = (BENCH, FLY, INCLINE) if name == "swapped" else (BENCH, INCLINE, FLY)
        sessions = {day: {k: [values[i]] for k, values in zip(actions, THREE[name], strict=True)
                          if values[i] is not None} for i, day in enumerate(DAYS)}
    if name in {"first", "one"}:
        sessions = {} if name == "first" else {DAYS[-1]: sessions[DAYS[-1]]}
    more = {}
    if name in ("only_first", "recovered", "repeated"):
        more["2026-12-02"] = {BENCH: {"only_first": [10], "recovered": [12, 11, 10],
                                     "repeated": [8, 7, 6]}[name]}
    if name == "backfill":
        more["2026-11-27"] = {BENCH: [11, 10, 9]}
    state = {"fatigue": 3 if name == "fatigue" else 0, "muscle": "chest",
             "pain": {"pain": "reported", "unknown": "unknown"}.get(name, "denied")}
    sleep = None
    if name.startswith("sleep") and name != "sleep_missing":
        sleep = {"minutes": 480 if name == "sleep480" else 225}
        if name == "sleep_late":
            sleep["available_at"] = "2026-12-05T18:00:00+08:00"
        if name == "sleep_other":
            sleep["source"] = "其他合成设备"
        if name == "sleep_unknown":
            sleep["time_precision"] = "date_only"
    plan = _items(actions, CHEST)
    if actions == (BENCH,):
        target = plan[0]["targets"]["sets"][0]
        plan[0]["targets"]["sets"] = [dict(target, load_value=65 if name == "load" else 60) for _ in range(3)]
    return dict(sessions=sessions, new_sessions=more, plan=plan, state=None if name == "missing_state" else state,
                pretraining_sleep=sleep, previous_sleep_minutes=450, reference_first=not name.endswith("-unmarked"),
                week=not (name.endswith("-plain") or name in THREE or name in {"first", "one"}), month=name == "both",
                report_at="2026-12-05T17:06:00+08:00" if name == "late_report" else WEEK_CUTOFF,
                revision=name if name in {"revised", "ineligible"} else None,
                training_start=START, cutoff=CHECK, rir=2)


def _history(svc, day, values, spec, *, entered_at=None):
    actual = datetime.fromisoformat(day + "T18:00:00+08:00")
    arrival = datetime.fromisoformat(entered_at) if entered_at else actual
    records = []
    with training_clock(arrival) as clock:
        session = svc.start_session("合成工作组", started_at=actual.isoformat(),
                                    session_goals={"muscle_target_ids": [CHEST]})
        for entry in _items(tuple(values), CHEST):
            exercise = entry["exercise_id"]
            entry["targets"]["sets"] *= len(values[exercise])
            instance = svc.add_exercise(session["id"], exercise, entry["condition"], entry["targets"], populate_sets=False)
            _, _, _, unit, load = EQUIPMENT[exercise]
            for index, reps in enumerate(values[exercise]):
                offset = timedelta(minutes=4 * len(records) + 3)
                clock[0] = arrival + offset - timedelta(minutes=1)
                draft = svc.add_set(instance["id"], {"set_type": "work", "completion_state": "draft",
                    **({"reference_set": True} if index == 0 and spec["reference_first"] and exercise == BENCH else {})})
                clock[0] = arrival + offset + timedelta(seconds=40)
                record = svc.edit_set(draft["set_uuid"], {"completion_state": "completed",
                    "load_value": load, "load_unit": unit, "reps": reps, "rir": spec["rir"],
                    "started_at": (actual + offset).isoformat(), "ended_at": (actual + offset + timedelta(seconds=40)).isoformat(),
                    "quality_status": "acceptable", "pain_flag": False}, base_revision=draft["revision"])
                records.append(record)
        clock[0] = arrival + timedelta(minutes=25)
        svc.end_session(session["id"], ended_at=(actual + timedelta(minutes=25)).isoformat())
    return records


def _report(repo, name, at):
    cutoff = WEEK_CUTOFF if name == "week" else MONTH_CUTOFF
    options = {"cutoff_time": cutoff, "timezone": "Asia/Shanghai", "selection_context": {}}
    with patch("healthzip.workflows.period_report.datetime", _clock(at)):
        report = create_report(repo, options, period=name, knowledge_root=".local/knowledge")
        assert load_report(repo, report["report_id"])["markdown"] == report["markdown"]
    return report


def sign(repo, session, at=CHECK, request_id="synthetic-handoff"):
    with training_clock(at), patch.object(session_review, "timestamp", return_value=at):
        request = session_review.capture_request(repo, session["id"], request_id=request_id, refresh=True)
        result, pending = session_review.issue_live_review(repo, request)
        assert result["status"] == "ready" and pending is None
        review = result["review"]
        assert session_review.load_review(repo, session["id"], review["review_id"]) == review
        assert session_review.issue_review(repo, request)["review"] == review
        return review


def scenario(repo, name, *, issue=True):
    """Run inside an isolated cwd. Set issue=False to let the browser issue."""
    spec = inputs(name)
    svc = TrainingService(repo)
    with training_clock("2026-11-01T12:00:00+08:00"):
        for identity, kind, *_ in EQUIPMENT.values():
            svc.create_equipment(identity, kind, equipment_id=identity)
    records = {}
    for day, items in spec["sessions"].items():
        import_sleep(repo, datetime.fromisoformat(day + "T18:00:00+08:00"), spec["previous_sleep_minutes"])
        records[day] = _history(svc, day, items, spec)
    reports = []
    if spec["week"] and name != "late_report":
        reports.append(_report(repo, "week", spec["report_at"]))
    if spec["month"]:
        reports.append(_report(repo, "month", MONTH_CUTOFF))
    for day, items in spec["new_sessions"].items():
        records[day] = _history(svc, day, items, spec, entered_at="2026-12-02T10:00:00+08:00" if name == "backfill" else None)
    if spec["revision"]:
        selected = records[DAYS[-1]][1]
        with training_clock("2026-12-03T12:00:00+08:00"):
            svc.edit_set(selected["set_uuid"], {"reps": 5, "pain_flag": name == "ineligible"},
                         base_revision=selected["revision"])
    if spec["pretraining_sleep"]:
        import_sleep(repo, datetime.fromisoformat(CHECK), **spec["pretraining_sleep"])
    with training_clock(START):
        template = svc.create_template("合成计划", deepcopy(spec["plan"]), template_goals={"muscle_target_ids": [CHEST]})
        current = svc.start_session("训练前", template_id=template["id"], template_version=template["version"], started_at=START)
    if spec["state"]:
        _save_state(repo, "2026-12-05T17:05:00+08:00", **spec["state"])
    if name == "late_report":
        reports.append(_report(repo, "week", spec["report_at"]))
    return {"inputs": spec, "records": records, "session": current, "reports": reports,
            "review": sign(repo, current) if issue else None}


def ordinary_scenario(repo, variant, *, issue=True):
    """An action-level plan without a declared target, following an issued week."""
    from tests.decision_fixture_419 import seed_ordinary
    from tests.weekly_fixture import END

    _, rows = seed_ordinary(repo, "ordinary" if variant == "new_load" else variant)
    report = _report(repo, "week", END)
    service = TrainingService(repo)
    plan = {"sets": [{"load_value": 65 if variant == "new_load" else 60,
                      "load_unit": "kg", "load_basis": "external_total_kg", "reps_min": 8, "reps_max": 12}]}
    with training_clock(START):
        session = service.start_session()
        service.add_exercise(session["id"], BENCH, rows[-1]["condition"], targets=deepcopy(plan))
        current = service.get_session(session["id"])
    spec = {"case": variant, "training_start": START, "cutoff": CHECK, "plan": plan, "history": [
        {k: row[k] for k in ("exercise", "day", "load", "unit", "reps", "condition", "declared")} for row in rows]}
    return {"inputs": spec, "records": rows, "session": current, "reports": [report],
            "review": sign(repo, current) if issue else None}
