"""Version-three synthetic monthly inputs, written through public data services.

The v3 plan and historical arrival times are explicit simulation inputs, not a
reconstruction of any earlier real-model request or a real person's records.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta

from healthzip.importers.incremental import import_json_payload
from healthzip.training.service import TrainingService
from tests.muscle_judgment_fixture import (
    BENCH,
    CHEST,
    EQUIPMENT,
    FLY,
    INCLINE,
    ZONE,
    _condition,
    _selection,
    training_clock,
)
from tests.sleep_strength_fixture import import_sleep
from tests.synthetic_arrival import fixture_sql

VERSION = "monthly-report-v3-fixture-1"
REPORT_MONTH = "2026-11"
CUTOFF = "2026-12-01T00:00:00+08:00"
START = "2026-11-01T00:00:00+08:00"
DAYS = ("2026-10-19", "2026-10-26", "2026-11-01", "2026-11-05", "2026-11-10",
        "2026-11-16", "2026-11-21", "2026-11-25")
ORDER = (BENCH, INCLINE, FLY)
TURN = (8, 9, 10, 12, 10, 8)
RHR_CYCLE = (58, 60, 59, 61, 60, 59, 60)
RHR_OVERRIDES = {
    "joint": (60, 60, 59, 60, 68, 70),
    "opposite": (60, 60, 70, 60, 60, 60),
}
CASES = {
    "M01": {"title": "核心转折", "bench": TURN, "incline": TURN, "sleep": True},
    "M02": {"title": "核心转折排列对照", "bench": TURN, "incline": TURN, "sleep": True,
            "reordered": True},
    "M03": {"title": "持续下降", "bench": (13, 12, 11, 10, 9, 8),
            "incline": (13, 12, 11, 10, 9, 8), "sleep": True},
    "M04": {"title": "动作冲突", "bench": (8, 9, 10, 10, 11, 12),
            "incline": (12, 11, 10, 10, 9, 8), "sleep": True},
    "M05": {"title": "动作冲突排列对照", "bench": (8, 9, 10, 10, 11, 12),
            "incline": (12, 11, 10, 10, 9, 8), "sleep": True, "reordered": True},
    "M06": {"title": "顺序变化", "bench": (9,) * 6, "incline": (12, 12, 12, 12, 9, 8),
            "sleep": True, "order_change": True},
    "M07": {"title": "身体缺失", "bench": TURN, "incline": TURN, "sleep": False},
    "M08": {"title": "静息心率共同变化", "bench": TURN, "incline": TURN, "sleep": False,
            "rhr": "joint"},
    "M09": {"title": "静息心率相反观察", "bench": TURN, "incline": TURN, "sleep": False,
            "rhr": "opposite"},
}


def condition(exercise):
    value = _condition(exercise)
    # A specified/rest protocol is not an actual observed rest interval.
    # The v3 case intentionally provides neither one.
    value["reference_protocol"].pop("rest_protocol", None)
    return value


def plan_items():
    items = []
    for exercise in ORDER:
        _, _, basis, unit, load = EQUIPMENT[exercise]
        items.append({"exercise_id": exercise, "condition": condition(exercise), "targets": {
            **_selection(CHEST, 1 if exercise == BENCH else None),
            "sets": [{"load_value": load, "load_unit": unit, "load_basis": basis,
                      "reps_min": 8, "reps_max": 12}],
        }})
    return items


def _actual_session(repo, day, values, order, *, rir=2, started_at=None, event_suffix=""):
    service = TrainingService(repo)
    started = datetime.fromisoformat(started_at or day + "T18:00:00+08:00")
    event_day = day + event_suffix
    records = {}
    with training_clock(started) as clock:
        session = service.start_session("v3 合成实际训练", started_at=started.isoformat(),
            session_goals={"muscle_target_ids": [CHEST]}, event_id="v3-session-" + event_day)
        planned = {item["exercise_id"]: item for item in plan_items()}
        for position, exercise in enumerate(order):
            item = planned[exercise]
            action = service.add_exercise(session["id"], exercise, item["condition"], item["targets"],
                populate_sets=False, event_id=f"v3-action-{event_day}-{exercise}")
            began = started + timedelta(minutes=3 + 5 * position)
            clock[0] = began - timedelta(minutes=1)
            draft = service.add_set(action["id"], {"set_type": "work", "completion_state": "draft",
                **({"reference_set": True} if exercise == BENCH else {})},
                event_id=f"v3-draft-{event_day}-{exercise}")
            clock[0] = began + timedelta(seconds=40)
            _, _, _, unit, load = EQUIPMENT[exercise]
            records[exercise] = service.edit_set(draft["set_uuid"], {
                "set_type": "work", "completion_state": "completed", "started_at": began.isoformat(),
                "ended_at": clock[0].isoformat(), "load_value": load, "load_unit": unit,
                "reps": values[exercise], "rir": rir, "quality_status": "acceptable", "pain_flag": False},
                base_revision=draft["revision"], event_id=f"v3-complete-{event_day}-{exercise}")
        clock[0] = started + timedelta(minutes=25)
        service.end_session(session["id"], ended_at=clock[0].isoformat(), event_id="v3-end-" + event_day)
    return {"session_id": session["id"], "records": records, "order": list(order)}


def _import_rhr(repo, mode):
    first, last = date(2026, 10, 4), date(2026, 11, 30)
    override = dict(zip(DAYS[2:], RHR_OVERRIDES[mode], strict=True))
    receipts = []
    for index in range((last - first).days + 1):
        day = first + timedelta(days=index)
        value = override.get(day.isoformat(), RHR_CYCLE[index % len(RHR_CYCLE)])
        at = day.isoformat() + "T07:30:00+08:00"
        arrival = day.isoformat() + "T07:35:00+08:00"
        item = {"id": "v3-rhr-" + day.isoformat(), "type": "HKQuantityTypeIdentifierRestingHeartRate",
                "value": value, "unit": "count/min", "start": at, "end": at,
                "sourceName": "v3 合成静息心率手表", "sourceVersion": "v3-synthetic-1",
                "device": "v3-synthetic-watch", "protocol_id": "v3-rhr-morning-1"}
        before = repo.one("SELECT COALESCE(MAX(revision_id),0) AS n FROM source_revision")["n"]
        result = import_json_payload({"samples": [item]}, repo,
                                     source_name="v3-synthetic-rhr-exporter", source_kind="canonical")
        assert result.status == "completed" and result.new == 1 and result.invalid == 0
        # The formal import creates the observation and revision. Only this
        # newly imported synthetic revision gets a simulated historical clock.
        fixture_sql(repo.conn, "UPDATE source_revision SET available_at=? WHERE revision_id>?", (arrival, before))
        repo.conn.commit()
        receipts.append({"date": day.isoformat(), "value": value, "unit": "count/min",
                         "measured_at": at, "available_at": arrival, "upstream_id": item["id"]})
    return receipts


def seed_monthly_v3(repo, case="M01", *, with_plan=True):
    definition = CASES[case]
    service = TrainingService(repo)
    with training_clock("2026-10-01T00:00:00+08:00"):
        for exercise in ORDER:
            equipment, kind, *_ = EQUIPMENT[exercise]
            service.create_equipment(equipment, kind, equipment_id=equipment,
                                     event_id="v3-create-" + equipment)
        template = service.create_template("v3 当前合成胸部计划", plan_items(),
            template_id="v3-synthetic-chest-plan", template_goals={"muscle_target_ids": [CHEST]},
            event_id="v3-create-plan") if with_plan else None
    sessions, sleeps = {}, []
    for index, day in enumerate(DAYS):
        offset = index - 2
        b = definition["bench"][offset] if offset >= 0 else 8
        incline = definition["incline"][offset] if offset >= 0 else 8
        changed = definition.get("order_change") and offset >= 4
        order = (BENCH, FLY, INCLINE) if changed else ORDER
        if definition["sleep"]:
            minutes = 405 if day == ("2026-11-21" if definition.get("order_change") else "2026-11-10") else 450
            item = import_sleep(repo, datetime.fromisoformat(day + "T18:00:00+08:00"), minutes,
                                source="v3 合成主睡眠手表", namespace="v3-synthetic-sleep-exporter")
            sleeps.append({"training_date": day, "minutes": minutes, "start": item["start"],
                           "end": item["end"], "available_at": day + "T07:05:00+08:00",
                           "sleep_episode": item["sleep_episode"]})
        sessions[day] = _actual_session(repo, day, {BENCH: b, INCLINE: incline, FLY: 12}, order)
    plan_session = None
    if template:
        with training_clock("2026-11-30T17:00:00+08:00"):
            plan_session = service.start_session("v3 已选择的下一次计划", template_id=template["id"],
                template_version=template["version"], started_at="2026-11-30T17:00:00+08:00",
                event_id="v3-current-plan-session")
    rhr = _import_rhr(repo, definition["rhr"]) if definition.get("rhr") else []
    context = {"report_plan_session_id": plan_session["id"]} if plan_session else {}
    return {"version": VERSION, "synthetic_only": True, "case": case, "title": definition["title"],
            "report_month": REPORT_MONTH, "window_start": START, "window_end": CUTOFF,
            "analysis": {"cutoff_time": CUTOFF, "timezone": ZONE, "selection_context": context},
            "plan_session_id": plan_session["id"] if plan_session else None,
            "template": {"id": template["id"], "version": template["version"],
                         "effective_from": "2026-10-01T00:00:00+08:00"} if template else None,
            "sessions": sessions, "sleep": sleeps, "rhr": rhr,
            "current_plan_rir": None, "numeric_adjustment_candidates": [],
            "reordered_model_input": definition.get("reordered", False),
            "historical_arrivals": "explicit_synthetic_simulation_not_real_historical_receipts"}


def append_monthly_v3_followup(repo, *, day="2026-12-02", bench=None, incline=None):
    values = {key: value for key, value in ((BENCH, bench), (INCLINE, incline)) if value is not None}
    if not values:
        raise ValueError("At least one observed action is required")
    return _actual_session(repo, day, values, tuple(key for key in ORDER if key in values))


def augment_personal_with_monthly_v3(repo, *, sessions_per_day=10):
    """Separate load simulation, never a core-case result or the old benchmark.

    Keep the two-year personal fixture unchanged in its original database. This
    function is only called on its independent backup. Multiple sessions on a
    day do not create additional independent calendar days or sleep nights.
    """
    before = {table: repo.one(f"SELECT COUNT(*) AS n FROM {table}")["n"]
              for table in ("health_sample", "strength_set")}
    assert before == {"health_sample": 11680, "strength_set": 1672}
    fixture = seed_monthly_v3(repo, "M07")
    first = date(2026, 11, 1)
    ids = []
    for offset in range(30):
        day = first + timedelta(days=offset)
        for slot in range(sessions_per_day):
            at = datetime.fromisoformat(day.isoformat() + "T08:00:00+08:00") + timedelta(minutes=45 * slot)
            record = _actual_session(repo, day.isoformat(), {BENCH: 8, INCLINE: 8, FLY: 12}, ORDER,
                started_at=at.isoformat(), event_suffix=f"-scale-{slot}")
            ids.append(record["session_id"])
    fixture["scale_simulation"] = {"separate_input_not_original_benchmark": True, "original_counts": before,
        "health_samples_unchanged": repo.one("SELECT COUNT(*) AS n FROM health_sample")["n"] == before["health_sample"],
        "extra_completed_sessions": len(ids) + 8, "extra_completed_work_sets": len(ids) * 3 + 24,
        "new_current_plan_drafts": 3, "sessions_per_day": sessions_per_day,
        "after_counts": {table: repo.one(f"SELECT COUNT(*) AS n FROM {table}")["n"]
                         for table in ("health_sample", "strength_set")}}
    return fixture
