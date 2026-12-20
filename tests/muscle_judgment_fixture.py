"""Synthetic longitudinal cases written through the training and import services."""

from contextlib import contextmanager
from datetime import date, datetime, timedelta
from unittest.mock import patch

from healthzip.training import service as training_service
from healthzip.training.semantics import timestamp
from healthzip.training.service import TrainingService
from tests.sleep_strength_fixture import import_sleep
from tests.synthetic_arrival import training_time

ZONE = "Asia/Shanghai"
WEEK_CUTOFF = "2026-11-29T23:59:59+08:00"
MONTH_CUTOFF = "2026-11-30T23:59:59+08:00"
SESSION_CUTOFF = "2026-12-02T17:00:00+08:00"
CHEST = "muscle.pectoralis_major"
UPPER_CHEST = f"{CHEST}.clavicular_portion"
BACK = "muscle.latissimus_dorsi"
BENCH = "psa.ex.barbell_bench_press"
INCLINE = "psa.ex.dumbbell_incline_press"
FLY = "psa.ex.cable_chest_fly"
PULLDOWN = "psa.ex.lat_pulldown"
ROW = "psa.ex.seated_cable_row"
CHEST_TEMPLATE = "合成胸部训练"
BACK_TEMPLATE = "合成背部训练"
TRAINING_DAYS = ("2026-10-19", "2026-10-26", "2026-11-02", "2026-11-09", "2026-11-16", "2026-11-23")

EQUIPMENT = {
    BENCH: ("synthetic-judgment-barbell", "barbell", "external_total_kg", "kg", 60),
    INCLINE: ("synthetic-judgment-dumbbell", "dumbbell", "per_dumbbell_kg", "kg", 20),
    FLY: ("synthetic-judgment-cables", "cable", "machine_setting", "level", 4),
    PULLDOWN: ("synthetic-judgment-pulldown", "cable", "machine_setting", "level", 5),
    ROW: ("synthetic-judgment-row", "cable", "machine_setting", "level", 4),
}


def report_clock(at):
    """Set a synthetic publication instant independently of the training and cutoff clocks."""
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime.fromisoformat(at).astimezone(tz)

    return patch("healthzip.workflows.period_report.datetime", Clock)


@contextmanager
def training_clock(at):
    clock = [datetime.fromisoformat(at) if isinstance(at, str) else at]

    def stamp(value=None):
        return timestamp(value) if value is not None else clock[0].isoformat()

    with patch.object(training_service, "timestamp", stamp), patch("healthzip.db.publication._publication_time", training_time):
        yield clock


def _condition(exercise, alternate=False):
    key, equipment_type, basis, _, _ = EQUIPMENT[exercise]
    angles = {BENCH: 0, INCLINE: 30, FLY: 0, PULLDOWN: 0, ROW: 0}
    return {"equipment_instance_id": key + ("-alternate" if alternate else ""), "equipment_type": equipment_type,
            "load_basis": basis, "load_basis_confirmed": True, "settings_confirmed": True,
            "side": "both", "repetition_semantics": "simultaneous", "rom_protocol": "full",
            "settings": {"bench_angle": angles[exercise], "grip": "neutral" if exercise != BENCH else "overhand"},
            "reference_protocol": {"protocol_id": "standard", "version": "1", "reference_policy_id": "first_work_set",
                                   "effort_protocol": "self_reported_RIR", "tempo": "controlled", "rest_protocol": "180s"}}


def _selection(target, priority, goal_domain="local_muscular_endurance"):
    return {"muscle_target_ids": [target], "outcome_selections": [
        {"domain_id": goal_domain, "revision": "1", "target_source": "user_explicit",
         "effective_from": "2026-10-01T00:00:00+08:00", **({"priority": priority} if priority is not None else {})}
    ]}


def _items(exercises, target, *, alternate=(), representative=BENCH, goal_domain="local_muscular_endurance"):
    result = []
    for exercise in exercises:
        _, _, basis, unit, load = EQUIPMENT[exercise]
        result.append({"exercise_id": exercise, "condition": _condition(exercise, exercise in alternate),
            "targets": {**_selection(target, 1 if exercise == representative else None, goal_domain), "sets": [
                {"load_value": load, "load_unit": unit, "load_basis": basis, "reps_min": 8, "reps_max": 12}]}})
    return result


