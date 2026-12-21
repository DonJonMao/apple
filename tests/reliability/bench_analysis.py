"""Compare all_analysis with aaf97c2a using only synthetic, temporary databases.

    mkdir -p /tmp/healthzip-baseline
    git archive aaf97c2a src | tar -x -C /tmp/healthzip-baseline
    python tests/reliability/bench_analysis.py /tmp/healthzip-baseline
"""
import json
import os
import subprocess
import sys
import tempfile
from collections import Counter
from contextlib import ExitStack, closing
from datetime import datetime, timedelta
from itertools import product
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]


def measure(repo, days, periods):
    from healthzip.analytics import cache, core

    cache.clear()
    calls = Counter()

    def profile(frame, event, arg):
        if event != "call" or frame.f_globals.get("__name__") not in ("healthzip.analytics.p1", "healthzip.analytics.core"):
            return
        name = frame.f_code.co_name
        if name == "body_state":
            name += "_cutoff" if frame.f_locals.get("cutoff_time") is not None else "_window"
        if name in {"heart_analysis", "sleep_analysis", "strength_quality", "body_state_window", "body_state_cutoff"}:
            calls[name] += 1

    repo.conn.set_trace_callback(lambda _: calls.update(["sql"]))
    sys.setprofile(profile)
    try:
        result = core.all_analysis(repo, days, include_periods=periods)
        return json.loads(json.dumps(result, default=str, sort_keys=True)), calls
    finally:
        sys.setprofile(None)
        repo.conn.set_trace_callback(None)


def window_contract(repo, expected, days):
    """Account for the intentionally changed projections, never discard a field."""
    end = datetime.fromisoformat("2026-12-08T12:00:00+08:00")
    start = end - timedelta(days=days)
    expected["workspace"] = [repo.workspace_uuid, repo.activation_id]
    expected["source_data_version"] = repo.one("SELECT value FROM schema_meta WHERE key='source_data_version'")[0]

    def label(item, first, last):
        card = item["card"]
        assert card["algorithm_version"] == "p1-1.4.5"
        card.update(algorithm_version="p1-1.4.6", window={
            "start": str(first.date()), "end": "2026-12-08", "timezone": "Asia/Shanghai",
            "start_at": first.isoformat(), "end_at": last.isoformat(), "closure": "[start,end)",
            "cutoff_time": "2026-12-08T04:00:00+00:00",
        })

    for key in ("strength_quality", "body_state_strength"):
        label(expected[key], start, end)
    for key, first, last in (("week_report", "2026-12-07", "2026-12-14"),
                             ("month_report", "2026-12-01", "2027-01-01")):
        if report := expected[key]:
            for item in (report, report["strength"], report["association"]):
                label(item, datetime.fromisoformat(first + "T00:00:00+08:00"),
                      datetime.fromisoformat(last + "T00:00:00+08:00"))

    # 24 independent fixture workouts. None in December. Since Oct 9 noon,
    # eight 50-minute gym sessions and five 32-minute runs across four weeks.
    workouts = expected["workouts"]
    if workouts["weeks"]:
        assert sum(w["sessions"] for w in workouts["weeks"]) == 24
        weeks = workouts["weeks"][-4:] if days == 60 else []
        if weeks:
            weeks[0].update(duration_minutes=82.0, distance_m=5100.0, sessions=2, types={
                "HKWorkoutActivityTypeRunning": 1, "HKWorkoutActivityTypeTraditionalStrengthTraining": 1})
        workouts["weeks"] = weeks
        card = workouts["card"]
        card["facts"][0]["value"] = 13 if weeks else 0
        card["facts"][1]["value"] = len(weeks)
        if weeks:
            card["summary"] = "已记录 13 次训练，共 560 分钟。"
        else:
            card.update(status="not_imported", summary="目前没有训练会话记录。", limitations=["需要导入 Workout 记录。"])

    # Published revisions carry SQLite JSON numbers and record order. The
    # original table's doubles can differ in the last significant digits.
    for state in expected["body_state"]:
        heart, other = [], []
        for source in state["source_ids"]:
            row = repo.one("SELECT payload_json FROM source_revision WHERE table_name='health_sample' AND record_id=?",
                           (source.split(":")[1],))
            original = json.loads(row[0])
            kind = original["canonical_type"]
            if kind in ("resting_heart_rate_bpm", "hrv_sdnn_ms"):
                assert abs(state[kind] - original["normalized_value"]) < 1e-12
                state[kind] = original["normalized_value"]
                heart.append(source)
            else:
                other.append(source)
        state["source_ids"] = sorted(heart, key=lambda ref: int(ref.split(":")[1])) + other
    expected["body_state_strength"]["body_state"] = expected["body_state"]


