"""Offline controlled M04 probes for claim scope and body-evidence binding.

Run at repository root with PYTHONPATH=src:. python /path/to/monthly_scope_probe.py
These are local software checks, not a model quality evaluation.
"""

import json
import tempfile
from contextlib import closing
from pathlib import Path

import jsonschema
from healthzip.analytics.muscle_judgment import prepare_report_judgments
from healthzip.db.repository import Repository
from healthzip.workflows.muscle_judgment_reading import headline
from healthzip.workflows.period_report import create_report
from tests.integration.test_monthly_selection_baselines import _judge
from tests.monthly_report_v3_fixture import REPORT_MONTH, seed_monthly_v3
from tests.muscle_judgment_fixture import BENCH, CHEST, INCLINE
from tests.muscle_judgment_selection_fixture import controlled_selection_response


def build():
    with (
        tempfile.TemporaryDirectory() as folder,
        closing(Repository(Path(folder) / "test.db")) as repo,
    ):
        fixture = seed_monthly_v3(repo, "M04")
        result = create_report(
            repo,
            fixture["analysis"],
            period="month",
            report_month=REPORT_MONTH,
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


def check(case, scope, direction, body_exercise=None):
    captured = []
    points = {f"P{i}": row["exercise_id"] for i, row in enumerate(case["points"], 1)}

    def transport(_, __, wire, ___):
        packet = json.loads(wire["messages"][1]["content"])["case"]
        response = controlled_selection_response(wire, direction=direction)
        response["evidence"]["exception"] = None
        response["judgment_scope"] = scope
        ex_by_option = {
            k: sorted({points[p] for p in value["records"]})
            for k, value in packet["body_options"].items()
        }
        if body_exercise:
            response["body_explanation"] = next(
                k for k, exs in ex_by_option.items() if exs == [body_exercise]
            )
        schema = wire["response_format"]["json_schema"]["schema"]
        errors = [
            e.message
            for e in jsonschema.Draft202012Validator(schema).iter_errors(response)
        ]
        captured.append(
            {
                "body_choices": packet["body_options"],
                "body_exercises": ex_by_option,
                "response": response,
                "schema_errors": errors,
            }
        )
        return response

    result = _judge(case, transport)
    # Check exercise identity a second time from references that the judge retained.
    real_refs = result.get("personal_refs", {})
    detail = {
        k: sorted({real_refs[p]["exercise_id"] for p in value["records"]})
        for k in ("summary", "body_explanation")
        if (value := result.get(k))
    }
    return {
        "case_scope": scope,
        "direction": direction,
        "requested_body_exercise": body_exercise,
        "inputs": captured,
        "headline": headline(result),
        "status": result["status"],
        "published_exercises": detail,
        "summary": result.get("summary"),
        "body_explanation": result.get("body_explanation"),
        "counterevidence": result.get("counterevidence"),
        "action": (result.get("next_step") or {}).get("condition"),
        "audit": [
            {k: a.get(k) for k in ("validation_errors", "publication_valid")}
            for a in result.get("audit", {}).get("attempts", ())
        ],
    }


if __name__ == "__main__":
    facts, case = build()
    checks = {
        "target_improving_omitted_decline": check(case, "target_tasks", "improving"),
        "target_declining_omitted_improvement": check(
            case, "target_tasks", "declining"
        ),
        "bench_with_bench_body_control": check(
            case, "single_action", "improving", BENCH
        ),
        "bench_with_incline_body": check(case, "single_action", "improving", INCLINE),
    }
    print(
        json.dumps(
            {
                "synthetic_only": True,
                "external_calls": 0,
                "fixture": "M04",
                "fact_target": facts,
                "checks": checks,
            },
            ensure_ascii=False,
            indent=2,
        )
    )
