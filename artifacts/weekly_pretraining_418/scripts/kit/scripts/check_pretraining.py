"""Offline, synthetic-only pretraining handoff audit. No model configuration.
Run from repository root, with project dev and UI dependencies available:
PYTHONPATH=src:. python /absolute/path/check_pretraining.py
Only simulated clock functions are patched. All records use application services.
"""

import json
from contextlib import chdir, closing
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from healthzip.db.repository import Repository
from healthzip.state_log import save_state
from healthzip.training.service import TrainingService
from healthzip.training.session_review import capture_request, issue_review
from healthzip.training.session_review_facts import build_session_review
from healthzip.ui.training_bridge import _session_review_reading
from healthzip.workflows.period_report import create_report
from tests.monthly_report_v3_fixture import (
    append_monthly_v3_followup,
    plan_items,
    seed_monthly_v3,
)
from tests.muscle_judgment_fixture import (
    BENCH,
    CHEST,
    FLY,
    INCLINE,
    _items,
    _session,
    seed_judgment_user,
    training_clock,
)


class Clock(datetime):
    stamp = "2026-12-01T09:00:00+08:00"

    @classmethod
    def now(cls, tz=None):
        return datetime.fromisoformat(cls.stamp).astimezone(tz)


def run(repo, full_protocol, load):
    if full_protocol:
        seed_judgment_user(
            repo,
            bench=(8, 8, 8, 9, 12, 8),
            incline=(8, 8, 8, 9, 12, 8),
            incline_last_after=10,
        )
        analysis = {
            "cutoff_time": "2026-12-01T00:00:00+08:00",
            "timezone": "Asia/Shanghai",
            "selection_context": {},
        }
        items = _items((BENCH, INCLINE, FLY), CHEST)
    else:
        analysis = seed_monthly_v3(repo, "M01", with_plan=False)["analysis"]
        items = plan_items()
    Clock.stamp = "2026-12-01T09:00:00+08:00"
    with patch("healthzip.workflows.period_report.datetime", Clock):
        old = create_report(
            repo,
            analysis,
            period="month",
            report_month="2026-11",
            knowledge_root=".local/knowledge",
        )
    if full_protocol:
        _session(repo, "2026-12-02", {BENCH: 10}, order=[BENCH], target=CHEST)
    else:
        append_monthly_v3_followup(repo, bench=10)
    ts = TrainingService(repo)
    items[0]["targets"]["sets"][0]["load_value"] = load
    with training_clock("2026-12-05T17:00:00+08:00"):
        t = ts.create_template(
            "合成计划",
            items,
            template_id="new",
            template_goals={"muscle_target_ids": [CHEST]},
            event_id="template",
        )
        new = ts.start_session(
            "12月练前",
            template_id=t["id"],
            template_version=t["version"],
            started_at="2026-12-05T17:00:00+08:00",
            event_id="start-new",
        )
    Clock.stamp = "2026-12-05T17:05:00+08:00"
    # Give SQLite's source-visibility clock the same simulated time during save.
    # Delegate all other timestamp formatting to an independent SQLite connection.
    import sqlite3

    with closing(sqlite3.connect(":memory:")) as sqlite_clock:

        def simulated_strftime(fmt, value):
            stamp = Clock.stamp if value == "now" else value
            return sqlite_clock.execute(
                "select strftime(?,?)", (fmt, stamp)
            ).fetchone()[0]

        repo.conn.create_function("strftime", 2, simulated_strftime)
        with patch("healthzip.state_log.datetime", Clock):
            save_state(repo, pain="reported", fatigue=3, muscle="chest")
        repo.conn.create_function("strftime", 2, None)
    cutoff = "2026-12-05T17:10:00+08:00"
    with (
        training_clock(cutoff),
        patch("healthzip.training.session_review.timestamp", return_value=cutoff),
    ):
        req = capture_request(repo, new["id"], request_id="test")
        visible = ts.session_as_of(new["id"], cutoff_time=req["cutoff_time"])
        data = build_session_review(
            repo,
            visible,
            cutoff_time=req["cutoff_time"],
            dependencies=req["dependencies"],
            knowledge_root=req["knowledge_root"],
            with_judgment=True,
        )
        case = next(
            c for c in data["_muscle_judgment_cases"] if c["target_id"] == CHEST
        )
        result = issue_review(repo, req)
        ui = _session_review_reading(repo, new, {})
    entry = next(
        c for c in result["review"]["muscle_judgments"] if c["target_id"] == CHEST
    )
    act = next(a for a in entry["observation_actions"] if a["exercise_id"] == BENCH)
    projected = next(
        x for x in ui["review"]["muscle_judgment_reading"] if x["target_id"] == CHEST
    )
    records = [
        p
        for f in case["descriptive_facts"]
        if f["exercise_id"] == BENCH
        for p in f["points"]
    ]
    reports = {
        m: [row["value"] for row in data["body"]["metrics"][m]["value"]["observations"]]
        for m in ["STATE-PAIN", "STATE-FATIGUE"]
    }
    assert reports == {"STATE-PAIN": ["reported"], "STATE-FATIGUE": [3.0]}
    assert records[-1]["value"] == 10 and records[-2]["value"] == 8
    return {
        "synthetic_only": True,
        "rest_protocol_assigned": full_protocol,
        "app_state": reports,
        "prepared_body": case["body"],
        "plan_source": data["actions"][0]["recorded_plan_definition"]["sets"],
        "plan_targets": [p.get("targets") for p in case["plan"]],
        "latest_limits": records[-1]["limitations"],
        "review_status": result["status"],
        "model_status": entry["status"],
        "old_month_linked": act.get("prior_observation", {}).get("source_id")
        == old["report_id"],
        "bench_status": act["status"],
        "plan_status": act.get("plan_status"),
        "followup": [act.get("followup", {}).get(k) for k in ["before", "after"]],
        "ui_status": ui["status"],
        "ui_muscle_keys": sorted(projected),
        "ui_contains_observed_rise": "observed_rise" in json.dumps(ui),
        "ui_contains_observation_actions": "observation_actions" in json.dumps(ui),
    }


if __name__ == "__main__":
    rows = []
    for full, load in [(False, 60), (True, 60), (True, 65)]:
        with (
            TemporaryDirectory() as d,
            chdir(d),
            closing(Repository(Path(d) / "core.sqlite3")) as repo,
        ):
            rows.append(run(repo, full, load))
    print(json.dumps(rows, ensure_ascii=False, indent=2))
