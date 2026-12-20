"""Generate offline weekly before/after reports and cache counterexamples on synthetic SQLite."""
import argparse
import hashlib
import json
import tempfile
from contextlib import closing
from pathlib import Path
from time import perf_counter

from healthzip.analytics.cache import clear
from healthzip.db.repository import Repository
from healthzip.workflows.period_report import create_report, load_report
from healthzip.workflows.report_objects import read_multi_period
from tests.muscle_judgment_fixture import report_clock
from tests.weekly_fixture import PREVIOUS, seed_week


def issue(repo, analysis, period="week", **kwargs):
    return create_report(repo, analysis, period=period, knowledge_root=repo.path.parent / "missing",
                         **kwargs)


def statuses(r):
    return [(e["target_id"], a["exercise"], a["status"]) for e in r.get("muscle_judgments", [])
            for a in e.get("observation_actions", [])]


def probe(repo, case):
    inputs = seed_week(repo, {"order": "W05", "load": "load"}.get(case, "W02"))
    first = issue(repo, inputs)
    other = inputs if case == "copy" else dict(inputs, cutoff_time=PREVIOUS)
    # Simulate an earlier issue becoming visible after the first cache fill.
    with report_clock(other["cutoff_time"]):
        issue(repo, other, "month" if case == "month" else "week")
    hot = issue(repo, inputs)
    try:
        issue(repo, inputs, preceding_fact_report_id=first["report_id"])
        error = ""
    except ValueError as exc:
        error = str(exc)
    clear()
    cold = issue(repo, inputs)
    return dict(first=statuses(first), hot=statuses(hot), cold=statuses(cold),
                same=statuses(hot) == statuses(cold), refused=error)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    out = args.output
    out.mkdir(parents=True, exist_ok=False)
    for case in [*(f"W{i:02}" for i in range(1, 13)), "body", "flat", "load", "M01", "M04", "M06"]:
        with tempfile.TemporaryDirectory() as d, closing(Repository(Path(d) / "data.db")) as repo:
            inputs = seed_week(repo, {"M04": "W04", "M06": "W05"}.get(case, case))
            t = perf_counter()
            result = issue(repo, inputs, "month" if case.startswith("M") else "week")
            elapsed = perf_counter() - t
            saved = load_report(repo, result["report_id"])
            summary = read_multi_period(repo, saved, fields=("observation_summary",)).get("observation_summary")
            content = result["markdown"].encode()
            assert content == saved["markdown"].encode()
            (out / (case + ".md")).write_bytes(content)
            proof = dict(inputs=inputs, id=result["report_id"], version=result["version"],
                         view=result["reading_view"]["version"], seconds=elapsed, synthetic=True, model_calls=0,
                         sha256=hashlib.sha256(content).hexdigest(), summary=summary, reopened_equal=True)
            (out / (case + ".json")).write_text(json.dumps(proof, ensure_ascii=False, indent=2))
            print(case, proof["view"], statuses(result), flush=True)
    cache = {}
    for case in ("week", "month", "order", "load", "copy"):
        with tempfile.TemporaryDirectory() as d, closing(Repository(Path(d) / "data.db")) as repo:
            cache[case] = probe(repo, case)
            print(case, cache[case], flush=True)
    (out / "cache.json").write_text(json.dumps(cache, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
