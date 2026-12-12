"""Independent holdout with one leg exercise, two work sets and no declared muscle target."""
from copy import deepcopy
from datetime import datetime, timedelta
from unittest.mock import patch

from healthzip.training.service import TrainingService
from healthzip.workflows.period_report import create_report
from tests.integration.test_monthly_followup_handoff import _clock, _save_state
from tests.muscle_judgment_fixture import BENCH, _condition, training_clock
from tests.sleep_strength_fixture import import_sleep


def populate(repo):
    service = TrainingService(repo)
    history = {"2026-12-12": [[11, 10]], "2026-12-19": [[11, 9]], "2026-12-26": [[11, 8]]}
    times = dict(week="2026-12-27T16:50:00+08:00", month="2027-01-01T08:10:00+08:00")
    start_at, check = "2027-01-02T17:00:00+08:00", "2027-01-02T17:10:00+08:00"
    name, muscle = "杠铃后蹲", "legs"
    condition = _condition(BENCH)
    condition.update(settings={"bar_position": "high_bar"}, equipment_instance_id="legs-barbell-72")
    prescription = dict(load_value=72.5, load_unit="kg", load_basis="external_total_kg", reps_min=8, reps_max=12)
    plan = [dict(exercise_id="psa.ex.barbell_back_squat", condition=condition, targets={"sets": [prescription]})]
    expectation = "本周一场两组。杠铃后蹲第 1 组一直 11 次，第 2 组连续少 1 次至 8 次。下一场先记第 1 组，第 2 组单独复核。"
    targets = {}
    for j, action in enumerate(plan):
        template = action["targets"]["sets"][0]
        action["targets"]["sets"] = [deepcopy(template) for _ in next(iter(history.values()))[j]]
    inputs = dict(plan=plan, history=history, days=list(history), reports=times, start=start_at, check=check,
                  sleep=[390, 450, 450, 435], fatigue=0, pain="denied", muscle=muscle, expected=expectation)
    with training_clock("2026-12-06T12:00:00+08:00"):
        for item in plan:
            identifier = item["condition"]["equipment_instance_id"]
            service.create_equipment(identifier, item["condition"]["equipment_type"], equipment_id=identifier)
    rows = []
    for i, (day, values) in enumerate(history.items()):
        start = datetime.fromisoformat(day + "T19:20:00+08:00")
        import_sleep(repo, start, [390, 450, 450][i])
        with training_clock(start) as clock:
            session = service.start_session("杠铃后蹲", started_at=start.isoformat(), session_goals=targets)
            for j, action in enumerate(plan):
                ex = action["exercise_id"]
                load = action["targets"]["sets"][0]
                a = service.add_exercise(session["id"], ex, action["condition"], action["targets"], populate_sets=False)
                for k, reps in enumerate(values[j]):
                    t = start + timedelta(minutes=2 + 4 * (2*j + k))
                    clock[0] = t - timedelta(seconds=40)
                    draft = service.add_set(a["id"], {"set_type": "work", "completion_state": "draft"})
                    clock[0] = t + timedelta(seconds=40)
                    row = service.edit_set(draft["set_uuid"], dict(completion_state="completed",
                         started_at=t.isoformat(), ended_at=clock[0].isoformat(), reps=reps, rir=2,
                         load_unit=load["load_unit"], load_value=load["load_value"], pain_flag=False,
                         quality_status="acceptable"), base_revision=draft["revision"])
                    rows.append(dict(id=row["set_uuid"], instance=a["id"], session=session["id"],
                                     position=k+1, exercise=ex, when=clock[0].isoformat(), revision=row["revision"],
                                     n=reps, load=load["load_value"], unit=load["load_unit"]))
            clock[0] = start + timedelta(minutes=21)
            service.end_session(session["id"], ended_at=clock[0].isoformat())
    reports = []
    for period, t in times.items():
        with patch("healthzip.workflows.period_report.datetime", _clock(t)):
            report = create_report(repo, dict(timezone="Asia/Shanghai", cutoff_time=t, selection_context={}),
                        period=period, knowledge_root=".local/absent", report_month=next(iter(history))[:7] if period == "month" else None)
        reports.append(report)
    import_sleep(repo, datetime.fromisoformat(check), 435)
    with training_clock(start_at):
        template = service.create_template(name, plan, template_goals=targets)
        session = service.start_session(name, template_id=template["id"],
                    template_version=template["version"], started_at=start_at)
    _save_state(repo, start_at.replace("17:00", "17:05"), pain="denied", muscle=muscle, fatigue=0)
    return reports, inputs, rows, service.get_session(session["id"])
