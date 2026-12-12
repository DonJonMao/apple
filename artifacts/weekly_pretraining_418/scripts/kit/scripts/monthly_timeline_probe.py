"""Offline checks for monthly timeline and evidence scope, using synthetic data only.

Run from repository root with project test dependencies installed:
PYTHONPATH=src:. python /path/to/monthly_timeline_probe.py > timeline.json
The test transport injects controlled objects and has no model endpoint.
"""

import json
import tempfile
from contextlib import closing
from pathlib import Path

import jsonschema
from healthzip.analytics.muscle_judgment import prepare_report_judgments
from healthzip.db.repository import Repository
from healthzip.training.service import TrainingService
from healthzip.workflows.muscle_judgment_reading import headline
from healthzip.workflows.period_report import create_report
from tests.integration.test_monthly_selection_baselines import _judge
from tests.monthly_report_v3_fixture import _actual_session
from tests.muscle_judgment_fixture import (
    BENCH,
    CHEST,
    EQUIPMENT,
    INCLINE,
    training_clock,
)
from tests.muscle_judgment_selection_fixture import controlled_selection_response

EARLY = [(1, 8, BENCH, 8), (2, 8, BENCH, 9), (3, 8, BENCH, 10)]
CASES = {
    "one_session_per_day_control": EARLY,
    "same_day_reversal": [*EARLY, (3, 18, BENCH, 7)],
    "staggered_exercises": [
        *EARLY,
        (17, 8, INCLINE, 8),
        (22, 8, INCLINE, 9),
        (27, 8, INCLINE, 10),
    ],
}


def build(rows):
    with (
        tempfile.TemporaryDirectory() as folder,
        closing(Repository(Path(folder) / "test.db")) as repo,
    ):
        with training_clock("2026-10-01T00:00:00+08:00"):
            for exercise in sorted({row[2] for row in rows}):
                equip, kind, *_ = EQUIPMENT[exercise]
                TrainingService(repo).create_equipment(equip, kind, equipment_id=equip)
        for index, (day, hour, exercise, value) in enumerate(rows):
            date = f"2026-11-{day:02d}"
            _actual_session(
                repo,
                date,
                {exercise: value},
                (exercise,),
                started_at=f"{date}T{hour:02}:00:00+08:00",
                event_suffix=f"-{index}",
            )
        analysis = {
            "cutoff_time": "2026-12-01T00:00:00+08:00",
            "timezone": "Asia/Shanghai",
        }
        result = create_report(
            repo,
            analysis,
            period="month",
            report_month="2026-11",
            knowledge_root=Path(folder) / "no-knowledge",
            include_details=True,
        )
        multi = result["multi_period"]
        cases = prepare_report_judgments(
            {**multi, "calendar_facts": result["calendar_facts"]}
        )
        return multi["observation_summary"]["targets"], next(
            c for c in cases if c["target_id"] == CHEST
        )


def check(case, mode):
    captured = []

    def transport(_, __, wire, ___):
        packet = json.loads(wire["messages"][1]["content"])["case"]
        response = controlled_selection_response(wire, direction="improving")
        allowed = packet.get("recent_originals", [])
        required = packet.get("required_recent_originals", [])
        if required:
            response["recent"] = [
                ref for ref in required if mode == "all_required" or ref in allowed
            ]
        schema = wire["response_format"]["json_schema"]["schema"]
        errors = [
            e.message
            for e in jsonschema.Draft202012Validator(schema).iter_errors(response)
        ]
        captured.append(
            {
                "allowed_recent": allowed,
                "required_recent": required,
                "required_outside_allowed": sorted(set(required) - set(allowed)),
                "comparisons": packet["comparisons"],
                "response": response,
                "schema_errors": errors,
            }
        )
        return response

    result = _judge(case, transport)
    return {
        "mode": mode,
        "inputs": captured,
        "headline": headline(result),
        "status": result["status"],
        "summary": result.get("summary"),
        "recent": result.get("recent"),
        "action": (result.get("next_step") or {}).get("condition"),
        "audit": [
            {k: a.get(k) for k in ("validation_errors", "publication_valid")}
            for a in result.get("audit", {}).get("attempts", ())
        ],
    }


if __name__ == "__main__":
    results = {"synthetic_only": True, "external_calls": 0, "cases": {}}
    for key, rows in CASES.items():
        facts, case = build(rows)
        modes = ["all_required"] + (
            ["only_allowed"] if key == "staggered_exercises" else []
        )
        results["cases"][key] = {
            "rows_day_hour_exercise_reps": rows,
            "fact_target": facts,
            "runs": [check(case, mode) for mode in modes],
        }
    print(json.dumps(results, ensure_ascii=False, indent=2))
