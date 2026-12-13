"""Synthetic 4.21 plans, deliberately changing one condition at a time."""

from copy import deepcopy
from datetime import datetime, timedelta
from unittest.mock import patch

from healthzip.training.service import TrainingService
from healthzip.workflows.period_report import create_report, load_report
from tests.integration.test_monthly_followup_handoff import START, _clock, _save_state
from tests.muscle_judgment_fixture import (
    BACK,
    BENCH,
    CHEST,
    EQUIPMENT,
    FLY,
    INCLINE,
    MONTH_CUTOFF,
    PULLDOWN,
    ROW,
    WEEK_CUTOFF,
    _items,
    training_clock,
)
from tests.pretraining_fixture_419 import DAYS, sign
from tests.sleep_strength_fixture import import_sleep

PRESS = (BENCH, INCLINE, FLY)
PLANS = {
    "base": (60, 60, 60),
    "third": (60, 60, 55),
    "first": (55, 60, 60),
    "two": (60, 55, 50),
    "gap": (60, 60, 60),
    "third_pain": (60, 60, 55),
    "third_tired": (60, 60, 55),
}
UP, DOWN, SAME = (0, 2, 3), (3, 2, 0), (2, 2, 2)
EFFORT = {
    "single": (UP, SAME, SAME),
    "opposed": (UP, DOWN, SAME),
    "swapped": (DOWN, UP, SAME),
    "last_two": (SAME, UP, DOWN),
    "dip": ((3, 0, 2), SAME, SAME),
    "peak": ((1, 4, 2), SAME, SAME),
    "tail": (DOWN, SAME, SAME),
}
MATRIX = [f"{name}-{period}" for name in PLANS for period in ("week", "plain")] + list(EFFORT)
EXTRA = [
    "A",
    "B",
    "C",
    "A-month",
    "A-mid",
    "A-wed",
    "back",
    "back-reversed",
    "back-extra",
    "reverse-order",
    "third-month",
    "third-both",
    "gap-month",
    "gap-both",
    "first-both",
    "two-month",
    "two-both",
    "base-both",
]


def plan_items(order, target, rest):
    items = _items(order, target, representative=order[0])
    for item in items:
        protocol = item["condition"]["reference_protocol"]
        if rest is None:
            protocol.pop("rest_protocol")
        else:
            protocol["rest_protocol"] = rest
    return items


def inputs(name):
    base, _, period = name.partition("-")
    order = PRESS
    target = CHEST
    groups = 1
    dates = DAYS
    sleep = [450] * 3
    today_sleep = None
    historical_rest = current_rest = "180s"
    publications = ["week"]
    state = {"fatigue": 0, "pain": "denied", "muscle": "chest"}
    if base in PLANS:
        order = (BENCH,)
        groups = 3
        publications = {
            "plain": [],
            "week": ["week"],
            "month": ["month"],
            "both": ["week", "month"],
        }[period]
        reps = [[(10, 10, 8)], [(10, 9, 8)], [(10, 8, 8)]]
        if base == "third_pain":
            state["pain"] = "reported"
        if base == "third_tired":
            state["fatigue"] = 3
    elif base in ("A", "B", "C"):
        dates = ("2026-10-19", "2026-10-26", "2026-11-01", "2026-11-05", "2026-11-10", *DAYS)
        reps = [[(n,), (n,), (12,)] for n in (8, 8, 8, 9, 10, 12, 10, 8)]
        sleep = [None, None, 450, 450, 405, 450, 450, 450]
        today_sleep = 425
        if base == "B":
            historical_rest = current_rest = None
        elif base == "C":
            current_rest = "120s"
        publications = {"month": ["month"], "mid": ["mid", "month"], "wed": ["wed", "month"]}.get(
            period, ["week", "month"]
        )
    elif base == "back":
        order = (PULLDOWN, ROW)
        target = BACK
        state["muscle"] = "back"
        reps = [[(n,), (8,)] for n in ((8, 9, 11) if period == "reversed" else (11, 9, 8))]
    else:
        if name == "reverse-order":
            order = tuple(reversed(order))
        reps = [
            [(12 if e == BENCH and name == "tail" and i == 0 else 8,) for e in order]
            for i in range(3)
        ]
    plans = plan_items(order, target, current_rest)
    if groups > 1:
        orig = plans[0]["targets"]["sets"][0]
        plans[0]["targets"]["sets"] = [dict(orig, load_value=load) for load in PLANS[base]]
        if base == "gap":
            plans[0]["targets"]["sets"][0].update(reps_min=11, reps_max=13)
    reserve = dict(
        zip(
            PRESS,
            EFFORT.get(name, EFFORT["opposed"] if name == "reverse-order" else (SAME,) * 3),
            strict=True,
        )
    )
    series = []
    for i, (day, row, minutes) in enumerate(zip(dates, reps, sleep, strict=True)):
        sets = {
            e: [
                {
                    "reps": v,
                    "rir": reserve[e][i] if name in EFFORT or name == "reverse-order" else 2,
                }
                for v in vals
            ]
            for e, vals in zip(order, row, strict=True)
        }
        series.append(dict(day=day, sleep=minutes, sets=sets))
    return dict(
        history=series,
        history_rest=historical_rest,
        plan=plans,
        target=target,
        state=state,
        publications=publications,
        sleep=today_sleep,
        unrelated=name == "back-extra",
        start=START,
    )


