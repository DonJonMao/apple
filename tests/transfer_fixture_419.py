"""October work sets and November handoff, with independent local clocks."""
from copy import deepcopy
from datetime import datetime, timedelta
from unittest.mock import patch

from healthzip.training.service import TrainingService
from healthzip.workflows.period_report import create_report
from tests.integration.test_monthly_followup_handoff import _clock, _save_state
from tests.muscle_judgment_fixture import BACK, PULLDOWN, ROW, _items, training_clock
from tests.sleep_strength_fixture import import_sleep

TIMES = {"week": "2026-10-31T20:00:00+08:00", "month": "2026-11-01T08:15:00+08:00"}
START = "2026-11-04T17:00:00+08:00"
CHECK = "2026-11-04T17:10:00+08:00"
INPUT = {"2026-10-14": [[11, 9], [9, 11]], "2026-10-21": [[11, 9], [10, 9]], "2026-10-28": [[11, 9], [11, 7]]}
EXERCISES = (ROW, PULLDOWN)


def populate(repo, *, curl=False):
    service = TrainingService(repo)
    if curl:
        target = "muscle.biceps_brachii"
        history = {"2026-11-06": [[8, 8, 7, 7]], "2026-11-15": [[9, 9, 8, 8]], "2026-11-27": [[10, 10, 9, 9]]}
        times = dict(week="2026-11-29T14:00:00+08:00", month="2026-11-30T21:00:00+08:00")
        start_at, check = "2026-12-03T17:00:00+08:00", "2026-12-03T17:10:00+08:00"
        name, muscle = "杠铃弯举", "arms"
        plan = _items(["psa.ex.barbell_bench_press"], target)
        item = plan[0]
        item["exercise_id"] = "psa.ex.barbell_curl"
        item["condition"].update(settings={"grip": "supinated"}, equipment_instance_id="test-curl-bar")
        item["targets"]["sets"][0].update(load_value=22.5)
        expectation = "本周一场四组。四组各增加一次，先记杠铃弯举第1组。优先核对能否保持，不擅自加重。"
    else:
        target, name, muscle = BACK, "划船与下拉", "back"
        history, times, start_at, check = INPUT, TIMES, START, CHECK
        plan = _items(EXERCISES, BACK, representative=PULLDOWN)
        expectation = "本周一场四组。划船两组持平。下拉第1组增加、第2组连续减少。按计划先记划船第1组。"
    targets = {"muscle_target_ids": [target]}
    for j, action in enumerate(plan):
        template = action["targets"]["sets"][0]
        action["targets"]["sets"] = [deepcopy(template) for _ in next(iter(history.values()))[j]]
    inputs = dict(plan=plan, history=history, days=list(history), reports=times, start=start_at, check=check,
                  sleep=[410, 435, 425, 430], fatigue=0, pain="denied", muscle=muscle, expected=expectation)
    with training_clock("2026-10-04T12:00:00+08:00"):
        for item in plan:
            identifier = item["condition"]["equipment_instance_id"]
            service.create_equipment(identifier, item["condition"]["equipment_type"], equipment_id=identifier)
    rows = []
    for i, (day, values) in enumerate(history.items()):
        start = datetime.fromisoformat(day + "T19:20:00+08:00")
        import_sleep(repo, start, [410, 435, 425][i])
        with training_clock(start) as clock:
            session = service.start_session("拉力练习", started_at=start.isoformat(), session_goals=targets)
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
    import_sleep(repo, datetime.fromisoformat(check), 430)
    with training_clock(start_at):
        template = service.create_template(name, plan, template_goals=targets)
        session = service.start_session(name, template_id=template["id"],
                    template_version=template["version"], started_at=start_at)
    _save_state(repo, start_at.replace("17:00", "17:05"), pain="denied", muscle=muscle, fatigue=0)
    return reports, inputs, rows, service.get_session(session["id"])
