"""Supplemental 4.19 week receipts. Run with either checkout's src first on PYTHONPATH."""
import argparse
import hashlib
import json
from contextlib import chdir, closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from healthzip.db.repository import Repository
from healthzip.training.service import TrainingService
from healthzip.workflows.period_report import load_report
from healthzip.workflows.report_objects import read_multi_period
from tests.integration.test_monthly_followup_handoff import _clock
from tests.monthly_report_v3_fixture import _import_rhr, seed_monthly_v3, training_clock
from tests.weekly_fixture import seed_week
from tools.weekly_replay import issue


def write(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, default=str) + "\n")


def sign(repo, options, at):
    with patch("healthzip.workflows.period_report.datetime", _clock(at)):
        return issue(repo, options, week_start="2026-11-23")


def save(out, repo, name, signed):
    original = load_report(repo, signed["report_id"])
    raw = signed["markdown"].encode()
    assert original["markdown"].encode() == raw
    (out / (name + ".md")).write_bytes(raw)
    receipt = {k: original.get(k) for k in ("report_id", "created_at", "version", "report_window",
                                            "cutoff_time", "content_signature", "input_snapshot")}
    projection = read_multi_period(repo, original, fields=("report_plan", "observation_summary"))
    write(out / (name + ".json"), {**receipt, **projection, "sha256": hashlib.sha256(raw).hexdigest(),
                                   "synthetic": True, "reopened_equal": True, "model_calls": 0})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    out = parser.parse_args().output.resolve()
    out.mkdir(parents=True, exist_ok=False)
    with TemporaryDirectory() as folder, chdir(folder), closing(Repository(Path(folder) / "plan.db")) as repo:
        seed = seed_monthly_v3(repo)
        service = TrainingService(repo)
        selected = service.get_session(seed["plan_session_id"])["exercises"][0]
        row = selected["sets"][0]
        before = service.current_targets(selected["id"])
        earlier = dict(seed["analysis"], cutoff_time="2026-11-30T17:15:00+08:00")
        signed = sign(repo, earlier, "2026-11-30T17:16:00+08:00")
        with training_clock("2026-11-30T17:30:00+08:00"):
            service.update_set_target(row["set_uuid"], {**row["planned"], "load_value": 65},
                                      base_revision=row["revision"], event_id="419-selected-plan-revision")
        revised = service.get_set(row["set_uuid"])
        after = service.current_targets(selected["id"])
        latest = sign(repo, seed["analysis"], "2026-12-01T00:02:00+08:00")
        assert service.get_set(row["set_uuid"]) == revised
        write(out / "plan-input.json", {"inputs": seed, "earlier": earlier, "before": before, "after": after,
                                       "changed_at": "2026-11-30T17:30:00+08:00", "unchanged_after_issue": True})
        save(out, repo, "plan-60", signed)
        save(out, repo, "plan-65", latest)
    with TemporaryDirectory() as folder, chdir(folder), closing(Repository(Path(folder) / "body.db")) as repo:
        inputs = seed_week(repo, "load")
        samples = _import_rhr(repo, "joint")
        write(out / "body-input.json", {"fixture": "load", "options": inputs, "rhr": samples})
        save(out, repo, "body", sign(repo, inputs, "2026-11-30T00:01:00+08:00"))


if __name__ == "__main__":
    with patch("socket.create_connection", side_effect=AssertionError("offline")) as network, \
         patch("healthzip.ai.muscle_judgment._send", side_effect=AssertionError("model disabled")) as model:
        main()
        network.assert_not_called()
        model.assert_not_called()