def history_session(svc, entry, target, rest):
    started = datetime.fromisoformat(entry["day"] + "T18:00:00+08:00")
    with training_clock(started) as clock:
        session = svc.start_session(
            "合成记录",
            started_at=started.isoformat(),
            session_goals={"muscle_target_ids": [target]},
        )
        records = []
        for plan in plan_items(tuple(entry["sets"]), target, rest):
            exercise = plan["exercise_id"]
            rows = entry["sets"][exercise]
            plan["targets"]["sets"] *= len(rows)
            action = svc.add_exercise(
                session["id"], exercise, plan["condition"], plan["targets"], populate_sets=False
            )
            unit, weight = EQUIPMENT[exercise][-2:]
            for values in rows:
                at = started + timedelta(minutes=3 + 4 * len(records))
                clock[0] = at - timedelta(minutes=1)
                draft = svc.add_set(
                    action["id"],
                    dict(set_type="work", completion_state="draft", reference_set=not records),
                )
                clock[0] = at + timedelta(seconds=40)
                records.append(
                    svc.edit_set(
                        draft["set_uuid"],
                        dict(
                            **values,
                            completion_state="completed",
                            load_unit=unit,
                            load_value=weight,
                            started_at=at.isoformat(),
                            ended_at=clock[0].isoformat(),
                            quality_status="acceptable",
                            pain_flag=False,
                        ),
                        base_revision=draft["revision"],
                    )
                )
        clock[0] += timedelta(minutes=4)
        svc.end_session(session["id"], ended_at=clock[0].isoformat())
    return records


def build(repo, name, *, issue=True):
    data = inputs(name)
    svc = TrainingService(repo)
    with training_clock("2026-10-01T12:00:00+08:00"):
        for identity, kind, *_ in EQUIPMENT.values():
            svc.create_equipment(identity, kind, equipment_id=identity)
    if data["unrelated"]:
        history_session(
            svc, {"day": "2026-11-12", "sets": {BENCH: [{"reps": 13, "rir": 2}]}}, CHEST, "180s"
        )
    reports = {}

    def publish(key):
        cutoff = {
            "mid": "2026-11-22T23:59:59+08:00",
            "wed": "2026-11-25T23:59:59+08:00",
            "week": WEEK_CUTOFF,
            "month": MONTH_CUTOFF,
        }[key]
        with patch("healthzip.workflows.period_report.datetime", _clock(cutoff)):
            report = create_report(
                repo,
                dict(cutoff_time=cutoff, timezone="Asia/Shanghai", selection_context={}),
                period="month" if key == "month" else "week",
                knowledge_root=".local/knowledge",
            )
            reports[key] = report

    records = {}
    for entry in data["history"]:
        if entry["sleep"] is not None:
            import_sleep(
                repo, datetime.fromisoformat(entry["day"] + "T18:00:00+08:00"), entry["sleep"]
            )
        records[entry["day"]] = history_session(svc, entry, data["target"], data["history_rest"])
        if entry["day"] == DAYS[1] and "mid" in data["publications"]:
            publish("mid")
    for period in data["publications"]:
        if period != "mid":
            publish(period)
    if data["sleep"]:
        import_sleep(repo, datetime.fromisoformat(START), data["sleep"])
    with training_clock(START):
        template = svc.create_template(
            "本次安排",
            deepcopy(data["plan"]),
            template_goals={"muscle_target_ids": [data["target"]]},
        )
        current = svc.start_session(template_id=template["id"])
    _save_state(repo, "2026-12-05T17:05:00+08:00", **data["state"])
    review = sign(repo, current) if issue else None
    for report in reports.values():
        assert load_report(repo, report["report_id"])["markdown"] == report["markdown"]
    return dict(inputs=data, session=current, records=records, reports=reports, review=review)
