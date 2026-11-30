"""Measure the avoided clone of the same complete request-local replay graph."""

from __future__ import annotations

import argparse
import hashlib
import json
import statistics
import time
from contextlib import closing
from pathlib import Path

from healthzip.db.repository import Repository
from healthzip.training.service import TrainingService
from healthzip.workflows.report_inputs import shared_report_inputs


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = {"complete": False, "synthetic_only": True,
        "scope": "same complete event graph in one request; clone policy stage only, not full report latency",
        "source_hashes": {name: hashlib.sha256(Path(name).read_bytes()).hexdigest()
            for name in ("src/healthzip/training/service.py", "src/healthzip/workflows/multi_period.py")},
        "samples": [], "os_cache": "retained", "concurrent_load": "shared host; independent validation may overlap"}
    args.output.parent.mkdir(exist_ok=True, parents=True)
    with closing(Repository(args.database)) as repo, shared_report_inputs(repo):
        assert repo.one("SELECT file_sha256 FROM import_batch")[0] == "synthetic-100000"
        service = TrainingService(repo)
        kwargs = {"cutoff_time": "2026-11-22T00:00:00+08:00", "window_start": "2026-06-01T00:00:00+08:00",
            "window_end": "2026-11-22T00:00:00+08:00", "_replay_only": True}
        shared = service.events_as_of(**kwargs, _share_report_readonly=True)
        before_json = json.dumps(shared, ensure_ascii=False, sort_keys=True)
        result.update(event_count=len(shared), decoded_json_bytes=len(before_json.encode()),
            exact_graph_sha256=hashlib.sha256(before_json.encode()).hexdigest())
        assert len({event["after"]["set_uuid"] for event in shared if event.get("entity_type") == "set"
            and isinstance(event.get("after"), dict) and event["after"].get("set_uuid")}) == 10000
        for index in range(5):
            sample, values = {"index": index}, {}
            for name, readonly in (("before", False), ("after", True)) if index % 2 == 0 else (("after", True), ("before", False)):
                start = time.perf_counter()
                values[name] = service.events_as_of(**kwargs, _share_report_readonly=readonly)
                sample[name + "_seconds"] = time.perf_counter() - start
            assert values["before"] == values["after"] == shared
            assert values["before"] is not shared and values["after"] is shared
            sample["same_complete_graph"] = True
            result["samples"].append(sample)
            args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
            print(json.dumps(sample), flush=True)
        assert json.dumps(shared, ensure_ascii=False, sort_keys=True) == before_json
    assert all(hashlib.sha256(Path(name).read_bytes()).hexdigest() == sha for name, sha in result["source_hashes"].items())
    result.update(complete=True, original_graph_unchanged=True,
        median_before_s=statistics.median(s["before_seconds"] for s in result["samples"]),
        median_after_s=statistics.median(s["after_seconds"] for s in result["samples"]))
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")


if __name__ == "__main__":
    main()
