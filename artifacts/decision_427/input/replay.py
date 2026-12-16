"""Recreate synthetic HealthZIP reports. Launch from the target repository root.

This invokes the repository's own offline fixture builders and captures results.
It does not grade the product, drive a browser, edit tracked files or push Git.
"""
import argparse
import itertools
import json
from contextlib import chdir, closing
from copy import deepcopy
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from artifacts.decision_425.periods import build as fixtures
from healthzip.training.service import TrainingService
from healthzip.workflows.period_report import load_report
from healthzip.workflows.report_objects import read_multi_period
from tests import decision_fixture_421 as journey
from tests import pretraining_fixture_419 as pre

HERE = Path(__file__).resolve().parent
CASES = json.loads((HERE / "cases.json").read_text(encoding="utf-8"))


def verify(repo, doc):
    frozen = load_report(repo, doc["report_id"])["markdown"]
    if frozen.encode() != doc["markdown"].encode():
        raise RuntimeError("Reopened download differs from issued document")
    data = read_multi_period(repo, doc, fields=("observation_summary",))["observation_summary"]
    return {"version": doc["version"], "brief": data["brief"],
            "titles": [s.get("titles") for s in data.get("graph", {}).get("scopes", [])]}


def history(repo, spec, past_start=True):
    original = TrainingService.edit_set

    def prepare_history(svc, uid, fields, *args, **kwargs):
        fields = deepcopy(fields)
        if not past_start:
            fields.pop("started_at", None)
        return original(svc, uid, fields, *args, **kwargs)

    with patch.object(journey, "inputs", return_value=deepcopy(spec)), patch.object(
        TrainingService, "edit_set", prepare_history
    ):
        return journey.build(repo, "A", issue=True)


def follow(repo, past_start, current_start, last):
    pack = history(repo, CASES["main"]["baseline"], past_start)
    svc = TrainingService(repo)
    reps = [11] if last is None else [11, 8, 7, last]
    for j, n in enumerate(reps):
        row = pack["session"]["exercises"][0]["sets"][j]
        t = datetime.fromisoformat(f"2026-12-05T17:{14 + 4*j:02d}:00+08:00")
        actual = dict(completion_state="completed", load_value=60, load_unit="kg",
                      reps=n, rir=2, ended_at=t.isoformat())
        if current_start:
            actual["started_at"] = (t - timedelta(seconds=40)).isoformat()
        if j:
            actual.update(rest_recorded_s=180, rest_recorded_method="manual")
        with journey.training_clock(t):
            svc.edit_set(row["set_uuid"], actual, base_revision=row["revision"])
    with journey.training_clock("2026-12-05T17:35:00+08:00"):
        svc.end_session(pack["session"]["id"])
    doc, _ = fixtures.issue(repo, "2026-12-06T14:00:00+08:00")
    out = verify(repo, doc)
    for prior in pack["reports"].values():
        verify(repo, prior)
    out.update(past_start=past_start, current_start=current_start, reps=reps)
    return out


def run(repo, group, key, case):
    if group in ("week", "month"):
        ids = fixtures.make(repo, deepcopy(case["rows"]))
        before = fixtures.independently(repo.path)
        if set(before) != set(ids):
            raise RuntimeError("Unexpected recorded sets")
        doc, _ = fixtures.issue(repo, case.get("cutoff") or fixtures.MONTH_CUTOFF)
        out = verify(repo, doc)
        if fixtures.independently(repo.path) != before:
            raise RuntimeError("Report changed training records")
        return out
    if group == "pre":
        with patch.object(pre, "inputs", return_value=deepcopy(case)):
            pack = pre.scenario(repo, key, issue=True)
        return pack["review"]["today_reading"]
    if group == "main":
        pack = history(repo, case)
        out = {k: verify(repo, doc) for k, doc in pack["reports"].items()}
        out["pre"] = pack["review"]["today_reading"]
        return out
    return follow(repo, *case)


def main():
    if not __debug__:
        raise RuntimeError("Run Python without -O")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="A NEW JSON file outside the repo")
    parser.add_argument("--group", choices=["all", *CASES, "follow"], default="all")
    args = parser.parse_args()
    target = args.output.resolve()
    if target.exists() or target.is_relative_to(Path.cwd().resolve()):
        parser.error("Please specify a new file outside the checkout")
    groups = dict(CASES)
    groups["follow"] = {
        f"{a}-{b}-{n}": (a, b, n)
        for a, b, n in itertools.product((0, 1), (0, 1), (5, 8))
    }
    groups["follow"]["early"] = (1, 0, None)
    results = {}
    for group, inputs in groups.items():
        if args.group not in ("all", group):
            continue
        results[group] = {}
        for key, spec in inputs.items():
            with TemporaryDirectory() as folder, chdir(folder), closing(
                fixtures.Repository(Path.cwd() / ".local" / "healthzip.sqlite3")
            ) as repo:
                results[group][key] = run(repo, group, key, spec)
            print(group, key, flush=True)
    with target.open("x", encoding="utf-8") as handle:
        json.dump(results, handle, ensure_ascii=False, indent=2)
    print({k: len(v) for k, v in results.items()})


if __name__ == "__main__":
    main()