def _session(repo, day, values, *, order, target, alternate=(), representative=BENCH, sleep_minutes=None,
             goal_domain="local_muscular_endurance"):
    started = datetime.fromisoformat(f"{day}T18:00:00+08:00")
    if sleep_minutes is not None:
        import_sleep(repo, started, sleep_minutes)
    service = TrainingService(repo)
    records = {}
    with training_clock(started) as clock:
        session = service.start_session("合成训练记录", started_at=started.isoformat(),
                                        session_goals={"muscle_target_ids": [target]}, event_id=f"judgment-session-{day}")
        actions = {item["exercise_id"]: service.add_exercise(session["id"], item["exercise_id"], item["condition"],
                    item["targets"], populate_sets=False, event_id=f"judgment-action-{day}-{item['exercise_id']}")
                   for item in _items(order, target, alternate=alternate, representative=representative, goal_domain=goal_domain)}
        for position, exercise in enumerate(order):
            began = started + timedelta(minutes=3 + 5 * position)
            clock[0] = began - timedelta(minutes=1)
            action = actions[exercise]
            draft = service.add_set(action["id"], {"set_type": "work", "completion_state": "draft",
                **({"reference_set": True} if exercise == representative else {})},
                event_id=f"judgment-draft-{day}-{exercise}")
            clock[0] = began + timedelta(seconds=40)
            _, _, _, unit, load = EQUIPMENT[exercise]
            records[exercise] = service.edit_set(draft["set_uuid"], {"set_type": "work", "completion_state": "completed",
                "started_at": began.isoformat(), "ended_at": clock[0].isoformat(), "load_value": load, "load_unit": unit,
                "reps": values[exercise], "rir": 2, "quality_status": "acceptable", "pain_flag": False},
                base_revision=draft["revision"], event_id=f"judgment-completed-{day}-{exercise}")
        clock[0] = started + timedelta(minutes=25)
        service.end_session(session["id"], ended_at=clock[0].isoformat(), event_id=f"judgment-finished-{day}")
    return records


def seed_judgment_user(repo, *, through="2026-11-30", bench=(8, 8, 9, 9, 10, 11), incline=(10, 10, 10, 10, 9, 8),
                       fly=(12, 12, 12, 12, 12, 12), alternate_bench_after=None, alternate_fly_after=None, target=CHEST,
                       incline_last_after=4, representative=BENCH, publication_dates=TRAINING_DAYS,
                       ordinary_order=(BENCH, INCLINE, FLY), goal_domain="local_muscular_endurance"):
    """Use the same persisted user across week, month, and the next training draft."""
    service = TrainingService(repo)
    with training_clock("2026-10-01T00:00:00+08:00"):
        for name, kind, _, _, _ in EQUIPMENT.values():
            service.create_equipment(name, kind, equipment_id=name, event_id=f"create-{name}")
        for exercise, change in ((BENCH, alternate_bench_after), (FLY, alternate_fly_after)):
            if change is not None:
                original, equipment_type, *_ = EQUIPMENT[exercise]
                name = original + "-alternate"
                service.create_equipment(name, equipment_type, equipment_id=name, event_id=f"create-{name}")
        chest = service.create_template(CHEST_TEMPLATE,
            _items((BENCH, INCLINE, FLY), target, representative=representative, goal_domain=goal_domain),
            template_id="synthetic-judgment-chest", template_goals={"muscle_target_ids": [target]})
        back = service.create_template(BACK_TEMPLATE, _items((PULLDOWN, ROW), BACK, representative=PULLDOWN),
            template_id="synthetic-judgment-back", template_goals={"muscle_target_ids": [BACK]})
    records = {}
    for index, (day, b, i, f) in enumerate(zip(publication_dates, bench, incline, fly, strict=True)):
        if date.fromisoformat(day) > date.fromisoformat(through):
            break
        values = {BENCH: b, INCLINE: i, FLY: f}
        ordering = tuple(exercise for exercise in ordinary_order if exercise != INCLINE) + (INCLINE,) if index >= incline_last_after else ordinary_order
        order = [exercise for exercise in ordering if values[exercise] is not None]
        if not order:
            continue
        records[day] = _session(repo, day, values, order=order, target=target, representative=representative,
            alternate=tuple(exercise for exercise, change in ((BENCH, alternate_bench_after), (FLY, alternate_fly_after))
                            if change is not None and index >= change),
            sleep_minutes=(450, 450, 450, 450, 405, 450)[index % 6], goal_domain=goal_domain)
    return {"templates": {CHEST: chest["id"], BACK: back["id"]}, "records": records,
            "week_cutoff": WEEK_CUTOFF, "month_cutoff": MONTH_CUTOFF, "session_cutoff": SESSION_CUTOFF}


def append_judgment_followup(repo, *, day="2026-12-01", repetitions=10, target=CHEST):
    return _session(repo, day, {BENCH: 11, INCLINE: repetitions, FLY: 12}, order=(BENCH, INCLINE, FLY),
                    target=target, sleep_minutes=450)


def seed_judgment_back_history(repo, *, days=TRAINING_DAYS):
    return {day: _session(repo, day, {PULLDOWN: first, ROW: second}, order=(PULLDOWN, ROW), target=BACK,
                          representative=PULLDOWN)
            for day, first, second in zip(days, (8, 8, 9, 10, 10, 11), (9, 9, 9, 10, 11, 11), strict=True)}