def run(baseline):
    from healthzip.analytics import core, p1, v13, workspaces
    from healthzip.db.repository import Repository
    from healthzip.importers.apple_xml import import_apple_zip
    from healthzip.science import contracts
    from healthzip.training.service import TrainingService
    from tests.integration.test_import_and_analysis import FrozenClock, FrozenDate, pin_import
    from tests.product_refresh_fixture import training_session

    class ClockMeta(type):
        def __instancecheck__(cls, value):
            return isinstance(value, datetime)

    class AnalysisTime(FrozenClock, metaclass=ClockMeta):
        pass

    before, after = Counter(), Counter()
    with ExitStack() as stack:
        stack.enter_context(patch.object(contracts, "datetime", AnalysisTime))
        for module in (core, v13, workspaces, p1):
            stack.enter_context(patch.object(module, "datetime", FrozenClock))
        for module in (core, p1):
            stack.enter_context(patch.object(module, "date", FrozenDate))
        for mode in ("empty", "apple", "training", "both"):
            with closing(Repository(Path.cwd() / f"{mode}.db")) as repo:
                service = TrainingService(repo)  # Exclude one-time seeding in both runs.
                if baseline and mode in ("training", "both"):
                    service.create_equipment("simulated", "smith", equipment_id="synthetic-smith")
                    for i in (2, 3, 5, 7):
                        training_session(service, datetime.fromisoformat(f"2026-12-{i:02}T13:00:00+08:00"), 5 + i)
                if baseline and mode in ("apple", "both"):
                    receipt = import_apple_zip(ROOT / "fixtures/synthetic_apple_health_export.zip", repo, include_cycle=True)
                    assert receipt.status == "completed"
                    pin_import(repo)
                for days, periods in product((7, 60), (False, True)):
                    case = f"{mode}-{days}-{periods}"
                    snapshot = Path(f"{case}.json")
                    actual, calls = measure(repo, days, periods)
                    if baseline:
                        snapshot.write_text(json.dumps([actual, calls]))
                        continue
                    expected, old = json.loads(snapshot.read_text())
                    before.update(old)
                    after.update(calls)
                    window_contract(repo, expected, days)
                    # The legacy absence-of-training correction also remains mandatory.
                    changes = []
                    if mode in ("empty", "apple"):
                        cards = {"strength_quality": expected["strength_quality"]}
                        if periods:
                            for key in ("week_report", "month_report"):
                                cards[key] = expected[key]["strength"]
                                sessions, = expected[key]["card"]["facts"]
                                assert sessions["metric"] == "sessions" and sessions["value"] == 0
                                sessions["value"] = None
                                changes.append(f"{key}.sessions")
                        for key, quality in cards.items():
                            for fact in quality["card"]["facts"]:
                                assert fact["metric"] in ("work_sets", "strength_sessions") and fact["value"] == 0
                                fact["value"] = None
                                changes.append(f"{key}.{fact['metric']}")
                    assert json.dumps(expected, sort_keys=True) == json.dumps(actual, sort_keys=True), (
                        case, [k for k in expected if expected[k] != actual.get(k)])
                    assert old.get("body_state_cutoff") == calls.get("body_state_cutoff")
                    print(json.dumps(dict(case=case, zero_to_null=changes, window_checked=True, before=old, after=calls)))
    if not baseline:
        print(json.dumps(dict(before=before, after=after)))


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--worker":
        run(sys.argv[2] == "baseline")
    else:
        if len(sys.argv) != 2:
            raise SystemExit(__doc__)
        with tempfile.TemporaryDirectory() as tmp:
            for tree, stage in ((Path(sys.argv[1]).resolve(), "baseline"), (ROOT, "candidate")):
                if not (tree / "src/healthzip/analytics/core.py").is_file():
                    raise SystemExit(f"Missing healthzip source in {tree}")
                paths = os.pathsep.join(map(str, (tree / "src", ROOT)))
                env = dict(os.environ, HOME=tmp, TZ="Asia/Shanghai", PYTHONPATH=paths)
                subprocess.run([sys.executable, str(Path(__file__).resolve()), "--worker", stage],
                               env=env, cwd=tmp, check=True)
