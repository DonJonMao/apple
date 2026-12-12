"""Post-timing audit of frozen synthetic runs and browser downloads."""

import json
import sys
from contextlib import closing
from datetime import datetime
from pathlib import Path

from healthzip.db.repository import Repository
from healthzip.workflows.period_report import load_report
from healthzip.workflows.report_objects import read_multi_period, read_muscle_judgment, read_object


def endpoints(repo, report, points):
    chain_origins = []
    expected = set()
    for item in report["muscle_judgments"]:
        judgment = read_muscle_judgment(repo, report, item["target_id"])
        for fact in judgment["descriptive_facts"]:
            if not (week := fact.get("week")):
                continue
            for scope in ["current", "previous_progress"]:
                expected.update(week[scope]["refs"])
            transitions = week["recent"]
            assert transitions[-1] == week["pair"]
            for i, step in enumerate(transitions):
                left, right = (points[step[key]] for key in ("from_ref", "to_ref"))
                expected.update([left["id"], right["id"]])
                assert left["exercise_id"] == right["exercise_id"] == fact["exercise_id"]
                assert left["session_id"] != right["session_id"]
                assert datetime.fromisoformat(left["occurred_at"]) < datetime.fromisoformat(
                    right["occurred_at"]
                )
                assert left["date"] == step["from_date"] and right["date"] == step["to_date"]
                assert left["value"] == step["before"] and right["value"] == step["after"]
                assert right["value"] - left["value"] == step["delta"]
                if i:
                    assert transitions[i - 1]["to_ref"] == left["id"]
            first = points[transitions[0]["from_ref"]]
            assert left["revision"] == week["pair"]["from_revision"]
            assert right["revision"] == week["pair"]["to_revision"]
            chain_origins.append(
                {
                    "exercise": fact["exercise_id"],
                    "direction": week["direction"],
                    "transitions_verified": len(transitions),
                    "first": first["occurred_at"],
                    "last": right["occurred_at"],
                    "first_id": first["id"],
                    "first_revision": first["revision"],
                    "last_id": right["id"],
                    "last_revision": right["revision"],
                }
            )
    assert points.keys() == expected and len(chain_origins) == 3
    return chain_origins


def audit(source, period, scenario, identity):
    with closing(Repository(source / period / (scenario + ".db"))) as repo:
        assert (
            repo.one("SELECT file_sha256 FROM import_batch")[0]
            == "synthetic-personal-two-years-27112026"
        )
        report = load_report(repo, identity)
        calendar = report["calendar_facts"]
        training = calendar["periods"][-1]["training"]
        result = {
            "sessions": training["actual_session_count"],
            "work_sets": training["work_set_count"],
        }
        if scenario != "targets":
            return result
        summary = read_multi_period(repo, report, fields=("observation_summary",))[
            "observation_summary"
        ]
        points = {p["id"]: p for p in summary["records"]}
        scoped = {}
        for ref in calendar["days"].values():
            for session in read_object(repo, ref)["sessions"]:
                for action in session["actions"]:
                    if action["goals"]["muscle_target_ids"]:
                        for group in action["groups"]:
                            scoped[group["set_uuid"]] = group
        current = set(training["work_set_ids"])
        assert current & scoped.keys() == {
            uid for uid, p in points.items() if p["phase"] == "in_period"
        }
        for uid, p in points.items():
            raw = scoped[uid]
            assert p["revision"] == raw["revision"] and p["value"] == raw["reps"]
            assert (
                p["occurred_at"] == raw["ended_at"]
                and p["source_event_id"] == raw["source_training_event_id"]
            )
        result.update(
            scoped_current=len(current & scoped.keys()),
            unassigned=len(current - scoped.keys()),
            comparison_refs=len(points.keys() - current),
            originals_verified=len(points),
        )
        if period == "week":
            prior = set(calendar["periods"][-2]["training"]["work_set_ids"])
            assert (prior & scoped.keys()) == (points.keys() & prior)
            result["runs"] = endpoints(repo, report, points)
        else:
            assert len(points) == 918 and points.keys() <= current
        return result


def main(source, out):
    rows = []
    for period in ("week", "month"):
        for scenario in ("targets", "personal"):
            service = json.loads((out / (period + "-service") / (scenario + ".json")).read_text())
            ui = json.loads((out / (period + "-ui") / (scenario + ".json")).read_text())
            assert (
                len(service["warm_s"]) == 30 and len(service["reopen_s"]) == len(ui["reads"]) == 31
            )
            assert ui["period"] == period and ui["before"] == ui["after"]
            assert len({r["id"] for r in ui["reads"]}) == 2
            assert all(("周" if period == "week" else "月") in label for label in ui["labels"])
            assert all(
                r["model_attempts"] == 0
                and r["download"]["frozen_exact"]
                and r["download"]["sha256"] == service["sha"]
                for r in ui["reads"]
            )
            details = audit(source, period, scenario, ui["reads"][0]["id"])
            rows.append(
                {
                    "period": period,
                    "scenario": scenario,
                    "audit": details,
                    "service_cold_generation_s": service["cold_s"],
                    "service_hot_generation_p95_s": service["hot_generation_p95"],
                    "service_first_reopen_s": service["reopen_s"][0],
                    "service_hot_reopen_p95_s": service["hot_reopen_p95"],
                    "browser_first_reopen_s": ui["cold"],
                    "browser_hot_reopen_p95_s": ui["hot_p95"],
                    "browser_pass": ui["passed"],
                    "download_first_s": ui["reads"][0]["download"]["seconds"],
                    "download_hot_p95_s": sorted(r["download"]["seconds"] for r in ui["reads"][1:])[
                        28
                    ],
                    "downloads_verified": len(ui["reads"]),
                    "read_only": True,
                }
            )
    (out / "summary.json").write_text(json.dumps(rows, ensure_ascii=False, indent=2) + "\n")
    assert all(r["browser_pass"] for r in rows)
    print("4/4 frozen scopes, 124/124 downloads and 4/4 reopen budgets verified")


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
