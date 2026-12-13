"""Synthetic histories for report handoff, written through the real services."""

from unittest.mock import patch

from healthzip.training.service import TrainingService
from healthzip.workflows.period_report import create_report
from healthzip.workflows.report_objects import read_multi_period
from tests.integration.test_monthly_followup_handoff import _clock
from tests.muscle_judgment_fixture import (
    BACK,
    BENCH,
    CHEST,
    FLY,
    INCLINE,
    MONTH_CUTOFF,
    PULLDOWN,
    ROW,
    WEEK_CUTOFF,
    _session,
    seed_judgment_user,
    training_clock,
)

DAYS = (
    "2026-10-19",
    "2026-10-26",
    "2026-11-01",
    "2026-11-05",
    "2026-11-10",
    "2026-11-16",
    "2026-11-21",
    "2026-11-25",
)
REPS = (8, 8, 8, 9, 10, 12, 10, 8)
MID = "2026-11-22T23:59:59+08:00"
WED = "2026-11-25T23:59:59+08:00"
NEXT = "2026-12-06T23:59:59+08:00"
CASES = (
    "main",
    "midweek",
    "none",
    "wednesday",
    "partial",
    "rise",
    "rest_changed",
    "level",
    "corrected",
    "back",
    "back_reversed",
    "back_extra",
    "before_anchor",
    "before_signature",
    "late",
)


def issue(repo, cutoff, *, issued_at=None):
    monthly = cutoff == MONTH_CUTOFF
    with patch("healthzip.workflows.period_report.datetime", _clock(issued_at or cutoff)):
        doc = create_report(
            repo,
            dict(cutoff_time=cutoff, timezone="Asia/Shanghai", selection_context={}),
            period="month" if monthly else "week",
            report_month="2026-11" if monthly else None,
            knowledge_root=".local/knowledge",
        )
    return doc, read_multi_period(repo, doc, fields=("observation_summary",))["observation_summary"]


def replay(repo, case):
    """Return the same inputs, pre/post issuance docs and optional saved rows."""
    inputs = dict(
        publication_dates=DAYS, bench=REPS, incline=REPS, fly=(12,) * 8, incline_last_after=10
    )
    if case in ("partial", "rise", "rest_changed"):
        inputs.update(
            publication_dates=DAYS[-4:], bench=[8, 9, 10, 11], incline=[13, 12, 10, 8], fly=[10] * 4
        )
    if case.startswith("back"):
        inputs.update(through="2026-10-01")
    if case == "midweek":
        inputs.update(through="2026-11-21")
    seed = seed_judgment_user(repo, **inputs)
    if case.startswith("back"):
        order = -1 if case == "back_reversed" else 1
        if case == "back_extra":
            seed["records"]["2026-11-18"] = _session(
                repo, "2026-11-18", {BENCH: 7}, order=(BENCH,), target=CHEST
            )
        for day, x, y in zip(DAYS[-3:], (10, 8, 6)[::order], (7, 8, 9)[::order], strict=True):
            seed["records"][day] = _session(
                repo,
                day,
                {PULLDOWN: x, ROW: y},
                order=(PULLDOWN, ROW),
                target=BACK,
                representative=PULLDOWN,
            )
    old_days = {
        "late": "2026-11-28",
        "before_anchor": "2026-11-23",
        "before_signature": "2026-12-01",
    }
    day = old_days.get(case, "2026-12-05")
    if case in old_days:
        with training_clock(day + "T17:00:00+08:00"):
            draft = TrainingService(repo).start_session(template_id=seed["templates"][CHEST])
    docs = {}
    if case == "midweek":
        docs[MID] = issue(repo, MID)
        seed["records"][DAYS[-1]] = _session(
            repo,
            DAYS[-1],
            {BENCH: 8, INCLINE: 8, FLY: 12},
            order=(BENCH, INCLINE, FLY),
            target=CHEST,
            sleep_minutes=450,
        )
    elif case != "none":
        cutoff = WED if case == "wednesday" else WEEK_CUTOFF
        docs[cutoff] = issue(
            repo,
            cutoff,
            issued_at="2026-12-02T00:00:00+08:00" if case == "before_signature" else None,
        )
    if case in ("main", "midweek", "none") or case.startswith("back"):
        docs[MONTH_CUTOFF] = issue(repo, MONTH_CUTOFF)
    if case in ("partial", "rise", "rest_changed", "level", "corrected") or case in old_days:
        service = TrainingService(repo)
        if case == "corrected":
            row = seed["records"][DAYS[-1]][BENCH]
            with training_clock("2026-12-01T00:00:00+08:00"):
                seed["correction"] = service.edit_set(
                    row["set_uuid"],
                    dict(quality_status="technique_limited", pain_flag=True),
                    base_revision=row["revision"],
                )
        rows = {
            "partial": [(65, 9)],
            "before_signature": [(60, 10)],
            "rise": [(65, 11), (20, 10)],
            "rest_changed": [(65, 11), (20, 10)],
        }.get(case, [(60, 8)])
        with training_clock("2026-12-05T17:00:00+08:00"):
            session = (
                draft
                if case in old_days
                else service.start_session(template_id=seed["templates"][CHEST])
            )
        for index, (load, reps) in enumerate(rows):
            row = session["exercises"][index]["sets"][0]
            minute = 13 + index * 5
            with training_clock(f"2026-12-05T17:{minute}:40+08:00"):
                service.edit_set(
                    row["set_uuid"],
                    dict(
                        set_type="work",
                        completion_state="completed",
                        load_value=load,
                        load_unit="kg",
                        rir=2,
                        reps=reps,
                        **({"rest_recorded_s": 185} if case == "rest_changed" and index else {}),
                        started_at=f"{day}T17:{minute}:00+08:00",
                        ended_at=f"{day}T17:{minute}:40+08:00",
                        quality_status="acceptable",
                        pain_flag=False,
                    ),
                    base_revision=row["revision"],
                )
        with training_clock("2026-12-05T17:25:00+08:00"):
            service.end_session(session["id"], ended_at=f"{day}T17:25:00+08:00")
        seed["saved"] = service.get_session(session["id"])
        docs[NEXT] = issue(repo, NEXT)
    return {"parameters": inputs, "result": seed}, docs
