"""Replay the product's daily deviation policy on fixed synthetic user-months."""

import argparse
import json
from collections import Counter
from contextlib import closing
from dataclasses import asdict
from datetime import date, datetime, time, timedelta
from pathlib import Path
from random import Random
from tempfile import TemporaryDirectory
from zoneinfo import ZoneInfo

from healthzip.analytics.body_deviations import POLICIES, VERSION, build_body_deviations
from healthzip.db.repository import Repository
from healthzip.importers.incremental import import_json_payload
from healthzip.science.contracts import instant
from tests.integration.test_v171_training_associations import RHR, RMSSD, SDNN, SLEEP, sample

ZONE = ZoneInfo("Asia/Shanghai")
MONTH = date(2026, 12, 1)
END = date(2027, 1, 1)
CHANGE = date(2026, 12, 10)
REFERENCE_START = date(2026, 10, 20)
CHANGE_DAYS = 4
METRICS = {
    "sleep_stage": (SLEEP, "min", 450, 18, -120),
    "resting_heart_rate_bpm": (RHR, "bpm", 58, 1.5, 11),
    "hrv_sdnn_ms": (SDNN, "ms", 40, 2.5, -18),
    "hrv_rmssd_ms": (RMSSD, "ms", 50, 3.5, -22),
}


def _stamp(day, hour=0):
    return datetime.combine(day, time(hour), ZONE)


def _items(index, scenario):
    rng = Random(20261209 + index)
    selected = {metric: mean + rng.uniform(-5, 5) for metric, (_, _, mean, _, _) in METRICS.items()}
    for offset in range((END - REFERENCE_START).days):
        day = REFERENCE_START + timedelta(days=offset)
        observed = _stamp(day, 7)
        anomalous = CHANGE <= day < CHANGE + timedelta(days=CHANGE_DAYS)
        for metric, (kind, unit, _, spread, delta) in METRICS.items():
            value = round(rng.gauss(selected[metric], spread), 1)
            changed = scenario in {"injected", "late"} and anomalous
            if changed:
                value += delta
            device = "replacement instrument" if scenario == "device_switch" and day >= CHANGE else "synthetic device A"
            identity = f"{metric}-{day}"
            if kind == SLEEP:
                began = observed - timedelta(minutes=value)
                item = sample(kind, identity, began.isoformat(), "HKCategoryValueSleepAnalysisAsleep", None,
                              device=device, end=observed.isoformat(),
                              sleep_episode={"id": identity, "start": began.isoformat(), "end": observed.isoformat(),
                                             "classification": "main", "complete": True, "origin": "source_session",
                                             "declared_at": (observed + timedelta(minutes=1)).isoformat()})
            else:
                item = sample(kind, identity, observed.isoformat(), value, unit, device=device)
            available = observed + timedelta(minutes=5, days=5 if changed and scenario == "late" else 0)
            yield item, available.isoformat()


def _replay(root, index, scenario):
    with closing(Repository(root / f"{scenario}-{index}.sqlite")) as repo:
        data = list(_items(index, scenario))
        imported = import_json_payload({"samples": [item for item, _ in data]}, repo,
                                      source_name="synthetic body deviation replay", source_kind="canonical_json")
        if imported.status != "completed" or imported.invalid:
            raise RuntimeError(imported.errors)
        records = repo.rows("SELECT revision_id,payload_json FROM source_revision WHERE table_name='health_sample'")
        arrivals = {item["id"]: available for item, available in data}
        repo.conn.executemany("UPDATE source_revision SET available_at=? WHERE revision_id=?", [
            (arrivals[json.loads(row["payload_json"])["source_record_id"].rsplit(":", 1)[-1]], row["revision_id"])
            for row in records])
        repo.conn.commit()
        return build_body_deviations(repo, window_start=_stamp(MONTH).isoformat(),
                                     window_end=_stamp(END).isoformat(), cutoff_time=_stamp(END).isoformat(),
                                     timezone_name=ZONE.key)


def run(user_count=8):
    statistics = {}
    with TemporaryDirectory(prefix="body-deviation-replay-") as temp:
        root = Path(temp)
        for scenario in ("stable", "injected", "device_switch", "late"):
            counts, delays, off_window, subjects_detected = Counter(), [], [], 0
            for index in range(user_count):
                result = _replay(root, index, scenario)
                signals = result["signals"]
                counts.update(item["kind"] for item in signals)
                for metric in result["metrics"].values():
                    counts["observed_days"] += metric["observed_valid_local_days"]
                    counts["assessable_days"] += metric["assessable_local_days"]
                alerts = [item for item in signals if item["kind"] == "repeated"
                          and CHANGE.isoformat() <= item["first_date"] < (CHANGE + timedelta(days=CHANGE_DAYS)).isoformat()]
                if alerts:
                    subjects_detected += 1
                    waits = [(instant(item["first_prompt_available_at"]).astimezone(ZONE).date() - CHANGE).days
                             for item in alerts]
                    delays.append(min(waits))
                    if scenario == "late":
                        off_window.extend(wait for wait in waits if wait < 5)
            statistics[scenario] = {
                "synthetic_user_months": user_count,
                "items_per_month": {kind: counts[kind] / user_count for kind in ("single", "repeated", "simultaneous")},
                "unevaluable_metric_day_fraction": 1 - counts["assessable_days"] / counts["observed_days"],
            }
            if scenario in {"injected", "late"}:
                statistics[scenario].update(
                    detected_user_fraction=subjects_detected / user_count,
                    first_prompt_delay_local_days=sorted(delays),
                )
            if scenario == "late":
                statistics[scenario]["prompts_before_body_records_became_available"] = len(off_window)
    return {"policy_version": VERSION, "data": "synthetic_only",
            "algorithm_parameters": {metric: asdict(policy) for metric, policy in POLICIES.items()},
            "scenarios": statistics, "intervention_days": CHANGE_DAYS,
            "scope": "fixed Gaussian replay with assigned instrument switches and late availability"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    payload = json.dumps(run(), ensure_ascii=False, sort_keys=True, indent=2) + "\n"
    if args.output:
        args.output.write_text(payload, encoding="utf-8")
    print(payload, end="")


if __name__ == "__main__":
    main()
