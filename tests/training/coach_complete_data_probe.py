"""Replay complete synthetic inputs through the real, offline monthly report path.

No controlled model response or network consent is used. Reports are saved bytes
from create_report/summary_markdown, never hand-written substitutes.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from contextlib import closing
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from healthzip.db.repository import Repository
from healthzip.science.contracts import instant
from healthzip.state_log import save_state
from healthzip.training.service import TrainingService
from healthzip.workflows.coach_summary import summary_markdown
from healthzip.workflows.period_report import create_report, load_report
from healthzip.workflows.report_objects import read_multi_period, read_muscle_judgment
from tests.integration.test_v171_training_associations import (
    RHR,
    RMSSD,
    SDNN,
    SPO2,
    WEIGHT,
    insert,
    sample,
)
from tests.muscle_judgment_fixture import (
    BENCH,
    CHEST,
    EQUIPMENT,
    FLY,
    INCLINE,
    ZONE,
    _items,
    seed_judgment_user,
    training_clock,
)
from tests.sleep_strength_fixture import import_sleep

ROOT = Path(__file__).resolve().parents[2]
DAYS = ("2026-12-02", "2026-12-04", "2026-12-07", "2026-12-09")
HISTORY_DAYS = ("2026-11-04", "2026-11-09", "2026-11-14", "2026-11-19", "2026-11-24", "2026-11-29")
CUTOFF = "2026-12-10T23:50:00+08:00"
VARIANTS = ("all-body-usual", "multiple-body-worse", "sleep-only-shorter")
BASELINE_START = date(2026, 11, 3)
FIRST_PERIOD_DAY = date(2026, 12, 1)
LAST_DAY = date(2026, 12, 10)
EXERCISES = (BENCH, INCLINE, FLY)
REPS = {BENCH: (11, 8, 7, 6), INCLINE: (10, 8, 7, 6), FLY: (12, 12, 12, 12)}
SOURCE_FILES = ("workflows/coach_summary.py", "workflows/coach_body.py", "workflows/coach_training.py",
                "workflows/period_report.py", "workflows/report_body.py", "workflows/coach_practice.py")


def _at(day, hour="07:00:00"):
    return f"{day}T{hour}+08:00"


def _clock_class(at):
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime.fromisoformat(at).astimezone(tz)
    return Clock


def _session(repo, day, first_reps):
    service = TrainingService(repo)
    started = datetime.fromisoformat(_at(day, "18:00:00"))
    actuals = []
    with training_clock(started) as clock:
        session = service.start_session("完整输入合成胸部训练", started_at=started.isoformat(),
                                        session_goals={"muscle_target_ids": [CHEST]},
                                        event_id=f"complete-session-{day}")
        for position, item in enumerate(_items(EXERCISES, CHEST)):
            exercise = item["exercise_id"]
            action = service.add_exercise(session["id"], exercise, item["condition"], item["targets"],
                                          populate_sets=False, event_id=f"complete-action-{day}-{exercise}")
            for group in range(3):
                began = started + timedelta(seconds=180 + (position * 3 + group) * 220)
                clock[0] = began - timedelta(seconds=1)
                draft = service.add_set(action["id"], {"set_type": "work", "completion_state": "draft",
                    "reference_set": exercise == BENCH and group == 0},
                    event_id=f"complete-draft-{day}-{exercise}-{group}")
                clock[0] = began + timedelta(seconds=40)
                _, _, _, unit, load = EQUIPMENT[exercise]
                row = service.edit_set(draft["set_uuid"], {
                    "set_type": "work", "completion_state": "completed", "started_at": began.isoformat(),
                    "ended_at": clock[0].isoformat(), "load_value": load, "load_unit": unit,
                    "reps": first_reps[exercise] - group, "rir": 2, "rir_qualifier": "exact",
                    "rest_recorded_s": 180, "rest_recorded_method": "self_recorded_stopwatch",
                    "quality_status": "acceptable", "pain_flag": False,
                }, base_revision=draft["revision"], event_id=f"complete-finished-{day}-{exercise}-{group}")
                actuals.append({"exercise_id": exercise, "group": group + 1, "session_id": session["id"],
                                **{key: row[key] for key in ("set_uuid", "revision", "reps", "rir", "started_at",
                                                             "ended_at", "rest_recorded_s", "load_value", "load_unit")}})
        clock[0] += timedelta(minutes=2)
        service.end_session(session["id"], ended_at=clock[0].isoformat(), event_id=f"complete-ended-{day}")
    return actuals


def _body_values(day, variant):
    offset = (day - BASELINE_START).days
    jitter = (-2, -1, 1, 2, -1, 1)[offset % 6]
    values = {"sleep": 480 + jitter * 3, "rhr": 58 + jitter, "sdnn": 58 + jitter * 2,
              "rmssd": 50 + jitter * 2, "weight": 74 + jitter * .1, "spo2": 98 + jitter * .5,
              "fatigue": 1, "soreness": 1}
    if day >= FIRST_PERIOD_DAY:
        # All observed days are populated, including the rest days between sessions.
        stage = sum(day.isoformat() >= point for point in DAYS[1:])
        values.update(sleep=480, rhr=58, sdnn=58, rmssd=50)
        if variant != "all-body-usual":
            values["sleep"] = (480, 450, 440, 430)[stage]
        if variant == "multiple-body-worse":
            values.update(rhr=(58, 64, 66, 68)[stage], sdnn=(58, 46, 40, 35)[stage],
                          rmssd=(50, 40, 34, 30)[stage], fatigue=(1, 2, 3, 4)[stage],
                          soreness=(1, 2, 3, 3)[stage])
    return values


def _seed_body(repo, variant):
    days = []
    for offset in range((LAST_DAY - BASELINE_START).days + 1):
        day = BASELINE_START + timedelta(days=offset)
        values = _body_values(day, variant)
        import_sleep(repo, datetime.fromisoformat(_at(day)), values["sleep"])
        samples = [sample(metric, f"complete-{metric}-{day}", _at(day, "05:20:00" if metric == SPO2 else "07:00:00"),
                          values[key], unit, **extra)
                   for metric, key, unit, extra in (
                       (RHR, "rhr", "bpm", {}), (SDNN, "sdnn", "ms", {}), (RMSSD, "rmssd", "ms", {}),
                       (WEIGHT, "weight", "kg", {"scale_id": "synthetic-same-scale", "posture": "standing"}),
                       (SPO2, "spo2", "%", {}))]
        insert(repo, samples, available=_at(day, "07:10:00"))
        with patch("healthzip.state_log.datetime", _clock_class(_at(day, "17:31:00"))):
            subject = save_state(repo, observed_at=_at(day, "17:30:00"), fatigue=values["fatigue"],
                                 soreness=values["soreness"], pain="denied", muscle=CHEST,
                                 side="both", location="胸部", movement_impact="none",
                                 event_id=f"complete-state-{day}")
        repo.conn.execute("UPDATE source_revision SET available_at=? WHERE table_name='subjective_log' AND record_id=?",
                          (_at(day, "17:31:00"), subject))
        repo.conn.commit()
        days.append({"date": str(day), "training_day": str(day) in DAYS, **values})
    return days


def seed(folder, variant):
    folder.mkdir(parents=True, exist_ok=False)
    with closing(Repository(folder / "healthzip.sqlite3")) as repo:
        # Create genuine equipment/goal/template records without the older sparse history.
        seed_judgment_user(repo, through="2026-10-01")
        body = _seed_body(repo, variant)
        history, current = [], []
        for day in HISTORY_DAYS:
            history.extend(_session(repo, day, {BENCH: 11, INCLINE: 10, FLY: 12}))
        for index, day in enumerate(DAYS):
            current.extend(_session(repo, day, {exercise: values[index] for exercise, values in REPS.items()}))
    manifest = {"synthetic_only": True, "variant": variant, "body_daily_inputs": body,
                "prior_training_actuals": history, "current_training_actuals": current,
                "baseline_days": (FIRST_PERIOD_DAY - BASELINE_START).days,
                "current_body_days": (LAST_DAY - FIRST_PERIOD_DAY).days + 1}
    (folder / "input-manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")
    return manifest


def generate(folder, output, variant, stage):
    import healthzip

    source_root = Path(healthzip.__file__).parent
    source_hashes = {name: hashlib.sha256((source_root / name).read_bytes()).hexdigest()
                     for name in SOURCE_FILES if (source_root / name).exists()}
    source_signature = hashlib.sha256(json.dumps(source_hashes, sort_keys=True).encode()).hexdigest()[:16]
    manifest = json.loads((folder / "input-manifest.json").read_text())
    with closing(Repository(folder / "healthzip.sqlite3")) as repo:
        with patch("healthzip.workflows.period_report.datetime", _clock_class(CUTOFF)):
            report = create_report(repo, {"cutoff_time": CUTOFF, "timezone": ZONE}, period="month",
                                   display_count=2, knowledge_root=folder / "absent-knowledge",
                                   request_id=f"complete-inputs-{variant}-{stage}-{source_signature}")
        reopened = load_report(repo, report["report_id"])
        assert reopened["coach_summary"] == report["coach_summary"]
        assert reopened["markdown"] == report["markdown"]
        entry = read_muscle_judgment(repo, report, CHEST)
        multi = read_multi_period(repo, report, fields=("body_deviations", "raw_subjective_records",
                                                       "raw_body_records", "training_longitudinal_profile"))
    summary = report["coach_summary"]
    tracks = list(summary["track_facts"].values())
    assert len(tracks) == 9 and all(row["session_count"] == 4 for row in tracks)
    assert all(row["comparison_status"] == "recorded_conditions_agree" for row in tracks)
    assert all(not row["conditions"]["unknown"] and not row["conditions"]["changed"] for row in tracks)
    pairs = [pair for fact in entry.get("body_observations", ()) for pair in fact.get("pairs", ())]
    fatigue = [fact for fact in entry.get("body_observations", ()) if fact["metric"] == "subjective_fatigue"]
    assert fatigue and all(fact["observation_count"] == 4 and fact["session_count"] == 4 for fact in fatigue)
    assert all(pair["timing"] == "before_training" for fact in fatigue for pair in fact["pairs"])
    assert all(instant(pair["body_available_at"]) <= instant(pair["training_started_at"])
               for fact in fatigue for pair in fact["pairs"])
    for metric in ("sleep_stage", "resting_heart_rate_bpm", "hrv_sdnn_ms", "hrv_rmssd_ms"):
        row = summary["body_state"]["metrics"][metric]
        assert row["session_count"] == 4, (metric, row)
        if metric != "sleep_stage":
            assert row["reference_status"] != "incomplete", (metric, row)
        assert row["reference_days"]["unassessed"] == 0, (metric, row)
    brief = summary_markdown(summary, report["report_id"]).encode()
    full = report["markdown"].encode()
    output.mkdir(parents=True, exist_ok=True)
    (output / f"{variant}-brief.md").write_bytes(brief)
    (output / f"{variant}-full.md").write_bytes(full)
    (output / f"{variant}-summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n")
    (output / f"{variant}-inputs.json").write_bytes((folder / "input-manifest.json").read_bytes())
    (output / f"{variant}-body-facts.json").write_text(json.dumps({
        "body_observations": entry.get("body_observations", []), "body_deviations": multi.get("body_deviations"),
        "body_training_associations": (multi.get("training_longitudinal_profile") or {}).get("body_training_associations", []),
    }, ensure_ascii=False, indent=2) + "\n")
    assert source_hashes == {name: hashlib.sha256((source_root / name).read_bytes()).hexdigest()
                             for name in source_hashes}, "source_changed_during_probe"
    receipt = {"synthetic_only": True, "model_calls": 0, "network_calls": 0,
        "generation": "production_create_report_offline_no_judgment_request_no_mocked_model",
        "variant": variant, "stage": stage, "report_id": report["report_id"], "report_version": report["version"],
        "summary_version": summary["version"], "cutoff": CUTOFF, "timezone": ZONE,
        "baseline_days": manifest["baseline_days"], "current_body_days": manifest["current_body_days"],
        "training_sessions": len(DAYS), "current_work_sets": len(manifest["current_training_actuals"]),
        "body_state": summary["body_state"], "all_training_conditions_recorded_and_agree": True,
        "prior_training_sessions": len(HISTORY_DAYS), "body_pair_count_across_all_original_tracks": len(pairs),
        "inputs_sha256": hashlib.sha256((folder / "input-manifest.json").read_bytes()).hexdigest(),
        "brief_sha256": hashlib.sha256(brief).hexdigest(), "full_sha256": hashlib.sha256(full).hexdigest(),
        "source_sha256": source_hashes}
    (output / f"{variant}-receipt.json").write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n")
    return receipt


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--stage", required=True)
    parser.add_argument("--seed", action="store_true")
    args = parser.parse_args()
    receipts = []
    originals = None
    for variant in VARIANTS:
        folder = args.work / variant
        manifest = seed(folder, variant) if args.seed and not folder.exists() else json.loads((folder / "input-manifest.json").read_text())
        if originals is None:
            originals = manifest["current_training_actuals"]
        assert manifest["current_training_actuals"] == originals
        receipt = generate(folder, args.output, variant, args.stage)
        receipts.append(receipt)
        print(json.dumps({key: receipt[key] for key in ("variant", "report_id", "report_version", "brief_sha256")}), flush=True)
    comparison = []
    baseline_output = args.output.parent / "before"
    baseline_result = baseline_output / "result.json"
    if args.output.resolve() != baseline_output.resolve() and baseline_result.is_file():
        baselines = {row["variant"]: row for row in json.loads(baseline_result.read_text())["reports"]}
        for receipt in receipts:
            variant = receipt["variant"]
            earlier = baselines[variant]
            assert receipt["inputs_sha256"] == earlier["inputs_sha256"]
            with closing(Repository(args.work / variant / "healthzip.sqlite3")) as repo:
                archived = load_report(repo, earlier["report_id"])
            brief = summary_markdown(archived["coach_summary"], archived["report_id"]).encode()
            assert brief == (baseline_output / f"{variant}-brief.md").read_bytes()
            assert archived["markdown"].encode() == (baseline_output / f"{variant}-full.md").read_bytes()
            comparison.append({"variant": variant, "identical_input_manifest": True,
                               "archived_before_brief_unchanged": True, "archived_before_full_unchanged": True,
                               "before_report_id": earlier["report_id"], "after_report_id": receipt["report_id"]})
    (args.output / "result.json").write_text(json.dumps({"synthetic_only": True, "reports": receipts,
                                                       "comparison_with_before": comparison},
                                                       ensure_ascii=False, indent=2) + "\n")


if __name__ == "__main__":
    main()
